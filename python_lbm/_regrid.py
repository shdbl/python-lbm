"""xarray/NumPy grid checks and bilinear regridding to the WK T42 Gaussian grid.

Input coordinates and data units must be declared.  Latitude and longitude
labels are validated (unique, strictly monotonic, in range) and normalised to
the target grid: 64 Gaussian latitudes north to south and 128 longitudes on
0..360 (endpoint excluded).  Resampling is bilinear in latitude/longitude
degrees, periodic in longitude for global grids, and never extrapolates or
uses conservative weights.  Missing values are rejected, not filled.
"""
import re
import numpy as np
from .spectral import gauss64

TARGET_LAT = np.degrees(np.arcsin(gauss64()[0][::-1]))
TARGET_LON = np.arange(128, dtype="f8") * 360.0 / 128.0
TARGET_SHAPE = (64, 128)
GRID_MATCH_TOLERANCE = 1e-3  # degrees; absorbs rounded labels such as frc.nc
METHOD = "bilinear"

xr = None


def _get_xarray():
    global xr
    if xr is None:
        try:
            import xarray as _xr
            xr = _xr
        except ImportError:  # The NumPy paths remain usable without xarray.
            xr = None
    return xr


class GridError(ValueError):
    """Invalid coordinates, units, coverage, dimension or non-finite data."""


_LAT_UNITS = {
    "degrees_north": "degrees_north", "degree_north": "degrees_north",
    "degreesnorth": "degrees_north", "degreenorth": "degrees_north",
    "degrees_n": "degrees_north", "degree_n": "degrees_north",
    "degreesn": "degrees_north", "degreen": "degrees_north",
    "deg_n": "degrees_north", "degn": "degrees_north",
}
_LON_UNITS = {
    "degrees_east": "degrees_east", "degree_east": "degrees_east",
    "degreeseast": "degrees_east", "degreeeast": "degrees_east",
    "degrees_e": "degrees_east", "degree_e": "degrees_east",
    "degreese": "degrees_east", "degreee": "degrees_east",
    "deg_e": "degrees_east", "dege": "degrees_east",
}
# Canonical data units and accepted spellings.  Dictates what is accepted,
# never converts values: unit conversion is only the caller's responsibility.
_DATA_UNITS = {
    "k": "K",
    "k/day": "K/day", "kday-1": "K/day", "kday^-1": "K/day",
    "kd-1": "K/day", "kd^-1": "K/day", "k/d": "K/day",
    "k/s": "K/s", "ks-1": "K/s", "ks^-1": "K/s",
    "ms-1": "m s-1", "ms^-1": "m s-1", "m/s": "m s-1",
    "m2s-2": "m2 s-2", "m^2s^-2": "m2 s-2", "m^2s-2": "m2 s-2",
    "m2s^-2": "m2 s-2", "m2/s2": "m2 s-2", "m^2/s^2": "m2 s-2",
    "kgkg-1": "kg kg-1", "kgkg^-1": "kg kg-1", "kg/kg": "kg kg-1",
    "pa": "Pa",
    "m": "m",
}
KNOWN_DATA_UNITS = tuple(dict.fromkeys(_DATA_UNITS.values()))


def target_grid():
    """Provenance record of the canonical WK T42 Gaussian target grid."""
    return {
        "grid": "T42 Gaussian",
        "shape": list(TARGET_SHAPE),
        "lat": {"units": "degrees_north", "order": "north_to_south",
                "direction": "descending", "values": TARGET_LAT.tolist()},
        "lon": {"units": "degrees_east", "convention": "0..360",
                "order": "ascending", "values": TARGET_LON.tolist()},
    }


def _data_units(value, context, *, required=False):
    if value is None:
        if required:
            raise GridError(
                f"{context}: data units must be declared (attribute units or "
                "explicit units=); no unit is assumed")
        return None
    if not isinstance(value, str) or not value.strip():
        raise GridError(f"{context}: invalid data units {value!r}")
    key = re.sub(r"\s+", "", value.strip().lower()).replace("**", "^")
    if key not in _DATA_UNITS:
        raise GridError(
            f"{context}: unsupported data units {value!r}; known units are "
            f"{', '.join(KNOWN_DATA_UNITS)}; no unit conversion is applied")
    return _DATA_UNITS[key]


