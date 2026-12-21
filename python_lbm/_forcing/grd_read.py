"""Grd read helpers for steady forcing conversion."""
from __future__ import annotations

from .._regrid import METHOD
from collections.abc import Mapping
from pathlib import Path
from .._regrid import TARGET_LAT
from .._regrid import TARGET_LON
import hashlib
import json
import math
import numpy as np
from ..manifest import sha256_file
import struct
from .common import (CANONICAL_UNITS, ForcingError, LAYOUTS, PAYLOAD_BYTES, PLANE_COUNTS, RECORD_BYTES, ROLES, SIGMA_CONVENTIONS, SIGMA_TOLERANCE, _fail)
from .units import (_strict_unit, _units_same)
from .provenance import normalized_fields_sha256


def _is_json_int(value):
    return isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_))


def _is_json_number(value):
    return (isinstance(value, (int, float, np.integer, np.floating))
            and not isinstance(value, (bool, np.bool_))
            and math.isfinite(float(value)))


def _sidecar_default_path(path):
    path = Path(path)
    return path.with_name(path.name + ".provenance.json")


def _read_exact_records(raw, path, layout):
    """Validate every Fortran record marker and return (case_count, payloads)."""
    if layout not in LAYOUTS:
        _fail("E_USAGE", f"unknown GRD layout {layout!r}; expected 'classic' or 'classic_q'",
              path="layout")
    if len(raw) == 0 or len(raw) % RECORD_BYTES:
        _fail("E_GRD_STRUCTURE",
              f"GRD file {path} size {len(raw)} is not a positive multiple of {RECORD_BYTES} bytes "
              "(61/81 records per case)", path=str(path))
    planes = PLANE_COUNTS[layout]
    records = len(raw) // RECORD_BYTES
    if records % planes:
        _fail("E_GRD_STRUCTURE",
              f"GRD file {path} has {records} records, not a multiple of {planes} planes per "
              f"'{layout}' case", path=str(path))
    marker = struct.pack(">I", PAYLOAD_BYTES)
    for index in range(records):
        off = index * RECORD_BYTES
        if raw[off:off + 4] != marker or raw[off + 4 + PAYLOAD_BYTES:off + RECORD_BYTES] != marker:
            _fail("E_GRD_STRUCTURE",
                  f"GRD file {path}: invalid Fortran record markers at record {index + 1}",
                  path=str(path), details={"record": index + 1})
    return records // planes, records


def _decode_grd_case(raw, layout, case, path):
    planes = PLANE_COUNTS[layout]
    start = (case - 1) * planes * RECORD_BYTES
    fields = {}
    offset = 0
    for key, levels in LAYOUTS[layout].items():
        layers = []
        for _ in range(levels):
            pos = start + (offset + _) * RECORD_BYTES + 4
            arr = np.frombuffer(raw[pos:pos + PAYLOAD_BYTES], dtype=">f4").reshape(64, 128)
            layers.append(np.array(arr, dtype="f4", copy=True))
        offset += levels
        fields[key] = layers[0] if key == "p" else np.stack(layers, axis=0)
    return fields


