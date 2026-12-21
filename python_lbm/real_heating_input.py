"""Deferred 2-D heating input preparation and provenance."""
from __future__ import annotations

import json
from pathlib import Path

OPTIONS = frozenset({"units", "lat", "lon", "lat_units", "lon_units", "lat_dim",
                     "lon_dim", "assume_target", "metadata"})


def validate_real_heating_input(value, path):
    from .config import _fail, _unknown
    from .forcing_conversion import _validate_input
    _unknown(value, {"source", "options"}, path)
    if "source" not in value:
        _fail(path + ".source", "is required")
    _validate_input(value["source"], path + ".source")
    if isinstance(value["source"], dict) and value["source"].get("kind") == "fields":
        _fail(path + ".source", "requires one 2-D field")
    _unknown(value.get("options", {}), OPTIONS, path + ".options")
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        _fail(path, f"must contain finite JSON values ({exc})")


def prepare_real_heating(value):
    from .forcing_conversion import _load_input
    from .era5 import prepare_heating
    from ._forcing.readers import _check_scale, _check_fill_mask, _xarray_coord_map_from
    source = _load_input(value["source"])
    if isinstance(source, str):
        from ._regrid import _get_xarray
        xr = _get_xarray()
        if xr is None:
            raise ValueError("xarray is required to read a NetCDF heating source")
        with xr.open_dataset(source, decode_cf=False, mask_and_scale=False) as dataset:
            if len(dataset.data_vars) != 1:
                raise ValueError("specify variable= for a NetCDF file with multiple data variables")
            source = next(iter(dataset.data_vars.values())).load()
    from ._regrid import _get_xarray
    xr = _get_xarray()
    if xr is not None and isinstance(source, xr.DataArray):
        _xarray_coord_map_from(source, xr)
    attrs = getattr(source, "attrs", {})
    if attrs:
        _check_scale("heating", attrs, "heating")
        _check_fill_mask("heating", source.values, attrs, "heating")
    return prepare_heating(source, **value.get("options", {}))


def provenance_path(path):
    return Path(str(path) + ".real_heat.provenance.json")


def write_real_heating_provenance(path, provenance):
    from .manifest import atomic_json, sha256_file
    record = {"schema_version": 1, "kind": "real_heating",
              "forcing_sha256": sha256_file(path), "pattern": provenance}
    atomic_json(provenance_path(path), record, exclusive=True)


def verify_real_heating_provenance(path):
    from .manifest import sha256_file
    sidecar = provenance_path(path)
    if sidecar.is_file():
        record = json.loads(sidecar.read_text(encoding="utf8"))
        if (not isinstance(record, dict) or record.get("kind") != "real_heating"
                or record.get("schema_version") != 1
                or record.get("forcing_sha256") != sha256_file(path)):
            raise ValueError(f"real heating provenance hash mismatch: {sidecar}")
