"""Convert a stationary pressure-level regression heating field to CLASSIC SIG20.

Input tendency and horizontal grid conventions follow forcing_v1. Vertical
interpolation uses linear weights in log pressure in each target-grid column.
This is separate from make_basic.p2s, whose extrapolation semantics differ.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from ._forcing.common import TIME_NAMES, ForcingError, _fail, _raw_array
from ._forcing.readers import (_check_coord_metadata, _check_fill_mask, _check_scale,
                               _xarray_coord_map_from)
from ._forcing.units import _convert_unit, _strict_unit, _coord_unit
from ._forcing.normalization import _map_grid_error, _is_target_grid
from ._regrid import TARGET_LAT, TARGET_LON, GridError, _spatial_dims, _get_xarray, regrid as horizontal_regrid
from .forcing_v1 import CANONICAL_UNITS, normalize_forcing, write_forcing_grd
from .make_basic import SIG20
from .manifest import sha256_file
from ._forcing.diagnostics import _target_area_weights

__all__ = ["pressure_heating", "convert_pressure_heating"]


def _sha256(values):
    values = np.ascontiguousarray(values, dtype="<f8")
    digest = hashlib.sha256(str(values.shape).encode("ascii"))
    digest.update(values.tobytes())
    return digest.hexdigest()


def _unit_factor(raw, *, kind, policy):
    if raw is None:
        _fail("E_UNITS_MISSING", f"{kind} units must be declared", field=kind)
    key = str(raw).strip().lower()
    if kind in ("pressure", "surface_pressure"):
        if kind == "pressure" and key in ("m", "meter", "metre", "m2 s-2", "m^2/s^2"):
            _fail("E_VERTICAL_UNSUPPORTED", "height/geopotential coordinates are unsupported")
        if key in ("hpa", "hectopascal", "hectopascals"):
            return 1.
        if key in ("pa", "pascal", "pascals", "mb", "mbar") and policy == "convert":
            return .01 if key in ("pa", "pascal", "pascals") else 1.
        _fail("E_UNITS_INCOMPATIBLE", f"{kind} requires hPa or explicit Pa/mb conversion", field=kind)
    if kind == "terrain":
        if key in ("m", "meter", "metre", "meters", "metres"):
            return 1.
        _fail("E_UNITS_INCOMPATIBLE", "terrain requires height in metres", field=kind)
    raise ValueError(kind)


def _declared_unit(attr, explicit, kind, policy):
    if attr is not None and explicit is not None:
        if kind == "heating":
            if policy == "strict":
                same = _strict_unit("t", attr) == _strict_unit("t", explicit)
            else:
                same = _convert_unit("t", attr)[2] == _convert_unit("t", explicit)[2]
        else:
            same = _unit_factor(attr, kind=kind, policy=policy) == _unit_factor(
                explicit, kind=kind, policy=policy)
        if not same:
            _fail("E_UNITS_INCOMPATIBLE", f"{kind} declared units conflict with source units", field=kind)
    return explicit if explicit is not None else attr


def _array_and_grid(source, *, kind, lat, lon, lat_units, lon_units,
                    assume_target, units, policy, pressure_levels=None, pressure_units=None):
    """Extract a labeled DataArray or explicitly ordered ndarray."""
    xr = _get_xarray()
    attrs = {}
    if xr is not None and isinstance(source, xr.DataArray):
        for dim in source.dims:
            if str(dim).lower() in TIME_NAMES:
                _fail("E_TIME_UNSUPPORTED",
                      f"time dimension/coordinate {dim!r} is not supported; inputs must already be "
                      "static (no time selection/averaging is performed)", path="dimensions")
        _xarray_coord_map_from(source, xr)  # rejects time, even scalar coordinates
        attrs = dict(source.attrs)
        try:
            y, x = _spatial_dims(source, None, None)
        except GridError as exc:
            _map_grid_error(exc, kind)
        other = [d for d in source.dims if d not in (y, x)]
        if lat is not None or lon is not None or assume_target:
            _fail("E_USAGE", f"{kind} DataArray supplies its own horizontal coordinates", field=kind)
        if y not in source.coords or x not in source.coords:
            _fail("E_DIM_UNKNOWN", f"{kind} requires dimension coordinates", field=kind)
        yc, xc = source.coords[y], source.coords[x]
        if yc.dims != (y,) or xc.dims != (x,):
            _fail("E_DIM_UNKNOWN", "latitude and longitude must be one-dimensional")
        lat, lon = yc.values, xc.values
        lat_units = _coord_unit(yc.attrs.get("units"), lat_units, "lat")
        lon_units = _coord_unit(xc.attrs.get("units"), lon_units, "lon")
        if kind == "heating":
            if len(other) != 1 or other[0] not in source.coords:
                _fail("E_VERTICAL_UNSUPPORTED", "heating requires exactly one pressure dimension")
            level = source.coords[other[0]]
            role = str(level.attrs.get("standard_name", "")).lower()
            if role in ("height", "altitude", "geopotential_height") or other[0].lower() in ("height", "altitude"):
                _fail("E_VERTICAL_UNSUPPORTED", "height-coordinate forcing is unsupported")
            if level.dims != (other[0],):
                _fail("E_VERTICAL_UNSUPPORTED", "pressure coordinate must have one dimension")
            if pressure_levels is not None and not np.array_equal(pressure_levels, level.values):
                _fail("E_VERTICAL_UNSUPPORTED", "explicit pressure levels differ from labeled coordinate")
            pressure_levels = level.values
            pressure_units = _declared_unit(level.attrs.get("units"), pressure_units, "pressure", policy)
            values = source.transpose(other[0], y, x).values
        else:
            if other:
                _fail("E_SHAPE", f"{kind} must be 2-D", field=kind)
            values = source.transpose(y, x).values
    else:
        values = source
    _check_scale(kind, attrs, kind)
    _check_fill_mask(kind, values, attrs, kind)
    data = _raw_array(values, kind, path=kind, field=kind).astype("f8")
    if data.ndim != (3 if kind == "heating" else 2):
        _fail("E_SHAPE", f"{kind} must be {'3-D' if kind == 'heating' else '2-D'}", field=kind)
    if assume_target:
        if lat is not None or lon is not None or data.shape[-2:] != (64, 128):
            _fail("E_SHAPE", "assume_target requires a coordinate-free 64x128 array")
        lat, lon = TARGET_LAT, TARGET_LON
        lat_units, lon_units = "degrees_north", "degrees_east"
    elif lat is None or lon is None:
        _fail("E_DIM_UNKNOWN", "array inputs require explicit lat/lon or assume_target=True", field=kind)
    else:
        lat_units = _coord_unit(None, lat_units, "lat")
        lon_units = _coord_unit(None, lon_units, "lon")
    if lat is not None:
        _check_coord_metadata("lat", lat, {})
    if lon is not None:
        _check_coord_metadata("lon", lon, {})
    if pressure_levels is not None:
        _check_coord_metadata("pressure", pressure_levels, {})
    lat, lon = np.asarray(lat), np.asarray(lon)
    if lat.ndim != 1 or lon.ndim != 1:
        _fail("E_DIM_UNKNOWN", f"{kind} horizontal coordinates must be one-dimensional")
    units = _declared_unit(attrs.get("units"), units, kind, policy)
    if data.shape[-2:] != (lat.size, lon.size):
        _fail("E_SHAPE", f"{kind} horizontal shape does not match its coordinates", field=kind)
    return data, lat, lon, lat_units, lon_units, units, pressure_levels, pressure_units


def _horizontal(data, lat, lon, lat_units, lon_units, *, kind, regrid):
    if not regrid and not _is_target_grid(lat, lon):
        _fail("E_SHAPE", f"{kind} grid differs from T42; explicitly enable regrid", field=kind)
    try:
        return horizontal_regrid(data, lat=lat, lon=lon, lat_units=lat_units,
                                 lon_units=lon_units, name=kind)
    except GridError as exc:
        _map_grid_error(exc, kind)


def _vertical_log_linear(heating, levels, ps):
    target = SIG20[:, None, None] * ps[None, :, :]
    if np.any(target < levels[-1]) or np.any(target > levels[0]):
        _fail("E_VERTICAL_OUT_OF_RANGE",
              f"target pressure range [{target.min():.6g}, {target.max():.6g}] hPa "
              f"exceeds source [{levels[-1]:.6g}, {levels[0]:.6g}] hPa")
    source_log = np.log(levels[::-1])
    target_log = np.log(target)
    # Select an adjacent interval at an exact endpoint without changing pressure.
    hi = np.clip(np.searchsorted(source_log, target_log, side="right"), 1, len(levels)-1)
    lo = hi - 1
    fraction = (target_log - source_log[lo]) / (source_log[hi] - source_log[lo])
    bottom = np.take_along_axis(heating[::-1], lo, axis=0)
    top = np.take_along_axis(heating[::-1], hi, axis=0)
    return bottom + fraction * (top - bottom), target


def pressure_heating(source, *, surface_pressure=None, terrain=None, ps_source=None, metadata=None,
                     basic_state=None, basic_selection=None,
                     units=None, pressure_levels=None, pressure_units=None, variable=None,
                     ps_units=None, terrain_units=None, lat=None, lon=None,
                     lat_units=None, lon_units=None, assume_target=False,
                     unit_policy="strict", regrid=False, vertical_method="log-linear"):
    """将气压层三维静态温度倾向插值到 CLASSIC ``SIG20`` 层表。

    常规科研试验推荐直接通过 :meth:`python_lbm.LBM.heating` 传入
    ``data=..., vertical="pressure"``（高层接口默认 ``unit_policy="convert"``
    且 ``regrid=True``）。本底层函数适合需要单独检查转换结果或复用强迫文件的场景。

    Parameters
    ----------
    source : xarray.DataArray, str, pathlib.Path, or numpy.ndarray
        气压层三维静态加热场，轴顺序为 ``(pressure, lat, lon)``；
        气压坐标必须为正且从大到小严格递减。
    surface_pressure : array-like or xarray.DataArray, optional
        手动传入地面气压场（与 ``basic_state`` 互斥）。
    terrain : array-like or xarray.DataArray, optional
        地形高度（m）。
    basic_state : str or pathlib.Path, optional
        基本态 Gtool3 文件路径；省略 ``surface_pressure`` 时从中读取地面气压 ``GAPS``。
    basic_selection : dict, optional
        读取基本态时的选择字段（如 ``start_date``、``calendar``）。
    units : str, optional
        加热率单位（如 ``"K s-1"`` 或 ``"K/day"``）；带单位的 ``DataArray`` 可省略。
    pressure_levels : array-like, optional
        无坐标 NumPy 输入对应的气压层数组。
    pressure_units : str, optional
        气压坐标单位（如 ``"hPa"``）。
    variable : str, optional
        ``source`` 为 NetCDF 文件路径时指定变量名。
    ps_units, terrain_units : str, optional
        手动地面气压 / 地形的单位。
    lat, lon : array-like, optional
        无坐标 NumPy 输入的纬度、经度坐标。
    lat_units, lon_units : str, optional
        纬度、经度单位。
    assume_target : bool, default=False
        无坐标输入是否已位于 T42 目标网格。
    unit_policy : {"strict", "convert"}, default="strict"
        单位策略；输入为 ``K/day`` 时需显式设为 ``"convert"``。
    regrid : bool, default=False
        是否允许将非 T42 全球规则网格双线性重网格到 T42。
    vertical_method : {"log-linear"}, default="log-linear"
        垂直插值方法，当前固定为对数气压线性插值（不做外推）。

    Returns
    -------
    ForcingDataset
        插值到 ``classic_sig20`` 上的稳态温度倾向强迫数据集（float64，``K s-1``）。

    Raises
    ------
    ForcingError
        单位不兼容、目标压力超出输入范围或参数组合非法时抛出。
    """
    if vertical_method != "log-linear":
        _fail("E_METHOD_UNSUPPORTED", "pressure_heating supports log-linear vertical interpolation")
    if unit_policy not in ("strict", "convert"):
        _fail("E_USAGE", "unit_policy must be strict or convert")
    background = None
    if surface_pressure is None:
        if basic_state is None:
            _fail("E_USAGE", "provide basic_state or surface_pressure")
        if ps_units is not None:
            _fail("E_USAGE", "ps_units applies only to manually supplied pressure")
        from .basic_selection import read_basic_fields
        path = Path(basic_state)
        surface_pressure = read_basic_fields(path, **(basic_selection or {}))["GAPS"][0]
        ps_units = "hPa"
        ps_source = ps_source or f"background GAPS: {path}"
        background = {"path": str(path.resolve()), "sha256": sha256_file(path),
                      "pressure_sha256": _sha256(surface_pressure),
                      "selection": dict(basic_selection or {})}
    elif basic_state is not None or basic_selection is not None:
        _fail("E_USAGE", "manual surface_pressure conflicts with basic_state/basic_selection")
    if ps_source is None:
        ps_source = "manually supplied surface pressure"
    if not isinstance(ps_source, str) or not ps_source.strip():
        _fail("E_METADATA_MISSING", "ps_source must describe the supplied surface pressure")
    metadata = {} if metadata is None else metadata
    if not isinstance(metadata, dict):
        _fail("E_METADATA_MISSING", "metadata must be a JSON object")
    metadata = dict(metadata)
    metadata.setdefault("sign", "positive_heating")
    if metadata["sign"] not in ("positive_heating", "positive_cooling"):
        _fail("E_METADATA_MISSING", "metadata.sign must be positive_heating or positive_cooling")
    try:
        json.dumps(metadata, allow_nan=False)
    except (TypeError, ValueError) as exc:
        _fail("E_PROVENANCE_INVALID", f"metadata must be finite JSON: {exc}")
    source_file = None
    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.is_file():
            _fail("E_INPUT_NOT_FOUND", f"heating file not found: {path}")
        xr = _get_xarray()
        if xr is None:
            _fail("E_UNSUPPORTED_FEATURE", "xarray is required for NetCDF heating files")
        try:
            with xr.open_dataset(path, decode_cf=False, mask_and_scale=False) as ds:
                if variable is None:
                    if len(ds.data_vars) != 1:
                        _fail("E_USAGE", "specify variable= for a NetCDF heating input "
                              f"with variables {list(ds.data_vars)}")
                    variable = next(iter(ds.data_vars))
                if variable not in ds.data_vars:
                    _fail("E_USAGE", f"heating variable {variable!r} is not a data variable; "
                          f"available variables: {list(ds.data_vars)}")
                source = ds[variable].load()
            source_file = {"path": str(path.resolve()), "sha256": sha256_file(path),
                           "variable": variable, "size": path.stat().st_size}
        except ForcingError:
            raise
        except (OSError, KeyError, ValueError) as exc:
            _fail("E_INPUT_FORMAT", f"cannot open heating variable {variable!r}: {exc}")
    elif variable is not None:
        _fail("E_USAGE", "variable is only used with a NetCDF path")
    settings = dict(lat=lat, lon=lon, lat_units=lat_units, lon_units=lon_units,
                    assume_target=assume_target, policy=unit_policy)
    data, y, x, yu, xu, declared, levels, pu = _array_and_grid(
        source, kind="heating", units=units, pressure_levels=pressure_levels,
        pressure_units=pressure_units, **settings)
    if levels is None or pu is None:
        _fail("E_UNITS_MISSING", "explicit pressure levels and units are required")
    try:
        levels = np.asarray(levels, dtype="f8")
    except (TypeError, ValueError):
        _fail("E_VERTICAL_UNSUPPORTED", "pressure levels must be numeric")
    if levels.ndim != 1 or len(levels) < 2 or len(levels) != data.shape[0]:
        _fail("E_VERTICAL_UNSUPPORTED", "pressure levels must match heating axis 0")
    level_factor = _unit_factor(pu, kind="pressure", policy=unit_policy)
    levels_hpa = levels * level_factor
    if not np.isfinite(levels_hpa).all() or np.any(levels_hpa <= 0) or np.any(np.diff(levels_hpa) >= 0):
        _fail("E_VERTICAL_UNSUPPORTED", "pressure levels must be finite, positive and strictly decreasing")
    if unit_policy == "strict":
        _strict_unit("t", declared)
        heat_factor = 1.
        conversion = {"factor": 1., "source": declared, "target": CANONICAL_UNITS["t"]}
    else:
        _, conversion, heat_factor = _convert_unit("t", declared)
    sign = 1. if metadata["sign"] == "positive_heating" else -1.
    with np.errstate(over="ignore", invalid="ignore"):
        heating = data * (heat_factor * sign)
    if not np.isfinite(heating).all():
        _fail("E_NONFINITE", "converted temperature tendency is non-finite")
    heating_grid, hp = _horizontal(heating, y, x, yu, xu, kind="heating", regrid=regrid)
    inputs = {"heating": {"sha256": _sha256(data), "grid": hp}, "pressure_levels": levels.tolist()}
    if source_file is not None:
        inputs["heating"]["file"] = source_file
    gridded = {}
    for kind, value, unit in (("surface_pressure", surface_pressure, ps_units),
                               ("terrain", terrain, terrain_units)):
        if value is None:
            continue
        # Array auxiliaries share explicit NumPy coordinates or T42 assumption.
        aux_settings = dict(settings, lat=y, lon=x, lat_units=yu, lon_units=xu, assume_target=False)
        xr = _get_xarray()
        if xr is not None and isinstance(value, xr.DataArray):
            aux_settings = dict(settings, lat=None, lon=None, assume_target=False)
        if kind == "surface_pressure" and background is not None:
            aux_settings = dict(settings, lat=None, lon=None, assume_target=True)
        arr, ay, ax, ayu, axu, declared_aux, _, _ = _array_and_grid(
            value, kind=kind, units=unit, **aux_settings)
        factor = _unit_factor(declared_aux, kind=kind, policy=unit_policy)
        if kind == "surface_pressure" and np.any(arr <= 0):
            _fail("E_VERTICAL_UNSUPPORTED", "surface pressure must be positive")
        gridded[kind], gp = _horizontal(arr*factor, ay, ax, ayu, axu, kind=kind, regrid=regrid)
        inputs[kind] = {"sha256": _sha256(arr), "source_units": declared_aux,
                        "factor": factor, "grid": gp}
    if background is not None:
        inputs["surface_pressure"]["background"] = background
    sigma_heating, target_pressure = _vertical_log_linear(heating_grid, levels_hpa, gridded["surface_pressure"])
    if not np.isfinite(sigma_heating).all() or np.max(np.abs(sigma_heating)) > np.finfo("f4").max:
        _fail("E_NONFINITE", "interpolated temperature tendency is outside finite float32 range")
    weights = _target_area_weights()
    source_integral = np.sum(
        (heating_grid[:-1] + heating_grid[1:]) * 0.5 *
        (levels_hpa[:-1] - levels_hpa[1:])[:, None, None], axis=0)
    target_integral = np.sum(
        (sigma_heating[:-1] + sigma_heating[1:]) * 0.5 *
        (target_pressure[:-1] - target_pressure[1:]), axis=0)
    provenance = dict(metadata)
    provenance["pressure_heating"] = {
        "schema_version": 1, "target_sigma": "classic_sig20", "sigma_values": SIG20.tolist(),
        "vertical_method": vertical_method, "pressure_levels_hpa": levels_hpa.tolist(),
        "pressure_units": pu, "pressure_factor": level_factor, "ps_source": ps_source,
        "temperature_conversion": conversion, "sign_factor": sign,
        "source": inputs, "target_pressure_range_hpa": [float(target_pressure.min()), float(target_pressure.max())],
        "vertical_range_policy": "reject", "conservative": False,
        "data_modified_by_diagnostics": False,
        "vertical_integrals": {
            "method": "trapezoid in pressure on each available vertical span; T42 area mean",
            "units": "K s-1 hPa", "source": float(np.sum(source_integral * weights)),
            "target": float(np.sum(target_integral * weights)),
        },
    }
    zeros = np.zeros_like(sigma_heating)
    return normalize_forcing({"v": zeros, "d": zeros, "t": sigma_heating, "p": zeros[0]},
                             units=CANONICAL_UNITS, assume_target=True,
                             sigma_convention="classic_sig20", metadata=provenance)


def convert_pressure_heating(source, destination, **options):
    """将气压层三维加热场插值到 ``SIG20`` 并写出经典 GRD 与 provenance 文件。

    Parameters
    ----------
    source : xarray.DataArray, str, pathlib.Path, or numpy.ndarray
        气压层三维静态加热场。
    destination : str or pathlib.Path
        输出强迫 GRD 文件路径。
    **options
        传递给 :func:`pressure_heating` 的所有关键字参数（如 ``basic_state``、
        ``unit_policy="convert"``、``regrid=True``）。

    Returns
    -------
    dict
        包含写出路径与 provenance 记录路径的报告字典。
    """
    return write_forcing_grd(pressure_heating(source, **options), Path(destination))
