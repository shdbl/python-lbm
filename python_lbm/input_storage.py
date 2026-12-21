"""Immutable, content-addressed NetCDF snapshots of large in-memory inputs.

Snapshot files preserve raw values, dtype, coordinates and attributes. No
physical normalization or regridding occurs at configuration time.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import numpy as np
from netCDF4 import Dataset
from .manifest import sha256_file

# 32 KiB includes a single T42 float32 horizontal field.
SNAPSHOT_THRESHOLD_BYTES = 32 * 1024
_SCHEMA = "python_lbm.input-snapshot.v1"
_SAFE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")


def _safe_name(value, fallback, occupied):
    name = value if isinstance(value, str) and _SAFE_NAME.fullmatch(value) else fallback
    while name in occupied:
        name += "_"
    occupied.add(name)
    return name


def _array(value):
    if np.ma.isMaskedArray(value) and np.ma.getmaskarray(value).any():
        raise ValueError("masked forcing inputs cannot be serialized")
    result = np.asarray(value)
    if result.dtype.kind not in "fiub" or result.dtype.itemsize > 8:
        raise ValueError(f"unsupported snapshot dtype {result.dtype}")
    if not np.isfinite(result).all():
        raise ValueError("forcing input contains non-finite values")
    return np.array(result, copy=True, order="C")


def _array_record(value, dimensions, variable, attrs):
    return {"dtype": value.dtype.str, "shape": list(value.shape),
            "dims": list(dimensions), "variable": variable, "attrs": attrs}


def _snapshot_spec(value):
    from ._regrid import _get_xarray
    from .forcing_conversion import serializable_options
    xr = _get_xarray()
    labeled = xr is not None and isinstance(value, xr.DataArray)
    arrays = {}
    data = _array(value.values if labeled else value)
    dims = list(value.dims) if labeled else [f"axis_{i}" for i in range(data.ndim)]
    dim_names = {}
    occupied_dims = set()
    for i, name in enumerate(dims):
        dim_names[name] = _safe_name(name, f"axis_{i}", occupied_dims)
    names = set()
    coords = {}
    if labeled:
        for number, (name, coord) in enumerate(value.coords.items()):
            vals = np.asarray(coord.values)
            attrs = serializable_options(dict(coord.attrs))
            if vals.dtype.kind in "fiub":
                arr = _array(vals)
                variable = _safe_name(name, f"coord_{number}", names)
                coords[str(name)] = _array_record(arr, coord.dims, variable, attrs)
                arrays[variable] = arr
            else:
                coords[str(name)] = {"dims": list(coord.dims), "attrs": attrs,
                                     "dtype": vals.dtype.str,
                                     "shape": list(vals.shape),
                                     "literal": serializable_options(vals.tolist())}
    data_name = _safe_name(value.name if labeled else "data", "data", names)
    attrs = serializable_options(dict(value.attrs)) if labeled else {}
    spec = {"schema": _SCHEMA, "kind": "dataarray" if labeled else "array",
            "name": str(value.name) if labeled and value.name is not None else None,
            "dimension_names": dim_names, "coordinates": coords,
            "data": _array_record(data, dims, data_name, attrs)}
    arrays[data_name] = data
    return spec, arrays


def _logical_hash(spec, arrays):
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",",":"),
                                       ensure_ascii=False, allow_nan=False).encode("utf8"))
    for name in sorted(arrays):
        arr = arrays[name]
        digest.update(name.encode("utf8") + b"\0" + arr.tobytes(order="C"))
    return digest.hexdigest()


def _storage_dtype(dtype):
    kind = dtype.kind
    if kind == "b":
        return "i1"
    if dtype.kind == "f" and dtype.itemsize == 2:
        return "f4"
    return dtype.newbyteorder("=")


def _write_snapshot(path, spec, arrays, logical):
    with Dataset(path, "w", format="NETCDF4") as nc:
        nc.setncattr("python_lbm_snapshot_schema", _SCHEMA)
        nc.setncattr("python_lbm_snapshot_metadata", json.dumps(spec, ensure_ascii=False,
                                                          allow_nan=False))
        nc.setncattr("python_lbm_snapshot_content_sha256", logical)
        records = [spec["data"]] + [r for r in spec["coordinates"].values()
                                   if "variable" in r]
        dims = spec["dimension_names"]
        for name, size in zip(spec["data"]["dims"], spec["data"]["shape"]):
            nc.createDimension(dims[name], size)
        for rec in records:
            array = arrays[rec["variable"]]
            var = nc.createVariable(rec["variable"], _storage_dtype(array.dtype),
                                    tuple(dims[name] for name in rec["dims"]),
                                    fill_value=False, zlib=bool(array.ndim),
                                    complevel=4 if array.ndim else 0)
            var.set_auto_maskandscale(False)
            var[...] = array
            # Keep common CF attributes readable in external tools. All original
            # attributes (including complex metadata) live in the raw descriptor.
            for key, value in rec["attrs"].items():
                if key in {"units", "long_name", "standard_name", "axis",
                           "scale_factor", "add_offset", "missing_value"} and isinstance(value, (str, int, float)):
                    var.setncattr(key, int(value) if isinstance(value, bool) else value)


def _read_snapshot(path):
    with Dataset(path, "r") as nc:
        schema = getattr(nc, "python_lbm_snapshot_schema", None)
        if schema != _SCHEMA:
            raise ValueError(f"not a python_lbm input snapshot: {path}")
        spec = json.loads(nc.getncattr("python_lbm_snapshot_metadata"))
        recorded = nc.getncattr("python_lbm_snapshot_content_sha256")
        if spec.get("schema") != schema:
            raise ValueError(f"invalid input snapshot schema: {path}")
        records = [spec["data"]] + [r for r in spec["coordinates"].values()
                                   if "variable" in r]
        arrays = {}
        for rec in records:
            var = nc.variables[rec["variable"]]
            var.set_auto_maskandscale(False)
            array = np.asarray(var[...], dtype=np.dtype(rec["dtype"]))
            if list(array.shape) != rec["shape"] or not np.isfinite(array).all():
                raise ValueError(f"invalid input snapshot variable: {rec['variable']}")
            arrays[rec["variable"]] = np.array(array, copy=True, order="C")
    if _logical_hash(spec, arrays) != recorded:
        raise ValueError(f"input snapshot content hash mismatch: {path}")
    return spec, arrays, recorded


def store_snapshot(value, folder):
    """Publish a raw NetCDF snapshot exclusively and return a config reference."""
    spec, arrays = _snapshot_spec(value)
    logical = _logical_hash(spec, arrays)
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"input-{logical}.nc"
    if not path.exists():
        fd, name = tempfile.mkstemp(prefix=".input-", suffix=".nc", dir=folder)
        os.close(fd)
        temp = Path(name)
        try:
            _write_snapshot(temp, spec, arrays, logical)
            with temp.open("r+b") as stream:
                os.fsync(stream.fileno())
            try:
                os.link(temp, path)
            except FileExistsError:
                pass  # another process may have published the identical input
        finally:
            temp.unlink(missing_ok=True)
    _, _, actual = _read_snapshot(path)
    if actual != logical:
        raise ValueError(f"existing input snapshot has different content: {path}")
    return {"kind": "netcdf_snapshot", "path": str(path), "sha256": sha256_file(path)}


def load_snapshot(reference):
    path = Path(reference["path"])
    if sha256_file(path) != reference["sha256"]:
        raise ValueError(f"input snapshot SHA256 mismatch: {path}")
    spec, arrays, _ = _read_snapshot(path)
    data = arrays[spec["data"]["variable"]]
    if spec["kind"] == "array":
        return data
    from ._regrid import _get_xarray
    xr = _get_xarray()
    if xr is None:
        raise ValueError("xarray is required to reconstruct a DataArray input snapshot")
    coords = {}
    for name, rec in spec["coordinates"].items():
        if "variable" in rec:
            array = arrays[rec["variable"]]
        else:
            array = np.asarray(rec["literal"], dtype=rec["dtype"]).reshape(rec["shape"])
        coords[name] = (rec["dims"], array, rec["attrs"])
    return xr.DataArray(data, dims=spec["data"]["dims"], coords=coords,
                        attrs=spec["data"]["attrs"], name=spec["name"])
