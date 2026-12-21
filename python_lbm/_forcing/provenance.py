"""Provenance helpers for steady forcing conversion."""
from __future__ import annotations

from .._regrid import GRID_MATCH_TOLERANCE
from .._regrid import METHOD
from collections.abc import Mapping
from .._regrid import TARGET_LAT
from .._regrid import TARGET_LON
from .. import __version__
import hashlib
import json
import numpy as np
from ..manifest import utc_now
from .common import (CANONICAL_UNITS, LAYOUTS, PLANE_COUNTS, RECORD_BYTES, ROLES, SIGMA_CONVENTIONS, _fail, _json_safe)
from .diagnostics import (AREA_WEIGHT_CONVENTION, _target_horizontal_record)


def normalized_fields_sha256(fields, layout):
    digest = hashlib.sha256()
    digest.update(b"python_lbm.forcing_v1 normalized fields v1\0")
    for key in LAYOUTS[layout]:
        arr = np.ascontiguousarray(np.asarray(fields[key], dtype="<f4"))
        digest.update(key.encode("ascii") + b"\0")
        digest.update(json.dumps(list(arr.shape)).encode("ascii") + b"\0")
        digest.update(arr.tobytes(order="C"))
    return digest.hexdigest()


def _normalized_sha256(dataset, layout):
    return normalized_fields_sha256(dataset.fields, layout)


def _field_record_fallback(key, arr, units, status):
    target = CANONICAL_UNITS[key]
    unit = units.get(key)
    conversion = {
        "mode": "none",
        "source": unit,
        "target": target if unit is not None else None,
        "factor": 1.0 if unit is not None else None,
        "pint_used": False, "exact": True,
        "basis": "in-memory ForcingDataset; no conversion performed",
    }
    return {
        "role": ROLES[key], "source_name": key,
        "shape": [int(x) for x in arr.shape],
        "dims": ["lat", "lon"] if key == "p" else ["sigma", "lat", "lon"],
        "dtype": "float32", "units": unit, "units_status": status,
        "source_units": unit, "unit_policy": "strict", "conversion": conversion,
        "broadcast": None, "finite": True, "missing_policy": "error",
        "source_dtype": str(arr.dtype), "intermediate_dtype": "none",
        "cast_roundoff_max_abs": 0.0,
        "diagnostics": {"data_modified_by_diagnostics": False, "finite": True},
    }


def _fallback_dataset_meta(dataset, layout, conv):
    sigma_values = (np.asarray(dataset.coordinates.sigma, "f8").tolist()
                    if dataset.coordinates.sigma is not None
                    else SIGMA_CONVENTIONS[conv][0].tolist())
    target_sigma = SIGMA_CONVENTIONS[conv][1]
    fields = {}
    for key in LAYOUTS[layout]:
        arr = dataset.fields[key]
        status = "declared" if dataset.units.get(key) is not None else "undeclared"
        fields[key] = _field_record_fallback(key, arr, dataset.units, status)
    source_summary = {
        "lat": {
            "dim": "lat", "units": "degrees_north", "order": "descending",
            "direction": "north_to_south", "size": 64,
            "values": TARGET_LAT.tolist(), "coverage_degrees": None, "periodic": None,
        },
        "lon": {
            "dim": "lon", "units": "degrees_east", "convention": "0..360",
            "order": "ascending", "direction": "west_to_east", "size": 128,
            "values": TARGET_LON.tolist(), "coverage_degrees": 360.0, "periodic": True,
        },
        "normalization": ["in-memory ForcingDataset already on the target T42 grid; no interpolation"],
        "area_weight_convention": AREA_WEIGHT_CONVENTION,
    }
    horizontal = {
        "method": METHOD, "regridded": False, "grid_match": True,
        "grid_match_tolerance_degrees": GRID_MATCH_TOLERANCE,
        "extrapolation": False, "conservative": False,
        "target": _target_horizontal_record(), "source_summary": source_summary,
        "notes": [
            "diagnostics only report values; data are never rescaled, filled, or sign-flipped",
            "extrapolation and conservative remapping are never performed",
        ],
    }
    vertical = {
        "sigma_convention": conv, "levels": 20, "order": "bottom_to_top",
        "vertical_interpolation": "none", "source": "sigma",
        "target_sigma": target_sigma, "sigma_values": sigma_values,
        "conversion": "none",
    }
    provenance = dataset.provenance if isinstance(dataset.provenance, Mapping) else {}
    source = provenance.get("source") if isinstance(provenance.get("source"), Mapping) else None
    if source is None or source.get("kind") not in ("netcdf", "xarray", "numpy", "grd"):
        kind = dataset.source_kind if dataset.source_kind in ("netcdf", "xarray", "numpy", "grd") else "numpy"
        source = {"kind": kind, "path": None}
    else:
        source = dict(source)
    inputs = []
    raw_inputs = provenance.get("inputs", [])
    if isinstance(raw_inputs, list):
        for item in raw_inputs:
            if isinstance(item, Mapping) and all(k in item for k in ("path", "sha256", "size")):
                inputs.append({
                    "path": str(item["path"]), "sha256": str(item["sha256"]),
                    "size": int(item["size"]), "kind": item.get("kind"),
                    "role": item.get("role"),
                })
    compatibility = {
        "legacy_io_forcing_readable": True,
        "q_in_classic": False,
        "notes": ["in-memory ForcingDataset provenance fallback; no conversion was recorded"],
    }
    user_metadata = provenance.get("user_metadata")
    if not isinstance(user_metadata, Mapping):
        user_metadata = {}
    return {
        "fields": fields, "horizontal": horizontal, "vertical": vertical,
        "source": source, "inputs": inputs, "compatibility": compatibility,
        "user_metadata": dict(user_metadata), "warnings": list(dataset.warnings),
        "layout": layout, "case": int(dataset.case), "case_count": int(dataset.case_count),
    }