def _validate_sidecar_dict(sidecar, *, path, layout, file_sha=None, file_size=None,
                           case=1):
    if not isinstance(sidecar, Mapping):
        _fail("E_SIDECAR_INVALID", "sidecar JSON must be an object", path=str(path))
    required = ("schema_version", "kind", "format", "producer", "created_at", "inputs",
                "output", "layout", "fields", "horizontal", "vertical", "field_order",
                "planes_per_case", "record_bytes", "warnings")
    missing = [name for name in required if name not in sidecar]
    if missing:
        _fail("E_SIDECAR_INVALID", f"sidecar is missing required field(s) {missing}",
              path=str(path), details={"missing": missing})
    if sidecar.get("schema_version") != 1:
        _fail("E_SIDECAR_INVALID",
              f"unsupported sidecar schema_version {sidecar.get('schema_version')!r}; expected 1",
              path=str(path))
    if sidecar.get("kind") != "steady_forcing" or sidecar.get("format") != "grd":
        _fail("E_SIDECAR_INVALID",
              "sidecar kind/format must be 'steady_forcing'/'grd'", path=str(path))
    if sidecar.get("layout") != layout:
        _fail("E_SIDECAR_MISMATCH",
              f"sidecar layout {sidecar.get('layout')!r} does not match requested layout {layout!r}",
              path=str(path))
    expected_order = list(LAYOUTS[layout])
    if sidecar.get("field_order") != expected_order:
        _fail("E_SIDECAR_MISMATCH",
              f"sidecar field_order {sidecar.get('field_order')!r} does not match layout {layout!r}",
              path=str(path))
    if sidecar.get("planes_per_case") != PLANE_COUNTS[layout] or sidecar.get("record_bytes") != RECORD_BYTES:
        _fail("E_SIDECAR_MISMATCH",
              f"sidecar planes/record_bytes do not match layout {layout!r}", path=str(path))
    if not isinstance(sidecar.get("warnings"), list) or any(
            not isinstance(item, str) for item in sidecar["warnings"]):
        _fail("E_SIDECAR_INVALID", "sidecar warnings must be a list of strings", path=str(path))
    if not isinstance(sidecar.get("inputs"), list):
        _fail("E_SIDECAR_INVALID", "sidecar inputs must be a list", path=str(path))
    if "case" in sidecar:
        if not _is_json_int(sidecar["case"]) or sidecar["case"] < 1:
            _fail("E_SIDECAR_INVALID",
                  f"sidecar case must be a positive integer, got {sidecar['case']!r}",
                  path=str(path), details={"field": "case"})
    if "case_count" in sidecar and sidecar["case_count"] is not None:
        if not _is_json_int(sidecar["case_count"]) or sidecar["case_count"] < 1:
            _fail("E_SIDECAR_INVALID",
                  f"sidecar case_count must be a positive integer or null, got "
                  f"{sidecar['case_count']!r}", path=str(path), details={"field": "case_count"})
    output = sidecar.get("output")
    if not isinstance(output, Mapping):
        _fail("E_SIDECAR_INVALID", "sidecar output must be an object", path=str(path))
    for key in ("sha256", "size", "dtype", "layout", "records", "shape"):
        if key not in output:
            _fail("E_SIDECAR_INVALID", f"sidecar output is missing {key!r}", path=str(path))
    if output.get("sha256") != file_sha:
        _fail("E_SIDECAR_MISMATCH",
              "sidecar output.sha256 does not match the GRD file bytes", path=str(path))
    if output.get("size") != file_size:
        _fail("E_SIDECAR_MISMATCH",
              f"sidecar output.size {output.get('size')!r} does not match GRD size {file_size!r}",
              path=str(path))
    if output.get("layout") != layout or output.get("records") != PLANE_COUNTS[layout] \
            or output.get("dtype") != ">f4":
        _fail("E_SIDECAR_MISMATCH", "sidecar output layout/records/dtype do not match GRD structure",
              path=str(path))
    fields = sidecar.get("fields")
    if not isinstance(fields, Mapping):
        _fail("E_SIDECAR_INVALID", "sidecar fields must be an object", path=str(path))
    for key in LAYOUTS[layout]:
        if key not in fields or not isinstance(fields[key], Mapping):
            _fail("E_SIDECAR_INVALID", f"sidecar fields.{key} is missing or invalid", path=str(path))
        record = fields[key]
        for item in ("role", "shape", "dims", "dtype", "units", "units_status",
                     "unit_policy", "conversion", "finite", "missing_policy"):
            if item not in record:
                _fail("E_SIDECAR_INVALID", f"sidecar fields.{key} is missing {item!r}", path=str(path))
        shape = record.get("shape")
        if (not isinstance(shape, (list, tuple)) or len(shape) not in (2, 3)
                or any(not _is_json_int(size) or size < 1 for size in shape)):
            _fail("E_SIDECAR_INVALID",
                  f"sidecar fields.{key}.shape must be 2-3 positive integers",
                  path=str(path), details={"field": f"fields.{key}.shape"})
        dims = record.get("dims")
        if (not isinstance(dims, (list, tuple)) or len(dims) not in (2, 3)
                or any(not isinstance(dim, str) or dim not in ("sigma", "lat", "lon")
                       for dim in dims)):
            _fail("E_SIDECAR_INVALID",
                  f"sidecar fields.{key}.dims must be a 2-3 element sigma/lat/lon list",
                  path=str(path), details={"field": f"fields.{key}.dims"})
        if record.get("dtype") not in ("float32", "float64"):
            _fail("E_SIDECAR_INVALID", f"sidecar fields.{key}.dtype must be float32 or float64",
                  path=str(path), details={"field": f"fields.{key}.dtype"})
        if record.get("units") is not None and not isinstance(record.get("units"), str):
            _fail("E_SIDECAR_INVALID", f"sidecar fields.{key}.units must be a string or null",
                  path=str(path), details={"field": f"fields.{key}.units"})
        if record.get("units_status") not in ("declared", "undeclared"):
            _fail("E_SIDECAR_INVALID",
                  f"sidecar fields.{key}.units_status must be declared or undeclared",
                  path=str(path), details={"field": f"fields.{key}.units_status"})
        if record.get("unit_policy") not in ("strict", "convert"):
            _fail("E_SIDECAR_INVALID",
                  f"sidecar fields.{key}.unit_policy must be strict or convert",
                  path=str(path), details={"field": f"fields.{key}.unit_policy"})
        conversion = record.get("conversion")
        if not isinstance(conversion, Mapping):
            _fail("E_SIDECAR_INVALID", f"sidecar fields.{key}.conversion must be an object",
                  path=str(path), details={"field": f"fields.{key}.conversion"})
        if conversion.get("mode") not in ("none", "explicit"):
            _fail("E_SIDECAR_INVALID",
                  f"sidecar fields.{key}.conversion.mode must be none or explicit",
                  path=str(path), details={"field": f"fields.{key}.conversion"})
        if record.get("finite") is not True:
            _fail("E_SIDECAR_INVALID", f"sidecar fields.{key}.finite must be true",
                  path=str(path), details={"field": f"fields.{key}.finite"})
        if record.get("missing_policy") != "error":
            _fail("E_SIDECAR_INVALID", f"sidecar fields.{key}.missing_policy must be error",
                  path=str(path), details={"field": f"fields.{key}.missing_policy"})
        if record.get("role") != ROLES[key]:
            _fail("E_SIDECAR_MISMATCH", f"sidecar fields.{key}.role does not match {ROLES[key]!r}",
                  path=str(path))
        if record.get("units") is not None:
            try:
                target = _strict_unit(key, record.get("units"))
            except ForcingError:
                _fail("E_SIDECAR_INVALID", f"sidecar fields.{key}.units is not canonical", path=str(path))
            if target != CANONICAL_UNITS[key]:
                _fail("E_SIDECAR_INVALID", f"sidecar fields.{key}.units is not canonical", path=str(path))
    vertical = sidecar.get("vertical")
    if not isinstance(vertical, Mapping) or vertical.get("sigma_convention") not in SIGMA_CONVENTIONS:
        _fail("E_SIDECAR_INVALID", "sidecar vertical.sigma_convention is missing or unsupported",
              path=str(path))
    for item in ("source", "target_sigma"):
        if item not in vertical:
            _fail("E_SIDECAR_INVALID", f"sidecar vertical is missing {item!r}", path=str(path))
    if vertical.get("source") not in ("sigma", "grd_undeclared"):
        _fail("E_SIDECAR_INVALID", "sidecar vertical.source is invalid", path=str(path))
    if vertical.get("target_sigma") not in ("vertical.SIG", "make_basic.SIG20", "unknown"):
        _fail("E_SIDECAR_INVALID", "sidecar vertical.target_sigma is invalid", path=str(path))
    if "conversion" in vertical and vertical.get("conversion") != "none":
        _fail("E_SIDECAR_INVALID", "sidecar vertical.conversion must be 'none'", path=str(path))
    if isinstance(vertical.get("levels"), (bool, np.bool_)) or \
            not isinstance(vertical.get("levels"), (int, np.integer)):
        _fail("E_SIDECAR_INVALID", "sidecar vertical.levels must be the integer 20", path=str(path))
    if vertical.get("levels") != 20 or vertical.get("order") != "bottom_to_top" \
            or vertical.get("vertical_interpolation") != "none":
        _fail("E_SIDECAR_MISMATCH", "sidecar vertical record does not describe a 20-level undeformed sigma grid",
              path=str(path))
    sigma_values = vertical.get("sigma_values")
    if sigma_values is not None:
        if (not isinstance(sigma_values, (list, tuple))
                or any(not _is_json_number(item) for item in sigma_values)):
            _fail("E_SIDECAR_INVALID",
                  "sidecar sigma_values must be a list of finite numbers", path=str(path))
        actual = np.asarray(sigma_values, dtype="f8")
        expected = SIGMA_CONVENTIONS[vertical["sigma_convention"]][0]
        if actual.shape != expected.shape or not np.allclose(
                actual, expected, rtol=0, atol=SIGMA_TOLERANCE):
            _fail("E_SIDECAR_MISMATCH", "sidecar sigma values differ from declared convention", path=str(path))
    horizontal = sidecar.get("horizontal")
    if not isinstance(horizontal, Mapping):
        _fail("E_SIDECAR_INVALID", "sidecar horizontal must be an object", path=str(path))
    for item in ("method", "regridded", "grid_match", "extrapolation", "conservative", "target"):
        if item not in horizontal:
            _fail("E_SIDECAR_INVALID", f"sidecar horizontal is missing {item!r}", path=str(path))
    if horizontal.get("method") != METHOD:
        _fail("E_SIDECAR_INVALID", "sidecar horizontal.method must be 'bilinear'", path=str(path))
    for item in ("regridded", "grid_match", "extrapolation", "conservative"):
        if not isinstance(horizontal.get(item), (bool, np.bool_)):
            _fail("E_SIDECAR_INVALID", f"sidecar horizontal.{item} must be a boolean",
                  path=str(path))
    if horizontal.get("extrapolation") is not False or horizontal.get("conservative") is not False:
        _fail("E_SIDECAR_INVALID",
              "sidecar horizontal.extrapolation/conservative must be false", path=str(path))
    target = horizontal.get("target")
    if not isinstance(target, Mapping):
        _fail("E_SIDECAR_INVALID", "sidecar horizontal.target must be an object", path=str(path))
    for item in ("grid", "shape", "lat_units", "lat_order", "lon_units", "lon_convention"):
        if item not in target:
            _fail("E_SIDECAR_INVALID", f"sidecar horizontal.target is missing {item!r}",
                  path=str(path))
    return dict(sidecar)


