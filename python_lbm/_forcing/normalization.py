"""Normalization helpers for steady forcing conversion."""
from __future__ import annotations

from .._regrid import GRID_MATCH_TOLERANCE
from .._regrid import GridError
from .._regrid import METHOD
from collections.abc import Mapping
from .._regrid import TARGET_LAT
from .._regrid import TARGET_LON
from .. import __version__
from .._regrid import regrid as _legacy_regrid
import json
import numpy as np
from .common import (FIELD_ORDER, ForcingError, LAYOUTS, PLANE_COUNTS, RECORD_BYTES, ROLES, SIGMA_CONVENTIONS, _fail, _json_safe)
from .units import (_convert_unit, _strict_unit)
from .dataset import (ForcingCoordinates, ForcingDataset)
from .readers import (_load_source_container, _parse_container)
from .grd_read import (_grd_to_parsed)
from .diagnostics import (_diagnostics_for_field, _source_area_weights, _source_summary, _target_area_weights, _target_horizontal_record)


def _apply_unit_policy(parsed, policy, *, allow_missing_units):
    if policy not in ("strict", "convert"):
        _fail("E_USAGE", f"unit_policy must be 'strict' or 'convert', got {policy!r}", path="unit_policy")
    fields = parsed["fields"]
    raw_units = parsed.get("raw_units", {})
    missing = [key for key in fields if raw_units.get(key) is None]
    warnings = list(parsed.get("warnings", []))
    units = {}
    source_units = {}
    conversions = {}
    factors = {}
    field_status = {}
    geometry_only = False
    if missing:
        if not allow_missing_units:
            _fail("E_UNITS_MISSING",
                  f"units must be declared for field(s) {missing}; no unit is guessed or assumed",
                  path=f"fields.{missing[0]}.units", field=missing[0],
                  details={"missing": missing})
        geometry_only = True
        base_status = "unknown" if parsed.get("kind") == "grd" else "undeclared"
        for key in missing:
            units[key] = None
            source_units[key] = None
            factors[key] = 1.0
            field_status[key] = base_status
            conversions[key] = {
                "mode": "none", "source": None, "target": None, "factor": None,
                "pint_used": False, "exact": True, "basis": "units undeclared; geometry-only",
            }
        warnings.append(
            "units undeclared: geometry-only result; not usable for physical integration/provenance "
            "unit claims")
    for key in fields:
        if key in units:
            continue
        raw = raw_units.get(key)
        if policy == "strict":
            target = _strict_unit(key, raw, path=f"fields.{key}.units")
            conversion = {
                "mode": "none", "source": raw, "target": target, "factor": 1.0,
                "pint_used": False, "exact": True, "basis": "strict canonical match; no conversion",
            }
            factor = 1.0
        else:
            target, conversion, factor = _convert_unit(key, raw, path=f"fields.{key}.units")
        units[key] = target
        source_units[key] = raw
        conversions[key] = conversion
        factors[key] = factor
        field_status[key] = "declared"
    out_data = {}
    for key, spec in fields.items():
        arr = np.asarray(spec["data"])
        factor = factors[key]
        if factor != 1.0:
            with np.errstate(over="ignore", invalid="ignore"):
                arr = arr.astype("f8") * factor
            if not np.isfinite(arr).all():
                _fail("E_NONFINITE",
                      f"field {key}: unit conversion factor {factor!r} produced non-finite values",
                      path=f"fields.{key}.data", field=key)
        else:
            arr = np.asarray(arr)
        out_data[key] = arr
    if any(v == "declared" for v in field_status.values()):
        top_status = "declared" if all(v == "declared" for v in field_status.values()) else (
            "unknown" if parsed.get("kind") == "grd" and "unknown" in field_status.values()
            else "undeclared")
    else:
        top_status = "unknown" if parsed.get("kind") == "grd" else "undeclared"
    return {
        "data": out_data,
        "units": units,
        "source_units": source_units,
        "conversions": conversions,
        "factors": factors,
        "field_status": field_status,
        "units_status": top_status,
        "geometry_only": geometry_only,
        "warnings": warnings,
    }


