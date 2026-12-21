"""Dataset helpers for steady forcing conversion."""
from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
import numpy as np
from .._regrid import TARGET_LAT, TARGET_LON, GRID_MATCH_TOLERANCE
from .common import (CANONICAL_UNITS, FIELD_ORDER, LAYOUTS, ROLES, SIGMA_CONVENTIONS, SIGMA_TOLERANCE, _fail, _get_xarray, _raw_array)
from .coordinates import (_readonly_array)


class ForcingCoordinates:
    """Read-only canonical coordinates of a forcing dataset."""

    __slots__ = ("lat", "lon", "sigma", "sigma_convention", "lat_units",
                 "lon_units", "sigma_units")

    def __init__(self, lat=None, lon=None, sigma=None, *, sigma_convention=None,
                 lat_units="degrees_north", lon_units="degrees_east",
                 sigma_units="1"):
        self.lat = None if lat is None else _readonly_array(lat, "f8")
        self.lon = None if lon is None else _readonly_array(lon, "f8")
        self.sigma = None if sigma is None else _readonly_array(sigma, "f8")
        self.sigma_convention = sigma_convention
        self.lat_units = lat_units
        self.lon_units = lon_units
        self.sigma_units = sigma_units

    def __getitem__(self, key):
        if key in self.__slots__:
            return getattr(self, key)
        raise KeyError(key)

    def keys(self):
        return ("lat", "lon", "sigma", "sigma_convention", "lat_units",
                "lon_units", "sigma_units")

    def to_dict(self):
        return {
            "lat": None if self.lat is None else self.lat.tolist(),
            "lon": None if self.lon is None else self.lon.tolist(),
            "sigma": None if self.sigma is None else self.sigma.tolist(),
            "sigma_convention": self.sigma_convention,
            "lat_units": self.lat_units,
            "lon_units": self.lon_units,
            "sigma_units": self.sigma_units,
        }