def _invalid_json_constant(value):
    raise ValueError(f"non-finite JSON constant {value}")


def _load_sidecar_for_grd(path, layout, *, sidecar=None, verify=True,
                          file_sha=None, file_size=None):
    sidecar_path = Path(sidecar) if sidecar is not None else _sidecar_default_path(path)
    if not sidecar_path.exists():
        if sidecar is not None:
            _fail("E_SIDECAR_INVALID", f"explicit sidecar does not exist: {sidecar_path}",
                  path=str(sidecar_path))
        return None, sidecar_path, ["no sidecar: units and sigma convention undeclared"]
    if not verify:
        return None, sidecar_path, ["sidecar verification disabled; units/sigma are unknown"]
    try:
        text = sidecar_path.read_text(encoding="utf8")
        data = json.loads(text, parse_constant=_invalid_json_constant)
    except (OSError, UnicodeError, ValueError) as exc:
        _fail("E_SIDECAR_INVALID", f"invalid sidecar JSON {sidecar_path}: {exc}",
              path=str(sidecar_path))
    data = _validate_sidecar_dict(data, path=sidecar_path, layout=layout,
                                  file_sha=file_sha, file_size=file_size)
    return data, sidecar_path, []


def _read_grd_raw(path, *, layout="classic", case=1, verify_sidecar=True, sidecar=None):
    path = Path(path)
    if layout not in LAYOUTS:
        _fail("E_USAGE", f"unknown GRD layout {layout!r}; expected 'classic' or 'classic_q'",
              path="layout")
    if isinstance(case, bool) or not isinstance(case, int) or case < 1:
        _fail("E_USAGE", f"case must be a positive 1-based integer, got {case!r}", path="case")
    if not path.exists():
        _fail("E_INPUT_NOT_FOUND", f"input file not found: {path}", path=str(path))
    if not path.is_file():
        _fail("E_INPUT_FORMAT", f"input is not a regular local file: {path}", path=str(path))
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _fail("E_IO", f"cannot read GRD input {path}: {exc}", path=str(path))
    case_count, records = _read_exact_records(raw, path, layout)
    if case > case_count:
        _fail("E_GRD_STRUCTURE",
              f"requested case {case} is outside 1..{case_count} (1-based) for {path}",
              path=str(path), details={"case": case, "case_count": case_count})
    file_sha = hashlib.sha256(raw).hexdigest()
    sidecar_data, sidecar_path, warnings = _load_sidecar_for_grd(
        path, layout, sidecar=sidecar, verify=verify_sidecar,
        file_sha=file_sha, file_size=len(raw))
    fields = _decode_grd_case(raw, layout, case, path)
    if sidecar_data is not None:
        if sidecar_data.get("case_count") != case_count:
            _fail("E_SIDECAR_MISMATCH", "sidecar case_count differs from GRD", path=str(path))
        if sidecar_data["output"].get("normalized_sha256") != normalized_fields_sha256(fields, layout):
            _fail("E_SIDECAR_MISMATCH", "sidecar normalized_sha256 differs from GRD fields", path=str(path))
        sc_case = sidecar_data.get("case", 1)
        if sc_case != case:
            _fail("E_SIDECAR_MISMATCH",
                  f"sidecar case {sc_case!r} does not match requested case {case}", path=str(path))
    if sidecar_data is not None:
        units = {}
        field_meta = {}
        for key in fields:
            rec = sidecar_data["fields"][key]
            units[key] = rec.get("units")
            field_meta[key] = rec
        sigma_convention = sidecar_data["vertical"]["sigma_convention"]
        sigma_values = SIGMA_CONVENTIONS[sigma_convention][0]
        units_status = ("declared" if all(units[k] is not None for k in fields)
                        else "undeclared")
        provenance = dict(sidecar_data)
        inputs = []
        try:
            inputs.append({"path": str(path), "sha256": file_sha, "size": len(raw),
                           "kind": "grd", "role": "input"})
            if sidecar_data is not None and sidecar_path.exists():
                inputs.append({"path": str(sidecar_path), "sha256": sha256_file(sidecar_path),
                               "size": sidecar_path.stat().st_size, "kind": "provenance",
                               "role": "input_sidecar"})
        except OSError:
            pass
    else:
        units = {key: None for key in fields}
        field_meta = {}
        sigma_convention = None
        sigma_values = None
        units_status = "unknown"
        inputs = [{"path": str(path), "sha256": file_sha, "size": len(raw),
                   "kind": "grd", "role": "input"}]
        provenance = {
            "schema_version": 1, "kind": "steady_forcing", "format": "grd",
            "layout": layout, "case": case, "case_count": case_count,
            "field_order": list(LAYOUTS[layout]), "planes_per_case": PLANE_COUNTS[layout],
            "record_bytes": RECORD_BYTES, "units_status": units_status,
            "warnings": list(warnings),
        }
    return {
        "kind": "grd",
        "path": str(path),
        "sidecar_path": str(sidecar_path),
        "layout": layout,
        "case": case,
        "case_count": case_count,
        "record_count": records,
        "file_sha256": file_sha,
        "size": len(raw),
        "fields": fields,
        "units": units,
        "field_meta": field_meta,
        "units_status": units_status,
        "sigma_convention": sigma_convention,
        "sigma_values": sigma_values,
        "sidecar": sidecar_data,
        "provenance": provenance,
        "warnings": list(warnings),
        "inputs": inputs,
    }