def _coordinate_units(value, axis, context):
    if not isinstance(value, str) or not value.strip():
        raise GridError(f"{context}: invalid latitude/longitude coordinate units {value!r}")
    key = re.sub(r"\s+", "", value.strip().lower())
    table = _LAT_UNITS if axis == "lat" else _LON_UNITS
    if key not in table:
        name = "degrees_north" if axis == "lat" else "degrees_east"
        raise GridError(
            f"{context}: coordinate units {value!r} are not {name}; "
            "no coordinate unit is assumed")
    return table[key]


def _merge_units(attr, declared, resolver, context, **kwargs):
    from_attr = resolver(attr, context, **kwargs) if attr is not None else None
    from_arg = resolver(declared, context, **kwargs) if declared is not None else None
    if from_attr is not None and from_arg is not None and from_attr != from_arg:
        raise GridError(
            f"{context}: declared units {declared!r} conflict with attribute units {attr!r}")
    return from_arg if from_arg is not None else from_attr, attr, declared


def _coord_units(attr, declared, axis, context):
    def resolve(value, ctx):
        return _coordinate_units(value, axis, ctx)
    if attr is None and declared is None:
        name = "degrees_north" if axis == "lat" else "degrees_east"
        raise GridError(
            f"{context}: coordinate units must be declared as {name} "
            "(coordinate attribute units or explicit lat_units/lon_units=)")
    return _merge_units(attr, declared, resolve, context)


def _is_dataarray(value):
    mod = _get_xarray()
    return mod is not None and isinstance(value, mod.DataArray)


def _spatial_dims(da, lat_dim, lon_dim):
    dims = tuple(da.dims)
    if lat_dim is not None or lon_dim is not None:
        if lat_dim is None or lon_dim is None:
            raise GridError("provide both lat_dim and lon_dim, or neither")
        if lat_dim not in dims or lon_dim not in dims or lat_dim == lon_dim:
            raise GridError(
                f"lat_dim={lat_dim!r} and lon_dim={lon_dim!r} must name two "
                f"distinct dimensions among {list(dims)}")
        return lat_dim, lon_dim

    def candidates(role):
        names = {"lat", "latitude"} if role == "lat" else {"lon", "longitude"}
        found = [d for d in dims if str(d).lower() in names]
        if found:
            return found
        std_name = "latitude" if role == "lat" else "longitude"
        axis = "Y" if role == "lat" else "X"
        for dim in dims:
            if dim in da.coords:
                attrs = da.coords[dim].attrs
                if (str(attrs.get("standard_name", "")).lower() == std_name
                        or str(attrs.get("axis", "")).upper() == axis):
                    found.append(dim)
        return found

    lats, lons = candidates("lat"), candidates("lon")
    if len(lats) != 1 or len(lons) != 1 or lats[0] == lons[0]:
        raise GridError(
            f"cannot identify unique latitude/longitude dimensions in {list(dims)}; "
            "use CF dimension names (lat/latitude, lon/longitude) or pass lat_dim/lon_dim")
    return lats[0], lons[0]


def _validate_values(values, context):
    if np.ma.isMaskedArray(values) and np.ma.is_masked(values):
        raise GridError(f"{context}: data contain masked/missing values; missing values are not filled")
    arr = np.asarray(values)
    if arr.dtype.kind not in "fiu":
        raise GridError(f"{context}: data must be real numeric, got dtype {arr.dtype}")
    if not np.isfinite(arr).all():
        raise GridError(f"{context}: data contain NaN or infinite values; missing values are not filled")
    return arr


def _validate_lat(values, context):
    lat = np.asarray(values)
    if lat.ndim != 1 or lat.dtype.kind not in "fiu" or lat.size < 2:
        raise GridError(f"{context}: latitude coordinates must be a 1D numeric vector of at least 2 points")
    lat = lat.astype("f8")
    if not np.isfinite(lat).all():
        raise GridError(f"{context}: latitude coordinates contain NaN or infinite values")
    if np.any(lat < -90.0) or np.any(lat > 90.0):
        raise GridError(f"{context}: latitude coordinates must lie in [-90, 90] degrees")
    diff = np.diff(lat)
    if np.any(diff == 0):
        raise GridError(f"{context}: duplicate latitude coordinates are not allowed")
    if not (np.all(diff > 0) or np.all(diff < 0)):
        raise GridError(
            f"{context}: latitude coordinates must be strictly monotonic; "
            "non-monotonic latitude is not silently reordered")
    order = "ascending" if diff[0] > 0 else "descending"
    direction = "south_to_north" if order == "ascending" else "north_to_south"
    return lat, order, direction