def _build_sidecar(dataset, *, output_path, output_sha, output_size, layout,
                   normalized_sha, command=None, dataset_meta=None):
    if layout not in LAYOUTS:
        _fail("E_USAGE", f"unknown layout {layout!r}", path="layout")
    for key in LAYOUTS[layout]:
        if key not in dataset.fields:
            _fail("E_SHAPE", f"layout {layout!r} requires field {key!r}", path=f"fields.{key}", field=key)
    if any(dataset.units.get(key) is None for key in LAYOUTS[layout]):
        _fail("E_UNITS_MISSING", "cannot write provenance for fields with undeclared units",
              path="units")
    meta = dataset_meta if dataset_meta is not None else dataset._meta
    if not meta.get("fields") or not meta.get("horizontal") or not meta.get("vertical"):
        meta = _fallback_dataset_meta(dataset, layout, dataset.sigma_convention)
    fields = {}
    for key in LAYOUTS[layout]:
        record = dict(meta["fields"][key])
        # Keep only schema-defined keys and normalise JSON-native values.
        allowed = ("role", "source_name", "shape", "dims", "dtype", "units",
                   "units_status", "source_units", "unit_policy", "conversion",
                   "broadcast", "finite", "missing_policy", "source_dtype",
                   "intermediate_dtype", "cast_roundoff_max_abs", "diagnostics")
        rec = {name: _json_safe(record.get(name)) for name in allowed if name in record}
        # Required fields always present from our own metadata/fallback.
        fields[key] = rec
    horizontal = {
        "method": meta["horizontal"].get("method", METHOD),
        "regridded": bool(meta["horizontal"].get("regridded", False)),
        "grid_match": bool(meta["horizontal"].get("grid_match", True)),
        "grid_match_tolerance_degrees": GRID_MATCH_TOLERANCE,
        "extrapolation": False, "conservative": False,
        "target": meta["horizontal"].get("target", _target_horizontal_record()),
    }
    src_summary = meta["horizontal"].get("source_summary")
    if isinstance(src_summary, Mapping):
        clean_summary = {}
        for coord_name in ("lat", "lon"):
            coord = src_summary.get(coord_name)
            if isinstance(coord, Mapping):
                coord_clean = {}
                for name in ("dim", "units", "order", "direction", "convention",
                             "coverage_degrees", "periodic", "size", "values"):
                    if name in coord:
                        coord_clean[name] = _json_safe(coord[name])
                clean_summary[coord_name] = coord_clean
        clean_summary["normalization"] = [str(x) for x in src_summary.get("normalization", [])]
        if "area_weight_convention" in src_summary:
            clean_summary["area_weight_convention"] = src_summary.get("area_weight_convention")
        horizontal["source_summary"] = clean_summary
    if meta["horizontal"].get("notes"):
        horizontal["notes"] = [str(x) for x in meta["horizontal"]["notes"]]
    vertical = dict(meta["vertical"])
    conv = vertical.get("sigma_convention")
    if conv not in SIGMA_CONVENTIONS:
        _fail("E_SIGMA_CONVENTION_MISMATCH",
              "cannot write provenance without a declared sigma convention", path="sigma_convention")
    vertical_clean = {
        "sigma_convention": conv, "levels": 20, "order": "bottom_to_top",
        "vertical_interpolation": "none",
        "source": vertical.get("source", "sigma"),
        "target_sigma": vertical.get("target_sigma", SIGMA_CONVENTIONS[conv][1]),
        "conversion": "none",
    }
    if vertical.get("sigma_values") is not None:
        vertical_clean["sigma_values"] = [float(x) for x in vertical["sigma_values"]]
    else:
        vertical_clean["sigma_values"] = SIGMA_CONVENTIONS[conv][0].tolist()
    source = _json_safe(meta.get("source", {"kind": "numpy", "path": None}))
    if not isinstance(source, Mapping) or source.get("kind") not in ("netcdf", "xarray", "numpy", "grd"):
        source = {"kind": "numpy", "path": None}
    source = dict(source)
    if dataset.case_count > 1:
        source["metadata"] = {**source.get("metadata", {}),
                              "selected_case": dataset.case, "case_count": dataset.case_count}
    inputs = []
    for item in meta.get("inputs", []) or []:
        if isinstance(item, Mapping) and all(k in item for k in ("path", "sha256", "size")):
            inputs.append({
                "path": str(item["path"]), "sha256": str(item["sha256"]),
                "size": int(item["size"]), "kind": item.get("kind"),
                "role": item.get("role"),
            })
    compatibility = _json_safe(meta.get("compatibility") or {
        "legacy_io_forcing_readable": True, "q_in_classic": False,
        "notes": [],
    })
    user_metadata = meta.get("user_metadata")
    if not isinstance(user_metadata, Mapping):
        user_metadata = {}
    out = {
        "schema_version": 1, "kind": "steady_forcing", "format": "grd",
        "producer": "python_lbm.forcing_v1", "python_lbm_version": __version__,
        "created_at": utc_now(),
        "source": dict(source),
        "inputs": inputs,
        "output": {
            "path": str(output_path), "sha256": str(output_sha),
            "size": int(output_size), "dtype": ">f4",
            "shape": {"lat": 64, "lon": 128, "levels": dict(LAYOUTS[layout])},
            "layout": layout, "records": PLANE_COUNTS[layout],
            "normalized_sha256": str(normalized_sha),
            "writing_order": list(LAYOUTS[layout]),
        },
        "layout": layout,
        "case": 1,
        "case_count": 1,
        "field_order": list(LAYOUTS[layout]),
        "planes_per_case": PLANE_COUNTS[layout],
        "record_bytes": RECORD_BYTES,
        "fields": fields,
        "horizontal": horizontal,
        "vertical": vertical_clean,
        "compatibility": compatibility,
        "user_metadata": dict(user_metadata),
        "warnings": [str(w) for w in dataset.warnings],
    }
    if command:
        out["command"] = [str(x) for x in command]
    return out

def _meta_from_sidecar(sidecar, *, source_path, inputs, layout, case, case_count, warnings):
    return {
        "fields": {key: dict(rec) for key, rec in sidecar["fields"].items()},
        "horizontal": dict(sidecar["horizontal"]),
        "vertical": dict(sidecar["vertical"]),
        "source": {"kind": "grd", "path": str(source_path)},
        "inputs": list(inputs),
        "compatibility": dict(sidecar.get("compatibility") or {}),
        "user_metadata": dict(sidecar.get("user_metadata") or {}),
        "warnings": list(warnings),
        "layout": layout, "case": case, "case_count": case_count,
    }
