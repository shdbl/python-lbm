"""Readers helpers for basic-state I/O."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from ..make_basic import SIG20
from .._regrid import TARGET_LAT
from .._regrid import TARGET_LON
from .. import io as _io
from dataclasses import field
import numpy as np
from ..calendar import parse_stamp
import re
from ..calendar import unpack
from .common import (BasicCoordinates, BasicState, BasicStateError, FIELD_ORDER, GTOOL_ORDER, _FIELD_TO_GTOOL, _GTOOL_TO_FIELD, _SIGMA, _TIME_DIMS, _TIME_VARS, _VERTICAL_NAMES, _as_text, _fail, _field_dims_for, _input_record, _parse_model_time)
from .validation import (_attrs_from_var)


def _gtool_error_code(message):
    text = str(message)
    if any(token in text for token in (
            "expected five header/data pairs", "short record marker",
            "unexpected size", "truncated or mismatched record",
            "invalid Gtool header length", "invalid Gtool header text",
            "bad Gtool payload", "expected 1024 bytes")):
        return "E_GRD_STRUCTURE"
    return "E_BASIC_LAYOUT"


def _read_gtool_raw(path, options):
    try:
        base = _io.basic(path)
    except BasicStateError:
        raise
    except ValueError as exc:
        code = _gtool_error_code(str(exc))
        field_name = None
        match = re.search(r"\b(GA[UVPQ]|GAPS)\b", str(exc))
        if match:
            field_name = match.group(1)
        _fail(code, f"{path}: {exc}", path=path, field_name=field_name)
    except FileNotFoundError as exc:
        _fail("E_INPUT_NOT_FOUND", f"file expected, actual missing: {path}",
              path=path)
    except OSError as exc:
        _fail("E_IO", f"cannot read {path}: {exc}", path=path)
    try:
        first_header = next(iter(_io.records(path)))
        meta = _io._gtool_header(first_header, path)
        when = parse_stamp(meta[26])
        model_time = tuple(unpack(when))
    except (ValueError, IndexError, KeyError) as exc:
        _fail("E_GRD_STRUCTURE", f"{path}: cannot parse Gtool header: {exc}",
              path=path)
    except OSError as exc:
        _fail("E_IO", f"cannot read {path}: {exc}", path=path)
    fields = {}
    for name in GTOOL_ORDER:
        field = _GTOOL_TO_FIELD[name]
        arr = np.array(base[name], dtype=np.float32, copy=True)
        if name == "GAPS":
            arr = arr[0]
        fields[field] = {
            "data": arr, "dims": _field_dims_for(field),
            "attrs": {"units": _io.BASIC_LAYOUT[name][0]},
        }
    coords = {
        "sigma": {"values": SIG20.copy(), "attrs": {"units": "1"},
                  "dim": "sigma"},
        "lat": {"values": TARGET_LAT.copy(),
                "attrs": {"units": "degrees_north"}, "dim": "lat"},
        "lon": {"values": TARGET_LON.copy(),
                "attrs": {"units": "degrees_east"}, "dim": "lon"},
    }
    inputs = [_input_record(path, "gtool")]
    provenance = {
        "source": {"kind": "gtool", "path": str(path)},
        "inputs": inputs, "model_time": list(model_time),
        "gtool_header": {"stamp": meta[26], "head25": meta[24],
                         "head26": meta[25], "duration_hours": meta[27],
                         "axes": list(meta[28:39]), "precision": meta[37],
                         "fill": meta[38], "writer": meta[1]},
    }
    return {
        "kind": "gtool", "format": "gtool", "path": Path(path),
        "fields": fields,
        "coords": coords,
        "coord_dims": {"sigma": "sigma", "lat": "lat", "lon": "lon"},
        "global_attrs": {}, "model_time": tuple(model_time),
        "provenance": provenance, "inputs": inputs,
        "source": {"kind": "gtool", "path": str(path)},
        "source_sha256": inputs[0]["sha256"], "warnings": [],
    }


def _netcdf_attr_value(value):
    value = _as_text(value)
    if isinstance(value, np.generic):
        value = value.item()
    return value


def _is_time_attrs(attrs):
    attrs = attrs or {}
    units = str(_as_text(attrs.get("units", "")) or "").lower()
    return (str(_as_text(attrs.get("standard_name", "")) or "").lower() == "time"
            or str(_as_text(attrs.get("axis", "")) or "").upper() == "T"
            or " since " in units or units.startswith("since "))


def _time_error_code(size):
    return "E_MULTI_TIME" if size is not None and int(size) > 1 else "E_TIME_UNSUPPORTED"


def _check_dims(dims, coord_dims, path):
    allowed = set(coord_dims.values())
    for name, size in dims.items():
        lower = str(name).lower()
        if lower in _TIME_DIMS:
            _fail(_time_error_code(size), f"{path}: time dimension {name!r} "
                  f"with size {size} is not supported; inputs must already be "
                  "static (no time selection/averaging is performed)", path=path,
                  field_name=str(name))
        if name not in allowed:
            code = ("E_VERTICAL_UNSUPPORTED" if lower in _VERTICAL_NAMES
                    else "E_DIM_UNKNOWN")
            _fail(code, f"{path}: unsupported dimension {name!r} (size {size}); "
                  f"expected coordinates {sorted(allowed)}", path=path,
                  field_name=str(name), details={"actual": str(name),
                                                 "size": int(size)})


def _coord_names_from_options(options):
    sigma = options.get("sigma_dim", options.get("level_dim", "sigma"))
    if options.get("sigma_dim") is not None and options.get("level_dim") is not None:
        if options["sigma_dim"] != options["level_dim"]:
            _fail("E_USAGE", "sigma_dim and level_dim must agree when both are given",
                  path="sigma_dim")
    lat = options.get("lat_dim", "lat")
    lon = options.get("lon_dim", "lon")
    for name in (sigma, lat, lon):
        if not isinstance(name, str) or not name:
            _fail("E_USAGE", f"coordinate dimension names must be non-empty "
                  f"strings, actual {name!r}", path="dimensions")
    if len({sigma, lat, lon}) != 3:
        _fail("E_DIM_DUPLICATE", f"coordinate dimension names must differ, "
              f"actual {sigma!r}/{lat!r}/{lon!r}", path="dimensions")
    return {"sigma": sigma, "lat": lat, "lon": lon}


def _read_netcdf_raw(path, options):
    try:
        import netCDF4
    except ImportError as exc:
        _fail("E_IO", f"netCDF4 is required to read NetCDF input: {exc}",
              path=path)
    coord_dims = _coord_names_from_options(options)
    try:
        nc = netCDF4.Dataset(str(path), "r")
    except Exception as exc:
        _fail("E_INPUT_FORMAT", f"{path}: cannot open NetCDF input: {exc}",
              path=path)
    try:
        if getattr(nc, "groups", {}):
            _fail("E_METHOD_UNSUPPORTED", f"{path}: NetCDF groups are not "
                  "supported in basic-state v1", path=path)
        nc.set_auto_maskandscale(False)
        dims = {str(name): int(len(dim)) for name, dim in nc.dimensions.items()}
        for var in nc.variables.values():
            var.set_auto_maskandscale(False)
        global_attrs = {str(name): _netcdf_attr_value(nc.getncattr(name))
                        for name in nc.ncattrs()}
        _check_dims(dims, coord_dims, str(path))
        # Time variables and time-looking metadata are rejected even when the
        # time axis has length one.
        all_names = list(nc.variables)
        for name in all_names:
            var = nc.variables[name]
            attrs = _attrs_from_var(var)
            lower = name.lower()
            if lower in _TIME_VARS or _is_time_attrs(attrs):
                size = 1
                if var.dimensions:
                    size = dims.get(str(var.dimensions[0]), len(var))
                _fail(_time_error_code(size),
                      f"{path}: time coordinate/variable {name!r} (size {size}) "
                      "is not supported; inputs must be static", path=path,
                      field_name=name)
        # Required coordinate variables.
        for role, name in coord_dims.items():
            if name not in nc.variables:
                _fail("E_DIM_UNKNOWN", f"{path}: expected coordinate {name!r} "
                      f"for {role}, actual missing", path=path, field_name=role)
            var = nc.variables[name]
            if tuple(var.dimensions) != (name,):
                _fail("E_COORD_ORDER", f"{path}: coordinate {name!r} expected "
                      f"1D dimension ({name!r},), actual dims "
                      f"{tuple(var.dimensions)}", path=path, field_name=role)
        coord_names = set(coord_dims.values())
        unknown = [name for name in all_names
                   if name not in FIELD_ORDER and name not in coord_names]
        if unknown and not options.get("allow_extra_fields"):
            unknown_sorted = sorted(unknown)
            _fail("E_FIELD_UNKNOWN", f"{path}: unknown variable(s) "
                  f"{unknown_sorted}; canonical fields are u,v,t,ps,q and no "
                  "variable-name guessing/renaming is performed", path=path,
                  field_name=unknown_sorted[0],
                  details={"unknown": unknown_sorted})
        warnings = []
        if unknown and options.get("allow_extra_fields"):
            for name in sorted(unknown):
                warnings.append(f"ignored extra field {name!r} "
                                "(allow_extra_fields=True)")
        missing = [name for name in FIELD_ORDER if name not in nc.variables]
        if missing:
            _fail("E_FIELD_MISSING", f"{path}: required field(s) {missing} are "
                  "missing; canonical fields are u,v,t,ps,q and no field is "
                  "synthesized", path=path, field_name=missing[0],
                  details={"missing": missing})
        coords = {}
        for role, name in coord_dims.items():
            var = nc.variables[name]
            attrs = {str(k): _netcdf_attr_value(v)
                     for k, v in _attrs_from_var(var).items()}
            coords[role] = {"values": var[...], "attrs": attrs, "dim": name}
        fields = {}
        for name in FIELD_ORDER:
            var = nc.variables[name]
            attrs = {str(k): _netcdf_attr_value(v)
                     for k, v in _attrs_from_var(var).items()}
            fields[name] = {"data": var[...], "dims": tuple(var.dimensions),
                            "attrs": attrs}
        model_time = None
        if "model_time" in global_attrs:
            model_time = _parse_model_time(global_attrs["model_time"], path)
        inputs = [_input_record(path, "netcdf")]
        provenance = {
            "source": {"kind": "netcdf", "path": str(path)},
            "inputs": inputs, "model_time": list(model_time) if model_time is not None else None,
            "global_attrs": global_attrs,
        }
        return {
            "kind": "netcdf", "format": "netcdf", "path": Path(path),
            "fields": fields, "coords": coords, "coord_dims": coord_dims,
            "global_attrs": global_attrs, "model_time": model_time,
            "provenance": provenance, "inputs": inputs,
            "source": {"kind": "netcdf", "path": str(path)},
            "source_sha256": inputs[0]["sha256"], "warnings": warnings,
            "user_metadata": {},
        }
    finally:
        try:
            nc.close()
        except Exception:
            pass


def _get_xarray():
    try:
        import xarray as xr
    except ImportError:
        return None
    return xr


def _xarray_coord_entry(coord):
    return {"values": np.asarray(coord.values), "attrs": dict(coord.attrs or {}),
            "dims": tuple(str(d) for d in coord.dims)}


def _xarray_variable_entry(var):
    attrs = dict(getattr(var, "attrs", {}) or {})
    return {"data": np.asarray(var.values), "dims": tuple(str(d) for d in var.dims),
            "attrs": attrs}


def _extract_xarray_dataset(ds, options):
    coord_dims = _coord_names_from_options(options)
    dims = {str(name): int(size) for name, size in ds.sizes.items()}
    _check_dims(dims, coord_dims, "<xarray.Dataset>")
    global_attrs = {str(k): _netcdf_attr_value(v)
                    for k, v in dict(ds.attrs or {}).items()}
    coords_all = {}
    for name, coord in ds.coords.items():
        entry = _xarray_coord_entry(coord)
        coords_all[str(name)] = entry
        if str(name).lower() in _TIME_DIMS or _is_time_attrs(entry["attrs"]):
            size = int(np.size(entry["values"]))
            _fail(_time_error_code(size), f"<xarray.Dataset>: time coordinate "
                  f"{name!r} (size {size}) is not supported; inputs must be static",
                  field_name=str(name))
    # Reject unknown dimensions/coordinates before fields.
    for name, entry in coords_all.items():
        if name.lower() in _TIME_DIMS or _is_time_attrs(entry["attrs"]):
            size = int(np.size(entry["values"]))
            _fail(_time_error_code(size), f"<xarray.Dataset>: time coordinate "
                  f"{name!r} (size {size}) is not supported", field_name=name)
    for role, name in coord_dims.items():
        if name not in coords_all:
            _fail("E_DIM_UNKNOWN", f"<xarray.Dataset>: expected coordinate "
                  f"{name!r} for {role}, actual missing", field_name=role)
    fields_all = {}
    for name, var in ds.data_vars.items():
        fields_all[str(name)] = _xarray_variable_entry(var)
    unknown = [name for name in fields_all if name not in FIELD_ORDER]
    if unknown and not options.get("allow_extra_fields"):
        unknown_sorted = sorted(unknown)
        _fail("E_FIELD_UNKNOWN", f"<xarray.Dataset>: unknown data variable(s) "
              f"{unknown_sorted}; canonical fields are u,v,t,ps,q",
              field_name=unknown_sorted[0], details={"unknown": unknown_sorted})
    warnings = []
    if unknown and options.get("allow_extra_fields"):
        for name in sorted(unknown):
            warnings.append(f"ignored extra field {name!r} (allow_extra_fields=True)")
    missing = [name for name in FIELD_ORDER if name not in fields_all]
    if missing:
        _fail("E_FIELD_MISSING", f"<xarray.Dataset>: required field(s) {missing} "
              "are missing", field_name=missing[0], details={"missing": missing})
    fields = {name: fields_all[name] for name in FIELD_ORDER}
    coords = {}
    for role, name in coord_dims.items():
        coords[role] = dict(coords_all[name], dim=name)
        if options.get(role) is not None:
            coords[role]["values"] = np.asarray(options[role])
    model_time = None
    if "model_time" in global_attrs:
        model_time = _parse_model_time(global_attrs["model_time"])
    provenance = {"source": {"kind": "xarray", "path": None},
                  "inputs": [], "model_time": list(model_time) if model_time is not None else None,
                  "global_attrs": global_attrs}
    return {
        "kind": "xarray", "format": "xarray", "path": None,
        "fields": fields, "coords": coords, "coord_dims": coord_dims,
        "global_attrs": global_attrs, "model_time": model_time,
        "provenance": provenance, "inputs": [],
        "source": {"kind": "xarray", "path": None}, "warnings": warnings,
    }


def _coords_from_mapping(mapping, options, coord_dims):
    coords = {}
    for role in ("sigma", "lat", "lon"):
        values = None
        attrs = {}
        if options.get("coordinates") is not None:
            c = options["coordinates"]
            if isinstance(c, BasicCoordinates):
                values = getattr(c, role)
            elif isinstance(c, Mapping) and role in c:
                item = c[role]
                if isinstance(item, Mapping):
                    values = item.get("values")
                    attrs = dict(item.get("attrs") or {})
                    if "units" in item and "units" not in attrs:
                        attrs["units"] = item["units"]
                else:
                    values = item
        if options.get(role) is not None:
            values = options[role]
        if values is None:
            return coords
        coords[role] = {"values": values, "attrs": attrs, "dim": coord_dims[role]}
    return coords


def _read_xarray_mapping(source, xr, options):
    coord_dims = _coord_names_from_options(options)
    fields = {}
    coords = {}
    dims = {}
    warnings = []
    for key, val in source.items():
        if key not in FIELD_ORDER:
            if str(key).lower() in _TIME_DIMS or _is_time_attrs(
                    getattr(val, "attrs", {}) or {}):
                _fail(_time_error_code(np.size(getattr(val, "values", val))),
                      f"<xarray mapping>: time field {key!r} is not supported",
                      field_name=str(key))
            if not options.get("allow_extra_fields"):
                _fail("E_FIELD_UNKNOWN", f"<xarray mapping>: unknown field "
                      f"{key!r}; canonical fields are u,v,t,ps,q",
                      field_name=str(key))
            warnings.append(f"ignored extra field {key!r} "
                            "(allow_extra_fields=True)")
            continue
        if not isinstance(val, xr.DataArray):
            _fail("E_TYPE", f"<xarray mapping>: field {key} expected xarray."
                  f"DataArray in a DataArray mapping", field_name=str(key))
        fields[key] = _xarray_variable_entry(val)
        for dim, size in zip(val.dims, val.shape):
            dims[str(dim)] = int(size)
        for cname, coord in val.coords.items():
            if str(cname).lower() in _TIME_DIMS or _is_time_attrs(coord.attrs):
                size = int(np.size(coord.values))
                _fail(_time_error_code(size), f"<xarray mapping>: time "
                      f"coordinate {cname!r} (size {size}) is not supported",
                      field_name=str(cname))
            entry = _xarray_coord_entry(coord)
            if cname in coords:
                old = coords[cname]
                if (old["values"].shape != entry["values"].shape
                        or not np.array_equal(old["values"], entry["values"])):
                    _fail("E_SHAPE", f"<xarray mapping>: coordinate {cname!r} "
                          "differs between fields", field_name=str(cname))
                if (old["attrs"].get("units") is not None
                        and entry["attrs"].get("units") is not None
                        and old["attrs"].get("units") != entry["attrs"].get("units")):
                    _fail("E_COORD_UNITS", f"<xarray mapping>: coordinate "
                          f"{cname!r} units differ between fields",
                          field_name=str(cname))
            else:
                coords[str(cname)] = entry
    _check_dims(dims, coord_dims, "<xarray mapping>")
    missing = [name for name in FIELD_ORDER if name not in fields]
    if missing:
        _fail("E_FIELD_MISSING", f"<xarray mapping>: required field(s) "
              f"{missing} are missing", field_name=missing[0],
              details={"missing": missing})
    out_coords = {}
    for role, name in coord_dims.items():
        if name not in coords:
            _fail("E_DIM_UNKNOWN", f"<xarray mapping>: expected coordinate "
                  f"{name!r} for {role}, actual missing", field_name=role)
        out_coords[role] = dict(coords[name], dim=name)
        if options.get(role) is not None:
            out_coords[role]["values"] = np.asarray(options[role])
    global_attrs = {}
    # Dataset-level attrs are not available for a plain mapping; accept
    # explicit model_time/calendar via options only if they are JSON values.
    if "model_time" in options:
        global_attrs["model_time"] = options["model_time"]
    model_time = _parse_model_time(options.get("model_time")) if options.get("model_time") is not None else None
    provenance = {"source": {"kind": "xarray", "path": None}, "inputs": [],
                  "model_time": list(model_time) if model_time is not None else None,
                  "global_attrs": global_attrs}
    return {
        "kind": "xarray", "format": "xarray", "path": None,
        "fields": {name: fields[name] for name in FIELD_ORDER},
        "coords": out_coords, "coord_dims": coord_dims,
        "global_attrs": global_attrs, "model_time": model_time,
        "provenance": provenance, "inputs": [],
        "source": {"kind": "xarray", "path": None}, "warnings": warnings,
    }


def _read_numpy_mapping(source, options):
    coord_dims = {"sigma": "sigma", "lat": "lat", "lon": "lon"}
    _check_dims({}, coord_dims, "<NumPy mapping>")
    coords = _coords_from_mapping(source, options, coord_dims)
    for role in ("sigma", "lat", "lon"):
        if role not in coords:
            _fail("E_DIM_UNKNOWN", f"<NumPy mapping>: coordinate {role} must be "
                  "supplied explicitly via sigma=/lat=/lon= or coordinates=",
                  field_name=role)
    if "time" in options or "time" in source:
        _fail("E_TIME_UNSUPPORTED", "<NumPy mapping>: time inputs are not "
              "supported; inputs must be static", field_name="time")
    fields = {}
    warnings = []
    for key, value in source.items():
        if key not in FIELD_ORDER:
            if str(key).lower() in _TIME_DIMS:
                _fail("E_TIME_UNSUPPORTED", f"<NumPy mapping>: time field "
                      f"{key!r} is not supported", field_name=str(key))
            if not options.get("allow_extra_fields"):
                _fail("E_FIELD_UNKNOWN", f"<NumPy mapping>: unknown field "
                      f"{key!r}; canonical fields are u,v,t,ps,q",
                      field_name=str(key))
            warnings.append(f"ignored extra field {key!r} "
                            "(allow_extra_fields=True)")
            continue
        if isinstance(value, Mapping):
            data = value.get("data")
            attrs = dict(value.get("attrs") or {})
        else:
            data = value
            attrs = {}
        fields[key] = {"data": data, "dims": _field_dims_for(key),
                       "attrs": attrs}
    missing = [name for name in FIELD_ORDER if name not in fields]
    if missing:
        _fail("E_FIELD_MISSING", f"<NumPy mapping>: required field(s) {missing} "
              "are missing", field_name=missing[0], details={"missing": missing})
    model_time = _parse_model_time(options.get("model_time")) if options.get("model_time") is not None else None
    provenance = {"source": {"kind": "numpy", "path": None}, "inputs": [],
                  "model_time": list(model_time) if model_time is not None else None}
    return {
        "kind": "numpy", "format": "numpy", "path": None,
        "fields": {name: fields[name] for name in FIELD_ORDER}, "coords": coords,
        "coord_dims": coord_dims, "global_attrs": {}, "model_time": model_time,
        "provenance": provenance, "inputs": [],
        "source": {"kind": "numpy", "path": None}, "warnings": warnings,
    }


def _raw_from_basic_state(state, options):
    if not isinstance(state, BasicState):
        _fail("E_TYPE", f"expected BasicState, actual {type(state).__name__}")
    if state.sigma_convention not in (None, _SIGMA) or (
            getattr(state.coordinates, "sigma_convention", _SIGMA) != _SIGMA):
        _fail("E_SIGMA_CONVENTION_MISMATCH",
              f"BasicState sigma convention {state.sigma_convention!r}/"
              f"{getattr(state.coordinates, 'sigma_convention', None)!r} is not "
              f"{_SIGMA!r}", field_name="sigma_convention")
    fields = {}
    raw_fields = getattr(state, "fields", None)
    if not isinstance(raw_fields, Mapping):
        _fail("E_TYPE", "BasicState.fields must be a mapping", field_name="fields")
    for name in FIELD_ORDER:
        if name not in raw_fields:
            _fail("E_FIELD_MISSING", f"BasicState.fields is missing {name!r}",
                  field_name=name)
    for name in raw_fields:
        if name not in FIELD_ORDER:
            _fail("E_FIELD_UNKNOWN", f"BasicState.fields has unknown field "
                  f"{name!r}", field_name=str(name))
    units = getattr(state, "units", None)
    if not isinstance(units, Mapping):
        units = {}
    for name in FIELD_ORDER:
        attrs = {}
        if name in units and units[name] is not None:
            attrs["units"] = units[name]
        fields[name] = {"data": raw_fields[name], "dims": _field_dims_for(name),
                        "attrs": attrs}
    coordinates = getattr(state, "coordinates", None)
    if not isinstance(coordinates, BasicCoordinates):
        _fail("E_TYPE", "BasicState.coordinates must be a BasicCoordinates object",
              field_name="coordinates")
    coords = {
        "sigma": {"values": np.asarray(coordinates.sigma),
                  "attrs": {"units": "1"}, "dim": "sigma"},
        "lat": {"values": np.asarray(coordinates.lat),
                "attrs": {"units": "degrees_north"}, "dim": "lat"},
        "lon": {"values": np.asarray(coordinates.lon),
                "attrs": {"units": "degrees_east"}, "dim": "lon"},
    }
    model_time = state.model_time
    if model_time is not None:
        model_time = _parse_model_time(model_time, "<BasicState>")
    provenance = dict(getattr(state, "provenance", None) or {})
    if isinstance(provenance.get("inputs"), Mapping):
        original_provenance = dict(provenance)
        provenance["era5_provenance"] = original_provenance
        provenance["inputs"] = []
        if "source" not in provenance:
            generator = str(original_provenance.get("generator", "")).lower()
            provenance["source"] = {
                "kind": "era5" if "era5" in generator else "memory",
                "path": None,
            }
        provenance.setdefault("user_metadata",
                              original_provenance.get("user_metadata", {}))
    provenance.setdefault("source", {"kind": "memory", "path": None})
    provenance.setdefault("inputs", list(provenance.get("inputs") or []))
    provenance["model_time"] = list(model_time) if model_time is not None else None
    return {
        "kind": "basicstate", "format": "basicstate", "path": None,
        "fields": fields, "coords": coords, "coord_dims": {
            "sigma": "sigma", "lat": "lat", "lon": "lon"},
        "global_attrs": {}, "model_time": model_time,
        "provenance": provenance, "inputs": list(provenance.get("inputs") or []),
        "source": provenance.get("source"), "warnings": list(state.warnings or ()),
        "user_metadata": provenance.get("user_metadata", {}),
        "prior_conversions": dict(provenance.get("conversions") or {}),
    }


def _raw_from_gtool_fields(fields, provenance=None, options=None,
                           *, source_kind="era5"):
    """Build a raw basic container from GAU/GAV/GAT/GAPS/GAQ fields."""
    if not isinstance(fields, Mapping):
        _fail("E_TYPE", "fields for Gtool naming must be a mapping",
              field_name="fields")
    options = options or {}
    warnings = []
    extras = sorted(str(k) for k in fields
                    if k not in GTOOL_ORDER and k not in FIELD_ORDER)
    if extras:
        if not options.get("allow_extra_fields"):
            _fail("E_FIELD_UNKNOWN", f"{source_kind}: unknown field(s) "
                  f"{extras}; expected {list(FIELD_ORDER)} or {list(GTOOL_ORDER)}",
                  field_name=extras[0], details={"unknown": extras})
        for extra in extras:
            warnings.append(f"ignored extra field {extra!r} "
                            "(allow_extra_fields=True)")
    source_fields = dict(fields)
    if extras and options.get("allow_extra_fields"):
        source_fields = {k: v for k, v in source_fields.items()
                         if str(k) not in extras}
    available = set(source_fields)
    if available & set(GTOOL_ORDER):
        missing = [name for name in GTOOL_ORDER if name not in source_fields]
        if missing:
            _fail("E_FIELD_MISSING", f"{source_kind}: Gtool fields missing "
                  f"{missing}", field_name=missing[0],
                  details={"missing": missing})
        mapping = {}
        for name in GTOOL_ORDER:
            value = source_fields[name]
            if name == "GAPS":
                arr = np.asarray(value)
                if arr.ndim == 3 and arr.shape[0] == 1:
                    arr = arr[0]
                mapping[_GTOOL_TO_FIELD[name]] = arr
            else:
                mapping[_GTOOL_TO_FIELD[name]] = value
    else:
        mapping = dict(source_fields)
    extra = set(mapping) - set(FIELD_ORDER)
    if extra:
        _fail("E_FIELD_UNKNOWN", f"{source_kind}: unknown field(s) "
              f"{sorted(extra)}; expected {list(FIELD_ORDER)}",
              field_name=sorted(extra)[0])
    for name in FIELD_ORDER:
        if name not in mapping:
            _fail("E_FIELD_MISSING", f"{source_kind}: missing field {name!r}",
                  field_name=name)
    fields_raw = {}
    for name in FIELD_ORDER:
        arr = mapping[name]
        fields_raw[name] = {
            "data": arr, "dims": _field_dims_for(name),
            "attrs": {"units": _io.BASIC_LAYOUT[_FIELD_TO_GTOOL[name]][0]},
        }
    input_provenance = dict(provenance or {})
    if source_kind == "era5":
        provenance = {
            "source": {"kind": "era5", "path": None},
            "era5_provenance": input_provenance,
            "inputs": [],
            "user_metadata": input_provenance.get("user_metadata", {}),
        }
    else:
        provenance = dict(input_provenance)
        provenance["context_kind"] = source_kind
        provenance.setdefault("source", {"kind": source_kind, "path": None})
        provenance.setdefault("inputs", [])
    model_time = provenance.get("model_time")
    if model_time is not None:
        model_time = _parse_model_time(model_time, f"<{source_kind}>")
    coords = {
        "sigma": {"values": SIG20.copy(), "attrs": {"units": "1"},
                  "dim": "sigma"},
        "lat": {"values": TARGET_LAT.copy(),
                "attrs": {"units": "degrees_north"}, "dim": "lat"},
        "lon": {"values": TARGET_LON.copy(),
                "attrs": {"units": "degrees_east"}, "dim": "lon"},
    }
    return {
        "kind": source_kind, "format": source_kind, "path": None,
        "fields": fields_raw, "coords": coords,
        "coord_dims": {"sigma": "sigma", "lat": "lat", "lon": "lon"},
        "global_attrs": {}, "model_time": model_time,
        "provenance": provenance,
        "inputs": list(provenance.get("inputs") or []) if isinstance(
            provenance.get("inputs"), list) else [],
        "source": provenance.get("source"),
        "warnings": warnings,
        "user_metadata": provenance.get("user_metadata", {}),
    }