def _validate_lon(values, context):
    lon = np.asarray(values)
    if lon.ndim != 1 or lon.dtype.kind not in "fiu" or lon.size < 2:
        raise GridError(f"{context}: longitude coordinates must be a 1D numeric vector of at least 2 points")
    lon = lon.astype("f8")
    if not np.isfinite(lon).all():
        raise GridError(f"{context}: longitude coordinates contain NaN or infinite values")
    if np.any(lon < -180.0) or np.any(lon > 360.0):
        raise GridError(
            f"{context}: longitude coordinates must lie in [-180, 360] degrees; "
            "supported conventions are 0..360 and -180..180")
    has_negative = bool(np.any(lon < 0))
    has_over_180 = bool(np.any(lon > 180))
    if has_negative and has_over_180:
        raise GridError(
            f"{context}: longitude coordinates mix the -180..180 and 0..360 conventions")
    convention = "-180..180" if has_negative else "0..360"
    diff = np.diff(lon)
    if np.any(diff == 0):
        raise GridError(f"{context}: duplicate longitude coordinates are not allowed")
    if not (np.all(diff > 0) or np.all(diff < 0)):
        raise GridError(
            f"{context}: longitude coordinates must be strictly monotonic; "
            "non-monotonic longitude is not silently reordered")
    order = "ascending" if diff[0] > 0 else "descending"
    direction = "west_to_east" if order == "ascending" else "east_to_west"
    normalized = np.mod(lon, 360.0)
    # np.mod(-180, 360) is 180; a grid containing both -180 and 180 would
    # describe the same meridian twice.
    sorted_lon = np.sort(normalized)
    if np.any(np.diff(sorted_lon) <= 0):
        raise GridError(
            f"{context}: duplicate longitude coordinates after conversion to 0..360")
    step = float(np.median(np.diff(sorted_lon)))
    coverage = float(sorted_lon[-1] - sorted_lon[0] + step)
    periodic = bool(np.isclose(coverage, 360.0, rtol=0.0, atol=1e-3))
    return lon, normalized, convention, order, direction, periodic, coverage


def _axis_weights(source, target, *, periodic, name):
    """Bracketing indices and fractions for 1D linear interpolation."""
    source = np.asarray(source, "f8")
    target = np.asarray(target, "f8")
    n = source.size
    if periodic:
        extended = np.concatenate([source, [source[0] + 360.0]])
        query = source[0] + np.mod(target - source[0], 360.0)
        index = np.searchsorted(extended, query, side="right") - 1
        index = np.clip(index, 0, n - 1)
        fraction = (query - extended[index]) / (extended[index + 1] - extended[index])
    else:
        extended = source
        tolerance = 1e-9
        if target.min() < source[0] - tolerance or target.max() > source[-1] + tolerance:
            raise GridError(
                f"target {name} range [{target.min():.6g}, {target.max():.6g}] "
                f"lies outside source range [{source[0]:.6g}, {source[-1]:.6g}]; "
                "no extrapolation is performed")
        query = np.clip(target, source[0], source[-1])
        index = np.searchsorted(extended, query, side="right") - 1
        index = np.clip(index, 0, n - 2)
        fraction = (query - extended[index]) / (extended[index + 1] - extended[index])
    return index, fraction


def _bilinear(data, lat_index, lat_fraction, lon_index, lon_fraction, *, periodic):
    """Bilinear interpolation for data shaped (..., lat, lon)."""
    if periodic:
        data_x = np.concatenate([data, data[..., :1]], axis=-1)
    else:
        data_x = data
    iy, fy = lat_index, lat_fraction
    ix, fx = lon_index, lon_fraction
    row0, row1 = iy[:, None], (iy + 1)[:, None]
    col0, col1 = ix[None, :], (ix + 1)[None, :]
    f00 = data_x[..., row0, col0]
    f01 = data_x[..., row0, col1]
    f10 = data_x[..., row1, col0]
    f11 = data_x[..., row1, col1]
    wy0, wy1 = (1.0 - fy)[:, None], fy[:, None]
    wx0, wx1 = (1.0 - fx)[None, :], fx[None, :]
    return (wy0 * wx0 * f00 + wy0 * wx1 * f01
            + wy1 * wx0 * f10 + wy1 * wx1 * f11).astype("f8", copy=False)


def _check_expected(data_units, expected_units, context):
    if expected_units is None:
        return
    expected = _data_units(expected_units, context)
    if data_units is None:
        raise GridError(
            f"{context}: expected data units {expected!r}, but data units must be "
            "declared (attribute units or explicit units=); no unit is assumed")
    if data_units != expected:
        raise GridError(
            f"{context}: data units {data_units!r} do not match expected {expected!r}; "
            "no unit conversion is applied")