class ForcingDataset:
    """Immutable canonical steady-forcing view (fields + separate metadata)."""

    def __init__(self, fields, units, coordinates, provenance=None, warnings=(),
                 *, units_status=None, layout="classic", case=1, case_count=1,
                 sigma_convention=None, geometry_only=False, source_kind=None,
                 meta=None):
        if not isinstance(fields, Mapping):
            raise TypeError("fields must be a mapping")
        unknown = set(fields) - set(FIELD_ORDER)
        if unknown:
            _fail("E_FIELD_UNKNOWN", f"unknown canonical field(s) {sorted(unknown, key=str)}")
        clean = {}
        for key in FIELD_ORDER:
            if key not in fields:
                if key == "q":
                    continue
                _fail("E_FIELD_MISSING", f"required field {key!r} is missing", path=f"fields.{key}",
                      field=key)
            arr = _raw_array(fields[key], f"field {key}", field=key)
            with np.errstate(over="ignore", invalid="ignore"):
                arr = np.array(arr, dtype="f4", copy=True)
            if not np.isfinite(arr).all():
                _fail("E_NONFINITE", f"field {key} is outside finite float32 range", field=key)
            arr.flags.writeable = False
            clean[key] = arr
        if clean["p"].ndim == 3 and clean["p"].shape == (1, 64, 128):
            clean["p"] = np.array(clean["p"][0], dtype="f4", copy=True)
            clean["p"].flags.writeable = False
        if clean["p"].shape != (64, 128):
            _fail("E_P_SHAPE", f"canonical p must have shape (64, 128), got {clean['p'].shape}",
                  path="fields.p.shape", field="p")
        for key in ("v", "d", "t", "q"):
            if key in clean and clean[key].shape != (20, 64, 128):
                _fail("E_LEVEL_COUNT" if clean[key].ndim == 3 and clean[key].shape[0] != 20 else "E_SHAPE",
                      f"canonical {key} must have shape (20, 64, 128), got {clean[key].shape}",
                      path=f"fields.{key}.shape", field=key)
        self.fields = MappingProxyType(clean)
        self.units = MappingProxyType({k: (None if units.get(k) is None else str(units.get(k)))
                                       for k in clean})
        if not isinstance(coordinates, ForcingCoordinates):
            raise TypeError("coordinates must be ForcingCoordinates")
        self.coordinates = coordinates
        self.provenance = dict(provenance or {})
        self.warnings = tuple(str(w) for w in warnings)
        if units_status is None:
            units_status = ("declared" if all(self.units[k] is not None for k in clean)
                            else "undeclared")
        self.units_status = units_status
        self.layout = layout
        self.case = int(case)
        self.case_count = int(case_count)
        self.sigma_convention = sigma_convention if sigma_convention is not None else coordinates.sigma_convention
        self.geometry_only = bool(geometry_only)
        self.source_kind = source_kind
        self._meta = dict(meta or {})
        self.validate_canonical()

    def validate_canonical(self, *, for_write=False):
        """Enforce canonical invariant at construction and serialization."""
        if self.layout not in LAYOUTS:
            _fail("E_USAGE", f"unknown layout {self.layout!r}", path="layout")
        for key, arr in self.fields.items():
            shape = (64, 128) if key == "p" else (20, 64, 128)
            if arr.shape != shape:
                _fail("E_SHAPE", f"field {key} must have shape {shape}", field=key)
            if not np.isfinite(arr).all():
                _fail("E_NONFINITE", f"field {key} contains non-finite values", field=key)
            unit = self.units.get(key)
            if unit is None:
                if for_write or self.units_status == "declared":
                    _fail("E_UNITS_MISSING", f"field {key} has no units", field=key)
            elif unit != CANONICAL_UNITS[key]:
                _fail("E_UNITS_INCOMPATIBLE", f"field {key} must use {CANONICAL_UNITS[key]}", field=key)
        coords = self.coordinates
        if coords.lat_units != "degrees_north" or coords.lon_units != "degrees_east":
            _fail("E_COORD_UNITS", "canonical latitude/longitude units must be degrees_north/degrees_east")
        for name, expected in (("lat", TARGET_LAT), ("lon", TARGET_LON)):
            actual = getattr(coords, name)
            if actual is None or actual.shape != expected.shape or not np.allclose(
                    actual, expected, atol=GRID_MATCH_TOLERANCE, rtol=0):
                _fail("E_COORD_ORDER", f"canonical {name} must match the T42 grid", path=f"coordinates.{name}")
        convention = self.sigma_convention
        if convention is None:
            if for_write:
                _fail("E_SIGMA_CONVENTION_MISMATCH", "sigma convention is undeclared")
            if coords.sigma is not None:
                _fail("E_SIGMA_CONVENTION_MISMATCH", "sigma values require a convention")
        else:
            if convention not in SIGMA_CONVENTIONS or coords.sigma_convention != convention:
                _fail("E_SIGMA_CONVENTION_MISMATCH", "inconsistent sigma convention")
            if coords.sigma_units != "1":
                _fail("E_SIGMA_CONVENTION_MISMATCH", "sigma must be dimensionless")
            expected = SIGMA_CONVENTIONS[convention][0]
            if coords.sigma is None or coords.sigma.shape != expected.shape or not np.allclose(
                    coords.sigma, expected, atol=SIGMA_TOLERANCE, rtol=0):
                _fail("E_SIGMA_CONVENTION_MISMATCH", "sigma does not match declared convention")

    @property
    def warnings_list(self):
        return list(self.warnings)

    def to_grd_fields(self, *, layout="classic"):
        if layout not in LAYOUTS:
            _fail("E_USAGE", f"unknown layout {layout!r}; expected one of {sorted(LAYOUTS)}")
        if "q" in self.fields and layout == "classic":
            _fail("E_Q_GRD_REQUIRES_LAYOUT",
                  "q is present but GRD layout 'classic' excludes q; pass layout='classic_q' explicitly",
                  path="layout")
        if "q" not in self.fields and layout == "classic_q":
            _fail("E_SHAPE", "layout 'classic_q' requires a q field", path="layout")
        out = {}
        for key in LAYOUTS[layout]:
            arr = self.fields[key]
            if key == "p":
                out[key] = np.array(arr[None, :, :], dtype="f4", copy=True)
            else:
                out[key] = np.array(arr, dtype="f4", copy=True)
        return out

    def to_dataset(self, *, decode_cf=False):
        xr = _get_xarray()
        if xr is None:
            _fail("E_UNSUPPORTED_FEATURE",
                  "xarray is not installed; install the optional analysis dependency to use to_dataset()")
        coords = {}
        if self.coordinates.sigma is not None:
            coords["sigma"] = xr.DataArray(
                np.asarray(self.coordinates.sigma, "f8"), dims=("sigma",),
                attrs={"units": "1", "standard_name": "sigma", "axis": "Z"})
        coords["lat"] = xr.DataArray(
            np.asarray(self.coordinates.lat, "f8"), dims=("lat",),
            attrs={"units": "degrees_north", "standard_name": "latitude", "axis": "Y"})
        coords["lon"] = xr.DataArray(
            np.asarray(self.coordinates.lon, "f8"), dims=("lon",),
            attrs={"units": "degrees_east", "standard_name": "longitude", "axis": "X"})
        data_vars = {}
        for key in FIELD_ORDER:
            if key not in self.fields:
                continue
            arr = np.array(self.fields[key], dtype="f4", copy=True)
            unit = self.units.get(key)
            attrs = {"long_name": ROLES[key]}
            if unit is not None:
                attrs["units"] = unit
            if key == "p":
                data_vars[key] = xr.DataArray(arr, dims=("lat", "lon"), attrs=attrs)
            else:
                data_vars[key] = xr.DataArray(arr, dims=("sigma", "lat", "lon"), attrs=attrs)
        attrs = {}
        if self.sigma_convention:
            attrs["sigma_convention"] = self.sigma_convention
        return xr.Dataset(data_vars, coords=coords, attrs=attrs)
