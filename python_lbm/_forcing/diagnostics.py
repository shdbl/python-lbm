"""Diagnostics helpers for steady forcing conversion."""
from __future__ import annotations

from .._regrid import TARGET_LAT
from .._regrid import TARGET_LON
from ..spectral import gauss64
import math
import numpy as np
from .common import (_json_safe)


def _target_area_weights():
    x, w = gauss64()
    w = np.asarray(w, dtype="f8") / 2.0
    w = w / w.sum()
    lon_w = np.full(128, 1.0 / 128.0, dtype="f8")
    return np.outer(w, lon_w)


def _source_area_weights(lat, lon, periodic):
    """Spherical cell-area weights using latitude/longitude boundaries.

    The returned weights follow the original (possibly descending/permuted)
    lat/lon order and sum to one over the source domain; the convention is
    recorded explicitly in provenance.
    """
    lat = np.asarray(lat, "f8")
    lon = np.asarray(lon, "f8")
    lat_idx = np.argsort(lat, kind="stable")
    lat_s = lat[lat_idx]
    if lat_s.size == 1:
        wlat_s = np.ones(1, dtype="f8")
    else:
        edges = np.empty(lat_s.size + 1, dtype="f8")
        edges[1:-1] = (lat_s[:-1] + lat_s[1:]) / 2.0
        edges[0] = lat_s[0] - (lat_s[1] - lat_s[0]) / 2.0
        edges[-1] = lat_s[-1] + (lat_s[-1] - lat_s[-2]) / 2.0
        edges = np.clip(edges, -90.0, 90.0)
        wlat_s = np.diff(np.sin(np.radians(edges))) / 2.0
        total = wlat_s.sum()
        wlat_s = wlat_s / total if total > 0 else np.full(lat_s.size, 1.0 / lat_s.size)
    lon_mod = np.mod(lon, 360.0)
    lon_idx = np.argsort(lon_mod, kind="stable")
    lon_s = lon_mod[lon_idx]
    n = lon_s.size
    if periodic:
        # Periodic seam: widths span the wrap-around gap.  Written explicitly
        # without assuming the input order.
        widths = np.empty(n, dtype="f8")
        for k in range(n):
            prev = lon_s[k - 1] if k else lon_s[-1] - 360.0
            nxt = lon_s[k + 1] if k + 1 < n else lon_s[0] + 360.0
            widths[k] = (nxt - prev) / 2.0
        total = widths.sum()
        wlon_s = widths / total if total > 0 else np.full(n, 1.0 / n)
    elif n == 1:
        wlon_s = np.ones(1, dtype="f8")
    else:
        edges = np.empty(n + 1, dtype="f8")
        edges[1:-1] = (lon_s[:-1] + lon_s[1:]) / 2.0
        edges[0] = lon_s[0] - (lon_s[1] - lon_s[0]) / 2.0
        edges[-1] = lon_s[-1] + (lon_s[-1] - lon_s[-2]) / 2.0
        wlon_s = np.diff(edges)
        total = wlon_s.sum()
        wlon_s = wlon_s / total if total > 0 else np.full(n, 1.0 / n)
    weights_sorted = np.outer(wlat_s, wlon_s)
    weights = np.empty_like(weights_sorted)
    weights[np.ix_(lat_idx, lon_idx)] = weights_sorted
    return weights


def _layer_stats(data2d, weights, lat, lon, *, level=None):
    data = np.asarray(data2d, dtype="f8")
    w = np.asarray(weights, dtype="f8")
    integral = float(4.0 * math.pi * float(np.sum(data * w)))
    negative = data < 0.0
    neg_fraction = float(np.sum(w[negative]))
    neg_area = float(4.0 * math.pi * neg_fraction)
    flat_abs = np.abs(data).ravel()
    peak_flat = int(np.argmax(flat_abs))
    lat_i, lon_i = np.unravel_index(peak_flat, data.shape)
    peak_value = float(data[lat_i, lon_i])
    location = {
        "level": level,
        "lat": float(np.asarray(lat)[lat_i]),
        "lon": float(np.asarray(lon)[lon_i]),
        "index": [int(lat_i), int(lon_i)] if level is None else [int(level), int(lat_i), int(lon_i)],
    }
    return {
        "source_integral": integral,
        "source_min": float(np.min(data)),
        "source_max": float(np.max(data)),
        "signed_peak_value": peak_value,
        "signed_peak_location": location,
        "negative_area": neg_area,
        "negative_fraction": neg_fraction,
    }


