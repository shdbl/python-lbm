"""Validation helpers for basic-state I/O."""
from __future__ import annotations

from collections.abc import Mapping
from ..make_basic import SIG20
from .._regrid import TARGET_LAT
from .._regrid import TARGET_LON
import math
import numpy as np
from .common import (BasicCoordinates, BasicState, CANONICAL_UNITS, FIELD_ORDER, _DIMS, _LAT_SIZE, _LEVELS, _LON_SIZE, _SIGMA, _TIME_DIMS, _TOLERANCE, _VERTICAL_NAMES, _as_text, _fail, _parse_model_time, _user_metadata)
from .units import (_coord_unit, _normalize_unit, _unit_same)
from .provenance import (_normalized_sha256, _verify_sidecar_if_present)


def _attrs_from_var(var):
    if hasattr(var, "attrs"):
        return dict(var.attrs)
    if hasattr(var, "ncattrs"):
        return {name: var.getncattr(name) for name in var.ncattrs()}
    return {}


def _check_fill_scale(name, attrs, path, *, coordinate=False):
    label = f"coordinate {name}" if coordinate else f"field {name}"
    fills = [key for key in ("_FillValue", "missing_value", "valid_min",
                             "valid_max", "valid_range") if key in attrs]
    if fills:
        _fail("E_MASK",
              f"{path}: {label} has missing/fill metadata {fills}; masks and "
              "fill values are not accepted or filled", path=path,
              field_name=name, details={"attributes": fills})
    for attr, default in (("scale_factor", 1.0), ("add_offset", 0.0)):
        if attr not in attrs:
            continue
        raw = attrs[attr]
        try:
            value = float(_as_text(raw))
        except (TypeError, ValueError):
            _fail("E_SCALE_UNSUPPORTED",
                  f"{path}: {label} has non-numeric {attr}={raw!r}; CF scaling "
                  "is not implicitly decoded", path=path, field_name=name,
                  details={"attribute": attr, "actual": str(raw)})
        if not math.isfinite(value) or value != default:
            _fail("E_SCALE_UNSUPPORTED",
                  f"{path}: {label} has CF {attr}={raw!r}, expected {default!r}; "
                  "scaling/offset is not implicitly decoded", path=path,
                  field_name=name,
                  details={"attribute": attr, "actual": value,
                           "expected": default})


def _prepare_array(name, data, path, *, coordinate=False, allow_integer=False):
    if np.ma.isMaskedArray(data) and np.any(np.ma.getmaskarray(data)):
        _fail("E_MASK", f"{path}: field {name} expected unmasked values, "
              "actual masked entries", path=path, field_name=name)
    array = np.asarray(np.ma.getdata(data) if np.ma.isMaskedArray(data) else data)
    if coordinate:
        if array.dtype.kind not in "fiu":
            _fail("E_TYPE", f"{path}: coordinate {name} expected finite numeric "
                  f"data, actual {array.dtype}", path=path, field_name=name,
                  details={"expected": ["integer", "float32", "float64"],
                           "actual": str(array.dtype)})
        if array.dtype.kind in "iu" and not allow_integer:
            # Coordinates are converted to float64; integer coordinates are
            # still explicit numeric axes and are not a data-cast shortcut.
            pass
        return np.ascontiguousarray(array, dtype=np.float64)
    if array.dtype.kind != "f" or array.dtype.itemsize not in (4, 8):
        _fail("E_TYPE", f"{path}: field {name} expected float32/float64, "
              f"actual {array.dtype}", path=path, field_name=name,
              details={"expected": ["float32", "float64"],
                       "actual": str(array.dtype)})
    native = np.float32 if array.dtype.itemsize == 4 else np.float64
    array = np.asarray(array, dtype=native)
    if array.dtype != np.dtype(native):
        array = np.array(array, dtype=native, copy=True)
    return array