def _load_grd_container(path, params):
    """Load a GRD path during normalize/validate/convert."""
    raw = _read_grd_raw(
        path, layout=params.get("layout", "classic"), case=params.get("case", 1),
        verify_sidecar=bool(params.get("verify_sidecar", True)),
        sidecar=params.get("sidecar"))
    return {
        "kind": "grd",
        "path": raw["path"],
        "variables": {
            key: {
                "data": raw["fields"][key],
                "dims": ("sigma", "lat", "lon") if key != "p" else ("lat", "lon"),
                "attrs": dict(raw["field_meta"].get(key, {}).get("attrs", {}))
                if raw["field_meta"].get(key, {}).get("attrs") else {},
                "coords": None,
            }
            for key in raw["fields"]
        },
        "dim_sizes": {},
        "coords": {},
        "global_attrs": {},
        "is_netcdf": False,
        "raw": raw,
    }


def _grd_to_parsed(raw, params, convention):
    """Adapt a structural GRD read into the raw parsed structure used by the
    normalization pipeline.  Without a sidecar no units/sigma are guessed."""
    fields = {}
    for key, arr in raw["fields"].items():
        fields[key] = {
            "data": np.array(arr, copy=True),
            "source_dims": ("sigma", "lat", "lon") if key != "p" else ("lat", "lon"),
            "source_shape": tuple(arr.shape),
            "source_dtype": str(arr.dtype),
            "attrs": {},
        }
    sidecar = raw.get("sidecar")
    units = dict(raw["units"])
    if sidecar is not None:
        levels = sidecar["fields"]
        # Fields in the GRD are already in canonical units; the sidecar's
        # source_units/conversion describe the historical write operation,
        # not a conversion to apply again on read.
        raw_units = {key: levels[key].get("units") for key in fields}
        units_source = {key: "sidecar" for key in fields}
        unit_override = params.get("units")
        if unit_override:
            for key, val in unit_override.items():
                if key in raw_units and val is not None and raw_units[key] is not None \
                        and not _units_same(key, raw_units[key], val):
                    _fail("E_UNITS_INCOMPATIBLE",
                          f"field {key}: declared units {val!r} conflict with sidecar units "
                          f"{raw_units[key]!r}", path=f"fields.{key}.units", field=key)
                if key in raw_units and raw_units[key] is None:
                    raw_units[key] = val
                    units[key] = val
        sigma_convention = sidecar["vertical"]["sigma_convention"]
        if sigma_convention != convention and (
                not params.get("inspect_mode", False) or "sigma_convention" in params):
            _fail("E_SIGMA_CONVENTION_MISMATCH",
                  f"sidecar declares {sigma_convention!r}; explicitly select that convention",
                  path="sigma_convention")
        sigma_values = SIGMA_CONVENTIONS[sigma_convention][0]
        sigma_meta = {
            "sigma_convention": sigma_convention,
            "target_sigma": sidecar["vertical"].get("target_sigma", SIGMA_CONVENTIONS[sigma_convention][1]),
            "match": "exact", "max_abs_difference": 0.0, "tolerance": SIGMA_TOLERANCE,
        }
        sigma_units_raw = sidecar["vertical"].get("sigma_values") and "sigma" or None
    else:
        raw_units = {key: None for key in fields}
        units_source = {key: "absent" for key in fields}
        unit_override = params.get("units")
        # A GRD without a sidecar can only gain units from explicit arguments.
        if unit_override:
            for key in fields:
                if key in unit_override and unit_override[key] is not None:
                    raw_units[key] = unit_override[key]
                    units_source[key] = "declared"
                    units[key] = unit_override[key]
        if any(v is None for v in raw_units.values()):
            # Leave sigma unvalidated; unit policy will raise E_UNITS_MISSING
            # for strict/convert unless inspect/geometry-only allows it.
            sigma_convention = None
            sigma_values = None
            sigma_meta = {"sigma_convention": None, "target_sigma": "unknown",
                          "match": "not_applicable", "max_abs_difference": None,
                          "tolerance": SIGMA_TOLERANCE}
            sigma_units_raw = None
        else:
            sigma_convention = convention if convention is not None else params.get("sigma_convention", "model_formula")
            sigma_values = SIGMA_CONVENTIONS[sigma_convention][0]
            sigma_meta = {"sigma_convention": sigma_convention,
                          "target_sigma": SIGMA_CONVENTIONS[sigma_convention][1],
                          "match": "convention_declared_by_caller",
                          "max_abs_difference": 0.0, "tolerance": SIGMA_TOLERANCE}
            sigma_units_raw = "sigma"
    warnings = list(raw.get("warnings", []))
    if sidecar is None:
        warnings.append("GRD without sidecar: structural read only; units/sigma are undeclared")
    return {
        "kind": "grd",
        "path": raw["path"],
        "source_name": "grd",
        "fields": fields,
        "q_2d": False,
        "lat_raw": TARGET_LAT.copy(),
        "lon_raw": TARGET_LON.copy(),
        "lat_meta": {
            "dim": "lat", "values": TARGET_LAT.tolist(), "units": "degrees_north",
            "units_raw": "degrees_north", "order": "descending",
            "direction": "north_to_south", "size": 64,
            "min": float(TARGET_LAT.min()), "max": float(TARGET_LAT.max()),
        },
        "lon_meta": {
            "dim": "lon", "values": TARGET_LON.tolist(), "units": "degrees_east",
            "units_raw": "degrees_east", "convention": "0..360", "order": "ascending",
            "direction": "west_to_east", "size": 128, "min": 0.0,
            "max": float(TARGET_LON.max()), "periodic": True,
            "coverage_degrees": 360.0,
        },
        "sigma_raw": None if sigma_values is None else sigma_values.copy(),
        "sigma_meta": sigma_meta,
        "lat_units": "degrees_north",
        "lon_units": "degrees_east",
        "lat_unit_raw": "degrees_north",
        "lon_unit_raw": "degrees_east",
        "sigma_units_raw": sigma_units_raw,
        "assumed_target": True,
        "raw_units": raw_units,
        "units_source": units_source,
        "units_attr": {key: None for key in fields},
        "inputs": list(raw.get("inputs", [])),
        "warnings": warnings,
        "geometry_only": False,
        "grd_raw": raw,
        "layout": raw["layout"],
        "case": raw["case"],
        "case_count": raw["case_count"],
        "sidecar": sidecar,
    }
