"""ERA5 basic-state and real-heating preparation on the WK T42 Gaussian grid.

The horizontal input layer is implemented by :mod:`python_lbm.regrid`: xarray
DataArray coordinates/units are validated, latitude/longitude directions and
conventions are documented, and bilinear interpolation produces the canonical
64x128 T42 Gaussian grid.  Scientific choices that change numbers (ERA5
product/time window, pressure-level selection, Ps chain, heating source and
unit conversion) are explicit arguments or caller metadata; none is assumed
and no data are synthesized.
"""
import re
from pathlib import Path
import numpy as np

from .io import write_records
from .make_basic import p2s, slp_to_ps, specsm, z2ps, zonal
from .manifest import atomic_json
from ._regrid import (GridError, TARGET_SHAPE, _get_xarray, regrid, target_grid)
from .spectral import ScalarT42

HEATING_UNITS = "K/day"
BASIC_UNITS = {
    "u": "m s-1", "v": "m s-1", "t": "K", "z": "m2 s-2",
    "q": "kg kg-1", "slp": "Pa", "ps": "Pa", "terrain": "m",
}
LEVEL_UNITS_TO_HPA = {
    "hpa": 1.0, "mb": 1.0, "millibar": 1.0, "millibars": 1.0, "pa": 0.01,
}


def prepare_heating(source, *, name="real_heat", units=None, lat=None, lon=None,
                    lat_dim=None, lon_dim=None, lat_units=None, lon_units=None,
                    assume_target=False, metadata=None):
    """校验并重网格二维真实加热水平场到 T42 网格（单位 ``K/day``）。

    Parameters
    ----------
    source : numpy.ndarray, xarray.DataArray, or mapping
        二维水平加热场。必须显式声明物理单位（可转换为 ``K/day``）。
    name : str, default="real_heat"
        字段名称，用于报错和 provenance 记录。
    units : str, optional
        加热率单位（带单位的 ``DataArray`` 可省略）。
    lat, lon : array-like, optional
        无坐标 NumPy 输入的纬度、经度数组。
    lat_dim, lon_dim : str, optional
        纬度、经度维度名。
    lat_units, lon_units : str, optional
        纬度、经度单位。
    assume_target : bool, default=False
        无坐标输入是否已位于 64×128 T42 网格。
    metadata : dict, optional
        写入 provenance 的附加来源信息。

    Returns
    -------
    pattern : numpy.ndarray
        形状为 ``(64, 128)`` 的 float64 加热场（K/day）。
    provenance : dict
        输入来源、单位与重网格记录。
    """
    values, provenance = regrid(
        source, name=name, lat=lat, lon=lon, lat_dim=lat_dim, lon_dim=lon_dim,
        lat_units=lat_units, lon_units=lon_units, units=units,
        expected_units=HEATING_UNITS, assume_target=assume_target,
        metadata=metadata)
    if values.ndim != 2:
        raise GridError(
            f"heating field {name!r}: real heat requires a single 2D horizontal "
            f"pattern; got output shape {values.shape}; select time/level explicitly")
    provenance["purpose"] = "real_heat_pattern"
    provenance["heating"] = {
        "horizontal_units": HEATING_UNITS,
        "vertical_profile": "not included; choose kvpr/azmannual in make_forcing",
        "time_conversion": "make_forcing divides by explicit s2d (default 86400 s/day)",
        "conservative": False,
    }
    return values, provenance


def write_provenance(path, provenance):
    """独占写出 provenance JSON 文件（不覆盖已有文件）。

    Parameters
    ----------
    path : str or pathlib.Path
        输出 JSON 文件路径。
    provenance : dict
        待写入的元数据字典。

    Returns
    -------
    pathlib.Path
        写出的文件路径。
    """
    if not isinstance(provenance, dict):
        raise TypeError("provenance must be a mapping")
    path = Path(path)
    atomic_json(path, provenance, exclusive=True)
    return path