def _validate_coordinates(raw, *, declared_units, path, allow_missing_units=False,
                          warnings=None):
    warnings = warnings if warnings is not None else []
    expected = {"sigma": SIG20, "lat": TARGET_LAT, "lon": TARGET_LON}
    sizes = {"sigma": _LEVELS, "lat": _LAT_SIZE, "lon": _LON_SIZE}
    clean = {}
    units = {}
    for role in ("sigma", "lat", "lon"):
        if role not in raw or raw[role] is None:
            _fail("E_DIM_UNKNOWN", f"{path}: expected coordinate {role}, actual "
                  "missing", path=path, field_name=role)
        entry = raw[role]
        attrs = dict(entry.get("attrs") or {})
        _check_fill_scale(role, attrs, path, coordinate=True)
        name = role
        array = _prepare_array(name, entry.get("values"), path,
                               coordinate=True)
        if array.ndim != 1:
            _fail("E_COORD_ORDER", f"{path}: coordinate {role} expected a 1D "
                  f"vector, actual shape {array.shape}", path=path,
                  field_name=role)
        if array.size != sizes[role]:
            code = "E_LEVEL_COUNT" if role == "sigma" else "E_SHAPE"
            _fail(code, f"{path}: coordinate {role} expected length "
                  f"{sizes[role]}, actual {array.size}", path=path,
                  field_name=role,
                  details={"expected": sizes[role], "actual": int(array.size)})
        if not np.isfinite(array).all():
            _fail("E_TYPE", f"{path}: coordinate {role} expected finite values, "
                  "actual NaN/Inf", path=path, field_name=role)
        if np.unique(array).size != array.size:
            _fail("E_COORD_DUPLICATE", f"{path}: coordinate {role} expected "
                  "unique values, actual duplicates", path=path, field_name=role)
        diff = np.diff(array)
        if role == "lat":
            if not np.all(diff < 0):
                _fail("E_COORD_ORDER", f"{path}: coordinate lat expected strictly "
                      "descending north-to-south values, actual non-monotonic "
                      "or ascending", path=path, field_name="lat")
            if np.any(array < -90.0) or np.any(array > 90.0):
                _fail("E_LAT_RANGE", f"{path}: coordinate lat expected values in "
                      "[-90, 90], actual range "
                      f"[{float(array.min()):g}, {float(array.max()):g}]",
                      path=path, field_name="lat")
        elif role == "lon":
            if not np.all(diff > 0):
                _fail("E_COORD_ORDER", f"{path}: coordinate lon expected strictly "
                      "ascending values, actual non-monotonic or descending",
                      path=path, field_name="lon")
            if np.any(array < 0.0) and np.all(array >= -360.0) and np.all(array <= 360.0):
                _fail("E_LON_CONVENTION",
                      f"{path}: coordinate lon expected convention 0..360, "
                      f"actual negative longitude range "
                      f"[{float(array.min()):g}, {float(array.max()):g}]",
                      path=path, field_name="lon")
            if np.any(array < 0.0) or np.any(array >= 360.0):
                _fail("E_LON_RANGE", f"{path}: coordinate lon expected values in "
                      "[0, 360), actual range "
                      f"[{float(array.min()):g}, {float(array.max()):g}]",
                      path=path, field_name="lon")
        else:
            if not np.all(diff < 0):
                _fail("E_LEVEL_ORDER", f"{path}: coordinate sigma expected "
                      "strictly decreasing bottom-to-top values, actual "
                      "non-monotonic or ascending", path=path,
                      field_name="sigma")
        unit = _coord_unit(role, attrs, (declared_units or {}).get(role), path,
                           allow_missing=allow_missing_units)
        if unit is None:
            warnings.append(f"coordinate {role} units undeclared; geometry-only result")
        else:
            units[role] = unit
        tolerance = _TOLERANCE
        if not np.allclose(array, expected[role], rtol=0, atol=tolerance):
            if role == "sigma":
                code = "E_SIGMA_VALUES"
            elif role == "lat":
                code = "E_GRID"
            else:
                code = "E_GRID"
            delta = float(np.max(np.abs(array - expected[role])))
            _fail(code, f"{path}: coordinate {role} expected canonical T42/SIG20 "
                  f"within atol={tolerance}, actual max_abs_diff={delta:g}",
                  path=path, field_name=role,
                  details={"expected": f"canonical {role}",
                           "actual_max_abs_diff": delta, "atol": tolerance})
        clean[role] = np.array(array, copy=True)
    return BasicCoordinates(clean["sigma"], clean["lat"], clean["lon"], _SIGMA), units


