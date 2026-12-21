"""Coordinates helpers for steady forcing conversion."""
from __future__ import annotations

import numpy as np
from .common import (PRESSURE_NAMES, SIGMA_CONVENTIONS, SIGMA_TOLERANCE, _fail)
from .units import (_unit_key)


def _validate_lat(values, *, path=None, field=None, coord_name="lat"):
    arr = np.asarray(values)
    if arr.ndim != 1 or arr.dtype.kind not in "fiu" or arr.size < 2:
        _fail("E_LAT_RANGE", "latitude coordinates must be a 1D numeric vector of at least 2 points",
              path=path or "coordinates.lat", field=field)
    arr = arr.astype("f8")
    if not np.isfinite(arr).all():
        _fail("E_COORD_ORDER", "latitude coordinates contain NaN or infinite values",
              path=path or "coordinates.lat", field=field)
    if np.any(arr < -90.0) or np.any(arr > 90.0):
        _fail("E_LAT_RANGE", "latitude coordinates must lie in [-90, 90] degrees",
              path=path or "coordinates.lat", field=field)
    diff = np.diff(arr)
    if np.any(diff == 0):
        _fail("E_COORD_DUPLICATE", "duplicate latitude coordinates are not allowed",
              path=path or "coordinates.lat", field=field)
    if not (np.all(diff > 0) or np.all(diff < 0)):
        _fail("E_COORD_ORDER",
              "latitude coordinates must be strictly monotonic; non-monotonic latitude is not reordered",
              path=path or "coordinates.lat", field=field)
    order = "ascending" if diff[0] > 0 else "descending"
    direction = "south_to_north" if order == "ascending" else "north_to_south"
    return arr, order, direction


def _validate_lon(values, *, path=None, field=None):
    arr = np.asarray(values)
    if arr.ndim != 1 or arr.dtype.kind not in "fiu" or arr.size < 2:
        _fail("E_LON_RANGE", "longitude coordinates must be a 1D numeric vector of at least 2 points",
              path=path or "coordinates.lon", field=field)
    arr = arr.astype("f8")
    if not np.isfinite(arr).all():
        _fail("E_COORD_ORDER", "longitude coordinates contain NaN or infinite values",
              path=path or "coordinates.lon", field=field)
    if np.any(arr < -180.0) or np.any(arr > 360.0):
        _fail("E_LON_RANGE",
              "longitude coordinates must lie in [-180, 360] degrees; supported conventions are 0..360 and -180..180",
              path=path or "coordinates.lon", field=field)
    has_negative = bool(np.any(arr < 0))
    has_over_180 = bool(np.any(arr > 180))
    if has_negative and has_over_180:
        _fail("E_LON_CONVENTION",
              "longitude coordinates mix the -180..180 and 0..360 conventions",
              path=path or "coordinates.lon", field=field)
    convention = "-180..180" if has_negative else "0..360"
    diff = np.diff(arr)
    if np.any(diff == 0):
        _fail("E_COORD_DUPLICATE", "duplicate longitude coordinates are not allowed",
              path=path or "coordinates.lon", field=field)
    if not (np.all(diff > 0) or np.all(diff < 0)):
        _fail("E_COORD_ORDER",
              "longitude coordinates must be strictly monotonic; non-monotonic longitude is not reordered",
              path=path or "coordinates.lon", field=field)
    order = "ascending" if diff[0] > 0 else "descending"
    direction = "west_to_east" if order == "ascending" else "east_to_west"
    normalized = np.mod(arr, 360.0)
    sorted_lon = np.sort(normalized)
    if np.any(np.diff(sorted_lon) <= 0):
        _fail("E_COORD_DUPLICATE",
              "duplicate longitude coordinates after conversion to 0..360",
              path=path or "coordinates.lon", field=field)
    step = float(np.median(np.diff(sorted_lon)))
    coverage = float(sorted_lon[-1] - sorted_lon[0] + step)
    periodic = bool(np.isclose(coverage, 360.0, rtol=0.0, atol=1e-3))
    return arr, normalized, convention, order, direction, periodic, coverage