def write_pattern(path, pattern, provenance):
    """独占写出 64×128 大端 float64 Gtool 二维加热场及其 provenance 文件。

    Parameters
    ----------
    path : str or pathlib.Path
        输出 Gtool pattern 文件路径（同时生成 ``<path>.provenance.json``）。
    pattern : array-like
        形状为 ``(64, 128)`` 的有限二维数组。
    provenance : dict
        元数据字典。

    Returns
    -------
    tuple of pathlib.Path
        ``(pattern_path, provenance_path)``。
    """
    path = Path(path)
    arr = np.asarray(pattern, dtype="f8")
    if arr.shape != TARGET_SHAPE or not np.isfinite(arr).all():
        raise GridError(
            f"real-heat pattern must be finite with shape {TARGET_SHAPE}, got {arr.shape}")
    if not isinstance(provenance, dict):
        raise TypeError("provenance must be a mapping")
    sidecar = path.with_name(path.name + ".provenance.json")
    if path.exists():
        raise FileExistsError(f"output already exists: {path}")
    if sidecar.exists():
        raise FileExistsError(f"provenance already exists: {sidecar}")
    write_records(path, [arr.astype(">f8").tobytes()])
    try:
        atomic_json(sidecar, provenance, exclusive=True)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return sidecar


def _levels(levels):
    try:
        values = np.asarray(levels, dtype="f8")
    except (TypeError, ValueError) as exc:
        raise GridError("levels must be a sequence of pressure values in hPa") from exc
    if values.ndim != 1 or values.size < 2:
        raise GridError("levels must be a 1D sequence of at least 2 pressure levels in hPa")
    if not np.isfinite(values).all() or np.any(values <= 0):
        raise GridError("levels must be positive finite pressure values in hPa")
    if not np.all(np.diff(values) < 0):
        raise GridError(
            "levels must be strictly descending in hPa (for example 1000, 850, 500, ..., 100)")
    return values


def _level_coordinate(da, key, level_dim, levels):
    if level_dim not in da.coords:
        raise GridError(f"{key}: missing pressure-level coordinate {level_dim!r}")
    coord = da.coords[level_dim]
    if coord.dims != (level_dim,):
        raise GridError(f"{key}: level coordinate {level_dim!r} must be 1D")
    raw_units = coord.attrs.get("units")
    if not isinstance(raw_units, str) or not raw_units.strip():
        raise GridError(
            f"{key}: pressure-level coordinate units must be declared (hPa or Pa); "
            "no unit is assumed")
    unit_key = re.sub(r"\s+", "", raw_units.strip().lower())
    if unit_key not in LEVEL_UNITS_TO_HPA:
        raise GridError(
            f"{key}: unsupported pressure-level units {raw_units!r}; use hPa (or Pa/mb)")
    scale = LEVEL_UNITS_TO_HPA[unit_key]
    values = np.asarray(coord.values)
    if values.ndim != 1 or values.size != levels.size:
        raise GridError(
            f"{key}: level coordinate has {values.shape}, expected {levels.size} levels")
    if values.dtype.kind not in "fiu" or not np.isfinite(values).all():
        raise GridError(f"{key}: pressure-level coordinates contain non-finite values")
    converted = values.astype("f8") * scale
    if not np.allclose(converted, levels, rtol=0.0, atol=1e-6):
        raise GridError(
            f"{key}: pressure levels {converted.tolist()} do not match declared "
            f"levels {levels.tolist()} in order; select/reorder levels explicitly")
    return {
        "dim": str(level_dim),
        "units": raw_units,
        "units_hpa": "Pa->hPa" if scale != 1.0 else "hPa",
        "values_hpa": [float(x) for x in converted],
    }


