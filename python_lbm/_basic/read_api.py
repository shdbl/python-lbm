"""Read api helpers for basic-state I/O."""
from __future__ import annotations

from collections.abc import Mapping
import os
from .common import (BasicState, BasicStateError, FIELD_ORDER, GTOOL_ORDER, _detect_format, _fail, _source_path)
from .validation import (_normalize_raw)
from .readers import (_extract_xarray_dataset, _get_xarray, _raw_from_basic_state, _raw_from_gtool_fields, _read_gtool_raw, _read_netcdf_raw, _read_numpy_mapping, _read_xarray_mapping)


_READ_OPTIONS = {
    "source_format", "units", "unit_policy", "allow_extra_fields", "sidecar",
    "verify_sidecar", "metadata", "lat", "lon", "sigma", "coordinates",
    "lat_units", "lon_units", "sigma_units", "lat_dim", "lon_dim", "sigma_dim",
    "level_dim", "model_time",
}
_WRITE_OPTIONS = {"sidecar", "metadata", "model_time", "calendar", "perpet",
                  "command", "dry_run", "provenance"}


def _check_options(options, allowed, context):
    unknown = set(options) - allowed
    if unknown:
        raise TypeError(f"unknown {context} options: {', '.join(sorted(unknown))}")


def _source_from_path_or_memory(source, options, *, allow_missing_units):
    fmt_opt = options.get("source_format", "auto")
    if fmt_opt is None:
        fmt_opt = "auto"
    if fmt_opt not in ("auto", "gtool", "netcdf"):
        _fail("E_USAGE", f"source_format must be 'auto', 'gtool' or 'netcdf', "
              f"actual {fmt_opt!r}", path="source_format")
    if isinstance(source, BasicState):
        raw = _raw_from_basic_state(source, options)
        return _normalize_raw(raw, options, unit_policy=options.get("unit_policy", "strict"),
                              allow_missing_units=allow_missing_units)
    if (isinstance(source, tuple) and len(source) == 2
            and isinstance(source[0], Mapping)
            and (isinstance(source[1], Mapping) or source[1] is None)):
        if fmt_opt not in ("auto",):
            _fail("E_USAGE", "source_format applies only to file paths",
                  path="source_format")
        raw = _raw_from_gtool_fields(source[0], source[1], options,
                                     source_kind="era5")
        return _normalize_raw(raw, options, unit_policy=options.get("unit_policy", "strict"),
                              allow_missing_units=allow_missing_units)
    if isinstance(source, (str, os.PathLike)):
        path = _source_path(source)
        fmt = _detect_format(path, fmt_opt)
        if fmt == "gtool":
            raw = _read_gtool_raw(path, options)
        else:
            raw = _read_netcdf_raw(path, options)
        return _normalize_raw(raw, options, unit_policy=options.get("unit_policy", "strict"),
                              allow_missing_units=allow_missing_units)
    xr = _get_xarray()
    if xr is not None:
        if isinstance(source, xr.Dataset):
            if fmt_opt not in ("auto",):
                _fail("E_USAGE", "source_format applies only to file paths",
                      path="source_format")
            raw = _extract_xarray_dataset(source, options)
            return _normalize_raw(raw, options, unit_policy=options.get("unit_policy", "strict"),
                                  allow_missing_units=allow_missing_units)
        if isinstance(source, xr.DataArray):
            name = source.name if source.name in FIELD_ORDER else None
            if name is None:
                _fail("E_FIELD_MISSING", "<xarray.DataArray>: a single DataArray "
                      "cannot define the five basic fields u,v,t,ps,q; pass a "
                      "Dataset or a mapping keyed by field names",
                      field_name="xarray")
            raw = _read_xarray_mapping({name: source}, xr, options)
            return _normalize_raw(raw, options, unit_policy=options.get("unit_policy", "strict"),
                                  allow_missing_units=allow_missing_units)
    if isinstance(source, Mapping):
        if fmt_opt not in ("auto",):
            _fail("E_USAGE", "source_format applies only to file paths; "
                  "in-memory mappings are already explicit", path="source_format")
        if any(str(k) in GTOOL_ORDER for k in source):
            raw = _raw_from_gtool_fields(source, None, options,
                                         source_kind="gtool_fields")
            return _normalize_raw(raw, options, unit_policy=options.get("unit_policy", "strict"),
                                  allow_missing_units=allow_missing_units)
        if xr is not None and any(isinstance(v, xr.DataArray)
                                  for v in source.values()):
            raw = _read_xarray_mapping(source, xr, options)
        else:
            raw = _read_numpy_mapping(source, options)
        return _normalize_raw(raw, options, unit_policy=options.get("unit_policy", "strict"),
                              allow_missing_units=allow_missing_units)
    _fail("E_TYPE", f"unsupported basic-state source type {type(source).__name__}; "
          "expected path, BasicState, xarray Dataset/mapping or NumPy mapping")


def _read_options(options):
    unknown = set(options) - _READ_OPTIONS
    if unknown:
        raise TypeError(f"unknown basic-state options: {', '.join(sorted(unknown))}")
    policy = options.get("unit_policy", "strict")
    if policy not in ("strict", "convert"):
        _fail("E_USAGE", f"unit_policy must be 'strict' or 'convert', actual "
              f"{policy!r}", path="unit_policy")
    if options.get("units") is not None and not isinstance(options["units"], Mapping):
        _fail("E_USAGE", "units= must be a mapping of field name to unit string or None",
              path="units")
    return policy


# ---------------------------------------------------------------------------
# Public read / inspect / validate


def inspect_basic(source, *, source_format=None, units=None, unit_policy="strict",
                  allow_extra_fields=False, **options):
    """Return a JSON-compatible report, allowing undeclared units for geometry inspection."""
    opts = dict(options)
    if source_format is not None:
        opts["source_format"] = source_format
    if units is not None:
        opts["units"] = units
    opts["unit_policy"] = unit_policy
    opts["allow_extra_fields"] = allow_extra_fields
    _check_options(opts, _READ_OPTIONS, "basic-state")
    _read_options(opts)
    try:
        _state, report = _source_from_path_or_memory(source, opts,
                                                     allow_missing_units=True)
        return report
    except BasicStateError as exc:
        return {"valid": False, "errors": [exc.to_dict()],
                "warnings": list(exc.warnings)}


def validate_basic(source, *, strict_units=True, raise_errors=True, **options):
    """Validate a basic state without writing; return a structured report."""
    opts = dict(options)
    _check_options(opts, _READ_OPTIONS, "basic-state")
    policy = _read_options(opts)
    try:
        _state, report = _source_from_path_or_memory(
            source, opts, allow_missing_units=not strict_units)
        return report
    except BasicStateError as exc:
        if raise_errors:
            raise
        return {"valid": False, "errors": [exc.to_dict()],
                "warnings": list(exc.warnings)}


def read_basic(source, *, source_format=None, **options):
    """Read and strictly validate a basic state, returning a BasicState."""
    opts = dict(options)
    if source_format is not None:
        opts["source_format"] = source_format
    _check_options(opts, _READ_OPTIONS, "basic-state")
    _read_options(opts)
    state, report = _source_from_path_or_memory(source, opts,
                                                allow_missing_units=False)
    if any(report["units"][name] is None for name in FIELD_ORDER):
        _fail("E_UNITS_MISSING", "read_basic requires declared field units",
              field_name="units")
    return state
