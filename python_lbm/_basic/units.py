"""Units helpers for basic-state I/O."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import field
import math
import re
from .common import (CANONICAL_UNITS, _as_text, _fail)


_LAT_UNIT_ALIASES = {
    "degreesnorth", "degreenorth", "degreesn", "degreen", "degn", "deg_n",
    "degrees_n", "degree_n",
}
_LON_UNIT_ALIASES = {
    "degreeseast", "degreeeast", "degreese", "degreee", "dege", "deg_e",
    "degrees_e", "degree_e",
}
_SIGMA_UNIT_ALIASES = {"1", "dimensionless"}
_STRICT_ALIASES = {
    "u": {"m/s", "ms-1", "ms^-1", "m*s^-1", "m.s-1", "m.s^-1",
          "ms^(-1)", "m/s-1"},
    "v": {"m/s", "ms-1", "ms^-1", "m*s^-1", "m.s-1", "m.s^-1",
          "ms^(-1)", "m/s-1"},
    "t": {"k", "kelvin", "kelvins"},
    "ps": {"hpa", "hectopascal", "hectopascals"},
    "q": {"kg/kg", "kgkg-1", "kgkg^-1", "kg*kg^-1", "kg.kg-1",
          "kg.kg^-1", "kgkg^(-1)"},
}
_BUILTIN_FACTORS = {
    "ps": {"pa": 0.01, "pascal": 0.01, "pascals": 0.01,
           "mb": 1.0, "mbar": 1.0, "millibar": 1.0, "millibars": 1.0},
    "q": {"g/kg": 0.001, "gkg-1": 0.001, "gkg^-1": 0.001,
          "gkg^(-1)": 0.001, "g*kg^-1": 0.001, "g.kg-1": 0.001,
          "g.kg^-1": 0.001},
    "u": {}, "v": {}, "t": {},
}
_KNOWN_INCOMPATIBLE = {
    "k", "kelvin", "kelvins", "degc", "c", "celsius", "degreec",
    "degreesc", "k/day", "kday-1", "kd-1", "k/s", "ks-1",
    "pa", "pascal", "pascals", "hpa", "hectopascal", "hectopascals",
    "mb", "mbar", "millibar", "millibars", "m/s", "m/s-1", "ms-1",
    "ms^-1", "m s-1", "kg/kg", "kgkg-1", "g/kg", "gkg-1",
    "m", "metre", "meter", "metres", "meters", "m2/s2", "m2s-2",
    "m**2/s**2", "1", "dimensionless", "s", "second", "seconds",
    "day", "days", "hour", "hours", "min", "minute", "minutes",
    "w/m2", "wm-2", "w m-2", "m2", "m^2",
}


def _unit_key(raw):
    text = str(raw).strip().lower()
    text = text.replace(" per ", "/").replace("·", "*").replace("**", "^")
    text = text.replace("μ", "u").replace("µ", "u")
    text = text.replace(" ", "")
    return text


def _unit_same(field, first, second):
    if first == second:
        return True
    if not isinstance(first, str) or not isinstance(second, str):
        return False
    first_key, second_key = _unit_key(first), _unit_key(second)
    if first_key == second_key:
        return True
    if first_key in _STRICT_ALIASES[field] and second_key in _STRICT_ALIASES[field]:
        return True
    builtin = _BUILTIN_FACTORS[field]
    if first_key in builtin and second_key in builtin:
        return math.isclose(builtin[first_key], builtin[second_key],
                            rel_tol=1e-15, abs_tol=0.0)
    return False


def _normalize_unit(name, raw, policy, path):
    target = CANONICAL_UNITS[name]
    if raw is None:
        _fail("E_UNITS_MISSING",
              f"{path}: field {name} expected explicit units {target!r}, actual missing; "
              "no unit is assumed", path=path, field_name=name,
              details={"expected": target, "actual": None,
                       "unit_policy": policy})
    if not isinstance(raw, str) or not raw.strip():
        _fail("E_UNITS_UNKNOWN", f"{path}: field {name} expected units {target!r}, "
              f"actual invalid {raw!r}", path=path, field_name=name,
              details={"expected": target, "actual": raw})
    text = raw.strip()
    key = _unit_key(text)
    if key in _STRICT_ALIASES[name]:
        return 1.0, {"mode": "none", "source_unit": text, "target_unit": target,
                     "factor": 1.0, "pint_used": False, "exact": True,
                     "basis": "canonical alias; no conversion"}
    if policy == "strict":
        if key in _KNOWN_INCOMPATIBLE:
            _fail("E_UNITS_INCOMPATIBLE",
                  f"{path}: field {name} expected {target!r} under strict policy, "
                  f"actual {text!r}; no implicit conversion", path=path,
                  field_name=name, details={"expected": target, "actual": text,
                                             "unit_policy": policy})
        _fail("E_UNITS_UNKNOWN",
              f"{path}: field {name} expected {target!r}, actual unsupported "
              f"unit {text!r}; no unit is guessed", path=path, field_name=name,
              details={"expected": target, "actual": text,
                       "unit_policy": policy})
    if policy != "convert":
        _fail("E_USAGE", f"unit_policy must be 'strict' or 'convert', "
              f"actual {policy!r}", path="unit_policy")
    if name == "t":
        code = ("E_UNITS_INCOMPATIBLE" if key in _KNOWN_INCOMPATIBLE
                else "E_UNITS_UNKNOWN")
        _fail(code, f"{path}: field t expected K only, actual {text!r}; "
              "temperature offsets and rates are unsupported", path=path,
              field_name="t", details={"expected": target, "actual": text,
                                        "unit_policy": policy})
    factors = _BUILTIN_FACTORS[name]
    factor = factors.get(key)
    if factor is not None:
        return factor, {"mode": "explicit", "source_unit": text,
                        "target_unit": target, "factor": float(factor),
                        "pint_used": False, "exact": True,
                        "basis": "builtin exact conversion; no Pint required"}
    if key in _KNOWN_INCOMPATIBLE:
        _fail("E_UNITS_INCOMPATIBLE",
              f"{path}: field {name} expected units convertible to {target!r}, "
              f"actual {text!r}; a physical assumption would be required",
              path=path, field_name=name,
              details={"expected": target, "actual": text,
                       "unit_policy": policy})
    try:
        import pint
    except ImportError:
        _fail("E_UNITS_CONVERSION_UNAVAILABLE",
              f"{path}: field {name} expected conversion to {target!r}, actual "
              f"{text!r}; optional Pint is unavailable and no builtin factor "
              "exists", path=path, field_name=name,
              details={"expected": target, "actual": text,
                       "unit_policy": policy})
    try:
        registry = pint.UnitRegistry()
        factor = float((1 * registry(text)).to(target).magnitude)
    except Exception as exc:
        _fail("E_UNITS_INCOMPATIBLE",
              f"{path}: field {name} expected units convertible to {target!r}, "
              f"actual {text!r}: {exc}", path=path, field_name=name,
              details={"expected": target, "actual": text,
                       "unit_policy": policy})
    if not math.isfinite(factor):
        _fail("E_UNITS_INCOMPATIBLE",
              f"{path}: field {name} conversion {text!r} -> {target!r} is not finite",
              path=path, field_name=name)
    return factor, {"mode": "explicit", "source_unit": text,
                    "target_unit": target, "factor": float(factor),
                    "pint_used": True, "exact": bool(factor == 1.0),
                    "basis": "optional Pint conversion"}

def _coord_unit(role, attrs, declared, path, *, allow_missing=False):
    allowed = {"lat": _LAT_UNIT_ALIASES, "lon": _LON_UNIT_ALIASES,
               "sigma": _SIGMA_UNIT_ALIASES}[role]
    canonical = {"lat": "degrees_north", "lon": "degrees_east",
                 "sigma": "1"}[role]
    sources = []
    raw_attr = attrs.get("units") if isinstance(attrs, Mapping) else None
    if raw_attr is not None:
        if not isinstance(raw_attr, str) or not raw_attr.strip():
            _fail("E_COORD_UNITS", f"{path}: coordinate {role} has invalid units "
                  f"attribute {raw_attr!r}", path=path, field_name=role)
        raw_attr = _as_text(raw_attr).strip()
        sources.append(("attribute", raw_attr))
    if declared is not None:
        if not isinstance(declared, str) or not declared.strip():
            _fail("E_COORD_UNITS", f"{path}: coordinate {role} has invalid "
                  f"declared units {declared!r}", path=path, field_name=role)
        sources.append(("declared", declared.strip()))
    if not sources:
        if allow_missing:
            return None
        _fail("E_COORD_UNITS", f"{path}: coordinate {role} expected units "
              f"{canonical!r}, actual missing", path=path, field_name=role,
              details={"expected": canonical, "actual": None})
    keys = []
    for origin, text in sources:
        key = re.sub(r"[\s_]+", "", text.lower())
        if key not in allowed:
            _fail("E_COORD_UNITS", f"{path}: coordinate {role} {origin} units "
                  f"{text!r} are not {canonical!r}; no coordinate unit is assumed",
                  path=path, field_name=role,
                  details={"expected": canonical, "actual": text,
                           "origin": origin})
        keys.append(key)
    if len(set(keys)) != 1:
        _fail("E_COORD_UNITS", f"{path}: coordinate {role} declared units "
              f"{sources[1][1]!r} conflict with attribute units "
              f"{sources[0][1]!r}", path=path, field_name=role,
              details={"expected": canonical,
                       "actual": [text for _, text in sources]})
    return canonical