def prepare_era5_basic(fields, *, levels, terrain, ps_source, smooth_degree=42,
                       ozm=False, osw=False, metadata=None, field_units=None,
                       terrain_units=None, gravity=9.80665):
    """由已按目标月份平均的 ERA5 ``DataArray`` 构建 T42L20 基本态字段。

    输入不能包含时间维或多余维度，且每个变量必须声明单位（或通过
    ``field_units`` / ``terrain_units`` 显式指定）。

    Parameters
    ----------
    fields : dict of str to xarray.DataArray
        变量字典，三维变量为 ``u`` , ``v`` (m s-1), ``t`` (K),
        ``z`` (位势, m2 s-2), ``q`` (kg kg-1)；二维变量为
        ``slp`` (Pa) 或 ``ps`` (Pa)。
    levels : array-like
        从大到小排列的气压层列表（hPa）。
    terrain : xarray.DataArray
        二维地形高度（m）。
    ps_source : {"z2ps", "slp", "direct"}
        地面气压获取方式（无默认值，因为会显著影响结果）。
    smooth_degree : int or None, default=42
        谱截断阶数（1–42）；设为 ``None`` 跳过平滑。
    ozm, osw : bool, default=False
        是否取纬向平均 / 仅保留纬向非对称部分。
    metadata : dict, optional
        写入 provenance 的附加来源信息。
    field_units, terrain_units : dict or str, optional
        显式指定变量/地形单位（覆盖或补充 DataArray 属性）。
    gravity : float, default=9.80665
        将位势 ``z`` 换算为位势高度时使用的重力加速度（m s-2）。

    Returns
    -------
    basic_fields : dict of str to numpy.ndarray
        包含 ``GAU``、``GAV``、``GAT``、``GAQ``（``(20, 64, 128)``）与
        ``GAPS``（``(1, 64, 128)``）的 float32 基本态字典。
    provenance : dict
        包含输入来源、单位换算与重网格信息的元数据字典。
    """
    if not isinstance(fields, dict) or not fields:
        raise GridError("fields must be a non-empty mapping of canonical names to DataArrays")
    if ps_source not in ("z2ps", "slp", "direct"):
        raise GridError("ps_source must be 'z2ps', 'slp' or 'direct'")
    if smooth_degree is not None:
        if (not isinstance(smooth_degree, (int, np.integer))
                or isinstance(smooth_degree, bool)
                or not 1 <= smooth_degree <= 42):
            raise GridError("smooth_degree must be in 1..42 or None")
        smooth_degree = int(smooth_degree)
    if (isinstance(gravity, bool)
            or not isinstance(gravity, (int, float, np.integer, np.floating))
            or not np.isfinite(gravity) or gravity <= 0):
        raise GridError("gravity must be a positive finite value in m s-2")
    gravity = float(gravity)
    for key, flag in (("ozm", ozm), ("osw", osw)):
        if not isinstance(flag, bool):
            raise GridError(f"{key} must be true or false")
    if metadata is not None and not isinstance(metadata, dict):
        raise GridError("metadata must be a mapping or None")
    if field_units is not None:
        if not isinstance(field_units, dict):
            raise GridError("field_units must be a mapping or None")
        extra = set(field_units) - set(fields)
        if extra:
            raise GridError(f"field_units names fields not present in fields: {sorted(extra)}")
    levels = _levels(levels)
    allowed = set(BASIC_UNITS) - {"terrain"}
    unknown = set(fields) - allowed
    if unknown:
        raise GridError(f"unknown basic-state field(s): {sorted(unknown)}")
    required = {"u", "v", "t", "q"}
    if ps_source == "z2ps":
        required |= {"z"}
    elif ps_source == "slp":
        required |= {"z", "slp"}
    else:
        required |= {"ps"}
    missing = sorted(required - set(fields))
    if missing:
        raise GridError(
            f"ps_source={ps_source!r} requires fields {sorted(required)}; missing {missing}")

    xr = _get_xarray()
    if xr is None or not isinstance(terrain, xr.DataArray):
        # NumPy compatibility: terrain without coordinates must explicitly
        # declare that it is already on the T42 Gaussian target grid.
        terrain_values, terrain_prov = regrid(
            terrain, name="terrain", units=terrain_units, expected_units="m",
            assume_target=True, metadata=metadata)
    else:
        terrain_values, terrain_prov = regrid(
            terrain, name="terrain", units=terrain_units, expected_units="m",
            metadata=metadata)
    if terrain_values.ndim != 2 or terrain_values.shape != TARGET_SHAPE:
        raise GridError(
            f"terrain must be a single 2D latitude/longitude field, got output shape {terrain_values.shape}")
    terrain_values = np.asarray(terrain_values, dtype="f4")

    regridded = {}
    input_prov = {}
    level_prov = {}
    for key, da in fields.items():
        if xr is None or not isinstance(da, xr.DataArray):
            raise GridError(
                f"{key}: ERA5 basic-state fields must be xarray.DataArray objects "
                "with declared coordinates and units")
        declared = None if field_units is None else field_units.get(key)
        values, provenance = regrid(
            da, name=key, units=declared, expected_units=BASIC_UNITS[key],
            metadata=metadata)
        if key in ("slp", "ps"):
            if values.ndim != 2 or values.shape != TARGET_SHAPE:
                raise GridError(
                    f"{key}: surface field must be a single 2D latitude/longitude field, "
                    f"got dims {provenance['source']['dims']}")
        else:
            lat_dim = provenance["source"]["lat"]["dim"]
            lon_dim = provenance["source"]["lon"]["dim"]
            extra = [d for d in provenance["source"]["dims"] if d not in (lat_dim, lon_dim)]
            if len(extra) != 1:
                raise GridError(
                    f"{key}: expected exactly one pressure-level dimension plus lat/lon; "
                    f"select/average time explicitly first (got dims "
                    f"{provenance['source']['dims']})")
            level_prov[key] = _level_coordinate(da, key, extra[0], levels)
            if values.ndim != 3 or values.shape != (levels.size, *TARGET_SHAPE):
                raise GridError(
                    f"{key}: expected one level dimension and target grid, got output "
                    f"shape {values.shape}")
        regridded[key] = np.asarray(values, dtype="f4")
        input_prov[key] = provenance

    # ERA5 z is geopotential (m2 s-2); z2ps and terrain are in metres.
    z_height = regridded["z"] / gravity if "z" in regridded else None
    op = ScalarT42() if smooth_degree is not None else None
    if ps_source == "z2ps":
        ps_raw = z2ps(z_height, terrain_values, levels)
        ps = specsm(ps_raw, smooth_degree, op)
    elif ps_source == "slp":
        ps_z = z2ps(z_height, terrain_values, levels)
        ps_first = specsm(ps_z, smooth_degree, op)
        t_first = p2s(regridded["t"], ps_first, levels)
        q_first = p2s(regridded["q"], ps_first, levels)
        ts = specsm(t_first[0], smooth_degree, op)
        qs = specsm(q_first[0], smooth_degree, op)
        # ecmsbs SLP->Ps (slp_to_ps) is defined in hPa, like WK GAPS.
        ps_raw = slp_to_ps(ts, qs, regridded["slp"] / 100.0, terrain_values)
        ps = specsm(ps_raw, smooth_degree, op)
    else:
        # ERA5 sp is Pa; WK basic state and p2s levels are hPa.
        ps_raw = regridded["ps"] / 100.0
        ps = specsm(ps_raw, smooth_degree, op)

    result = {}
    for key, name in (("u", "GAU"), ("v", "GAV"), ("t", "GAT"), ("q", "GAQ")):
        raw = p2s(regridded[key], ps, levels)
        result[name] = zonal(specsm(raw, smooth_degree, op), ozm, osw)
    result["GAPS"] = zonal(ps[None], ozm, osw)

    provenance = {
        "generator": "python_lbm.era5.prepare_era5_basic",
        "target_grid": target_grid(),
        "levels_hpa": [float(x) for x in levels],
        "ps_source": ps_source,
        "smooth_degree": smooth_degree,
        "ozm": ozm,
        "osw": osw,
        "gravity_m_s2": gravity,
        "inputs": input_prov,
        "level_coordinates": level_prov,
        "terrain": terrain_prov,
        "method": {
            "horizontal": "bilinear via python_lbm.regrid (no conservative remapping)",
            "vertical": "P2S natural cubic spline in log(p), endpoint clamp (make_basic.p2s)",
        },
        "units": {
            "conversion": ("z: geopotential (m2 s-2) / gravity -> geopotential height (m); "
                           "slp/ps: Pa / 100 -> hPa; other data fields unchanged; "
                           "pressure-level coordinates Pa/mb -> hPa only when declared"),
            "geopotential_to_height": {"divisor_m_s2": gravity,
                                        "basis": "default standard gravity 9.80665 m s-2; caller may override"},
            "pressure_to_hpa": {"divisor": 100.0,
                                "basis": "1 hPa = 100 Pa; WK GAPS and p2s levels are hPa"},
            "outputs": {"GAPS": "hPa", "GAU/GAV": "m s-1", "GAT": "K", "GAQ": "kg kg-1"},
            "validated": BASIC_UNITS,
        },
        "user_metadata": metadata,
        "notes": [
            "inputs must already be averaged over the chosen ERA5 time window and calendar; no time selection or averaging is performed",
            "scientific choices for the ERA5 product, time window, level set, terrain source and Ps chain must be declared by the caller",
        ],
    }
    return result, provenance