def _diagnostics_for_field(source_data, target_data, src_lat, src_lon,
                           src_weights, tgt_lat, tgt_lon, tgt_weights):
    """Return (schema-safe aggregate diagnostics, per-level report rows)."""
    source_data = np.asarray(source_data, dtype="f8")
    target_data = np.asarray(target_data, dtype="f8")
    if source_data.ndim == 2:
        source_layers = [(None, source_data)]
        target_layers = [(None, target_data)]
    else:
        source_layers = [(k + 1, source_data[k]) for k in range(source_data.shape[0])]
        target_layers = [(k + 1, target_data[k]) for k in range(target_data.shape[0])]
    per_level = []
    src_integrals = []
    tgt_integrals = []
    src_mins, src_maxs, tgt_mins, tgt_maxs = [], [], [], []
    neg_areas, neg_fracs = [], []
    # Target peak over all levels; choose max |value|.
    peak_abs = -1.0
    peak_value = None
    peak_location = None
    for (level_s, s_layer), (level_t, t_layer) in zip(source_layers, target_layers):
        s_stats = _layer_stats(s_layer, src_weights, src_lat, src_lon, level=level_s)
        t_stats = _layer_stats(t_layer, tgt_weights, tgt_lat, tgt_lon, level=level_t)
        row = {
            "level": level_s,
            "source_integral": s_stats["source_integral"],
            "target_integral": t_stats["source_integral"],
            "source_min": s_stats["source_min"],
            "source_max": s_stats["source_max"],
            "target_min": t_stats["source_min"],
            "target_max": t_stats["source_max"],
            "signed_peak_value": t_stats["signed_peak_value"],
            "signed_peak_location": t_stats["signed_peak_location"],
            "negative_area": t_stats["negative_area"],
            "negative_fraction": t_stats["negative_fraction"],
            "source_negative_area": s_stats["negative_area"],
            "source_negative_fraction": s_stats["negative_fraction"],
        }
        per_level.append(row)
        src_integrals.append(s_stats["source_integral"])
        tgt_integrals.append(t_stats["source_integral"])
        src_mins.append(s_stats["source_min"])
        src_maxs.append(s_stats["source_max"])
        tgt_mins.append(t_stats["source_min"])
        tgt_maxs.append(t_stats["source_max"])
        neg_areas.append(t_stats["negative_area"])
        neg_fracs.append(t_stats["negative_fraction"])
        value = t_stats["signed_peak_value"]
        if abs(value) > peak_abs:
            peak_abs = abs(value)
            peak_value = value
            peak_location = t_stats["signed_peak_location"]
    # Aggregate over levels by the arithmetic mean; documented in provenance
    # notes.  For the single-layer p field the mean equals the layer value.
    source_integral = float(np.mean(src_integrals))
    target_integral = float(np.mean(tgt_integrals))
    if source_integral == 0.0:
        relative = 0.0 if target_integral == 0.0 else None
    else:
        relative = float((target_integral - source_integral) / abs(source_integral))
    aggregate = {
        "data_modified_by_diagnostics": False,
        "source_integral": source_integral,
        "target_integral": target_integral,
        "integral_relative_change": relative,
        "source_min": float(np.min(src_mins)),
        "source_max": float(np.max(src_maxs)),
        "target_min": float(np.min(tgt_mins)),
        "target_max": float(np.max(tgt_maxs)),
        "signed_peak_value": float(peak_value) if peak_value is not None else None,
        "signed_peak_location": _json_safe(peak_location),
        "negative_area": float(np.mean(neg_areas)),
        "negative_fraction": float(np.mean(neg_fracs)),
        "time_axis_present": False,
        "finite": True,
    }
    return aggregate, per_level


AREA_WEIGHT_CONVENTION = (
    "unit_sphere_steradians: target uses T42 Gaussian gauss64 weights/2 and equal "
    "longitude spacing (sum=1); source uses spherical latitude-boundary sin(lat) "
    "cell weights and longitude boundary widths (periodic seam when coverage=360), "
    "normalized to sum=1 over the source grid; integrals=4*pi*sum(value*weight); "
    "negative_area=4*pi*area_fraction_negative; 3-D aggregates are arithmetic "
    "means over levels (per-level rows are reported separately)"
)


def _target_horizontal_record():
    return {
        "grid": "T42 Gaussian", "shape": [64, 128],
        "lat_units": "degrees_north", "lat_order": "north_to_south",
        "lon_units": "degrees_east", "lon_convention": "0..360",
        "lat_values": TARGET_LAT.tolist(), "lon_values": TARGET_LON.tolist(),
    }


def _source_summary(parsed, normalization, legacy_prov=None):
    lat_meta = dict(parsed["lat_meta"])
    lon_meta = dict(parsed["lon_meta"])
    lat_summary = {
        "dim": lat_meta.get("dim"), "units": lat_meta.get("units"),
        "order": lat_meta.get("order"), "direction": lat_meta.get("direction"),
        "size": lat_meta.get("size"), "values": lat_meta.get("values"),
        "coverage_degrees": None, "periodic": None,
    }
    lon_summary = {
        "dim": lon_meta.get("dim"), "units": lon_meta.get("units"),
        "convention": lon_meta.get("convention"), "order": lon_meta.get("order"),
        "direction": lon_meta.get("direction"), "size": lon_meta.get("size"),
        "values": lon_meta.get("values"),
        "coverage_degrees": lon_meta.get("coverage_degrees"),
        "periodic": lon_meta.get("periodic"),
    }
    return {
        "lat": lat_summary, "lon": lon_summary,
        "normalization": list(normalization),
        "area_weight_convention": AREA_WEIGHT_CONVENTION,
    }
