"""Units helpers for steady forcing conversion."""
from __future__ import annotations

import math
import re
from .common import (CANONICAL_UNITS, ForcingError, _fail, _get_pint)


def _unit_key(raw):
    text = str(raw).strip().lower()
    text = text.replace(" per ", "/").replace("·", "*").replace("**", "^")
    text = text.replace("μ", "u").replace("µ", "u")
    return re.sub(r"\s+", "", text)


def _expanded_alias_keys(*keys):
    result = set()
    for key in keys:
        result.add(_unit_key(key))
    return result


# Aliases that denote exactly the canonical unit and therefore never change
# values.  The table is deliberately explicit; unsupported spellings are an
# error rather than an invitation to guess.
_STRICT_ALIASES = {
    "K s-1": _expanded_alias_keys(
        "K s-1", "K/s", "K s^-1", "K s**-1", "K*s^-1", "kelvin/s",
        "kelvins/s", "K s^(-1)"),
    "s-2": _expanded_alias_keys(
        "s-2", "s^-2", "s**-2", "1/s2", "1/s^2", "1/s**2", "1s-2", "s^(-2)"),
    "s-1": _expanded_alias_keys(
        "s-1", "s^-1", "s**-1", "1/s", "1s-1", "1/s^1"),
    "kg kg-1 s-1": _expanded_alias_keys(
        "kg kg-1 s-1", "kg/kg/s", "kg kg^-1 s^-1", "kg kg**-1 s**-1",
        "kg*kg^-1*s^-1", "kg/kg s-1", "kg kg-1/s", "kg kg^-1/s",
        "kg/kg*s^-1"),
}

# Builtin same-dimension conversions used when Pint is absent (and as an
# exactness reference when Pint is present).  Keys are _unit_key values.
_BUILTIN_CONVERSIONS = {
    "K s-1": {
        **{k: (1.0, "identity") for k in _STRICT_ALIASES["K s-1"]},
        **{k: (1.0 / 86400.0, "day=86400 s") for k in _expanded_alias_keys(
            "K/day", "K d-1", "K day-1", "K d^-1", "K day^-1")},
        **{k: (1.0 / 3600.0, "hour=3600 s") for k in _expanded_alias_keys(
            "K/hour", "K h-1", "K hr-1", "K hour-1")},
        **{k: (1.0 / 60.0, "minute=60 s") for k in _expanded_alias_keys(
            "K/minute", "K min-1", "K minute-1")},
    },
    "s-2": {
        **{k: (1.0, "identity") for k in _STRICT_ALIASES["s-2"]},
        **{k: (1.0 / (86400.0 ** 2), "day^-2=(86400 s)^-2") for k in _expanded_alias_keys(
            "day-2", "day^-2", "d-2", "d^-2", "1/day2", "1/day^2", "1/d^2")},
        **{k: (1.0 / (3600.0 ** 2), "hour^-2=(3600 s)^-2") for k in _expanded_alias_keys(
            "hour-2", "hour^-2", "h-2", "h^-2", "1/hour2", "1/hour^2", "1/h^2")},
    },
    "s-1": {
        **{k: (1.0, "identity") for k in _STRICT_ALIASES["s-1"]},
        **{k: (1.0 / 86400.0, "day=86400 s") for k in _expanded_alias_keys(
            "day-1", "day^-1", "d-1", "d^-1", "1/day", "1/d")},
        **{k: (1.0 / 3600.0, "hour=3600 s") for k in _expanded_alias_keys(
            "hour-1", "hour^-1", "h-1", "h^-1", "1/hour", "1/h")},
        **{k: (1.0 / 60.0, "minute=60 s") for k in _expanded_alias_keys(
            "min-1", "minute-1", "1/min", "1/minute")},
    },
    "kg kg-1 s-1": {
        **{k: (1.0, "identity") for k in _STRICT_ALIASES["kg kg-1 s-1"]},
        **{k: (1e-3, "g=1e-3 kg") for k in _expanded_alias_keys(
            "g kg-1 s-1", "g/kg/s", "g kg^-1 s^-1", "g/kg s-1", "g kg-1/s")},
        **{k: (1.0 / 86400.0, "day=86400 s") for k in _expanded_alias_keys(
            "kg kg-1 day-1", "kg/kg/day", "kg kg^-1 day^-1", "kg/kg s-1/day")},
        **{k: (1e-3 / 86400.0, "g=1e-3 kg and day=86400 s") for k in _expanded_alias_keys(
            "g kg-1 day-1", "g/kg/day", "g kg^-1 day^-1", "g/kg s-1/day")},
    },
}

