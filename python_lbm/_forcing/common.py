"""Common helpers for steady forcing conversion."""
from __future__ import annotations

from collections.abc import Mapping
from ..vertical import SIG
from ..make_basic import SIG20
from .._regrid import _get_xarray as _regrid_get_xarray
import json
import math
import numpy as np
import os
import re


RECORD_BYTES = 32776
PAYLOAD_BYTES = 64 * 128 * 4
LAYOUTS = {
    "classic": {"v": 20, "d": 20, "t": 20, "p": 1},
    "classic_q": {"v": 20, "d": 20, "t": 20, "p": 1, "q": 20},
}
PLANE_COUNTS = {"classic": 61, "classic_q": 81}
FIELD_ORDER = ("v", "d", "t", "p", "q")
REQUIRED_FIELDS = ("v", "d", "t", "p")
ROLES = {
    "v": "vorticity_tendency",
    "d": "divergence_tendency",
    "t": "temperature_tendency",
    "p": "log_surface_pressure_tendency",
    "q": "specific_humidity_tendency",
}
# D-01 frozen canonical units.  The p field is a tendency added to logp_dot
# (s-1), never surface pressure in Pa/s.
CANONICAL_UNITS = {
    "v": "s-2",
    "d": "s-2",
    "t": "K s-1",
    "p": "s-1",
    "q": "kg kg-1 s-1",
}
SIGMA_CONVENTIONS = {
    "model_formula": (SIG, "vertical.SIG"),
    "classic_sig20": (SIG20, "make_basic.SIG20"),
}
SIGMA_TOLERANCE = 1e-6
TIME_NAMES = {
    "time", "t", "valid_time", "forecast_time", "forecast_reference_time",
    "init_time", "analysis_time", "step", "lead_time", "time_bnds",
    "time_bounds", "times",
}
LAT_NAMES = {"lat", "latitude"}
LON_NAMES = {"lon", "longitude"}
LEVEL_NAMES = {"sigma", "lev", "level"}
PRESSURE_NAMES = {
    "plev", "pressure", "pressure_level", "pressure_levels", "height",
    "altitude", "depth", "zlev",
}
URL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


class ForcingError(ValueError):
    """Stable, JSON-serialisable error raised by the forcing v1 API."""

    def __init__(self, code, message, *, path=None, field=None, details=None,
                 warnings=None):
        self.code = str(code)
        self.message = str(message)
        self.path = path
        self.field = field
        self.details = dict(details or {})
        self.warnings = list(warnings or [])
        super().__init__(f"{self.code}: {self.message}" if self.code else self.message)

    def to_dict(self):
        return {
            "code": self.code,
            "message": self.message,
            "path": self.path,
            "field": self.field,
            "details": _json_safe(self.details),
            "warnings": list(self.warnings),
        }


def _fail(code, message, *, path=None, field=None, details=None, warnings=None):
    raise ForcingError(code, message, path=path, field=field, details=details,
                       warnings=warnings)


def _json_safe(value):
    """Convert NumPy scalars/arrays to finite JSON-compatible Python values."""
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, np.ndarray):
        return _json_safe(value.tolist())
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return value
    if isinstance(value, (np.floating,)):
        value = float(value)
        return value if math.isfinite(value) else None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, bytes):
        return value.decode("utf8", "replace")
    return value


def _json_dumps_strict(data):
    """Serialise metadata/sidecar with finite JSON only."""
    return json.dumps(_json_safe(data), ensure_ascii=False, allow_nan=False, indent=2)


def _get_xarray():
    return _regrid_get_xarray()


def _get_pint():
    """Optional Pint adapter; tests can disable it via env or monkeypatch."""
    flag = os.environ.get("PYTHON_LBM_FORCING_V1_DISABLE_PINT", "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return None
    try:
        import pint  # noqa: F401
        return pint
    except Exception:
        return None


def _is_mapping(value):
    return isinstance(value, Mapping)


def _is_xarray_dataset(value):
    xr = _get_xarray()
    return xr is not None and isinstance(value, xr.Dataset)


def _is_xarray_dataarray(value):
    xr = _get_xarray()
    return xr is not None and isinstance(value, xr.DataArray)


def _is_masked_nonempty(value):
    return np.ma.isMaskedArray(value) and np.ma.is_masked(value)


def _raw_array(value, context, path=None, field=None):
    """Check masked/type/finiteness and return a plain NumPy array copy/view."""
    if _is_masked_nonempty(value):
        _fail("E_MASK", f"{context}: data contain masked/missing values; missing values are not filled",
              path=path, field=field)
    if isinstance(value, np.ma.MaskedArray):
        value = np.ma.getdata(value)
    try:
        arr = np.asarray(value)
    except Exception as exc:
        _fail("E_TYPE", f"{context}: data are not a numeric array: {exc}", path=path, field=field)
    if arr.dtype.kind not in "fiu":
        _fail("E_TYPE", f"{context}: data must be float32/float64 real numeric, got dtype {arr.dtype}",
              path=path, field=field)
    if arr.dtype.kind in "iu":
        _fail("E_TYPE", f"{context}: integer dtype {arr.dtype} requires explicit float promotion; "
              "no implicit cast is performed", path=path, field=field)
    if not np.isfinite(arr).all():
        bad = np.argwhere(~np.isfinite(arr))
        first = [int(x) for x in bad[0]] if bad.size else []
        _fail("E_NONFINITE", f"{context}: data contain NaN or infinite values (first index {first}); "
              "no fill or interpolation across missing data is performed",
              path=path, field=field, details={"first_index": first, "count": int(bad.shape[0])})
    return arr
