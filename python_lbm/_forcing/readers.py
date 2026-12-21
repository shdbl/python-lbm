"""Readers helpers for steady forcing conversion."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from .._regrid import TARGET_LAT
from .._regrid import TARGET_LON
import math
import numpy as np
import os
import re
from ..manifest import sha256_file
import struct
from .common import (FIELD_ORDER, ForcingError, LAT_NAMES, LEVEL_NAMES, LON_NAMES, PAYLOAD_BYTES, PRESSURE_NAMES, REQUIRED_FIELDS, SIGMA_CONVENTIONS, TIME_NAMES, URL_RE, _fail, _get_xarray, _is_masked_nonempty, _is_xarray_dataset, _json_safe, _raw_array)
from .units import (_LAT_UNIT_ALIASES, _LON_UNIT_ALIASES, _coord_unit, _units_same)
from .coordinates import (_validate_lat, _validate_lon, _validate_sigma)
from .grd_read import (_load_grd_container)


def _attr_value(value):
    """Convert NetCDF/xarray attribute values into deterministic Python values."""
    if isinstance(value, bytes):
        return value.decode("utf8", "replace")
    if isinstance(value, np.ndarray):
        return [_attr_value(v) for v in value.tolist()]
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, (list, tuple)):
        return [_attr_value(v) for v in value]
    return value


def _attrs_dict(attrs):
    try:
        items = attrs.items()
    except AttributeError:
        return {}
    return {str(k): _attr_value(v) for k, v in items}


def _coord_record(values, attrs):
    if np.ma.isMaskedArray(values):
        data = np.ma.array(values, copy=True)
    else:
        data = np.asarray(values).copy()
    return {"values": data, "attrs": dict(attrs or {})}


def _source_path_format(path, source_format):
    if source_format not in (None, "auto"):
        fmt = str(source_format).lower()
        if fmt in ("netcdf", "nc", "nc4", "netcdf4"):
            return "netcdf"
        if fmt in ("grd", "grads", "binary"):
            return "grd"
        _fail("E_USAGE", f"unsupported source_format {source_format!r}; expected auto, netcdf or grd")
    suffix = path.suffix.lower()
    if suffix == ".grd":
        return "grd"
    if suffix in (".nc", ".nc4", ".netcdf", ".cdf", ".h5", ".hdf5"):
        return "netcdf"
    try:
        with path.open("rb") as stream:
            head = stream.read(8)
    except OSError as exc:
        _fail("E_IO", f"cannot read input {path}: {exc}", path=str(path))
    if head.startswith(b"CDF") or head.startswith(b"\x89HDF"):
        return "netcdf"
    if len(head) >= 4 and struct.unpack(">I", head[:4])[0] == PAYLOAD_BYTES:
        return "grd"
    _fail("E_INPUT_FORMAT", f"cannot determine input format for {path}; pass source_format explicitly",
          path=str(path))


def _load_netcdf_container(path):
    try:
        import netCDF4
    except ImportError as exc:
        _fail("E_UNSUPPORTED_FEATURE", f"netCDF4 is required to read {path}: {exc}", path=str(path))
    try:
        with netCDF4.Dataset(str(path), "r") as ds:
            if getattr(ds, "groups", None):
                _fail("E_UNSUPPORTED_CONTAINER",
                      "NetCDF groups are not supported by forcing v1; use a flat local file",
                      path=str(path))
            variables = {}
            for name, var in ds.variables.items():
                try:
                    var.set_auto_maskandscale(False)
                except Exception:
                    pass
                attrs = {str(k): _attr_value(var.getncattr(k)) for k in var.ncattrs()}
                data = np.array(var[...], copy=True)
                variables[str(name)] = {
                    "data": data,
                    "dims": tuple(str(d) for d in var.dimensions),
                    "attrs": attrs,
                }
            dim_sizes = {str(k): int(len(v)) for k, v in ds.dimensions.items()}
            global_attrs = {str(k): _attr_value(ds.getncattr(k)) for k in ds.ncattrs()}
    except ForcingError:
        raise
    except FileNotFoundError:
        _fail("E_INPUT_NOT_FOUND", f"input file not found: {path}", path=str(path))
    except OSError as exc:
        _fail("E_INPUT_FORMAT", f"cannot read NetCDF input {path}: {exc}", path=str(path))
    coords = {}
    for name, spec in variables.items():
        if name in dim_sizes and spec["dims"] == (name,):
            coords[name] = _coord_record(spec["data"], spec["attrs"])
    return {
        "kind": "netcdf",
        "path": str(path),
        "variables": variables,
        "dim_sizes": dim_sizes,
        "coords": coords,
        "global_attrs": global_attrs,
        "is_netcdf": True,
    }


def _xarray_coord_map_from(obj, xr):
    """Extract 1D dimension coordinates from a DataArray/Dataset object."""
    coords = {}
    try:
        coord_items = obj.coords.items()
    except AttributeError:
        return coords
    for name, coord in coord_items:
        attrs = _attrs_dict(coord.attrs)
        if (str(name).lower() in TIME_NAMES
                or str(attrs.get("standard_name", "")).lower() == "time"
                or str(attrs.get("axis", "")).upper() == "T"
                or " since " in str(attrs.get("units", "")).lower()):
            _fail("E_TIME_UNSUPPORTED", f"time coordinate {name!r} is not supported", path=str(name))
        dims = tuple(str(d) for d in coord.dims)
        if len(dims) != 1:
            continue
        raw_values = coord.data if np.ma.isMaskedArray(getattr(coord, "data", None)) else coord.values
        _check_coord_metadata(str(name), raw_values, attrs)
        coords[str(name)] = _coord_record(raw_values, attrs)
    return coords


def _load_xarray_container(source, *, is_dataset):
    xr = _get_xarray()
    if xr is None:
        _fail("E_UNSUPPORTED_FEATURE", "xarray is not installed; NumPy inputs remain available")
    if is_dataset:
        data_vars = {}
        for name, da in source.data_vars.items():
            if _is_masked_nonempty(da.data):
                _fail("E_MASK", f"field {name}: data contain masked/missing values; missing values are not filled",
                      path=f"fields.{name}", field=str(name))
            data_vars[str(name)] = {
                "data": np.array(da.values, copy=True),
                "dims": tuple(str(d) for d in da.dims),
                "attrs": _attrs_dict(da.attrs),
            }
        coords = _xarray_coord_map_from(source, xr)
        return {
            "kind": "xarray",
            "path": None,
            "variables": data_vars,
            "dim_sizes": {str(k): int(v) for k, v in source.sizes.items()},
            "coords": coords,
            "global_attrs": _attrs_dict(source.attrs),
            "is_netcdf": False,
        }
    # Mapping of DataArray objects.  Each variable may carry its own coords.
    items = list(source.items())
    seen = set()
    for key, _ in items:
        if not isinstance(key, str):
            _fail("E_TYPE", f"field names must be strings, got {type(key).__name__}")
        if key in seen:
            _fail("E_DUPLICATE_VAR", f"duplicate variable/field name {key!r}", path=f"fields.{key}",
                  field=key)
        seen.add(key)
    variables = {}
    shared_coords = None
    for name, da in items:
        if _is_masked_nonempty(da.data):
            _fail("E_MASK", f"field {name}: data contain masked/missing values; missing values are not filled",
                  path=f"fields.{name}", field=name)
        cmap = _xarray_coord_map_from(da, xr)
        if shared_coords is None:
            shared_coords = dict(cmap)
        else:
            # Keep per-variable coordinates; consistency is checked after dim
            # resolution in _parse_container.
            pass
        variables[name] = {
            "data": np.array(da.values, copy=True),
            "dims": tuple(str(d) for d in da.dims),
            "attrs": _attrs_dict(da.attrs),
            "coords": cmap,
        }
    return {
        "kind": "xarray",
        "path": None,
        "variables": variables,
        "dim_sizes": {},
        "coords": shared_coords or {},
        "global_attrs": {},
        "is_netcdf": False,
    }


def _load_numpy_container(source, params):
    items = list(source.items())
    seen = set()
    variables = {}
    for key, value in items:
        if not isinstance(key, str):
            _fail("E_TYPE", f"field names must be strings, got {type(key).__name__}")
        if key in seen:
            _fail("E_DUPLICATE_VAR", f"duplicate variable/field name {key!r}", path=f"fields.{key}",
                  field=key)
        seen.add(key)
        if _is_masked_nonempty(value):
            _fail("E_MASK", f"field {key}: data contain masked/missing values; missing values are not filled",
                  path=f"fields.{key}", field=key)
        arr = np.asarray(value)
        variables[key] = {
            "data": arr,
            "dims": None,
            "attrs": {},
            "coords": {},
        }
    return {
        "kind": "numpy",
        "path": None,
        "variables": variables,
        "dim_sizes": {},
        "coords": {},
        "global_attrs": {},
        "is_netcdf": False,
    }


def _load_source_container(source, params):
    """Return raw container metadata for a path or in-memory object."""
    if isinstance(source, (str, os.PathLike)):
        text = os.fspath(source)
        if URL_RE.match(text):
            _fail("E_UNSUPPORTED_CONTAINER",
                  f"remote URL/OPeNDAP input is not supported by forcing v1: {text}")
        path = Path(source)
        if not path.exists():
            _fail("E_INPUT_NOT_FOUND", f"input file not found: {path}", path=str(path))
        if not path.is_file():
            _fail("E_INPUT_FORMAT", f"input is not a regular local file: {path}", path=str(path))
        fmt = _source_path_format(path, params.get("source_format"))
        if fmt == "netcdf":
            container = _load_netcdf_container(path)
        else:
            container = _load_grd_container(path, params)
        container["path"] = str(path)
        return container
    if _is_xarray_dataset(source):
        return _load_xarray_container(source, is_dataset=True)
    if isinstance(source, Mapping):
        xr = _get_xarray()
        if xr is not None and any(isinstance(v, xr.DataArray) for v in source.values()):
            if not all(isinstance(v, xr.DataArray) for v in source.values()):
                _fail("E_UNSUPPORTED_CONTAINER",
                      "mapping inputs must be all xarray.DataArray or all NumPy arrays; mixed containers are rejected")
            return _load_xarray_container(source, is_dataset=False)
        return _load_numpy_container(source, params)
    _fail("E_UNSUPPORTED_CONTAINER",
          f"unsupported forcing source type {type(source).__name__}; expected a local path, "
          "xarray Dataset/DataArray mapping or NumPy mapping")


def _container_time_detected(container):
    """Time dimensions/coordinates anywhere in the container are rejected."""
    for name in list(container.get("dim_sizes", {})) + list(container.get("coords", {})):
        if str(name).lower() in TIME_NAMES:
            return str(name)
    for name, spec in container.get("coords", {}).items():
        attrs = spec.get("attrs", {})
        if str(attrs.get("standard_name", "")).lower() == "time":
            return str(name)
        if str(attrs.get("axis", "")).upper() == "T":
            return str(name)
        if " since " in str(attrs.get("units", "")).lower():
            return str(name)
    for name, spec in container.get("variables", {}).items():
        attrs = spec.get("attrs", {})
        if (str(name).lower() in TIME_NAMES and name not in FIELD_ORDER
                or str(attrs.get("standard_name", "")).lower() == "time"
                or str(attrs.get("axis", "")).upper() == "T"
                or " since " in str(attrs.get("units", "")).lower()):
            return str(name)
        for dim in spec.get("dims") or ():
            if str(dim).lower() in TIME_NAMES:
                return str(dim)
    return None


def _coord_map_for_entry(container, entry, params):
    """Resolve coordinate values for each field dimension, respecting explicit
    lat/lon/sigma NumPy arguments."""
    if container["kind"] == "numpy":
        return _numpy_coord_map(entry, params)
    cmap = {}
    own = entry.get("coords")
    for dim in entry["dims"]:
        spec = None
        if own and dim in own:
            spec = own[dim]
        elif dim in container.get("coords", {}):
            spec = container["coords"][dim]
        if spec is None:
            # NetCDF fallback: a uniquely named 1D auxiliary coordinate on
            # this dimension (lat(y), lon(y), sigma(lev) style).
            candidates = []
            for name, var in container.get("variables", {}).items():
                if tuple(var.get("dims", ())) != (dim,):
                    continue
                if name in FIELD_ORDER:
                    continue
                attrs = var.get("attrs", {})
                if (str(name).lower() in LAT_NAMES | LON_NAMES | LEVEL_NAMES
                        or str(attrs.get("standard_name", "")).lower() in
                        ("latitude", "longitude", "sigma", "air_pressure", "height")
                        or str(attrs.get("axis", "")).upper() in ("X", "Y", "Z")):
                    candidates.append(name)
            if len(candidates) > 1:
                _fail("E_DIM_AMBIGUOUS",
                      f"field {entry['name']}: multiple coordinate variables for dimension {dim!r}: "
                      f"{candidates}", path=f"fields.{entry['name']}.dims", field=entry["name"])
            if candidates:
                var = container["variables"][candidates[0]]
                spec = _coord_record(var["data"], var["attrs"])
        if spec is not None:
            cmap[dim] = spec
    # Explicit in-memory coordinate arguments can fill missing coordinates
    # (the NumPy path requires them; xarray/NetCDF may use them as overrides
    # only when the file has no coordinate variable at all).
    for role, dim in (("lat", _pick_dim(entry["dims"], params.get("lat_dim"), LAT_NAMES)),
                      ("lon", _pick_dim(entry["dims"], params.get("lon_dim"), LON_NAMES))):
        if dim is not None and dim not in cmap and params.get(role) is not None:
            cmap[dim] = _coord_record(params[role], {})
    lvl = _pick_dim(entry["dims"], params.get("level_dim"), LEVEL_NAMES)
    if lvl is not None and lvl not in cmap and params.get("sigma") is not None:
        cmap[lvl] = _coord_record(params["sigma"], {})
    return cmap


def _pick_dim(dims, explicit, names):
    if explicit is not None:
        return explicit if explicit in dims else None
    found = [d for d in dims if str(d).lower() in names]
    return found[0] if len(found) == 1 else None


def _numpy_coord_map(entry, params):
    """Synthetic dims/coords for the NumPy mapping path."""
    arr = entry["data"]
    key = entry["name"]
    dims = entry.get("dims")
    assume_target = bool(params.get("assume_target"))
    target_lat = TARGET_LAT if assume_target else params.get("lat")
    target_lon = TARGET_LON if assume_target else params.get("lon")
    if params.get("field_dims") and key in params["field_dims"]:
        dims = tuple(str(d) for d in params["field_dims"][key])
    if dims is None:
        if key == "p":
            if arr.ndim == 2:
                dims = ("lat", "lon")
            elif arr.ndim == 3 and arr.shape[0] == 1:
                dims = ("lev", "lat", "lon")
            else:
                _fail("E_P_SHAPE", f"field p: NumPy data must be 2D (lat, lon) or explicitly "
                      f"declared singleton; got shape {arr.shape}", path="fields.p.shape", field="p")
        elif arr.ndim == 2:
            # v/d/t/q are 3D fields; a 2D array is never guessed into a layer.
            dims = ("lat", "lon")
        elif arr.ndim == 3:
            dims = ("sigma", "lat", "lon")
        elif arr.ndim >= 4:
            _fail("E_DIM_UNKNOWN",
                  f"field {key}: NumPy data with {arr.ndim} dimensions requires an explicit field_dims "
                  "declaration; no positional guess is made", path=f"fields.{key}.dims", field=key)
        else:
            dims = ("lat", "lon")
    entry["dims"] = dims
    cmap = {}
    if assume_target:
        if params.get("lat") is not None or params.get("lon") is not None:
            _fail("E_USAGE", "assume_target=True cannot be combined with explicit lat/lon coordinates")
        cmap["lat"] = _coord_record(TARGET_LAT, {})
        cmap["lon"] = _coord_record(TARGET_LON, {})
        if params.get("sigma") is not None:
            cmap["sigma"] = _coord_record(params["sigma"], {})
        elif "sigma" in dims:
            # Convention values are assigned later when the declared sigma
            # convention is validated.
            convention = params.get("sigma_convention", "model_formula")
            cmap["sigma"] = _coord_record(SIGMA_CONVENTIONS.get(
                convention, SIGMA_CONVENTIONS["model_formula"])[0], {})
        return cmap
    if target_lat is None or target_lon is None:
        _fail("E_DIM_UNKNOWN",
              "NumPy mapping input requires explicit lat= and lon= coordinates (or assume_target=True); "
              "no coordinate or dimension order is guessed", path=f"fields.{key}.dims", field=key)
    lat_dim = params.get("lat_dim") or ("lat" if "lat" in dims else
                                        "latitude" if "latitude" in dims else None)
    lon_dim = params.get("lon_dim") or ("lon" if "lon" in dims else
                                        "longitude" if "longitude" in dims else None)
    if lat_dim is None or lon_dim is None:
        _fail("E_DIM_UNKNOWN",
              f"field {key}: NumPy data dims {dims} do not identify lat/lon; use explicit lat_dim/lon_dim",
              path=f"fields.{key}.dims", field=key)
    cmap[lat_dim] = _coord_record(params["lat"], {})
    cmap[lon_dim] = _coord_record(params["lon"], {})
    lvl_dim = params.get("level_dim")
    if lvl_dim is None:
        for candidate in LEVEL_NAMES:
            if candidate in dims:
                lvl_dim = candidate
                break
    if lvl_dim is not None and lvl_dim in dims:
        if params.get("sigma") is not None:
            cmap[lvl_dim] = _coord_record(params["sigma"], {})
        elif key != "p" and not assume_target:
            _fail("E_LEVEL_VALUES",
                  f"field {key}: sigma coordinate values must be supplied explicitly for NumPy input "
                  "(use sigma=)", path=f"fields.{key}.sigma", field=key)
    return cmap


def _analyze_dims(key, dims, coord_map, params, data_shape):
    """Resolve semantic dims for one field; reject time, ambiguity and
    pressure/height axes with stable errors."""
    dims = tuple(str(d) for d in dims)
    if len(set(dims)) != len(dims):
        _fail("E_DIM_DUPLICATE", f"field {key}: duplicate dimension names {dims}",
              path=f"fields.{key}.dims", field=key)
    for d in dims:
        if d.lower() in TIME_NAMES or _coord_is_time(coord_map.get(d)):
            _fail("E_TIME_UNSUPPORTED",
                  f"field {key}: time dimension/coordinate {d!r} is not supported; inputs must be static "
                  "(no time selection or averaging is performed)", path=f"fields.{key}.dims", field=key)
    lat_dim = params.get("lat_dim")
    lon_dim = params.get("lon_dim")
    level_dim = params.get("level_dim")
    if lat_dim is not None and lat_dim not in dims:
        _fail("E_DIM_UNKNOWN", f"field {key}: lat_dim={lat_dim!r} not in dims {dims}",
              path=f"fields.{key}.dims", field=key)
    if lon_dim is not None and lon_dim not in dims:
        _fail("E_DIM_UNKNOWN", f"field {key}: lon_dim={lon_dim!r} not in dims {dims}",
              path=f"fields.{key}.dims", field=key)
    if level_dim is not None and level_dim not in dims:
        _fail("E_DIM_UNKNOWN", f"field {key}: level_dim={level_dim!r} not in dims {dims}",
              path=f"fields.{key}.dims", field=key)
    lat_candidates = ([lat_dim] if lat_dim is not None else
                      [d for d in dims if d.lower() in LAT_NAMES])
    lon_candidates = ([lon_dim] if lon_dim is not None else
                      [d for d in dims if d.lower() in LON_NAMES])
    if not lat_candidates:
        lat_candidates = [d for d in dims if _coord_axis(coord_map.get(d), "lat")]
    if not lon_candidates:
        lon_candidates = [d for d in dims if _coord_axis(coord_map.get(d), "lon")]
    if len(lat_candidates) > 1:
        _fail("E_DIM_AMBIGUOUS", f"field {key}: ambiguous latitude dimensions {lat_candidates} in {dims}",
              path=f"fields.{key}.dims", field=key)
    if len(lon_candidates) > 1:
        _fail("E_DIM_AMBIGUOUS", f"field {key}: ambiguous longitude dimensions {lon_candidates} in {dims}",
              path=f"fields.{key}.dims", field=key)
    if not lat_candidates or not lon_candidates:
        _fail("E_DIM_UNKNOWN",
              f"field {key}: cannot identify unique latitude/longitude dimensions in {dims}; "
              "use lat/lon/latitude/longitude or explicit lat_dim/lon_dim",
              path=f"fields.{key}.dims", field=key)
    lat_dim, lon_dim = lat_candidates[0], lon_candidates[0]
    if lat_dim == lon_dim:
        _fail("E_DIM_AMBIGUOUS", f"field {key}: latitude and longitude share dimension {lat_dim!r}",
              path=f"fields.{key}.dims", field=key)
    extras = [d for d in dims if d not in (lat_dim, lon_dim)]
    squeeze_level = None
    if key == "p":
        if not extras:
            level_dim = None
        else:
            if any(d.lower() in PRESSURE_NAMES for d in extras):
                _fail("E_VERTICAL_UNSUPPORTED",
                      f"field p: pressure/height dimension {extras} is not supported in v1",
                      path="fields.p.dims", field="p")
            if len(extras) != 1:
                _fail("E_P_SHAPE",
                      f"field p: must be (lat, lon) or an explicitly declared singleton level axis; "
                      f"got dims {dims}", path="fields.p.dims", field="p")
            extra = extras[0]
            axis_index = dims.index(extra)
            size = data_shape[axis_index] if axis_index < len(data_shape) else None
            if size != 1:
                _fail("E_P_SHAPE",
                      f"field p: level axis {extra!r} has size {size}; only a size-1 singleton is allowed "
                      "when explicitly declared", path="fields.p.shape", field="p")
            allowed = (params.get("p_level_dim") == extra
                       or bool(params.get("singleton_ok")) or bool(params.get("p_singleton")))
            if not allowed:
                _fail("E_P_SHAPE",
                      f"field p: singleton level axis {extra!r} requires p_level_dim={extra!r} "
                      "or singleton_ok=True; automatic squeeze is not performed",
                      path="fields.p.dims", field="p")
            level_dim = extra
            squeeze_level = extra
    else:
        if key == "q" and not extras and len(dims) == 2:
            # A 2-D q may only be expanded via explicit broadcast_2d={"q": "constant"}.
            return {
                "lat_dim": lat_dim, "lon_dim": lon_dim,
                "level_dim": None, "squeeze_level": None,
            }
        if not extras:
            if len(dims) == 2:
                _fail("E_LEVEL_COUNT",
                      f"field {key}: 3-D field requires a 20-level sigma dimension; got dims {dims}",
                      path=f"fields.{key}.dims", field=key)
            _fail("E_DIM_UNKNOWN", f"field {key}: cannot determine sigma dimension in {dims}",
                  path=f"fields.{key}.dims", field=key)
        if any(d.lower() in PRESSURE_NAMES for d in extras):
            _fail("E_VERTICAL_UNSUPPORTED",
                  f"field {key}: pressure/height coordinate dimension {extras} is not supported in v1 "
                  "(no vertical interpolation or p2s conversion is performed)",
                  path=f"fields.{key}.dims", field=key)
        if level_dim is None:
            level_candidates = [d for d in extras if d.lower() in LEVEL_NAMES]
            if len(level_candidates) == 0:
                _fail("E_DIM_UNKNOWN",
                      f"field {key}: cannot identify a sigma/lev/level dimension in {dims}; "
                      "extra dimensions are not guessed", path=f"fields.{key}.dims", field=key)
            if len(level_candidates) > 1:
                _fail("E_DIM_AMBIGUOUS",
                      f"field {key}: ambiguous vertical dimensions {level_candidates} in {dims}",
                      path=f"fields.{key}.dims", field=key)
            level_dim = level_candidates[0]
        if level_dim not in extras:
            extra_other = [d for d in extras if d != level_dim]
            if extra_other:
                _fail("E_VERTICAL_UNSUPPORTED" if any(d.lower() in PRESSURE_NAMES for d in extra_other)
                      else "E_DIM_UNKNOWN",
                      f"field {key}: unsupported extra dimensions {extra_other} in {dims}",
                      path=f"fields.{key}.dims", field=key)
            _fail("E_DIM_UNKNOWN", f"field {key}: level_dim {level_dim!r} is not in dims {dims}",
                  path=f"fields.{key}.dims", field=key)
        if len(extras) > 1:
            other = [d for d in extras if d != level_dim]
            _fail("E_VERTICAL_UNSUPPORTED" if any(d.lower() in PRESSURE_NAMES for d in other)
                  else "E_DIM_UNKNOWN",
                  f"field {key}: unsupported extra dimensions {other} in {dims}",
                  path=f"fields.{key}.dims", field=key)
    return {
        "lat_dim": lat_dim,
        "lon_dim": lon_dim,
        "level_dim": level_dim,
        "squeeze_level": squeeze_level,
    }


def _coord_is_time(spec):
    if not spec:
        return False
    attrs = spec.get("attrs", {})
    if str(attrs.get("standard_name", "")).lower() == "time":
        return True
    if str(attrs.get("axis", "")).upper() == "T":
        return True
    return " since " in str(attrs.get("units", "")).lower()


def _coord_axis(spec, axis):
    if not spec:
        return False
    attrs = spec.get("attrs", {})
    if axis == "lat":
        return (str(attrs.get("standard_name", "")).lower() == "latitude"
                or str(attrs.get("axis", "")).upper() == "Y"
                or str(attrs.get("units", "")).lower().replace(" ", "") in _LAT_UNIT_ALIASES)
    return (str(attrs.get("standard_name", "")).lower() == "longitude"
            or str(attrs.get("axis", "")).upper() == "X"
            or str(attrs.get("units", "")).lower().replace(" ", "") in _LON_UNIT_ALIASES)

def _check_scale(key, attrs, path, *, subject=None):
    label = subject or f"field {key}"
    for attr, default in (("scale_factor", 1.0), ("add_offset", 0.0)):
        if attr not in attrs:
            continue
        raw = attrs[attr]
        try:
            value = float(raw)
        except (TypeError, ValueError):
            _fail("E_SCALE_UNSUPPORTED",
                  f"{label}: attribute {attr}={raw!r} is not numeric; CF scaling is not "
                  "implicitly decoded", path=path, field=key)
        if not math.isfinite(value) or not math.isclose(value, default, rel_tol=0.0, abs_tol=0.0):
            _fail("E_SCALE_UNSUPPORTED",
                  f"{label}: CF {attr}={raw!r} (expected {default!r}) requires explicit pre-decoding; "
                  "no implicit scaling/offset is applied", path=path, field=key,
                  details={"attribute": attr, "value": _json_safe(raw), "expected": default})


def _check_coord_metadata(role, values, attrs, path=None):
    """Reject CF scaling and real missing markers on coordinate variables."""
    where = path or f"coordinates.{role}"
    _check_scale(role, attrs, where, subject=f"coordinate {role}")
    _check_fill_mask(role, values, attrs, where, subject=f"coordinate {role}")
    raw = np.ma.getdata(values) if np.ma.isMaskedArray(values) else values
    arr = np.asarray(raw)
    if arr.dtype.kind in "fc" and np.any(~np.isfinite(arr)):
        _fail("E_MASK",
              f"coordinate {role}: data contain non-finite values; missing values are not filled",
              path=where, field=role)


def _check_fill_mask(key, data, attrs, path, *, subject=None):
    label = subject or f"field {key}"
    fills = []
    for attr in ("_FillValue", "missing_value"):
        if attr in attrs:
            raw = attrs[attr]
            if isinstance(raw, (list, tuple, np.ndarray)):
                fills.extend(list(np.asarray(raw).ravel()))
            else:
                fills.append(raw)
    if np.ma.isMaskedArray(data) and np.ma.is_masked(data):
        _fail("E_MASK", f"{label}: data contain masked/missing values; missing values are not filled",
              path=path, field=key)
    arr = np.asarray(np.ma.getdata(data)) if np.ma.isMaskedArray(data) else np.asarray(data)
    if fills:
        for raw in fills:
            try:
                fill = float(np.asarray(raw).item()) if np.asarray(raw).ndim == 0 else raw
            except Exception:
                fill = raw
            if isinstance(fill, float) and math.isnan(fill):
                if np.issubdtype(arr.dtype, np.floating) and np.isnan(arr).any():
                    _fail("E_MASK", f"{label}: data contain _FillValue/missing_value NaN markers; "
                          "missing values are not filled", path=path, field=key)
            elif arr.dtype.kind in "fiu":
                try:
                    matches = np.any(arr == fill)
                except (TypeError, ValueError):
                    matches = False
                if matches:
                    _fail("E_MASK", f"{label}: data contain _FillValue/missing_value markers; "
                          "missing values are not filled", path=path, field=key)
        if arr.dtype.kind == "f" and np.any(~np.isfinite(arr)):
            _fail("E_MASK", f"{label}: data contain non-finite values with a declared fill/missing "
                  "marker; missing values are not filled", path=path, field=key)

def _is_aux_coord(name, spec, container):
    if name in container.get("coords", {}):
        return True
    dims = tuple(spec.get("dims") or ())
    if len(dims) != 1:
        return False
    attrs = spec.get("attrs", {})
    lower = str(name).lower()
    if lower in LAT_NAMES | LON_NAMES | LEVEL_NAMES | TIME_NAMES | PRESSURE_NAMES:
        return True
    if str(attrs.get("standard_name", "")).lower() in (
            "latitude", "longitude", "sigma", "time", "air_pressure", "height"):
        return True
    if str(attrs.get("axis", "")).upper() in ("X", "Y", "Z", "T"):
        return True
    if lower in ("crs", "spatial_ref") or "grid_mapping_name" in attrs:
        return True
    return False


def _coord_spec_or_fail(cmap, dim, key, role):
    spec = cmap.get(dim)
    if spec is None:
        code = "E_COORD_UNITS" if role in ("lat", "lon") else "E_LEVEL_VALUES"
        _fail(code, f"field {key}: missing coordinate values for {role} dimension {dim!r}; "
              "coordinates must be explicit (coordinate variable or explicit argument)",
              path=f"fields.{key}.{role}", field=key)
    attrs = dict(spec.get("attrs") or {})
    raw_values = spec.get("values")
    _check_coord_metadata(role, raw_values, attrs, path=f"coordinates.{role}")
    if np.ma.isMaskedArray(raw_values):
        values = np.asarray(np.ma.getdata(raw_values))
    else:
        values = np.asarray(raw_values)
    if values.ndim != 1:
        _fail("E_COORD_ORDER",
              f"field {key}: {role} coordinate for dimension {dim!r} must be a 1D vector, got shape {values.shape}",
              path=f"fields.{key}.{role}", field=key)
    return values, attrs


def _parse_container(container, params, convention):
    """Validate structure/coordinates and return raw source fields.

    Unit *policy* is applied after this stage so that inspect() can report
    missing units as ``units_status='undeclared'`` instead of throwing.
    """
    key_order = FIELD_ORDER
    variables = container["variables"]
    kind = container["kind"]
    allow_extra = bool(params.get("allow_extra_fields"))
    warnings = []
    time_name = _container_time_detected(container)
    if time_name is not None:
        _fail("E_TIME_UNSUPPORTED",
              f"time dimension/coordinate {time_name!r} is not supported; inputs must already be static "
              "(no time selection/averaging is performed)", path="dimensions")
    unknown = []
    for name in variables:
        if name in FIELD_ORDER:
            continue
        spec = variables[name]
        if kind == "netcdf" and _is_aux_coord(name, spec, container):
            continue
        unknown.append(name)
    if unknown and not allow_extra:
        _fail("E_FIELD_UNKNOWN",
              f"unknown field(s) {sorted(unknown)}; canonical fields are v,d,t,p,q and no variable-name "
              "guessing/renaming is performed", path=f"fields.{sorted(unknown)[0]}",
              field=sorted(unknown)[0], details={"unknown": sorted(unknown)})
    if unknown and allow_extra:
        for name in sorted(unknown):
            warnings.append(f"ignored extra field {name!r} (allow_extra_fields=True)")
    missing = [name for name in REQUIRED_FIELDS if name not in variables]
    if missing:
        _fail("E_FIELD_MISSING",
              f"required field(s) {missing} are missing; canonical fields are v,d,t,p,q and no field is "
              "synthesized", path=f"fields.{missing[0]}", field=missing[0],
              details={"missing": missing})
    explicit_units = params.get("units")
    if explicit_units is not None:
        if not isinstance(explicit_units, Mapping):
            _fail("E_USAGE", "units= must be a mapping of field name to unit string or None", path="units")
        for name, raw in explicit_units.items():
            if name not in FIELD_ORDER:
                _fail("E_FIELD_UNKNOWN", f"units= contains unknown field {name!r}", path=f"units.{name}",
                      field=str(name))
            if raw is not None and (not isinstance(raw, str) or not raw.strip()):
                _fail("E_UNITS_UNKNOWN", f"field {name}: invalid declared units {raw!r}",
                      path=f"units.{name}", field=str(name))
    explicit_lat = params.get("lat")
    explicit_lon = params.get("lon")
    explicit_sigma = params.get("sigma")
    assume_target = kind == "numpy" and bool(params.get("assume_target"))
    field_data = {}
    field_dims_source = {}
    field_shapes_source = {}
    field_dtypes = {}
    field_attrs = {}
    field_coords_info = {}
    q_2d = False
    for key in key_order:
        if key not in variables:
            continue
        spec = variables[key]
        attrs = dict(spec.get("attrs") or {})
        raw_data = spec.get("data")
        original_shape = tuple(int(x) for x in np.shape(raw_data))
        entry = {
            "name": key,
            "data": raw_data,
            "dims": spec.get("dims"),
            "attrs": attrs,
            "coords": spec.get("coords"),
        }
        if kind == "numpy":
            cmap = _numpy_coord_map(entry, params)
        else:
            if entry["dims"] is None:
                _fail("E_DIM_UNKNOWN", f"field {key}: dimensions are not declared", path=f"fields.{key}.dims",
                      field=key)
            cmap = _coord_map_for_entry(container, entry, params)
        dims = tuple(str(d) for d in entry["dims"])
        _check_scale(key, attrs, f"fields.{key}")
        _check_fill_mask(key, raw_data, attrs, f"fields.{key}.data")
        arr = _raw_array(raw_data, f"field {key}", path=f"fields.{key}.data", field=key)
        dims_info = _analyze_dims(key, dims, cmap, params, original_shape)
        if arr.ndim != len(dims):
            _fail("E_SHAPE", f"field {key}: data shape {arr.shape} does not match dimension labels {dims}",
                  path=f"fields.{key}.shape", field=key)
        lat_dim = dims_info["lat_dim"]
        lon_dim = dims_info["lon_dim"]
        level_dim = dims_info["level_dim"]
        if key == "p":
            lat_values, lat_attrs = _coord_spec_or_fail(cmap, lat_dim, key, "lat")
            lon_values, lon_attrs = _coord_spec_or_fail(cmap, lon_dim, key, "lon")
            if dims_info["squeeze_level"] is not None:
                singleton = dims_info["squeeze_level"]
                arr = np.squeeze(arr, axis=dims.index(singleton))
                dims = tuple(dim for dim in dims if dim != singleton)
            if arr.ndim != 2:
                _fail("E_P_SHAPE", f"field p: expected 2D (lat, lon) after explicit singleton handling, "
                      f"got shape {arr.shape}", path="fields.p.shape", field="p")
            arr = np.transpose(arr, (dims.index(lat_dim), dims.index(lon_dim)))
            if arr.shape != (lat_values.size, lon_values.size):
                _fail("E_P_SHAPE", f"field p: shape {arr.shape} does not match coordinate sizes "
                      f"({lat_values.size}, {lon_values.size})", path="fields.p.shape", field="p")
            field_coords_info[key] = {
                "lat_dim": lat_dim, "lon_dim": lon_dim, "level_dim": None,
                "lat": lat_values, "lon": lon_values, "lat_attrs": lat_attrs,
                "lon_attrs": lon_attrs, "sigma": None, "sigma_attrs": {},
            }
        elif key == "q" and level_dim is None:
            lat_values, lat_attrs = _coord_spec_or_fail(cmap, lat_dim, key, "lat")
            lon_values, lon_attrs = _coord_spec_or_fail(cmap, lon_dim, key, "lon")
            if arr.ndim != 2:
                _fail("E_SHAPE", f"field q: 2D q requires shape (lat, lon), got {arr.shape}",
                      path="fields.q.shape", field="q")
            arr = np.transpose(arr, (dims.index(lat_dim), dims.index(lon_dim)))
            if arr.shape != (lat_values.size, lon_values.size):
                _fail("E_SHAPE", f"field q: shape {arr.shape} does not match coordinate sizes "
                      f"({lat_values.size}, {lon_values.size})", path="fields.q.shape", field="q")
            q_2d = True
            field_coords_info[key] = {
                "lat_dim": lat_dim, "lon_dim": lon_dim, "level_dim": None,
                "lat": lat_values, "lon": lon_values, "lat_attrs": lat_attrs,
                "lon_attrs": lon_attrs, "sigma": None, "sigma_attrs": {},
            }
        else:
            if level_dim is None:
                _fail("E_LEVEL_COUNT", f"field {key}: a 20-level sigma dimension is required",
                      path=f"fields.{key}.dims", field=key)
            lat_values, lat_attrs = _coord_spec_or_fail(cmap, lat_dim, key, "lat")
            lon_values, lon_attrs = _coord_spec_or_fail(cmap, lon_dim, key, "lon")
            sigma_values, sigma_attrs = _coord_spec_or_fail(cmap, level_dim, key, "sigma")
            axes = (dims.index(level_dim), dims.index(lat_dim), dims.index(lon_dim))
            arr = np.transpose(arr, axes)
            if arr.ndim != 3:
                _fail("E_SHAPE", f"field {key}: expected 3D (sigma, lat, lon), got {arr.shape}",
                      path=f"fields.{key}.shape", field=key)
            if arr.shape[0] != 20:
                _fail("E_LEVEL_COUNT", f"field {key}: expected 20 sigma levels, got {arr.shape[0]}; "
                      "no padding/truncation/vertical interpolation is performed",
                      path=f"fields.{key}.shape", field=key)
            if arr.shape[1:] != (lat_values.size, lon_values.size):
                _fail("E_SHAPE", f"field {key}: shape {arr.shape} does not match coordinate sizes "
                      f"({lat_values.size}, {lon_values.size})", path=f"fields.{key}.shape", field=key)
            field_coords_info[key] = {
                "lat_dim": lat_dim, "lon_dim": lon_dim, "level_dim": level_dim,
                "lat": lat_values, "lon": lon_values, "lat_attrs": lat_attrs,
                "lon_attrs": lon_attrs, "sigma": sigma_values, "sigma_attrs": sigma_attrs,
            }
        field_data[key] = np.array(arr, dtype=arr.dtype, copy=True)
        field_dims_source[key] = dims
        field_shapes_source[key] = original_shape
        field_dtypes[key] = str(np.asarray(raw_data).dtype)
        field_attrs[key] = attrs
    # All fields must share lat/lon (and 3D fields must share sigma).
    first_key = next(k for k in REQUIRED_FIELDS if k in field_coords_info)
    base = field_coords_info[first_key]
    for key, info in field_coords_info.items():
        for role in ("lat", "lon"):
            if (np.shape(info[role]) != np.shape(base[role])
                    or not np.allclose(np.asarray(info[role], "f8"),
                                       np.asarray(base[role], "f8"), rtol=0.0, atol=1e-12)):
                _fail("E_SHAPE", f"field {key}: {role} coordinates differ from field {first_key}; "
                      "all fields must share aligned coordinates", path=f"fields.{key}.{role}", field=key)
        if info["sigma"] is not None and base["sigma"] is not None:
            if (np.shape(info["sigma"]) != np.shape(base["sigma"])
                    or not np.allclose(np.asarray(info["sigma"], "f8"),
                                       np.asarray(base["sigma"], "f8"), rtol=0.0, atol=1e-12)):
                _fail("E_SHAPE", f"field {key}: sigma coordinates differ from field {first_key}; "
                      "all 3-D fields must share aligned sigma levels", path=f"fields.{key}.sigma", field=key)
    lat_raw = np.asarray(base["lat"], "f8")
    lon_raw = np.asarray(base["lon"], "f8")
    # Coordinate units and literal values.
    lat_attr_unit = base["lat_attrs"].get("units")
    lon_attr_unit = base["lon_attrs"].get("units")
    lat_declared_unit = params.get("lat_units")
    lon_declared_unit = params.get("lon_units")
    if assume_target:
        # Target coordinates are assumed only under the explicit assume_target
        # identity contract; no coordinate unit is guessed for arbitrary data.
        for raw in (lat_attr_unit, lat_declared_unit):
            if raw is not None and re.sub(r"\s+", "", str(raw).strip().lower()) not in _LAT_UNIT_ALIASES:
                _fail("E_COORD_UNITS", f"latitude coordinate units {raw!r} are not degrees_north",
                      path="coordinates.lat")
        for raw in (lon_attr_unit, lon_declared_unit):
            if raw is not None and re.sub(r"\s+", "", str(raw).strip().lower()) not in _LON_UNIT_ALIASES:
                _fail("E_COORD_UNITS", f"longitude coordinate units {raw!r} are not degrees_east",
                      path="coordinates.lon")
        lat_units = "degrees_north"
        lon_units = "degrees_east"
        lat_unit_raw = lat_declared_unit or lat_attr_unit or "degrees_north"
        lon_unit_raw = lon_declared_unit or lon_attr_unit or "degrees_east"
    else:
        lat_units = _coord_unit(lat_attr_unit, lat_declared_unit, "lat", role="lat")
        lon_units = _coord_unit(lon_attr_unit, lon_declared_unit, "lon", role="lon")
        lat_unit_raw = lat_attr_unit if lat_attr_unit is not None else lat_declared_unit
        lon_unit_raw = lon_attr_unit if lon_attr_unit is not None else lon_declared_unit
    lat_arr, lat_order, lat_direction = _validate_lat(lat_raw)
    (lon_arr, lon_norm, lon_convention, lon_order, lon_direction,
     lon_periodic, lon_coverage) = _validate_lon(lon_raw)
    sigma_raw = base["sigma"]
    sigma_attrs = base.get("sigma_attrs") or {}
    sigma_units_raw = sigma_attrs.get("units")
    sigma_declared = params.get("sigma_units")
    if sigma_raw is None:
        # q may be 2-D but required v/d/t are 3-D, so a sigma always exists.
        _fail("E_LEVEL_COUNT", "no 20-level sigma coordinate was found in the input fields",
              path="coordinates.sigma")
    sigma_arr, sigma_meta = _validate_sigma(
        sigma_raw, convention, units_raw=sigma_units_raw, units_declared=sigma_declared,
        dim_name=base["level_dim"], field=first_key, path=f"fields.{first_key}.sigma")
    sigma_units_raw = sigma_units_raw if sigma_units_raw is not None else sigma_declared
    # Source units (attribute vs explicit mapping), without applying policy.
    raw_units = {}
    units_source = {}
    for key in field_data:
        attr_unit = field_attrs[key].get("units")
        declared = None
        if explicit_units is not None and key in explicit_units:
            declared = explicit_units[key]
        if attr_unit is not None and not isinstance(attr_unit, str):
            _fail("E_UNITS_UNKNOWN", f"field {key}: invalid units attribute {attr_unit!r}",
                  path=f"fields.{key}.units", field=key)
        if declared is not None and attr_unit is not None and not _units_same(key, attr_unit, declared):
            _fail("E_UNITS_INCOMPATIBLE",
                  f"field {key}: declared units {declared!r} conflict with attribute units {attr_unit!r}",
                  path=f"fields.{key}.units", field=key)
        if attr_unit is not None:
            raw_units[key] = attr_unit
            units_source[key] = "attribute+declared" if declared is not None else "attribute"
        elif declared is not None:
            raw_units[key] = declared
            units_source[key] = "declared"
        else:
            raw_units[key] = None
            units_source[key] = "absent"
    lat_meta = {
        "dim": base["lat_dim"], "values": lat_arr.tolist(), "units": lat_units,
        "units_raw": lat_unit_raw, "order": lat_order, "direction": lat_direction,
        "size": int(lat_arr.size), "min": float(lat_arr.min()), "max": float(lat_arr.max()),
    }
    lon_meta = {
        "dim": base["lon_dim"], "values": lon_raw.tolist(), "units": lon_units,
        "units_raw": lon_unit_raw, "convention": lon_convention, "order": lon_order,
        "direction": lon_direction, "size": int(lon_raw.size), "min": float(lon_raw.min()),
        "max": float(lon_raw.max()), "periodic": lon_periodic,
        "coverage_degrees": lon_coverage,
    }
    inputs = []
    if kind == "netcdf" and container.get("path"):
        try:
            path_obj = Path(container["path"])
            inputs.append({
                "path": str(path_obj), "sha256": sha256_file(path_obj),
                "size": int(path_obj.stat().st_size), "kind": "netcdf", "role": "input",
            })
        except OSError:
            pass
    return {
        "kind": kind,
        "path": container.get("path"),
        "source_name": kind,
        "fields": {
            key: {
                "data": field_data[key],
                "source_dims": field_dims_source[key],
                "source_shape": field_shapes_source[key],
                "source_dtype": field_dtypes[key],
                "attrs": field_attrs[key],
            }
            for key in field_data
        },
        "q_2d": q_2d,
        "lat_raw": lat_raw,
        "lon_raw": lon_raw,
        "lat_meta": lat_meta,
        "lon_meta": lon_meta,
        "sigma_raw": sigma_arr,
        "sigma_meta": sigma_meta,
        "lat_units": lat_units,
        "lon_units": lon_units,
        "lat_unit_raw": lat_unit_raw,
        "lon_unit_raw": lon_unit_raw,
        "sigma_units_raw": sigma_units_raw,
        "assumed_target": assume_target,
        "raw_units": raw_units,
        "units_source": units_source,
        "units_attr": {k: field_attrs[k].get("units") for k in field_data},
        "inputs": inputs,
        "warnings": warnings,
        "geometry_only": False,
    }