# Known units that cannot be converted to any forcing canonical unit without
# an additional physical assumption (or that are not tendencies at all).
_KNOWN_INCOMPATIBLE = _expanded_alias_keys(
    "K", "kelvin", "degC", "m/s", "m s-1", "Pa", "hPa", "Pa/s", "hPa/s",
    "m2 s-2", "m2/s2", "m2 s^-2", "m^2/s^2", "m", "W/m2", "W m-2", "W m^-2",
    "kg/kg", "kg kg-1", "g/kg", "1", "dimensionless", "s", "second", "day",
    "hour", "min", "minute", "mK", "K m2 W-1", "K s m2 kg-1",
)


def _looks_like_target_family(raw, target):
    """Heuristic used only when Pint is unavailable to distinguish
    'a convertible unit we do not implement' from an unknown string."""
    key = _unit_key(raw)
    if not key:
        return False
    if target == "K s-1":
        return ("k" in key or "kelvin" in key) and any(tok in key for tok in ("/", "^-", "day", "hour", "min", "s-", "^"))
    if target in ("s-2", "s-1"):
        return ("s" in key or "day" in key or "hour" in key or "min" in key) and any(tok in key for tok in ("^", "-", "/"))
    if target == "kg kg-1 s-1":
        return ("kg" in key or "g" in key) and any(tok in key for tok in ("/", "^-", "day", "hour", "min", "s-", "^"))
    return False


def _strict_unit(field, raw, *, path=None):
    target = CANONICAL_UNITS[field]
    if raw is None:
        _fail("E_UNITS_MISSING", f"field {field}: units must be declared; no unit is assumed",
              path=path or f"fields.{field}.units", field=field)
    if not isinstance(raw, str) or not raw.strip():
        _fail("E_UNITS_UNKNOWN", f"field {field}: invalid units {raw!r}", path=path or f"fields.{field}.units",
              field=field)
    key = _unit_key(raw)
    if key in _STRICT_ALIASES[target]:
        return target
    if key in _BUILTIN_CONVERSIONS[target] or key in _KNOWN_INCOMPATIBLE:
        _fail("E_UNITS_INCOMPATIBLE",
              f"field {field}: unit {raw!r} is not canonical {target!r}; strict mode does not convert "
              "values (use unit_policy='convert' for an explicit same-dimension conversion)",
              path=path or f"fields.{field}.units", field=field,
              details={"source": raw, "target": target})
    if _looks_like_target_family(raw, target):
        _fail("E_UNITS_INCOMPATIBLE",
              f"field {field}: unit {raw!r} is not canonical {target!r}; strict mode does not convert values",
              path=path or f"fields.{field}.units", field=field,
              details={"source": raw, "target": target})
    # Ask Pint for a dimension classification when available, but never use
    # it to numerically convert in strict mode.
    pint = _get_pint()
    if pint is not None:
        try:
            ureg = pint.UnitRegistry()
            ureg.Unit(raw)
            ureg.Unit(target)
        except Exception:
            _fail("E_UNITS_UNKNOWN", f"field {field}: unsupported unit {raw!r}; no unit is guessed",
                  path=path or f"fields.{field}.units", field=field)
        _fail("E_UNITS_INCOMPATIBLE",
              f"field {field}: unit {raw!r} is incompatible with canonical {target!r}; no numeric conversion "
              "or physical assumption is applied", path=path or f"fields.{field}.units", field=field,
              details={"source": raw, "target": target})
    _fail("E_UNITS_UNKNOWN", f"field {field}: unsupported unit {raw!r}; no unit is guessed",
          path=path or f"fields.{field}.units", field=field)


def _pint_factor(raw, target):
    """Return (factor, exact, basis) using Pint, or raise ForcingError."""
    pint = _get_pint()
    if pint is None:
        return None
    try:
        ureg = pint.UnitRegistry()
        source = ureg.Unit(raw)
        destination = ureg.Unit(target)
        if source.dimensionality != destination.dimensionality:
            _fail("E_UNITS_INCOMPATIBLE",
                  f"unit {raw!r} is incompatible with canonical {target!r}; a physical assumption or "
                  "different quantity would be required and is not supplied",
                  details={"source": raw, "target": target})
        factor = float((1.0 * source).to(destination).magnitude)
    except ForcingError:
        raise
    except Exception as exc:
        _fail("E_UNITS_UNKNOWN", f"unsupported unit {raw!r}: {exc}",
              details={"source": raw, "target": target})
    if not math.isfinite(factor):
        _fail("E_UNITS_INCOMPATIBLE", f"unit {raw!r} conversion to {target!r} is not finite",
              details={"source": raw, "target": target})
    return factor


