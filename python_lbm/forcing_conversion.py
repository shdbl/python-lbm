"""Serializable forcing conversion settings and file dependency discovery."""
from __future__ import annotations

from collections.abc import Mapping
import json
import os
from pathlib import Path


SIGMA_OPTIONS = frozenset({
    "source_format", "layout", "case", "units", "unit_policy", "sigma_convention",
    "broadcast_2d", "regrid", "method", "metadata", "lat_dim", "lon_dim",
    "level_dim", "lat_units", "lon_units", "sigma_units", "lat", "lon", "sigma",
    "assume_target", "field_dims", "p_level_dim", "p_singleton", "singleton_ok",
    "allow_extra_fields", "sidecar", "verify_sidecar",
})
PRESSURE_OPTIONS = frozenset({
    "ps_source", "metadata", "units", "pressure_levels", "pressure_units",
    "variable", "ps_units", "terrain_units", "lat", "lon", "lat_units",
    "lon_units", "assume_target", "unit_policy", "regrid", "vertical_method",
})
_INPUT_KEYS = ("source", "surface_pressure", "terrain")


def _json_value(value):
    """Copy NumPy scalar/array options into finite configuration JSON."""
    import numpy as np
    if isinstance(value, np.ndarray):
        return _json_value(value.tolist())
    if isinstance(value, np.generic):
        return _json_value(value.item())
    if isinstance(value, Mapping):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    if isinstance(value, os.PathLike):
        return str(value)
    return value


def serializable_options(options):
    result = _json_value(options)
    json.dumps(result, allow_nan=False)
    return result


def serialize_input(value, *, storage_dir=None):
    """Represent input data; large arrays go to immutable NetCDF snapshots."""
    import numpy as np
    from ._regrid import _get_xarray
    xr = _get_xarray()
    if isinstance(value, (str, os.PathLike)):
        return str(Path(value).resolve())
    if xr is not None and isinstance(value, xr.Dataset):
        value = {name: value[name] for name in value.data_vars}
    if xr is not None and isinstance(value, xr.DataArray):
        from ._forcing.readers import _xarray_coord_map_from
        _xarray_coord_map_from(value, xr)
        if storage_dir is not None:
            from .input_storage import SNAPSHOT_THRESHOLD_BYTES, store_snapshot
            if value.nbytes >= SNAPSHOT_THRESHOLD_BYTES:
                return store_snapshot(value, storage_dir)
        return serializable_options({
            "kind": "dataarray", "values": value.values, "dtype": str(value.dtype),
            "dims": list(value.dims), "attrs": dict(value.attrs),
            "coords": {name: {"dims": list(coord.dims), "values": coord.values,
                              "attrs": dict(coord.attrs)} for name, coord in value.coords.items()},
        })
    if isinstance(value, Mapping):
        if "path" in value and set(value) <= {"path", "variable"}:
            return {"kind": "file", "path": str(Path(value["path"]).resolve()),
                    **({"variable": value["variable"]} if "variable" in value else {})}
        return {"kind": "fields", "fields": {
            str(k): serialize_input(v, storage_dir=storage_dir) for k, v in value.items()}}
    if np.ma.isMaskedArray(value) and np.ma.getmaskarray(value).any():
        raise ValueError("masked forcing inputs cannot be serialized")
    array = np.asarray(value)
    if storage_dir is not None:
        from .input_storage import SNAPSHOT_THRESHOLD_BYTES, store_snapshot
        if array.nbytes >= SNAPSHOT_THRESHOLD_BYTES:
            return store_snapshot(array, storage_dir)
    return serializable_options({"kind": "array", "values": array, "dtype": str(array.dtype)})


def validate_conversion(conversion, path):
    from .config import _fail, _unknown, _path
    _unknown(conversion, {"mode", "source", "surface_pressure", "terrain", "options"}, path)
    mode = conversion.get("mode")
    if mode not in ("sigma", "pressure"):
        _fail(f"{path}.mode", "must be sigma or pressure")
    if "source" not in conversion:
        _fail(f"{path}.source", "is required")
    for key in _INPUT_KEYS:
        if key in conversion:
            _validate_input(conversion[key], f"{path}.{key}")
    if mode == "sigma" and any(key in conversion for key in ("surface_pressure", "terrain")):
        _fail(path, "surface_pressure and terrain require pressure mode")
    options = conversion.get("options", {})
    _unknown(options, SIGMA_OPTIONS if mode == "sigma" else PRESSURE_OPTIONS, f"{path}.options")
    if mode == "sigma":
        if options.get("layout", "classic") != "classic":
            _fail(f"{path}.options.layout", "workflow only accepts dry classic layout")
        if "sidecar" in options:
            _path(options["sidecar"], f"{path}.options.sidecar", optional=False)
        if options.get("verify_sidecar") is False:
            _fail(f"{path}.options.verify_sidecar", "workflow requires sidecar verification")
    elif "surface_pressure" not in conversion and "ps_units" in options:
        _fail(f"{path}.options.ps_units", "applies only to manually supplied pressure")
    try:
        json.dumps(conversion, allow_nan=False)
    except (TypeError, ValueError) as exc:
        _fail(path, f"must contain finite JSON values ({exc})")