def _normalize_broadcast(broadcast_2d, parsed):
    if broadcast_2d is None:
        mapping = {}
    elif isinstance(broadcast_2d, Mapping):
        mapping = dict(broadcast_2d)
    else:
        _fail("E_USAGE", "broadcast_2d must be a mapping such as {'q': 'constant'} or None",
              path="broadcast_2d")
    for key, value in mapping.items():
        if key != "q":
            _fail("E_USAGE", f"broadcast_2d only supports explicit broadcast of q, got key {key!r}",
                  path=f"broadcast_2d.{key}")
        if value != "constant":
            _fail("E_USAGE", f"broadcast_2d[{key!r}] must be 'constant', got {value!r}",
                  path=f"broadcast_2d.{key}")
    records = {}
    if "q" not in parsed["fields"]:
        if mapping:
            _fail("E_FIELD_MISSING", "broadcast_2d requested for q but q is not present",
                  path="fields.q", field="q")
        return records
    q_data = parsed["fields"]["q"]["data"]
    is_2d = bool(parsed.get("q_2d")) or np.asarray(q_data).ndim == 2
    if is_2d:
        if mapping.get("q") != "constant":
            _fail("E_Q_BROADCAST_REQUIRED",
                  "2-D q is present without explicit broadcast_2d={'q': 'constant'}; "
                  "q is never broadcast implicitly", path="fields.q.shape", field="q")
        shape2d = tuple(int(x) for x in np.asarray(q_data).shape)
        expanded = np.broadcast_to(np.asarray(q_data)[None, :, :],
                                   (20, shape2d[0], shape2d[1])).copy()
        parsed["fields"]["q"]["data"] = expanded
        parsed["q_2d"] = False
        records["q"] = {
            "policy": "constant", "from_shape": list(shape2d),
            "to_shape": [20, shape2d[0], shape2d[1]],
        }
    elif mapping:
        # An explicit broadcast request for an already 3-D q implies no shape
        # change; no broadcast record is attached and the data are untouched.
        pass
    return records


def _is_target_grid(lat, lon):
    lat = np.asarray(lat, "f8")
    lon = np.asarray(lon, "f8")
    if lat.size != TARGET_LAT.size or lon.size != TARGET_LON.size:
        return False
    lat_ns = np.sort(lat)[::-1]
    lon_norm = np.sort(np.mod(lon, 360.0))
    return (bool(np.allclose(lat_ns, TARGET_LAT, rtol=0.0, atol=GRID_MATCH_TOLERANCE))
            and bool(np.allclose(lon_norm, TARGET_LON, rtol=0.0, atol=GRID_MATCH_TOLERANCE)))


def _map_grid_error(exc, key):
    message = str(exc)
    lower = message.lower()
    if "no extrapolation" in lower or "outside source range" in lower:
        code = "E_DOMAIN"
    elif "mix the -180..180" in lower or "longitude convention" in lower:
        code = "E_LON_CONVENTION"
    elif "duplicate latitude" in lower or "duplicate longitude" in lower:
        code = "E_COORD_DUPLICATE"
    elif "monotonic" in lower or "reordered" in lower:
        code = "E_COORD_ORDER"
    elif "latitude coordinates must lie" in lower:
        code = "E_LAT_RANGE"
    elif "longitude coordinates must lie" in lower:
        code = "E_LON_RANGE"
    elif "latitude/longitude" in lower or "cannot identify" in lower:
        code = "E_DIM_UNKNOWN"
    elif "shape" in lower or "does not match" in lower:
        code = "E_SHAPE"
    else:
        code = "E_DOMAIN"
    _fail(code, f"field {key}: {message}", field=key, path=f"fields.{key}")