def regrid(source, *, name=None, lat=None, lon=None, lat_dim=None, lon_dim=None,
           lat_units=None, lon_units=None, units=None, expected_units=None,
           assume_target=False, metadata=None):
    """Validate a field and bilinearly regrid it to the WK T42 Gaussian grid.

    ``source`` is an xarray.DataArray or a NumPy array.

    * DataArray: latitude/longitude dimension coordinates and units come from
      the DataArray.  Coordinate dimensions must be 1D dimension coordinates.
    * NumPy with ``lat``/``lon``: the last two axes are (lat, lon); explicit
      ``lat_units``/``lon_units`` are required.
    * NumPy without coordinates: ``assume_target=True`` must be passed and the
      last two axes must already be the 64x128 T42 Gaussian target grid.

    Extra leading dimensions (for example a pressure level) are preserved
    ahead of the target lat/lon axes.  Data units are recorded but never
    inferred or converted; when ``expected_units`` is given, a declared unit
    must match it.  Missing/NaN/inf values and out-of-domain targets are
    rejected.  Returns ``(values_float64, provenance)``.
    """
    context = f"field {name!r}" if name else "field"
    if metadata is not None and not isinstance(metadata, dict):
        raise GridError(f"{context}: metadata must be a mapping or None")
    mod = _get_xarray()
    if mod is not None and isinstance(source, mod.Dataset):
        raise GridError(
            f"{context}: pass one DataArray variable (for example ds['var']), not a Dataset")

    coordinates_provided = True
    data_units_attr = None
    data_units_declared = units
    if _is_dataarray(source):
        if lat is not None or lon is not None:
            raise GridError(
                f"{context}: latitude/longitude coordinates come from the DataArray; "
                "do not pass lat=/lon=")
        if assume_target:
            raise GridError(f"{context}: assume_target is only for coordinate-free NumPy arrays")
        kind = "xarray.DataArray"
        da = source
        lat_dim, lon_dim = _spatial_dims(da, lat_dim, lon_dim)
        for dim, axis in ((lat_dim, "lat"), (lon_dim, "lon")):
            if dim not in da.coords:
                raise GridError(f"{context}: missing coordinate for dimension {dim!r}")
            coord = da.coords[dim]
            if coord.dims != (dim,):
                raise GridError(
                    f"{context}: coordinate {dim!r} must be a 1D dimension coordinate")
        lat_coord, lon_coord = da.coords[lat_dim], da.coords[lon_dim]
        lat_raw = np.asarray(lat_coord.values)
        lon_raw = np.asarray(lon_coord.values)
        lat_units_c, lat_units_attr, lat_units_declared = _coord_units(
            lat_coord.attrs.get("units"), lat_units, "lat", f"{context} latitude")
        lon_units_c, lon_units_attr, lon_units_declared = _coord_units(
            lon_coord.attrs.get("units"), lon_units, "lon", f"{context} longitude")
        data_units_attr = da.attrs.get("units")
        data_units_c, _, _ = _merge_units(
            data_units_attr, units, _data_units, f"{context} data")
        values = da.values
        dims = tuple(da.dims)
        source_shape = tuple(int(x) for x in np.shape(values))
        source_dtype = str(np.asarray(values).dtype)
    else:
        if assume_target:
            if lat is not None or lon is not None:
                raise GridError(
                    f"{context}: assume_target cannot be combined with explicit lat/lon coordinates")
            coordinates_provided = False
            kind = "numpy.ndarray"
            arr = _validate_values(source, context)
            if arr.ndim < 2 or arr.shape[-2:] != TARGET_SHAPE:
                raise GridError(
                    f"{context}: assume_target=True requires last two axes of shape "
                    f"{TARGET_SHAPE}, got {arr.shape}")
            data_units_c, _, _ = _merge_units(
                None, units, _data_units, f"{context} data")
            _check_expected(data_units_c, expected_units, context)
            out = np.asarray(arr, dtype="f8")
            dims = tuple(f"dim{i}" for i in range(out.ndim - 2)) + ("lat", "lon")
            source_dims = list(dims)
            prov = {
                "name": name,
                "method": METHOD,
                "operation": "assumed_target_no_interpolation",
                "interpolated": False,
                "grid_match": True,
                "conservative": False,
                "extrapolation": False,
                "assumed_target_grid": True,
                "coordinates_provided": False,
                "source": {
                    "kind": kind, "dims": source_dims,
                    "shape": [int(x) for x in arr.shape], "dtype": str(arr.dtype),
                    "lat": {"dim": "lat", "values": TARGET_LAT.tolist(),
                            "units": "degrees_north", "order": "descending",
                            "direction": "north_to_south", "size": int(TARGET_LAT.size),
                            "assumed": True},
                    "lon": {"dim": "lon", "values": TARGET_LON.tolist(),
                            "units": "degrees_east", "convention": "0..360",
                            "order": "ascending", "direction": "west_to_east",
                            "size": int(TARGET_LON.size), "periodic": True,
                            "assumed": True},
                    "units": data_units_c, "units_raw": None,
                    "units_source": "declared" if data_units_c is not None else "absent",
                    "physical_units_declared": data_units_c is not None,
                    "missing": "none (finite required)",
                },
                "target": target_grid(),
                "units": {"source": data_units_c, "output": data_units_c,
                          "conversion": "none"},
                "normalization": ["no coordinate checks: array explicitly declared as target grid"],
                "output": {"shape": [int(x) for x in out.shape], "dtype": "float64",
                           "dims": ["lat", "lon"] if out.ndim == 2 else
                                   [f"dim{i}" for i in range(out.ndim - 2)] + ["lat", "lon"]},
                "user_metadata": metadata,
            }
            if data_units_c is None:
                prov["notes"] = ["data units were not declared; result is for geometric checks only"]
            return out, prov

        if lat is None or lon is None:
            raise GridError(
                f"{context}: NumPy input needs lat= and lon= coordinates, or "
                "assume_target=True when the array is already on the T42 Gaussian grid")
        kind = "numpy.ndarray"
        arr = _validate_values(source, context)
        if lat_units is None or lon_units is None:
            raise GridError(
                f"{context}: NumPy coordinate arrays require explicit lat_units and lon_units")
        lat_units_c, lat_units_attr, lat_units_declared = _coord_units(
            None, lat_units, "lat", f"{context} latitude")
        lon_units_c, lon_units_attr, lon_units_declared = _coord_units(
            None, lon_units, "lon", f"{context} longitude")
        data_units_c, _, _ = _merge_units(
            None, units, _data_units, f"{context} data")
        lat_raw = np.asarray(lat)
        lon_raw = np.asarray(lon)
        if lat_raw.ndim != 1 or lon_raw.ndim != 1:
            raise GridError(f"{context}: lat and lon must be 1D vectors")
        if arr.ndim < 2 or arr.shape[-2:] != (lat_raw.size, lon_raw.size):
            raise GridError(
                f"{context}: NumPy field must have shape (..., {lat_raw.size}, "
                f"{lon_raw.size}) with latitude then longitude as the last two axes; "
                f"got {arr.shape}")
        values = arr
        dims = tuple(f"dim{i}" for i in range(arr.ndim - 2)) + ("lat", "lon")
        lat_dim, lon_dim = "lat", "lon"
        source_shape = tuple(int(x) for x in arr.shape)
        source_dtype = str(arr.dtype)

    data_units_c, _, _ = _merge_units(
        data_units_attr, data_units_declared, _data_units, f"{context} data")
    _check_expected(data_units_c, expected_units, context)
    values = _validate_values(values, context)
    lat, lat_order, lat_direction = _validate_lat(lat_raw, context)
    (lon, lon_norm, lon_convention, lon_order, lon_direction,
     lon_periodic, lon_coverage) = _validate_lon(lon_raw, context)

    lat_axis = dims.index(lat_dim)
    lon_axis = dims.index(lon_dim)
    if values.ndim != len(dims):
        raise GridError(
            f"{context}: data dimensions {values.shape} do not match coordinate dimensions {list(dims)}")
    if values.shape[lat_axis] != lat.size or values.shape[lon_axis] != lon.size:
        raise GridError(
            f"{context}: data shape {values.shape} does not match latitude/longitude "
            f"sizes {lat.size}/{lon.size}")
    extra_axes = [i for i in range(values.ndim) if i not in (lat_axis, lon_axis)]
    transpose = extra_axes + [lat_axis, lon_axis]
    data = np.transpose(values, transpose)
    extra_dims = [str(dims[i]) for i in extra_axes]
    output_dims = extra_dims + ["lat", "lon"]

    # Internal values are ordered south-to-north/ascending for interpolation;
    # explicit label values determine every reordering (never an assumed flip).
    lat_order_idx = np.argsort(lat, kind="stable")
    lat_asc = lat[lat_order_idx]
    lon_order_idx = np.argsort(lon_norm, kind="stable")
    lon_sorted = lon_norm[lon_order_idx]
    data = data[..., lat_order_idx, :][..., :, lon_order_idx]

    normalization = []
    if lon_convention == "-180..180":
        normalization.append("longitude convention -180..180 -> 0..360")
    if lon_order == "descending" or not np.array_equal(lon_order_idx, np.arange(lon.size)):
        normalization.append(f"longitude order {lon_order} -> ascending 0..360 for interpolation")
    if lat_order == "ascending":
        normalization.append("latitude order ascending -> reordered north_to_south for output")
    elif not np.array_equal(lat_order_idx, np.arange(lat.size)):
        normalization.append("latitude order descending -> south_to_north lookup; output north_to_south")
    normalization.append("latitude output north_to_south; longitude output 0..360 ascending")

    lat_ns = lat_asc[::-1]
    lat_match = (lat_ns.size == TARGET_LAT.size
                 and np.allclose(lat_ns, TARGET_LAT, rtol=0.0, atol=GRID_MATCH_TOLERANCE))
    lon_match = (lon_sorted.size == TARGET_LON.size
                 and np.allclose(lon_sorted, TARGET_LON, rtol=0.0, atol=GRID_MATCH_TOLERANCE))
    grid_match = lat_match and lon_match
    lat_max_diff = (float(np.max(np.abs(lat_ns - TARGET_LAT)))
                    if lat_ns.size == TARGET_LAT.size else None)
    lon_max_diff = (float(np.max(np.abs(lon_sorted - TARGET_LON)))
                    if lon_sorted.size == TARGET_LON.size else None)

    if grid_match:
        out = np.asarray(data[..., ::-1, :], dtype="f8")
        operation = "grid_match_no_interpolation"
        interpolated = False
    else:
        lat_index, lat_fraction = _axis_weights(
            lat_asc, TARGET_LAT, periodic=False, name="latitude")
        lon_index, lon_fraction = _axis_weights(
            lon_sorted, TARGET_LON, periodic=lon_periodic, name="longitude")
        out = _bilinear(data, lat_index, lat_fraction, lon_index, lon_fraction,
                        periodic=lon_periodic)
        operation = "bilinear_interpolation"
        interpolated = True

    units_source = ("attribute" if data_units_attr is not None else
                    "declared" if data_units_declared is not None else "absent")
    source_record = {
        "kind": kind,
        "dims": [str(d) for d in dims],
        "shape": list(source_shape),
        "dtype": source_dtype,
        "lat": {"dim": str(lat_dim), "values": lat_raw.tolist(),
                "units": lat_units_c, "units_raw": lat_units_attr,
                "order": lat_order, "direction": lat_direction,
                "size": int(lat.size), "min": float(lat.min()), "max": float(lat.max())},
        "lon": {"dim": str(lon_dim), "values": lon_raw.tolist(),
                "units": lon_units_c, "units_raw": lon_units_attr,
                "convention": lon_convention, "order": lon_order,
                "direction": lon_direction, "size": int(lon.size),
                "min": float(lon.min()), "max": float(lon.max()),
                "periodic": lon_periodic, "coverage_degrees": lon_coverage},
        "units": data_units_c,
        "units_raw": data_units_attr if data_units_attr is not None else data_units_declared,
        "units_source": units_source,
        "physical_units_declared": data_units_c is not None,
        "missing": "none (finite required)",
    }
    prov = {
        "name": name,
        "method": METHOD,
        "operation": operation,
        "interpolated": interpolated,
        "grid_match": grid_match,
        "conservative": False,
        "extrapolation": False,
        "assumed_target_grid": False,
        "coordinates_provided": coordinates_provided,
        "source": source_record,
        "target": target_grid(),
        "units": {"source": data_units_c, "output": data_units_c,
                  "conversion": "none"},
        "normalization": normalization,
        "grid_match_tolerance_degrees": GRID_MATCH_TOLERANCE,
        "coordinate_max_abs_difference": {"lat": lat_max_diff, "lon": lon_max_diff},
        "output": {"shape": [int(x) for x in out.shape], "dtype": "float64",
                   "dims": output_dims},
        "user_metadata": metadata,
    }
    if data_units_c is None:
        prov["notes"] = ["data units were not declared; result is for geometric checks only"]
    return out, prov