def _convert_unit(field, raw, *, path=None):
    """Return (target, conversion_record, factor)."""
    target = CANONICAL_UNITS[field]
    if raw is None:
        _fail("E_UNITS_MISSING", f"field {field}: units must be declared; no unit is assumed",
              path=path or f"fields.{field}.units", field=field)
    if not isinstance(raw, str) or not raw.strip():
        _fail("E_UNITS_UNKNOWN", f"field {field}: invalid units {raw!r}", path=path or f"fields.{field}.units",
              field=field)
    key = _unit_key(raw)
    if key in _STRICT_ALIASES[target]:
        return target, {
            "mode": "none", "source": raw, "target": target, "factor": 1.0,
            "pint_used": False, "exact": True, "basis": "canonical alias; no conversion",
        }, 1.0
    builtin = _BUILTIN_CONVERSIONS[target].get(key)
    if _get_pint() is not None:
        try:
            factor = _pint_factor(raw, target)
            pint_used = True
            if builtin is not None:
                exact = bool(math.isclose(factor, builtin[0], rel_tol=1e-14, abs_tol=1e-18))
                basis = builtin[1]
            else:
                exact = bool(factor == 1.0)
                basis = "pint conversion"
        except ForcingError as exc:
            if exc.code == "E_UNITS_UNKNOWN" and builtin is not None:
                factor = builtin[0]
                pint_used = False
                exact = True
                basis = builtin[1]
            else:
                raise
    else:
        if builtin is not None:
            factor = builtin[0]
            pint_used = False
            exact = True
            basis = builtin[1]
        elif key in _KNOWN_INCOMPATIBLE:
            _fail("E_UNITS_INCOMPATIBLE",
                  f"field {field}: unit {raw!r} is incompatible with canonical {target!r}; no numeric "
                  "conversion or physical assumption is applied",
                  path=path or f"fields.{field}.units", field=field,
                  details={"source": raw, "target": target})
        elif _looks_like_target_family(raw, target):
            _fail("E_UNITS_CONVERSION_UNAVAILABLE",
                  f"field {field}: explicit conversion {raw!r} -> {target!r} requires Pint or a builtin "
                  "factor not available in this installation; no approximate conversion is performed "
                  "(install the optional units dependency or pre-convert the data)",
                  path=path or f"fields.{field}.units", field=field,
                  details={"source": raw, "target": target})
        else:
            _fail("E_UNITS_UNKNOWN", f"field {field}: unsupported unit {raw!r}; no unit is guessed",
                  path=path or f"fields.{field}.units", field=field)
    return target, {
        "mode": "explicit", "source": raw, "target": target, "factor": float(factor),
        "pint_used": bool(pint_used), "exact": bool(exact), "basis": basis,
    }, float(factor)


# ---------------------------------------------------------------------------
# Coordinates and data model
# ---------------------------------------------------------------------------

_LAT_UNIT_ALIASES = {
    "degrees_north", "degree_north", "degreesnorth", "degreenorth",
    "degrees_n", "degree_n", "degreesn", "degreen", "deg_n", "degn",
}
_LON_UNIT_ALIASES = {
    "degrees_east", "degree_east", "degreeseast", "degreeeast",
    "degrees_e", "degree_e", "degreese", "degreee", "deg_e", "dege",
}


def _coord_unit(raw, declared, axis, *, path=None, role=None):
    table = _LAT_UNIT_ALIASES if axis == "lat" else _LON_UNIT_ALIASES
    canonical = "degrees_north" if axis == "lat" else "degrees_east"
    vals = []
    for value in (raw, declared):
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            _fail("E_COORD_UNITS", f"{role or axis} coordinate units are invalid: {value!r}",
                  path=path or "coordinates", field=role)
        key = re.sub(r"\s+", "", value.strip().lower())
        if key not in table:
            _fail("E_COORD_UNITS",
                  f"{role or axis} coordinate units {value!r} are not {canonical}; no coordinate unit is assumed",
                  path=path or "coordinates", field=role)
        vals.append(canonical)
    if not vals:
        _fail("E_COORD_UNITS",
              f"{role or axis} coordinate units must be declared as {canonical} "
              "(coordinate attribute units or explicit lat_units/lon_units=); no unit is assumed",
              path=path or "coordinates", field=role)
    if len(set(vals)) != 1:
        _fail("E_COORD_UNITS",
              f"{role or axis} coordinate units {declared!r} conflict with attribute units {raw!r}",
              path=path or "coordinates", field=role)
    return canonical

def _units_same(field, first, second):
    if first == second:
        return True
    if not isinstance(first, str) or not isinstance(second, str):
        return False
    k1, k2 = _unit_key(first), _unit_key(second)
    if k1 == k2:
        return True
    target = CANONICAL_UNITS[field]
    if k1 in _STRICT_ALIASES[target] and k2 in _STRICT_ALIASES[target]:
        return True
    builtin = _BUILTIN_CONVERSIONS[target]
    if k1 in builtin and k2 in builtin:
        return math.isclose(builtin[k1][0], builtin[k2][0], rel_tol=1e-15, abs_tol=0.0)
    return False