def _readonly_array(value, dtype="f8"):
    arr = np.asarray(value, dtype=dtype).copy()
    arr.flags.writeable = False
    return arr

def _validate_sigma(values, convention, *, units_raw, units_declared, dim_name,
                    field, path):
    """Validate a 20-level sigma coordinate against the declared convention."""
    name = str(dim_name).lower()
    if name in PRESSURE_NAMES:
        _fail("E_VERTICAL_UNSUPPORTED",
              f"field {field}: vertical dimension {dim_name!r} is pressure/height, not sigma; "
              "v1 performs no vertical interpolation", path=path, field=field)
    for raw in (units_raw, units_declared):
        if raw is None:
            continue
        key = _unit_key(raw)
        if key in ("hpa", "pa", "mbar", "mb", "m", "km", "meter", "metre", "hectopascal", "pascal"):
            _fail("E_VERTICAL_UNSUPPORTED",
                  f"field {field}: vertical coordinate units {raw!r} describe pressure/height, not sigma; "
                  "v1 performs no vertical interpolation", path=path, field=field)
        if key not in ("1", "dimensionless", "sigma", "none"):
            _fail("E_VERTICAL_UNSUPPORTED",
                  f"field {field}: unsupported vertical coordinate units {raw!r}; sigma units must be "
                  "dimensionless (1) or explicitly sigma", path=path, field=field)
    arr = np.asarray(values)
    if arr.ndim != 1 or arr.dtype.kind not in "fiu":
        _fail("E_LEVEL_VALUES", f"field {field}: sigma coordinates must be a 1D numeric vector",
              path=path, field=field)
    arr = arr.astype("f8")
    if arr.size != 20:
        _fail("E_LEVEL_COUNT", f"field {field}: expected 20 sigma levels, got {arr.size}; "
              "no padding/truncation is performed", path=path, field=field)
    if not np.isfinite(arr).all():
        _fail("E_LEVEL_VALUES", f"field {field}: sigma coordinates contain non-finite values",
              path=path, field=field)
    diff = np.diff(arr)
    if np.all(diff > 0):
        _fail("E_LEVEL_ORDER",
              f"field {field}: sigma coordinates must be ordered bottom-to-top (decreasing K=1..20); "
              "no vertical flip is performed", path=path, field=field)
    if not np.all(diff < 0):
        _fail("E_LEVEL_VALUES", f"field {field}: sigma coordinates must be strictly decreasing",
              path=path, field=field)
    if convention not in SIGMA_CONVENTIONS:
        _fail("E_SIGMA_CONVENTION_MISMATCH",
              f"field {field}: unsupported sigma_convention {convention!r}; expected one of "
              f"{sorted(SIGMA_CONVENTIONS)}", path=path, field=field)
    target, target_name = SIGMA_CONVENTIONS[convention]
    other_name = next(k for k in SIGMA_CONVENTIONS if k != convention)
    other, _ = SIGMA_CONVENTIONS[other_name]
    declared_match = np.allclose(arr, target, rtol=0.0, atol=SIGMA_TOLERANCE)
    other_match = np.allclose(arr, other, rtol=0.0, atol=SIGMA_TOLERANCE)
    if not declared_match:
        if other_match:
            _fail("E_SIGMA_CONVENTION_MISMATCH",
                  f"field {field}: sigma coordinates match {other_name!r}, not declared convention "
                  f"{convention!r}; conventions are never swapped or relabeled",
                  path=path, field=field,
                  details={"declared": convention, "matched": other_name})
        _fail("E_LEVEL_VALUES",
              f"field {field}: sigma coordinate values do not match declared convention {convention!r} "
              f"({target_name}); no vertical interpolation or relabeling is performed",
              path=path, field=field)
    match_kind = "exact" if np.array_equal(arr, target) else "tolerance"
    return arr, {
        "sigma_convention": convention,
        "target_sigma": target_name,
        "match": match_kind,
        "max_abs_difference": float(np.max(np.abs(arr - target))),
        "tolerance": SIGMA_TOLERANCE,
    }
