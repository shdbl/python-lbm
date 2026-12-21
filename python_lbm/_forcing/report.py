"""Report helpers for steady forcing conversion."""
from __future__ import annotations

from .._regrid import METHOD
from collections.abc import Mapping
from .common import (FIELD_ORDER, LAYOUTS, _json_safe)
from .provenance import (_normalized_sha256)


def _report_fields(meta, include_per_level=True):
    fields = {}
    per_level_all = meta.get("per_level", {})
    for key, rec in meta.get("fields", {}).items():
        item = _json_safe(dict(rec))
        if include_per_level:
            item["diagnostics"] = _json_safe(dict(rec.get("diagnostics", {})))
            if key in per_level_all:
                item["per_level"] = _json_safe(per_level_all[key])
        fields[key] = item
    return fields


def _base_report(dataset, *, include_per_level=True):
    meta = dataset._meta
    fields = _report_fields(meta, include_per_level=include_per_level)
    horizontal = meta.get("horizontal", {})
    vertical = meta.get("vertical", {})
    return {
        "valid": True, "errors": [], "warnings": list(dataset.warnings),
        "source": _json_safe(meta.get("source", {"kind": dataset.source_kind})),
        "source_kind": dataset.source_kind,
        "source_path": meta.get("source", {}).get("path") if isinstance(meta.get("source"), Mapping) else None,
        "inputs": _json_safe(meta.get("inputs", [])),
        "layout": dataset.layout, "case": dataset.case, "case_count": dataset.case_count,
        "field_order": [k for k in FIELD_ORDER if k in dataset.fields],
        "units_status": dataset.units_status, "geometry_only": bool(dataset.geometry_only),
        "fields": fields,
        "diagnostics": {k: _json_safe(v.get("diagnostics", {})) for k, v in meta.get("fields", {}).items()},
        "coordinates": {
            "lat_units": "degrees_north", "lon_units": "degrees_east",
            "lat_order": "north_to_south", "lon_convention": "0..360",
            "lat_size": 64, "lon_size": 128,
            "sigma_convention": vertical.get("sigma_convention"),
            "sigma_levels": 20,
            "sigma_values": _json_safe(vertical.get("sigma_values")),
        },
        "horizontal": _json_safe(horizontal),
        "vertical": _json_safe(vertical),
        "grid_match": bool(horizontal.get("grid_match", False)),
        "regridded": bool(horizontal.get("regridded", False)),
        "method": horizontal.get("method", METHOD),
        "normalized_sha256": _normalized_sha256(dataset, dataset.layout) if all(
            k in dataset.fields for k in LAYOUTS[dataset.layout]) else None,
        "provenance": _json_safe(dataset.provenance),
    }