def _validate_field_dims_and_shape(name, entry, coord_sizes, coord_names,
                                   raw_coords, path):
    dims = tuple(str(d) for d in (entry.get("dims") or ()))
    if len(set(dims)) != len(dims):
        _fail("E_DIM_DUPLICATE", f"{path}: field {name} declared duplicate "
              f"dimensions {dims}", path=path, field_name=name)
    allowed = set(coord_names.values())
    for dim in dims:
        lower = dim.lower()
        if lower in _TIME_DIMS:
            _fail("E_TIME_UNSUPPORTED", f"{path}: field {name} uses time "
                  f"dimension {dim!r}; inputs must be static", path=path,
                  field_name=name)
        if dim not in allowed:
            code = ("E_VERTICAL_UNSUPPORTED" if lower in _VERTICAL_NAMES
                    else "E_DIM_UNKNOWN")
            _fail(code, f"{path}: field {name} uses unsupported dimension "
                  f"{dim!r}; expected {sorted(allowed)}", path=path,
                  field_name=name, details={"expected": sorted(allowed),
                                             "actual": dim})
    expected = ({"lat", "lon"} if name == "ps" else {"sigma", "lat", "lon"})
    role_by_name = {v: k for k, v in coord_names.items()}
    expected_names = {coord_names[r] for r in expected}
    if entry.get("data") is None:
        _fail("E_SHAPE", f"{path}: field {name} has no data", path=path,
              field_name=name)
    data = entry.get("data")
    ndim = np.ndim(data)
    if len(dims) != ndim or set(dims) != expected_names:
        _fail("E_SHAPE", f"{path}: field {name} expected dimensions "
              f"{tuple(coord_names[r] for r in ('sigma', 'lat', 'lon')) if name != 'ps' else (coord_names['lat'], coord_names['lon'])} "
              f"and rank {3 if name != 'ps' else 2}, actual dims {dims} "
              f"and rank {ndim}", path=path, field_name=name,
              details={"expected_dims": [coord_names[r] for r in expected],
                       "actual_dims": list(dims)})
    axes = []
    for role in ("sigma", "lat", "lon") if name != "ps" else ("lat", "lon"):
        axes.append(dims.index(coord_names[role]))
    shape = np.shape(data)
    if name == "ps":
        expected_shape = (coord_sizes["lat"], coord_sizes["lon"])
        if shape != expected_shape:
            _fail("E_SHAPE", f"{path}: field ps expected shape "
                  f"{expected_shape}, actual {shape}", path=path,
                  field_name="ps", details={"expected": expected_shape,
                                            "actual": shape})
        return tuple(axes), shape
    if shape[axes[0]] != _LEVELS:
        _fail("E_LEVEL_COUNT", f"{path}: field {name} expected {_LEVELS} sigma "
              f"levels, actual {shape[axes[0]]}; no padding, truncation or "
              "vertical interpolation is performed", path=path,
              field_name=name, details={"expected": _LEVELS,
                                        "actual": int(shape[axes[0]])})
    expected_shape = (_LEVELS, coord_sizes["lat"], coord_sizes["lon"])
    if (shape[axes[0]], shape[axes[1]], shape[axes[2]]) != expected_shape:
        _fail("E_SHAPE", f"{path}: field {name} expected shape "
              f"{expected_shape}, actual {shape}", path=path, field_name=name,
              details={"expected": expected_shape, "actual": shape})
    return tuple(axes), shape


