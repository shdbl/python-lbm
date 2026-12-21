"""Common helpers for basic-state I/O."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from ..make_basic import SIG20
from .._regrid import TARGET_LAT
from .._regrid import TARGET_LON
from .. import __version__
from dataclasses import dataclass
from ..calendar import date
from dataclasses import field
import json
import math
import numpy as np
import os
from ..manifest import sha256_file
from ..calendar import unpack


FIELD_ORDER = ("u", "v", "t", "ps", "q")
GTOOL_ORDER = ("GAU", "GAV", "GAT", "GAPS", "GAQ")
CANONICAL_UNITS = {"u": "m s-1", "v": "m s-1", "t": "K", "ps": "hPa", "q": "kg kg-1"}
_DIMS = {"u": ("sigma", "lat", "lon"), "v": ("sigma", "lat", "lon"),
         "t": ("sigma", "lat", "lon"), "ps": ("lat", "lon"), "q": ("sigma", "lat", "lon")}
_GTOOL_TO_FIELD = dict(zip(GTOOL_ORDER, FIELD_ORDER))
_FIELD_TO_GTOOL = dict(zip(FIELD_ORDER, GTOOL_ORDER))
_SIGMA = "classic_sig20"
_LAT_SIZE, _LON_SIZE, _LEVELS = 64, 128, 20
_TOLERANCE = 1e-6
_TIME_DIMS = {"time", "times", "date", "dates", "datetime", "valid_time",
              "forecast_time", "obs_time", "t"}
_TIME_VARS = {"time", "times", "date", "dates", "datetime", "valid_time",
              "forecast_time", "obs_time"}
_VERTICAL_NAMES = {"lev", "level", "levels", "plev", "plevel", "pressure",
                   "height", "altitude", "z", "depth", "sigma_level"}


class BasicStateError(ValueError):
    """A stable machine-readable basic-state error."""
    def __init__(self, code, message, *, path=None, field_name=None,
                 details=None, warnings=None, **kwargs):
        if field_name is None and "field" in kwargs:
            field_name = kwargs.pop("field")
        if kwargs:
            raise TypeError(f"unexpected BasicStateError arguments: "
                            f"{', '.join(sorted(kwargs))}")
        self.code = str(code)
        self.path = None if path is None else str(path)
        self.field = field_name
        self.details = dict(details or {})
        self.warnings = list(warnings or [])
        super().__init__(f"{code}: {message}")
    def to_dict(self):
        result = {"code": self.code, "message": str(self)}
        if self.path is not None:
            result["path"] = self.path
        if self.field is not None:
            result["field"] = self.field
        if self.details:
            result["details"] = self.details
        return result


@dataclass(frozen=True)
class BasicCoordinates:
    sigma: np.ndarray = field(default_factory=lambda: SIG20.copy())
    lat: np.ndarray = field(default_factory=lambda: TARGET_LAT.copy())
    lon: np.ndarray = field(default_factory=lambda: TARGET_LON.copy())
    sigma_convention: str = _SIGMA


@dataclass
class BasicState:
    fields: dict
    units: dict = field(default_factory=lambda: dict(CANONICAL_UNITS))
    coordinates: BasicCoordinates = field(default_factory=BasicCoordinates)
    sigma_convention: str = _SIGMA
    provenance: dict = field(default_factory=dict)
    warnings: tuple = ()
    model_time: tuple | None = None

    def __post_init__(self):
        if self.sigma_convention is None:
            self.sigma_convention = self.coordinates.sigma_convention

    def to_gtool_fields(self):
        from .read_api import read_basic
        state = read_basic(self)
        values = {_FIELD_TO_GTOOL[k]: np.array(state.fields[k], copy=True)
                  for k in FIELD_ORDER}
        if values["GAPS"].ndim == 2:
            values["GAPS"] = values["GAPS"][None]
        return values

    def to_dataset(self):
        from .read_api import read_basic
        state = read_basic(self)
        try:
            import xarray as xr
        except ImportError as exc:
            raise BasicStateError(
                "E_IO", "xarray is required for BasicState.to_dataset()",
                field_name="xarray", details={"dependency": "xarray"}) from exc
        values = {k: (_DIMS[k], np.array(state.fields[k], copy=True),
                      {"units": CANONICAL_UNITS[k]})
                  for k in FIELD_ORDER}
        result = xr.Dataset(values, coords={
            "sigma": ("sigma", np.array(state.coordinates.sigma, copy=True),
                      {"units": "1"}),
            "lat": ("lat", np.array(state.coordinates.lat, copy=True),
                    {"units": "degrees_north"}),
            "lon": ("lon", np.array(state.coordinates.lon, copy=True),
                    {"units": "degrees_east"})})
        result.attrs.update(
            basic_state_schema_version="1", sigma_convention=_SIGMA,
            Conventions="CF-1.10", python_lbm_version=__version__)
        if state.model_time is not None:
            result.attrs["model_time"] = _model_time_text(state.model_time)
        for key in ("calendar", "perpet"):
            value = (state.provenance or {}).get(key)
            if isinstance(value, str) and value:
                result.attrs[key] = value
        return result

    def to_xarray(self):
        return self.to_dataset()


def _fail(code, message, *, path=None, field_name=None, details=None,
          warnings=None):
    raise BasicStateError(code, message, path=path, field_name=field_name,
                          details=details, warnings=warnings)


def _as_text(value):
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.decode("ascii", "replace")
    if isinstance(value, np.bytes_):
        return _as_text(bytes(value))
    return value


def _json_safe(value):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite JSON value")
        return value
    if isinstance(value, np.generic):
        return _json_safe(value.item())
    if isinstance(value, np.ndarray):
        return [_json_safe(v) for v in value.tolist()]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    raise TypeError(f"value of type {type(value).__name__} is not JSON serializable")


def _json_dumps_strict(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False,
                      sort_keys=True, separators=(",", ":"))


def _model_time_text(value):
    return json.dumps(list(value), separators=(",", ":"))


def _parse_model_time(value, path=None):
    if value is None:
        return None
    try:
        if isinstance(value, (bytes, np.bytes_)):
            value = _as_text(value)
        parsed = json.loads(value) if isinstance(value, str) else value
        if (not isinstance(parsed, (list, tuple)) or len(parsed) != 6
                or any(type(item) is not int for item in parsed)):
            raise ValueError("expected JSON six-integer array")
        parsed = [int(x) for x in parsed]
        return tuple(unpack(date(parsed)))
    except (TypeError, ValueError, OverflowError, json.JSONDecodeError) as exc:
        _fail("E_MODEL_TIME",
              f"{path}: field model_time expected valid JSON six-integer date, "
              f"actual {value!r}: {exc}", path=path, field_name="model_time")


def _user_metadata(value):
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        _fail("E_PROVENANCE_INVALID", "metadata must be a JSON object mapping",
              field_name="metadata")
    try:
        clean = _json_safe(dict(value))
        _json_dumps_strict(clean)
    except (TypeError, ValueError) as exc:
        _fail("E_PROVENANCE_INVALID", f"metadata is not JSON serializable: {exc}",
              field_name="metadata")
    return clean


def _source_path(source):
    if not isinstance(source, (str, os.PathLike)):
        return None
    path = Path(source)
    if not path.is_file():
        _fail("E_INPUT_NOT_FOUND",
              f"file expected, actual missing/not-file: {path}", path=path)
    return path


def _detect_format(path, source_format="auto"):
    if source_format in (None, "auto"):
        try:
            with path.open("rb") as stream:
                magic = stream.read(8)
        except OSError as exc:
            _fail("E_IO", f"cannot read {path}: {exc}", path=path)
        if magic.startswith((b"CDF\x01", b"CDF\x02", b"CDF\x05",
                             b"\x89HDF\r\n\x1a\n")):
            return "netcdf"
        if magic[:4] == b"\x00\x00\x04\x00":
            return "gtool"
        _fail("E_INPUT_FORMAT",
              f"{path}: expected NetCDF magic or Gtool record header, "
              f"actual {magic!r}", path=path)
    if source_format not in ("gtool", "netcdf"):
        _fail("E_USAGE", f"source_format must be 'auto', 'gtool' or 'netcdf', "
              f"actual {source_format!r}", path="source_format")
    return source_format


def _is_netcdf_file(path):
    """Return True only when *path* exists and has a NetCDF/HDF5 signature."""
    try:
        with Path(path).open("rb") as stream:
            magic = stream.read(8)
    except OSError:
        return False
    return magic.startswith((b"CDF\x01", b"CDF\x02", b"CDF\x05",
                             b"\x89HDF\r\n\x1a\n"))


def _input_record(path, kind):
    return {"path": str(path), "sha256": sha256_file(path),
            "size": int(Path(path).stat().st_size), "kind": kind,
            "role": "basic_state"}


def _field_dims_for(field):
    return _DIMS[field]
