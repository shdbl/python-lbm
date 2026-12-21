"""Convert steady 3-D forcing between canonical T42L20 data and files."""
from __future__ import annotations

import os
from pathlib import Path

from ._forcing.common import CANONICAL_UNITS, FIELD_ORDER, LAYOUTS, ForcingError
from ._forcing.dataset import ForcingCoordinates, ForcingDataset
from ._forcing.normalization import _normalize_impl
from ._forcing.report import _base_report
from ._forcing.writer import (
    _write_grd_files, _write_netcdf_files, read_forcing_grd, write_forcing_grd,
)

__all__ = [
    "ForcingCoordinates", "ForcingDataset", "ForcingError", "CANONICAL_UNITS",
    "FIELD_ORDER", "LAYOUTS", "inspect_forcing", "validate_forcing",
    "normalize_forcing", "convert_forcing", "read_forcing_grd", "write_forcing_grd",
]

_OPTIONS = {
    "source_format", "layout", "case", "units", "unit_policy",
    "sigma_convention", "broadcast_2d", "regrid", "method", "metadata",
    "lat_dim", "lon_dim", "level_dim", "lat_units", "lon_units", "sigma_units",
    "lat", "lon", "sigma", "assume_target", "field_dims", "p_level_dim",
    "p_singleton", "singleton_ok", "allow_extra_fields", "sidecar", "verify_sidecar",
}


def _normalize(source, options, *, inspect=False, allow_geometry_only=False):
    unknown = set(options) - _OPTIONS
    if unknown:
        raise TypeError(f"unknown forcing options: {', '.join(sorted(unknown))}")
    if isinstance(source, ForcingDataset):
        if set(options) - {"sigma_convention"}:
            raise TypeError("conversion options apply to raw forcing inputs")
        source.validate_canonical(for_write=not (inspect or allow_geometry_only))
        expected = options.get("sigma_convention", "model_formula")
        if source.sigma_convention is not None and source.sigma_convention != expected and (
                not inspect or "sigma_convention" in options):
            raise ForcingError("E_SIGMA_CONVENTION_MISMATCH",
                               f"dataset declares {source.sigma_convention!r}; explicitly select that convention")
        return source
    params = dict(options, allow_missing_units=inspect or allow_geometry_only,
                  inspect_mode=inspect)
    return _normalize_impl(source, params)["dataset"]


def normalize_forcing(source, *, allow_geometry_only=False, **options):
    """Normalize a stationary source onto an explicitly declared T42 sigma grid."""
    return _normalize(source, options, allow_geometry_only=allow_geometry_only)


def inspect_forcing(source, *, allow_geometry_only=False, **options):
    """Return JSON-compatible diagnostics, allowing undeclared units for inspection."""
    dataset = _normalize(source, options, inspect=True,
                         allow_geometry_only=allow_geometry_only)
    return _base_report(dataset)


def validate_forcing(source, *, strict_units=True, raise_errors=True, **options):
    """Validate without writing outputs; optionally return structured errors."""
    try:
        dataset = _normalize(source, options, allow_geometry_only=not strict_units)
        return _base_report(dataset)
    except ForcingError as exc:
        if raise_errors:
            raise
        return {"valid": False, "errors": [exc.to_dict()], "warnings": exc.warnings}


def convert_forcing(source, destination, *, output_format="grd", dry_run=False,
                    overwrite=False, allow_geometry_only=False, **options):
    """Validate, normalize, and exclusively publish a file and provenance."""
    layout = options.setdefault("layout", "classic")
    normalization_options = dict(options)
    if isinstance(source, ForcingDataset):
        normalization_options.pop("layout")
    dataset = _normalize(source, normalization_options,
                         allow_geometry_only=allow_geometry_only)
    source_path = Path(source) if isinstance(source, (str, os.PathLike)) else None
    writers = {"grd": _write_grd_files, "netcdf": _write_netcdf_files, "nc": _write_netcdf_files}
    if output_format not in writers:
        raise ForcingError("E_USAGE", f"unsupported output format {output_format!r}")
    return writers[output_format](
        dataset, destination, layout=layout, source_path=source_path,
        overwrite=overwrite, dry_run=dry_run)