def _normalize_impl(source, params):
    """Core normalization shared by inspect/validate/normalize/convert."""
    method = params.get("method", METHOD)
    if method != METHOD:
        _fail("E_METHOD_UNSUPPORTED",
              f"method {method!r} is not supported in v1; the only method is {METHOD!r} "
              "(no silent fallback)", path="method")
    policy = params.get("unit_policy", "strict")
    if policy not in ("strict", "convert"):
        _fail("E_USAGE", f"unit_policy must be 'strict' or 'convert', got {policy!r}", path="unit_policy")
    convention = params.get("sigma_convention", "model_formula")
    if convention not in SIGMA_CONVENTIONS:
        _fail("E_SIGMA_CONVENTION_MISMATCH",
              f"unsupported sigma_convention {convention!r}; expected one of {sorted(SIGMA_CONVENTIONS)}",
              path="sigma_convention")
    layout = params.get("layout", "classic")
    if layout not in LAYOUTS:
        _fail("E_USAGE", f"unknown layout {layout!r}; expected 'classic' or 'classic_q'", path="layout")
    case = params.get("case", 1)
    if isinstance(case, bool) or not isinstance(case, int) or case < 1:
        _fail("E_USAGE", f"case must be a positive 1-based integer, got {case!r}", path="case")
    user_metadata = params.get("metadata")
    if user_metadata is not None:
        if not isinstance(user_metadata, Mapping):
            _fail("E_TYPE", "metadata must be a JSON object/mapping", path="metadata")
        try:
            json.dumps(dict(user_metadata), allow_nan=False)
        except (TypeError, ValueError) as exc:
            _fail("E_PROVENANCE_INVALID", f"metadata is not finite JSON: {exc}", path="metadata")
        user_metadata = _json_safe(dict(user_metadata))
    require_target = bool(params.get("require_target", True))
    allow_missing_units = bool(params.get("allow_missing_units", False))
    inspect_mode = bool(params.get("inspect_mode", False))
    regrid = bool(params.get("regrid", False))
    container = _load_source_container(source, params)
    if container["kind"] == "grd":
        raw = container["raw"]
        parsed = _grd_to_parsed(raw, params, convention)
    else:
        parsed = _parse_container(container, params, convention)
    # Explicit q broadcast is handled before unit/regrid diagnostics so that
    # every downstream shape describes the actual data operated on.
    broadcast_records = _normalize_broadcast(params.get("broadcast_2d"), parsed)
    unit_plan = _apply_unit_policy(parsed, policy, allow_missing_units=allow_missing_units)
    warnings = list(parsed.get("warnings", [])) + list(unit_plan["warnings"])
    for rec in broadcast_records.values():
        if rec.get("from_shape") != rec.get("to_shape"):
            warnings.append(f"q was expanded from 2-D to 20 levels via explicit constant broadcast")
    # Coordinates for diagnostics (source raw order, target canonical).
    src_lat, src_lon = parsed["lat_raw"], parsed["lon_raw"]
    src_periodic = bool(parsed["lon_meta"].get("periodic"))
    src_weights = _source_area_weights(src_lat, src_lon, src_periodic)
    tgt_weights = _target_area_weights()
    assume_target = bool(parsed.get("assumed_target"))
    grid_matches = []
    legacy_provs = []
    regridded = False
    normalization_all = []
    out_fields = {}
    per_field_internal = {}
    field_meta_map = {}
    common_horizontal = None
    for key in parsed["fields"]:
        if key not in unit_plan["data"]:
            _fail("E_FIELD_MISSING", f"field {key}: internal data missing", field=key)
        data = unit_plan["data"][key]
        if assume_target:
            arr = np.asarray(data, dtype="f8")
            expected = (64, 128) if key == "p" else (20, 64, 128)
            if arr.shape != expected:
                _fail("E_P_SHAPE" if key == "p" else "E_SHAPE",
                      f"field {key}: target-grid input must have shape {expected}, got {arr.shape}",
                      path=f"fields.{key}.shape", field=key)
            with np.errstate(over="ignore", invalid="ignore"):
                out32 = np.array(arr, dtype="f4", copy=True)
            out64 = arr
            legacy = None
            grid_match = True
            interpolated = False
            normalization = ["target T42 grid assumed/declared by GRD structure; no interpolation"]
        else:
            if not regrid and not _is_target_grid(parsed["lat_raw"], parsed["lon_raw"]):
                _fail("E_SHAPE",
                      f"field {key}: source grid is not the target T42 64x128 grid; pass regrid=True "
                      "for explicit bilinear regridding (no implicit interpolation is performed)",
                      path=f"fields.{key}.shape", field=key)
            if not regrid and not require_target and not _is_target_grid(
                    parsed["lat_raw"], parsed["lon_raw"]):
                # Only inspect may opt out; normalize/validate always require target.
                pass
            try:
                out64, legacy = _legacy_regrid(
                    data, name=key, lat=parsed["lat_raw"], lon=parsed["lon_raw"],
                    lat_units=parsed["lat_units"], lon_units=parsed["lon_units"],
                    units=None, expected_units=None, metadata=None)
            except GridError as exc:
                _map_grid_error(exc, key)
            except ForcingError:
                raise
            grid_match = bool(legacy.get("grid_match"))
            interpolated = bool(legacy.get("interpolated"))
            if not regrid and not grid_match:
                _fail("E_SHAPE",
                      f"field {key}: source grid is not the target T42 64x128 grid; pass regrid=True "
                      "for explicit bilinear regridding (no implicit interpolation is performed)",
                      path=f"fields.{key}.shape", field=key)
            with np.errstate(over="ignore", invalid="ignore"):
                out32 = np.array(out64, dtype="f4", copy=True)
            normalization = list(legacy.get("normalization", []))
        expected = (64, 128) if key == "p" else (20, 64, 128)
        if out32.shape != expected:
            _fail("E_P_SHAPE" if key == "p" else "E_SHAPE",
                  f"field {key}: normalized output must have shape {expected}, got {out32.shape}",
                  path=f"fields.{key}.shape", field=key)
        if not np.isfinite(out32).all():
            _fail("E_NONFINITE", f"field {key}: normalized data contain non-finite values",
                  path=f"fields.{key}.data", field=key)
        roundoff = 0.0
        if out64 is not None and out64.dtype.kind == "f":
            diff = np.abs(np.asarray(out64, "f8") - np.asarray(out32, "f8"))
            roundoff = float(np.max(diff)) if diff.size else 0.0
        intermediate_dtype = "none" if assume_target else "float64"
        diag, per_level = _diagnostics_for_field(
            unit_plan["data"][key], out32, src_lat, src_lon, src_weights,
            TARGET_LAT, TARGET_LON, tgt_weights)
        field_meta = {
            "role": ROLES[key],
            "source_name": key,
            "shape": [int(x) for x in out32.shape],
            "dims": ["lat", "lon"] if key == "p" else ["sigma", "lat", "lon"],
            "dtype": "float32",
            "units": unit_plan["units"].get(key),
            "units_status": unit_plan["field_status"].get(key, "undeclared"),
            "source_units": unit_plan["source_units"].get(key),
            "unit_policy": policy,
            "conversion": dict(unit_plan["conversions"].get(key, {
                "mode": "none", "source": None, "target": None, "factor": None,
                "pint_used": False, "exact": True, "basis": "none"})),
            "broadcast": broadcast_records.get(key),
            "finite": True,
            "missing_policy": "error",
            "source_dtype": parsed["fields"][key].get("source_dtype"),
            "intermediate_dtype": intermediate_dtype,
            "cast_roundoff_max_abs": roundoff,
            "diagnostics": diag,
        }
        field_meta_map[key] = field_meta
        internal = {
            "per_level": per_level,
            "normalization": normalization,
            "grid_match": grid_match,
            "interpolated": interpolated,
            "roundoff": roundoff,
            "legacy": legacy,
        }
        out_fields[key] = out32
        per_field_internal[key] = internal
        grid_matches.append(grid_match)
        if legacy is not None:
            legacy_provs.append(legacy)
            if common_horizontal is None:
                common_horizontal = legacy
            if interpolated:
                regridded = True
        normalization_all.extend(normalization)
    # Horizontal provenance.
    if common_horizontal is not None:
        source_summary = _source_summary(parsed, common_horizontal.get("normalization", []),
                                         common_horizontal)
        # Prefer the regrid provenance's source coordinate summaries because
        # they include exact raw values/direction/coverage after validation.
        src = common_horizontal.get("source", {})
        if "lat" in src and "lon" in src:
            lat_source = src["lat"]
            lon_source = src["lon"]
            source_summary["lat"].update({
                "dim": lat_source.get("dim"), "units": lat_source.get("units"),
                "order": lat_source.get("order"), "direction": lat_source.get("direction"),
                "size": lat_source.get("size"), "values": lat_source.get("values"),
            })
            source_summary["lon"].update({
                "dim": lon_source.get("dim"), "units": lon_source.get("units"),
                "convention": lon_source.get("convention"), "order": lon_source.get("order"),
                "direction": lon_source.get("direction"), "coverage_degrees": lon_source.get("coverage_degrees"),
                "periodic": lon_source.get("periodic"), "size": lon_source.get("size"),
                "values": lon_source.get("values"),
            })
        horizontal = {
            "method": METHOD, "regridded": regridded,
            "grid_match": all(grid_matches), "grid_match_tolerance_degrees": GRID_MATCH_TOLERANCE,
            "extrapolation": False, "conservative": False,
            "target": _target_horizontal_record(), "source_summary": source_summary,
            "notes": [
                "diagnostics only report values; data are never rescaled, filled, or sign-flipped",
                "3-D aggregate diagnostics are arithmetic means over levels; per-level rows are in reports",
                "extrapolation and conservative remapping are never performed",
            ],
        }
    else:
        normalization = (per_field_internal[next(iter(per_field_internal))]["normalization"]
                         if per_field_internal else ["assumed target T42 grid"])
        source_summary = _source_summary(parsed, normalization)
        horizontal = {
            "method": METHOD, "regridded": False,
            "grid_match": True, "grid_match_tolerance_degrees": GRID_MATCH_TOLERANCE,
            "extrapolation": False, "conservative": False,
            "target": _target_horizontal_record(), "source_summary": source_summary,
            "notes": [
                "diagnostics only report values; data are never rescaled, filled, or sign-flipped",
                "3-D aggregate diagnostics are arithmetic means over levels; per-level rows are in reports",
                "extrapolation and conservative remapping are never performed",
            ],
        }
    sigma_arr = parsed.get("sigma_raw")
    sigma_meta = parsed.get("sigma_meta", {})
    effective_convention = sigma_meta.get("sigma_convention") if sigma_meta else convention
    if sigma_arr is None and effective_convention is None:
        effective_sigma = None
        effective_convention = None
    else:
        if sigma_arr is None:
            sigma_arr = SIGMA_CONVENTIONS.get(effective_convention, SIGMA_CONVENTIONS["model_formula"])[0]
        effective_sigma = np.asarray(sigma_arr, dtype="f8")
    target_sigma_name = sigma_meta.get("target_sigma", "unknown") if sigma_meta else "unknown"
    vertical = {
        "sigma_convention": effective_convention,
        "levels": 20, "order": "bottom_to_top", "vertical_interpolation": "none",
        "source": "sigma" if effective_convention is not None else "grd_undeclared",
        "target_sigma": target_sigma_name,
        "sigma_values": None if effective_sigma is None else effective_sigma.tolist(),
        "conversion": "none",
    }
    # Keep informative metadata in the in-memory provenance; sidecar builder
    # emits only schema-allowed keys and the complete field records.
    inputs = list(parsed.get("inputs", []))
    source_record = {"kind": parsed["kind"], "path": parsed.get("path")}
    if parsed["kind"] == "netcdf" and inputs:
        source_record["metadata"] = {"size": inputs[0].get("size"), "sha256": inputs[0].get("sha256")}
    compatibility = {
        "legacy_io_forcing_readable": True,
        "q_in_classic": False,
        "notes": [
            "classic layout v20,d20,t20,p1 is readable by existing io.forcing" if "q" not in out_fields
            else "classic_q adds q20; existing io.forcing remains classic-only",
        ],
    }
    source_kind = parsed["kind"]
    provenance = {
        "schema_version": 1, "kind": "steady_forcing",
        "producer": "python_lbm.forcing_v1", "python_lbm_version": __version__,
        "source": source_record, "inputs": inputs,
        "layout": parsed.get("layout", layout), "case": parsed.get("case", case),
        "case_count": parsed.get("case_count", 1),
        "field_order": [k for k in FIELD_ORDER if k in out_fields],
        "planes_per_case": PLANE_COUNTS[parsed.get("layout", layout)],
        "record_bytes": RECORD_BYTES,
        "fields": {},
        "horizontal": horizontal, "vertical": vertical,
        "compatibility": compatibility, "warnings": warnings,
        "user_metadata": user_metadata if user_metadata is not None else {},
        "geometry_only": bool(unit_plan["geometry_only"]),
        "units_status": unit_plan["units_status"],
    }
    # Field records for provenance are schema-safe aggregates; per-level rows
    # remain attached to the in-memory dataset meta/report.
    field_records = {key: dict(meta) for key, meta in field_meta_map.items()}
    provenance["fields"] = field_records
    coordinates = ForcingCoordinates(
        TARGET_LAT, TARGET_LON, effective_sigma,
        sigma_convention=effective_convention,
        lat_units="degrees_north", lon_units="degrees_east",
        sigma_units="1" if effective_sigma is not None else None)
    dataset_units = {k: unit_plan["units"].get(k) for k in out_fields}
    dataset_meta = {
        "fields": {key: dict(meta) for key, meta in field_meta_map.items()},
        "horizontal": horizontal, "vertical": vertical,
        "source": source_record, "inputs": inputs,
        "compatibility": compatibility, "user_metadata": user_metadata,
        "warnings": warnings, "layout": parsed.get("layout", layout),
        "case": parsed.get("case", case), "case_count": parsed.get("case_count", 1),
        "geometry_only": bool(unit_plan["geometry_only"]),
        "units_status": unit_plan["units_status"],
        "per_level": {k: v["per_level"] for k, v in per_field_internal.items()},
        "field_internal": {k: {"normalization": v["normalization"], "grid_match": v["grid_match"],
                               "interpolated": v["interpolated"], "roundoff": v["roundoff"]}
                           for k, v in per_field_internal.items()},
    }
    dataset = ForcingDataset(
        out_fields, dataset_units, coordinates, provenance=provenance,
        warnings=warnings, units_status=unit_plan["units_status"],
        layout=parsed.get("layout", layout), case=parsed.get("case", case),
        case_count=parsed.get("case_count", 1),
        sigma_convention=effective_convention,
        geometry_only=bool(unit_plan["geometry_only"]),
        source_kind=source_kind, meta=dataset_meta)
    return {
        "dataset": dataset,
        "out_fields": out_fields,
        "unit_plan": unit_plan,
        "parsed": parsed,
        "per_field_internal": per_field_internal,
        "grid_matches": grid_matches,
        "horizontal": horizontal,
        "vertical": vertical,
        "provenance": provenance,
        "dataset_meta": dataset_meta,
        "warnings": warnings,
        "user_metadata": user_metadata,
        "source_record": source_record,
        "inputs": inputs,
        "coordinates": coordinates,
        "effective_convention": effective_convention,
        "effective_sigma": effective_sigma,
    }
