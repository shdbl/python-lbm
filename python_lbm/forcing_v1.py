"""Convert steady 3-D forcing between canonical T42L20 data and files."""
from __future__ import annotations

import os
from pathlib import Path

from ._forcing.common import CANONICAL_UNITS, FIELD_ORDER, LAYOUTS, ForcingError
from ._forcing.dataset import ForcingCoordinates, ForcingDataset
from ._forcing.normalization import _normalize_impl
from ._forcing.report import _base_report
from ._forcing.writer import (
    _write_grd_files, _write_netcdf_files, read_forcing_grd, write_forcing_grd,
)

__all__ = [
    "ForcingCoordinates", "ForcingDataset", "ForcingError", "CANONICAL_UNITS",
    "FIELD_ORDER", "LAYOUTS", "inspect_forcing", "validate_forcing",
    "normalize_forcing", "convert_forcing", "read_forcing_grd", "write_forcing_grd",
]

_OPTIONS = {
    "source_format", "layout", "case", "units", "unit_policy",
    "sigma_convention", "broadcast_2d", "regrid", "method", "metadata",
    "lat_dim", "lon_dim", "level_dim", "lat_units", "lon_units", "sigma_units",
    "lat", "lon", "sigma", "assume_target", "field_dims", "p_level_dim",
    "p_singleton", "singleton_ok", "allow_extra_fields", "sidecar", "verify_sidecar",
}


def _normalize(source, options, *, inspect=False, allow_geometry_only=False):
    unknown = set(options) - _OPTIONS
    if unknown:
        raise TypeError(f"unknown forcing options: {', '.join(sorted(unknown))}")
    if isinstance(source, ForcingDataset):
        if set(options) - {"sigma_convention"}:
            raise TypeError("conversion options apply to raw forcing inputs")
        source.validate_canonical(for_write=not (inspect or allow_geometry_only))
        expected = options.get("sigma_convention", "model_formula")
        if source.sigma_convention is not None and source.sigma_convention != expected and (
                not inspect or "sigma_convention" in options):
            raise ForcingError("E_SIGMA_CONVENTION_MISMATCH",
                               f"dataset declares {source.sigma_convention!r}; explicitly select that convention")
        return source
    params = dict(options, allow_missing_units=inspect or allow_geometry_only,
                  inspect_mode=inspect)
    return _normalize_impl(source, params)["dataset"]


def normalize_forcing(source, *, allow_geometry_only=False, **options):
    """校验并将静态 σ 层强迫规范化到 T42 网格。

    Parameters
    ----------
    source : str, pathlib.Path, xarray.Dataset, mapping, or ForcingDataset
        输入强迫来源。必需字段为 ``v``、``d``、``t``、``p``，``q`` 可选。
    allow_geometry_only : bool, default=False
        设为 ``True`` 时允许缺少单位声明（仅用于几何检查）。
    **options
        可选转换参数，常用包括 ``sigma_convention``（``"model_formula"`` /
        ``"classic_sig20"``）、``unit_policy``（``"strict"`` / ``"convert"``）与 ``regrid``。

    Returns
    -------
    ForcingDataset
        规范化后的强迫数据集对象（单位统一为 ``s-2``、``K s-1``、``s-1``）。

    Raises
    ------
    ForcingError
        缺少必需变量、坐标不匹配、单位非法或存在 NaN 时抛出。
    """
    return _normalize(source, options, allow_geometry_only=allow_geometry_only)


def inspect_forcing(source, *, allow_geometry_only=False, **options):
    """检查强迫文件/对象的字段、坐标与单位并返回诊断报告（不写文件）。

    Parameters
    ----------
    source : str, pathlib.Path, xarray.Dataset, or mapping
        待检查的强迫输入。
    allow_geometry_only : bool, default=False
        是否允许未声明单位的几何检查。
    **options
        传递给规范化流程的选项。

    Returns
    -------
    dict
        可 JSON 序列化的诊断字典（包含 ``valid``、``coordinates``、``fields`` 等）。
    """
    dataset = _normalize(source, options, inspect=True,
                         allow_geometry_only=allow_geometry_only)
    return _base_report(dataset)


def validate_forcing(source, *, strict_units=True, raise_errors=True, **options):
    """校验 σ 层强迫输入合法性（不写文件）。

    Parameters
    ----------
    source : str, pathlib.Path, xarray.Dataset, or mapping
        待校验的强迫输入。
    strict_units : bool, default=True
        是否严格要求声明并匹配规范单位。
    raise_errors : bool, default=True
        ``True`` 时遇到错误直接抛出 :class:`ForcingError`；``False`` 时返回结构化错误报告。
    **options
        传递给规范化流程的选项。

    Returns
    -------
    dict
        校验报告字典；``raise_errors=False`` 且失败时含 ``valid=False`` 与 ``errors`` 列表。
    """
    try:
        dataset = _normalize(source, options, allow_geometry_only=not strict_units)
        return _base_report(dataset)
    except ForcingError as exc:
        if raise_errors:
            raise
        return {"valid": False, "errors": [exc.to_dict()], "warnings": exc.warnings}


def convert_forcing(source, destination, *, output_format="grd", dry_run=False,
                    overwrite=False, allow_geometry_only=False, **options):
    """校验、规范化 σ 层强迫并写出目标文件与 provenance 记录。

    Parameters
    ----------
    source : str, pathlib.Path, xarray.Dataset, mapping, or ForcingDataset
        输入强迫来源。
    destination : str or pathlib.Path
        输出文件路径。
    output_format : {"grd", "netcdf", "nc"}, default="grd"
        输出格式。
    dry_run : bool, default=False
        设为 ``True`` 时只校验不写文件。
    overwrite : bool, default=False
        是否允许覆盖已有输出文件。
    allow_geometry_only : bool, default=False
        是否允许仅几何检查（不推荐用于正式积分）。
    **options
        规范化选项（如 ``layout="classic"``、``sigma_convention``、``unit_policy``）。

    Returns
    -------
    dict
        包含 ``output``、``provenance_path`` 等信息的写入报告字典。

    Raises
    ------
    ForcingError
        不支持的输出格式、输入校验失败或目标冲突时抛出。
    """
    layout = options.setdefault("layout", "classic")
    normalization_options = dict(options)
    if isinstance(source, ForcingDataset):
        normalization_options.pop("layout")
    dataset = _normalize(source, normalization_options,
                         allow_geometry_only=allow_geometry_only)
    source_path = Path(source) if isinstance(source, (str, os.PathLike)) else None
    writers = {"grd": _write_grd_files, "netcdf": _write_netcdf_files, "nc": _write_netcdf_files}
    if output_format not in writers:
        raise ForcingError("E_USAGE", f"unsupported output format {output_format!r}")
    return writers[output_format](
        dataset, destination, layout=layout, source_path=source_path,
        overwrite=overwrite, dry_run=dry_run)