def _normalize_raw(raw, options, *, unit_policy, allow_missing_units=False):
    path = raw.get("path")
    label = str(path) if path is not None else f"<{raw.get('kind', 'memory')}>"
    warnings = list(raw.get("warnings") or [])
    coord_names = raw.get("coord_dims") or {"sigma": "sigma", "lat": "lat",
                                            "lon": "lon"}
    raw_coords = raw.get("coords") or {}
    for role, entry in raw_coords.items():
        if entry is not None and entry.get("values") is not None:
            arr = np.asarray(entry["values"])
            if arr.ndim != 1:
                _fail("E_COORD_ORDER", f"{label}: coordinate {role} expected a "
                      f"1D vector, actual shape {arr.shape}", path=path,
                      field_name=role)
    coord_sizes = {"sigma": _LEVELS, "lat": _LAT_SIZE, "lon": _LON_SIZE}
    for role in ("sigma", "lat", "lon"):
        if role not in raw_coords or raw_coords[role] is None:
            _fail("E_DIM_UNKNOWN", f"{label}: expected coordinate {role}, actual "
                  "missing", path=path, field_name=role)
        arr = np.asarray(raw_coords[role].get("values"))
        if arr.ndim != 1:
            _fail("E_COORD_ORDER", f"{label}: coordinate {role} expected a 1D "
                  f"vector, actual shape {arr.shape}", path=path,
                  field_name=role)
        coord_sizes[role] = int(arr.size)
    fields_raw = raw.get("fields") or {}
    missing = [name for name in FIELD_ORDER if name not in fields_raw]
    if missing:
        _fail("E_FIELD_MISSING", f"{label}: required field(s) {missing} are "
              "missing; canonical fields are u,v,t,ps,q and no field is "
              "synthesized", path=path, field_name=missing[0],
              details={"missing": missing})
    for name in fields_raw:
        if name not in FIELD_ORDER:
            _fail("E_FIELD_UNKNOWN", f"{label}: unknown field {name!r}; "
                  "canonical fields are u,v,t,ps,q and no variable-name "
                  "guessing/renaming is performed", path=path,
                  field_name=str(name))
    prepared = {}
    for name in FIELD_ORDER:
        entry = fields_raw[name]
        attrs = dict(entry.get("attrs") or {})
        _check_fill_scale(name, attrs, label)
        axes, shape = _validate_field_dims_and_shape(
            name, entry, coord_sizes, coord_names, raw_coords, label)
        data = _prepare_array(name, entry.get("data"), label)
        ndim = data.ndim
        if ndim != len(axes):
            _fail("E_SHAPE", f"{label}: field {name} rank mismatch", path=path,
                  field_name=name)
        if axes != tuple(range(ndim)):
            data = np.transpose(data, axes)
        if not data.flags.c_contiguous:
            data = np.ascontiguousarray(data)
        prepared[name] = {"data": np.array(data, copy=True), "attrs": attrs,
                          "dims": tuple(entry.get("dims") or ()),
                          "source_shape": tuple(shape)}
    declared_units = options.get("units")
    if declared_units is not None:
        if not isinstance(declared_units, Mapping):
            _fail("E_USAGE", "units= must be a mapping of field name to unit "
                  "string or None", path="units")
        allowed_unit_keys = set(FIELD_ORDER) | {"sigma", "lat", "lon"}
        for key in declared_units:
            if key not in allowed_unit_keys:
                _fail("E_FIELD_UNKNOWN", f"units= contains unknown field "
                      f"{key!r}", path="units", field_name=str(key))
        for key, value in declared_units.items():
            if value is not None and (not isinstance(value, str)
                                      or not value.strip()):
                _fail("E_UNITS_UNKNOWN", f"{label}: field {key} has invalid "
                      f"declared units {value!r}", path=path, field_name=str(key))
    coord_declared = {}
    for role in ("sigma", "lat", "lon"):
        explicit = options.get(f"{role}_units")
        mapped = declared_units.get(role) if isinstance(declared_units, Mapping) else None
        if explicit is not None and mapped is not None and str(explicit) != str(mapped):
            _fail("E_COORD_UNITS", f"{label}: coordinate {role} declared units "
                  f"{explicit!r} conflict with units mapping {mapped!r}",
                  path=path, field_name=role)
        coord_declared[role] = explicit if explicit is not None else mapped
    coordinates, coord_units = _validate_coordinates(
        raw_coords, declared_units=coord_declared, path=label,
        allow_missing_units=allow_missing_units, warnings=warnings)
    # unit policy for data fields
    conversions = {}
    units = {}
    field_reports = {}
    geometry_only = any(coord_units.get(r) is None for r in ("sigma", "lat", "lon"))
    for name in FIELD_ORDER:
        info = prepared[name]
        attrs = info["attrs"]
        attr_unit = attrs.get("units")
        if attr_unit is not None:
            attr_unit = _as_text(attr_unit)
            if not isinstance(attr_unit, str):
                _fail("E_UNITS_UNKNOWN", f"{label}: field {name} has invalid "
                      f"units attribute {attr_unit!r}", path=path, field_name=name)
            attr_unit = attr_unit.strip()
        declared = declared_units.get(name) if isinstance(declared_units, Mapping) else None
        if declared is not None and not isinstance(declared, str):
            _fail("E_UNITS_UNKNOWN", f"{label}: field {name} has invalid declared "
                  f"units {declared!r}", path=path, field_name=name)
        if (attr_unit is not None and declared is not None
                and not _unit_same(name, attr_unit, declared)):
            _fail("E_UNITS_INCOMPATIBLE", f"{label}: field {name} declared units "
                  f"{declared!r} conflict with attribute units {attr_unit!r}",
                  path=path, field_name=name,
                  details={"expected": attr_unit, "actual": declared})
        source_unit = attr_unit if attr_unit is not None else (
            declared.strip() if isinstance(declared, str) else None)
        if source_unit is None:
            if allow_missing_units:
                units[name] = None
                conversions[name] = {
                    "mode": "none", "source_unit": None,
                    "target_unit": None, "factor": None, "pint_used": False,
                    "exact": True,
                    "basis": "units undeclared; geometry-only result",
                }
                geometry_only = True
                warnings.append(f"field {name} units undeclared; geometry-only result")
            else:
                _fail("E_UNITS_MISSING", f"{label}: field {name} expected explicit "
                      f"units {CANONICAL_UNITS[name]!r}, actual missing; no unit "
                      "is assumed", path=path, field_name=name,
                      details={"expected": CANONICAL_UNITS[name],
                               "actual": None,
                               "unit_policy": unit_policy})
            factor = 1.0
        else:
            factor, conversion = _normalize_unit(name, source_unit, unit_policy,
                                                 label)
            conversions[name] = conversion
            units[name] = CANONICAL_UNITS[name]
        data = info["data"]
        if factor != 1.0:
            with np.errstate(over="ignore", invalid="ignore"):
                if data.dtype == np.float32:
                    data = np.asarray(data * np.float32(factor), dtype=np.float32)
                else:
                    data = np.asarray(data * float(factor), dtype=np.float64)
            if not np.isfinite(data).all():
                _fail("E_NONFINITE", f"{label}: field {name} expected finite "
                      "values after unit conversion, actual NaN/Inf", path=path,
                      field_name=name)
        if not np.isfinite(data).all():
            _fail("E_NONFINITE", f"{label}: field {name} expected finite values, "
                  "actual NaN/Inf; no missing values are filled", path=path,
                  field_name=name)
        if np.max(np.abs(data)) > np.finfo(np.float32).max:
            _fail("E_NONFINITE", f"{label}: field {name} exceeds finite float32 range",
                  path=path, field_name=name)
        if name == "ps" and np.any(data <= 0):
            _fail("E_RANGE", f"{label}: surface pressure must be positive",
                  path=path, field_name=name)
        info["data"] = data
        field_reports[name] = {
            "shape": [int(x) for x in data.shape], "dims": list(_DIMS[name]),
            "dtype": str(data.dtype), "units": units[name],
            "source_unit": source_unit,
            "units_status": "declared" if source_unit is not None else "undeclared",
            "unit_policy": unit_policy, "conversion": conversions[name],
            "finite": True,
        }
        prepared[name] = info
    prior_conversions = raw.get("prior_conversions")
    if isinstance(prior_conversions, Mapping):
        for name in FIELD_ORDER:
            old = prior_conversions.get(name)
            if (isinstance(old, Mapping)
                    and conversions[name].get("mode") == "none"
                    and conversions[name].get("source_unit") is not None):
                conversions[name] = dict(old)
                field_reports[name]["conversion"] = dict(old)
                field_reports[name]["source_unit"] = old.get("source_unit")
    sigma_convention = raw.get("sigma_convention")
    if sigma_convention is None:
        sigma_convention = (raw.get("global_attrs") or {}).get("sigma_convention")
    if sigma_convention is not None:
        sigma_convention = _as_text(sigma_convention)
        if str(sigma_convention) != _SIGMA:
            _fail("E_SIGMA_CONVENTION_MISMATCH",
                  f"{label}: global sigma_convention={sigma_convention!r}, "
                  f"expected {_SIGMA!r}; model_formula/pressure/height conventions "
                  "are not accepted", path=path, field_name="sigma_convention")
    model_time = raw.get("model_time")
    if model_time is not None:
        model_time = _parse_model_time(model_time, label)
    normalized_sha = _normalized_sha256(
        {name: prepared[name]["data"] for name in FIELD_ORDER})
    # sidecar verification for file sources
    _verify_sidecar_if_present(raw, options, normalized_sha)
    unit_values = {name: units[name] for name in FIELD_ORDER}
    declared_count = sum(1 for value in units.values() if value is not None)
    units_status = ("declared" if declared_count == len(FIELD_ORDER)
                    else "undeclared" if declared_count == 0 else "partial")
    provenance = dict(raw.get("provenance") or {})
    provenance.setdefault("source", raw.get("source"))
    provenance["format"] = raw.get("format")
    provenance["inputs"] = list(raw.get("inputs") or [])
    provenance["fields"] = field_reports
    provenance["units"] = unit_values
    provenance["conversions"] = conversions
    provenance["model_time"] = list(model_time) if model_time is not None else None
    provenance["normalized_sha256"] = normalized_sha
    if raw.get("source_sha256") is not None:
        provenance["source_sha256"] = raw["source_sha256"]
    if raw.get("global_attrs"):
        ga = raw["global_attrs"]
        for key in ("calendar", "perpet", "basic_state_schema_version",
                    "Conventions", "python_lbm_version"):
            if key in ga:
                provenance[key] = _as_text(ga[key])
    user_meta = _user_metadata(raw.get("user_metadata"))
    if user_meta:
        provenance["user_metadata"] = user_meta
    user_meta = _user_metadata(options.get("metadata")) if options.get("metadata") is not None else provenance.get("user_metadata", {})
    if user_meta:
        provenance["user_metadata"] = user_meta
    provenance["warnings"] = list(warnings)
    state = BasicState(
        fields={name: prepared[name]["data"] for name in FIELD_ORDER},
        units=unit_values, coordinates=coordinates,
        sigma_convention=_SIGMA, model_time=model_time,
        provenance=provenance, warnings=tuple(warnings))
    report = {
        "valid": True, "errors": [], "warnings": list(warnings),
        "format": raw.get("format"), "source": raw.get("source"),
        "source_kind": raw.get("kind"), "source_hash": raw.get("source_sha256"),
        "inputs": list(raw.get("inputs") or []), "outputs": [],
        "field_order": list(FIELD_ORDER), "fields": field_reports,
        "units": unit_values, "units_status": units_status,
        "geometry_only": bool(geometry_only),
        "sigma_convention": _SIGMA,
        "grid_match": True,
        "grid": {"lat": _LAT_SIZE, "lon": _LON_SIZE, "levels": _LEVELS},
        "coordinates": {
            "sigma": coordinates.sigma.tolist(),
            "lat": coordinates.lat.tolist(),
            "lon": coordinates.lon.tolist(),
            "sigma_convention": _SIGMA,
            "units": {"sigma": coord_units.get("sigma"),
                      "lat": coord_units.get("lat"),
                      "lon": coord_units.get("lon")},
            "order": {"sigma": "bottom_to_top", "lat": "north_to_south",
                      "lon": "0..360"},
        },
        "time_status": "single" if model_time is not None else "metadata_absent",
        "model_time": list(model_time) if model_time is not None else None,
        "normalized_sha256": normalized_sha,
        "provenance": provenance,
        "layout": "basic",
    }
    return state, report