def _validate_input(value, path):
    from .config import _fail, _unknown, _path
    if isinstance(value, str):
        _path(value, path, optional=False)
        return
    if not isinstance(value, dict):
        _fail(path, "must be a path or serialized data descriptor")
    kind = value.get("kind")
    keys = {
        "file": {"kind", "path", "variable"},
        "netcdf_snapshot": {"kind", "path", "sha256"},
        "array": {"kind", "values", "dtype"},
        "dataarray": {"kind", "values", "dtype", "dims", "attrs", "coords"},
        "fields": {"kind", "fields"},
    }
    if kind not in keys:
        _fail(f"{path}.kind", "unsupported data descriptor kind")
    _unknown(value, keys[kind], path)
    if kind == "netcdf_snapshot":
        import re
        _path(value.get("path"), f"{path}.path", optional=False)
        digest = value.get("sha256")
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            _fail(f"{path}.sha256", "must be a SHA256 hex digest")
    elif kind == "file":
        _path(value.get("path"), f"{path}.path", optional=False)
        if "variable" in value and not isinstance(value["variable"], str):
            _fail(f"{path}.variable", "must be a string")
    elif kind == "fields":
        fields = value.get("fields")
        if not isinstance(fields, dict) or not fields:
            _fail(f"{path}.fields", "must be a nonempty field mapping")
        for name, field in fields.items():
            _validate_input(field, f"{path}.fields.{name}")
    else:
        if not isinstance(value.get("values"), list) or not isinstance(value.get("dtype"), str):
            _fail(path, "requires numeric values and dtype")
        if kind == "dataarray" and (not isinstance(value.get("dims"), list)
                or not isinstance(value.get("attrs"), dict) or not isinstance(value.get("coords"), dict)):
            _fail(path, "DataArray requires dims, coords and attrs")


def _transform_input(value, transform):
    if isinstance(value, str):
        return transform(value)
    if value["kind"] in ("file", "netcdf_snapshot"):
        return {**value, "path": transform(value["path"])}
    if value["kind"] == "fields":
        return {**value, "fields": {k: _transform_input(v, transform)
                                    for k, v in value["fields"].items()}}
    return value


def resolve_input(value, base):
    return _transform_input(value, lambda path: str((Path(base) / Path(path)).resolve()))


def resolve_conversion(conversion, base):
    def resolve(path):
        return str((Path(base) / Path(path)).resolve())
    for key in _INPUT_KEYS:
        if key in conversion:
            conversion[key] = resolve_input(conversion[key], base)
    opts = conversion.get("options", {})
    if opts.get("sidecar"):
        opts["sidecar"] = resolve(opts["sidecar"])


def input_records(value, role):
    """Gather the file dependencies of a serialized input."""
    if isinstance(value, str):
        return [(role, Path(value))]
    if value["kind"] in ("file", "netcdf_snapshot"):
        return [(role, Path(value["path"]))]
    if value["kind"] == "fields":
        return [record for key, field in value["fields"].items()
                for record in input_records(field, f"{role}:{key}")]
    return []


def conversion_inputs(conversion):
    """Gather paths exactly as the conversion stage will read them."""
    result = []
    for key in _INPUT_KEYS:
        if key in conversion:
            result.extend(input_records(conversion[key], f"forcing_conversion:{key}"))
    if conversion["mode"] == "sigma":
        sidecar = conversion.get("options", {}).get("sidecar")
        source = conversion["source"]
        if isinstance(source, dict) and source["kind"] == "file" and "variable" not in source:
            source = source["path"]
        if sidecar is None and isinstance(source, str):
            candidate = Path(source + ".provenance.json")
            if candidate.is_file():
                sidecar = candidate
        if sidecar is not None:
            result.append(("forcing_conversion:sidecar", Path(sidecar)))
    return result


def _load_input(value):
    import numpy as np
    if isinstance(value, str):
        return value
    kind = value["kind"]
    if kind == "netcdf_snapshot":
        from .input_storage import load_snapshot
        return load_snapshot(value)
    if kind == "file":
        if "variable" not in value:
            return value["path"]
        from ._regrid import _get_xarray
        xr = _get_xarray()
        if xr is None:
            raise ValueError("xarray is required to read a named variable")
        with xr.open_dataset(value["path"], decode_cf=False, mask_and_scale=False) as ds:
            return ds[value["variable"]].load()
    if kind == "fields":
        return {k: _load_input(v) for k, v in value["fields"].items()}
    data = np.asarray(value["values"], dtype=value["dtype"])
    if kind == "array":
        return data
    from ._regrid import _get_xarray
    xr = _get_xarray()
    if xr is None:
        raise ValueError("xarray is required to reconstruct a DataArray input")
    coords = {k: (v["dims"], v["values"], v["attrs"]) for k, v in value["coords"].items()}
    return xr.DataArray(data, dims=value["dims"], coords=coords, attrs=value["attrs"])


def uses_background(conversion):
    return conversion.get("mode") == "pressure" and "surface_pressure" not in conversion


def execute_conversion(conversion, destination, *, background=None):
    options = dict(conversion.get("options", {}))
    source = _load_input(conversion["source"])
    if conversion["mode"] == "sigma":
        from .forcing_v1 import convert_forcing
        return convert_forcing(source, destination, **options)
    from .forcing_v2 import convert_pressure_heating
    auxiliaries = {key: _load_input(conversion[key]) for key in ("surface_pressure", "terrain")
                   if key in conversion}
    if uses_background(conversion):
        if background is None:
            raise ValueError("automatic pressure requires background selection")
        selection = dict(background)
        options.update(basic_state=selection.pop("basic_state"), basic_selection=selection)
    return convert_pressure_heating(source, destination, **auxiliaries, **options)
