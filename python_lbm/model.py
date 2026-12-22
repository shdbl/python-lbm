"""High-level research interface over the validated experiment workflow."""
from __future__ import annotations

import copy
import json
from dataclasses import fields
from pathlib import Path
import shutil

from .experiment import load_experiment, run_experiment
from .manifest import atomic_json
from .planning import existing_stage_input, normalize_config


def _same_config_value(left, right):
    """比较配置值，同时避免把 bool 与数字误判为同一个值。"""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return len(left) == len(right) and all(
            _same_config_value(a, b) for a, b in zip(left, right))
    try:
        return bool(left == right)
    except (TypeError, ValueError):
        return False


def _strip_default_settings(values, cls):
    """去掉与 dataclass 默认值相同的字段，避免两种写法生成不同配置。"""
    defaults = cls()
    known = {field.name for field in fields(cls)}
    return {
        key: value for key, value in values.items()
        if key not in known or not _same_config_value(value, getattr(defaults, key))
    }


class Result:
    """已完成试验的运行记录与输出文件访问接口。

    通常由 :meth:`LBM.run` 或 :meth:`Result.open` 返回，用于读取 NetCDF/xarray
    结果、查询产物路径、复制输出文件或生成加热场峰值报告。

    Attributes
    ----------
    manifest : dict
        运行记录字典的独立副本，包含 ``status``、``inputs``、``outputs``
        与规范化后的 ``config`` 等字段。
    """

    def __init__(self, manifest):
        self.manifest = copy.deepcopy(manifest)

    def __repr__(self):
        manifest = self.manifest if isinstance(self.manifest, dict) else {}
        status = manifest.get("status", "unknown")
        outputs = manifest.get("outputs")
        if not isinstance(outputs, list):
            outputs = []
        nc_files = []
        for record in outputs:
            if not isinstance(record, dict) or record.get("kind") != "netcdf":
                continue
            path = record.get("path")
            if isinstance(path, (str, Path)) and str(path):
                nc_files.append(Path(path).name)
        nc_desc = ", ".join(nc_files) if nc_files else "none"
        return f"Result(status={status!r}, netcdf={nc_desc!r}, outputs={len(outputs)})"

    @classmethod
    def open(cls, source):
        """从试验目录、积分目录或成功的 manifest 文件重新打开已完成结果。

        Parameters
        ----------
        source : str or pathlib.Path
            试验工作目录（``workdir``）、积分目录或 ``manifest.json`` 路径。

        Returns
        -------
        Result
            对应的结果访问对象。

        Raises
        ------
        ValueError
            运行状态不是 ``"succeeded"`` 或 manifest 结构不合法时抛出。

        Examples
        --------
        >>> from python_lbm import Result
        >>> result = Result.open("runs/winter")
        >>> ds = result.to_xarray()
        """
        path = Path(source).resolve()
        if path.is_dir():
            candidates = (path / "postprocess.manifest.json", path / "manifest.json",
                          path / "integration/postprocess.manifest.json",
                          path / "integration/manifest.json")
            path = next((candidate for candidate in candidates if candidate.is_file()),
                        path / "integration/manifest.json")
        manifest = json.loads(path.read_text(encoding="utf8"))
        if manifest.get("status") != "succeeded":
            raise ValueError(f"experiment is not complete ({manifest.get('status')}): {path}")
        if not isinstance(manifest.get("outputs"), list):
            raise ValueError(f"invalid result manifest: {path}")
        return cls(manifest)

    @property
    def config(self):
        """返回运行记录中已规范化配置的独立副本。

        Returns
        -------
        dict
            规范化后的试验配置字典。
        """
        return copy.deepcopy(self.manifest["config"]["normalized"])

    def paths(self, kind=None):
        """返回试验产物的路径元组。

        Parameters
        ----------
        kind : str, optional
            按产物类型过滤（如 ``"netcdf"``、``"forcing_grd"``）。
            省略时返回全部产物路径。

        Returns
        -------
        tuple of pathlib.Path
            匹配的产物文件路径。
        """
        return tuple(Path(record["path"]) for record in self.manifest["outputs"]
                     if kind is None or record.get("kind") == kind)

    def _netcdf(self, name=None):
        candidates = self.paths("netcdf")
        if name is not None:
            candidates = tuple(path for path in candidates if path.name == name)
        if len(candidates) != 1:
            raise ValueError("select one generated NetCDF filename with name=; "
                             f"available outputs: {[p.name for p in self.paths('netcdf')]}")
        source = candidates[0]
        from .workflow import _verify_recorded_outputs
        _verify_recorded_outputs(self.manifest["outputs"], [source])
        return source

    def to_netcdf(self, path=None, *, name=None):
        """返回生成的 NetCDF 文件路径；指定 ``path`` 时复制到新位置（不覆盖已有文件）。

        Parameters
        ----------
        path : str or pathlib.Path, optional
            目标复制路径。若省略则直接返回原输出文件路径；目标已存在时拒绝覆盖。
        name : str, optional
            存在多个 NetCDF 输出（如双层次输出）时，按文件名指定目标。

        Returns
        -------
        pathlib.Path
            NetCDF 文件路径。

        Raises
        ------
        ValueError
            无法唯一确定 NetCDF 输出文件或文件哈希校验失败时抛出。
        FileExistsError
            指定的目标 ``path`` 已存在时抛出。
        """
        source = self._netcdf(name)
        if path is None:
            return source
        destination = Path(path).resolve()
        if destination == source.resolve():
            return source
        destination.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as inp, destination.open("xb") as out:
            try:
                shutil.copyfileobj(inp, out)
            except BaseException:
                out.close()
                destination.unlink(missing_ok=True)
                raise
        return destination

    def open_xarray(self, *, name=None, **options):
        """校验并按需打开 NetCDF 数据集（需在使用后关闭）。

        Parameters
        ----------
        name : str, optional
            存在多个 NetCDF 输出时按文件名选择。
        **options
            直接传给 :func:`xarray.open_dataset` 的关键字参数。
            默认 ``decode_timedelta=False``。

        Returns
        -------
        xarray.Dataset
            已打开的扰动响应数据集；建议配合 ``with`` 语句使用。
        """
        import xarray as xr
        options.setdefault("decode_timedelta", False)
        return xr.open_dataset(self._netcdf(name), **options)

    def to_xarray(self, *, name=None, **options):
        """加载完整的内存 :class:`xarray.Dataset` 并自动关闭底层文件。

        所有变量均为**相对于基本态的扰动**；地下气压层在原文件中以
        ``-999`` 标记缺测，xarray 打开时会自动转为 ``NaN``。

        Parameters
        ----------
        name : str, optional
            存在多个 NetCDF 输出时按文件名选择。
        **options
            直接传给 :func:`xarray.open_dataset` 的关键字参数。

        Returns
        -------
        xarray.Dataset
            已载入内存的扰动响应数据集。常规三维变量维度为
            ``(day, lev, lat, lon)``，地面气压扰动 ``p`` 为 ``(day, lat, lon)``。

        Examples
        --------
        >>> ds = result.to_xarray()
        >>> z200 = ds["z"].sel(lev=200).isel(day=-1)
        """
        with self.open_xarray(name=name, **options) as dataset:
            return dataset.load()

    def heating_report(self):
        """校验强迫文件并返回实际离散格点上的温度强迫极值报告（K/day）。

        Returns
        -------
        dict
            包含以下键的字典：

            - ``file`` (str): 强迫 GRD 文件路径。
            - ``units`` (str): 固定为 ``"K/day"``。
            - ``minimum`` / ``maximum`` (float): 全场最小/最大值。
            - ``peak`` / ``peak_magnitude`` (float): 绝对值最大处的值与幅值。
            - ``sigma`` / ``latitude`` / ``longitude`` (float): 峰值所在位置。
            - ``index`` (list of int): 峰值格点下标 ``[k, j, i]``。
            - ``integration_scale`` (float): 积分时的 ``scale`` 倍率。
            - ``scaled_peak`` (float): 乘以 ``scale`` 后的峰值。
            - ``steady_enabled`` (bool): 是否启用了定常强迫。

        Raises
        ------
        ValueError
            结果未关联唯一强迫文件或文件 SHA-256 校验失败时抛出。
        """
        import numpy as np
        from .io import forcing
        from .manifest import sha256_file
        from .spectral import gauss64
        from .vertical import SIG

        candidates = [record for record in self.manifest.get("inputs", [])
                      if record.get("role") == "steady"]
        if not candidates:
            candidates = [record for record in self.manifest.get("outputs", [])
                          if record.get("kind") == "forcing_grd"]
        if len(candidates) != 1:
            raise ValueError("result must reference one generated or existing forcing file")
        record = candidates[0]
        path = Path(record["path"])
        if sha256_file(path) != record["sha256"]:
            raise ValueError(f"forcing file hash mismatch: {path}")
        integration = self.manifest["config"]["normalized"].get("integrate", {})
        field = forcing(path, integration.get("steady_case", 1))["t"].astype(float)
        field *= 86400
        k, j, i = np.unravel_index(np.abs(field).argmax(), field.shape)
        lat = np.rad2deg(np.arcsin(gauss64()[0][::-1]))
        scale = integration.get("scale", 1.)
        return {"file": str(path), "units": "K/day",
                "minimum": float(field.min()), "maximum": float(field.max()),
                "peak": float(field[k, j, i]),
                "peak_magnitude": float(abs(field[k, j, i])),
                "sigma": float(SIG[k]), "latitude": float(lat[j]),
                "longitude": float(i * 360 / 128), "index": [int(k), int(j), int(i)],
                "integration_scale": scale,
                "scaled_peak": float(field[k, j, i] * scale),
                "steady_enabled": integration.get("steady_enabled", True)}


class LBM:
    """T42L20 CLASSIC 干线性斜压模式的高层试验接口。

    通过一个对象依次完成四步流程：

    1. **生成背景态**：:meth:`basic_state`
    2. **生成强迫**：:meth:`heating` / :meth:`real_heating` / :meth:`forcing`
    3. **运行模式**：:meth:`configure` (可选) 与 :meth:`run`
    4. **后处理**：:meth:`output` (运行前可选) 与 :meth:`Result.to_xarray`

    所有执行均委托给 :func:`python_lbm.experiment.run_experiment`，
    自动完成参数校验、输入哈希记录，且不会覆盖已有输出。

    Parameters
    ----------
    resolution : str, default="T42L20"
        模式分辨率，当前仅支持 ``"T42L20"``。
    workdir : str or pathlib.Path, default="lbm-experiment"
        试验工作目录。每次新试验应使用独立目录，默认不覆盖已有输出。

    Raises
    ------
    ValueError
        传入不支持的分辨率时抛出。

    Examples
    --------
    >>> from python_lbm import LBM
    >>> model = LBM(workdir="runs/winter")
    >>> model.basic_state(source="NCEP", months=(12, 1, 2))
    >>> model.heating(lon=200, lat=10, radius=(30, 15), amplitude=8)
    >>> result = model.run(days=30)
    >>> ds = result.to_xarray()
    """

    def __init__(self, resolution="T42L20", workdir="lbm-experiment"):
        if resolution.upper() != "T42L20":
            raise ValueError("the CLASSIC backend currently supports T42L20")
        self.workdir = Path(workdir).resolve()
        self._config = {
            "integrate": {"out": str(self.workdir / "integration")},
            "postprocess": {"opl": True, "netcdf": True},
        }

    def __repr__(self):
        cfg = self._config if isinstance(self._config, dict) else {}
        integ = cfg.get("integrate", {})
        post = cfg.get("postprocess", {})
        if not isinstance(integ, dict):
            integ = {}
        if not isinstance(post, dict):
            post = {}

        def _name(val):
            if isinstance(val, dict):
                val = val.get("path")
            return Path(val).name if isinstance(val, (str, Path)) else None

        # ① basic_state
        if "basic" in cfg:
            b = cfg["basic"]
            src = "ERA40" if b.get("cecm") else "NCEP"
            kmo = b.get("kmo", 12)
            navg = b.get("navg", 3)
            months = [((kmo - 1 + i) % 12) + 1 for i in range(navg)]
            parts = [f"{src} months={months}"]
            for flag, label in (("ozm", "zonal_mean"), ("osw", "osw"),
                                ("onh", "onh"), ("osh", "osh")):
                if b.get(flag):
                    parts.append(f"{label}=True")
            if src == "NCEP" and b.get("ousez") is False:
                parts.append("ousez=False")
            if b.get("smooth_degree", 42) != 42:
                parts.append(f"smooth_degree={b.get('smooth_degree')}")
            basic_desc = ", ".join(parts)
        elif "basic_state" in integ:
            bs = integ["basic_state"]
            basic_desc = "(none)" if bs is None else f"file={_name(bs) or bs!r}"
        else:
            basic_desc = "(not set)"

        # ② forcing
        if integ.get("steady_enabled") is False:
            forcing_desc = "disabled"
        elif "forcing" in cfg:
            f = cfg["forcing"]
            if "conversion" in f:
                conv = f["conversion"]
                mode = conv.get("mode", "unknown")
                src_name = _name(conv.get("source"))
                if mode == "pressure":
                    forcing_desc = f"pressure heating ({src_name})" if src_name else "pressure heating"
                elif mode == "sigma":
                    forcing_desc = f"sigma forcing ({src_name})" if src_name else "sigma forcing"
                else:
                    forcing_desc = f"conversion ({mode})"
            elif f.get("khpr") == 5:
                src_name = _name((f.get("real_heat_input") or {}).get("source"))
                forcing_desc = f"2D real_heating ({src_name})" if src_name else "2D real_heating"
            elif (f.get("khpr") == 1 and f.get("kvpr") == 2
                  and f.get("otmp", True)
                  and not any(f.get(k) for k in ("ovor", "odiv", "ops", "osph"))):
                forcing_desc = (f"idealized lon={f.get('xcnt')}, lat={f.get('ycnt')}, "
                                f"radius=({f.get('xdil')}, {f.get('ydil')}), "
                                f"amp={f.get('vamp')} K/day")
            else:
                forcing_desc = (f"custom (khpr={f.get('khpr')}, kvpr={f.get('kvpr')}, "
                                f"vamp={f.get('vamp')})")
        elif "steady" in integ:
            st = integ["steady"]
            forcing_desc = ("(none)" if st is None
                            else f"file={_name(st) or st!r}, case={integ.get('steady_case', 1)}")
        else:
            forcing_desc = "(not set)"

        # ③ integrate
        ts = integ.get("time_step")
        if not isinstance(ts, dict):
            ts = {}
        if integ.get("end_date") is not None and "days" not in integ:
            span = f"end_date={integ['end_date']}"
        elif integ.get("duration") is not None and "days" not in integ:
            span = f"duration={integ['duration']} {integ.get('duration_unit', 'DAY')}"
        else:
            span = f"days={integ.get('days', 30)}"
        integ_parts = [
            span,
            f"delt={ts.get('delt', 40)} {ts.get('tunit', 'MIN')}",
            f"intcal={ts.get('intcal', 120)}",
            f"backend={integ.get('backend', 'auto')}",
        ]
        if integ.get("threads") is not None:
            integ_parts.append(f"threads={integ['threads']}")
        if integ.get("scale", 1.0) != 1.0:
            integ_parts.append(f"scale={integ['scale']}")
        if integ.get("initial"):
            integ_parts.append(f"initial={_name(integ['initial'])!r}")
        if integ.get("force_end_day") is not None:
            integ_parts.append(f"force_end_day={integ['force_end_day']}")
        dissipation = integ.get("dissipation")
        if isinstance(dissipation, dict):
            from .config import Dissipation
            defaults = Dissipation()
            changed = []
            for field in fields(Dissipation):
                if field.name not in dissipation:
                    continue
                value = dissipation[field.name]
                if _same_config_value(value, getattr(defaults, field.name)):
                    continue
                if isinstance(value, (list, tuple)):
                    changed.append(field.name)
                else:
                    changed.append(f"{field.name}={value!r}")
            if changed:
                integ_parts.append("dissipation=(" + ", ".join(changed) + ")")
        integ_desc = ", ".join(integ_parts)

        # ④ output
        groups = post.get("groups")
        if isinstance(groups, list) and groups:
            modes = [
                ("pressure" if g.get("opl", True) else "sigma") if isinstance(g, dict)
                else "invalid"
                for g in groups
            ]
            out_desc = f"groups={len(groups)} ({', '.join(modes)})"
        else:
            opl = post.get("opl", True)
            lvl_desc = "pressure" if opl else "sigma"
            if opl and post.get("pressure_levels_hpa"):
                lvl_desc = f"pressure {post['pressure_levels_hpa']}"
            out_desc = f"{lvl_desc}, netcdf={post.get('netcdf', True)}"

        return (
            f"LBM(workdir={str(self.workdir)!r})\n"
            f"  ① basic_state : {basic_desc}\n"
            f"  ② forcing     : {forcing_desc}\n"
            f"  ③ integrate   : {integ_desc}\n"
            f"  ④ output      : {out_desc}"
        )

    @classmethod
    def from_config(cls, source, *, base_dir=None):
        """从 YAML/JSON 配置文件路径或 Python 字典加载试验。

        Parameters
        ----------
        source : str, pathlib.Path, or mapping
            配置文件路径（``.yaml``/``.yml``/``.json``）或配置字典。
        base_dir : str or pathlib.Path, optional
            解析相对路径时的基准目录。传文件路径时默认使用文件所在目录。

        Returns
        -------
        LBM
            加载完成的试验对象。
        """
        config = load_experiment(source, base_dir=base_dir)
        model = cls(workdir=Path(config["integrate"]["out"]).parent)
        model._config = copy.deepcopy(dict(config))
        return model

    def to_config(self):
        """返回完整试验配置的独立已校验字典副本。

        Returns
        -------
        dict
            通过校验并解析为绝对路径的完整配置字典。
        """
        return copy.deepcopy(dict(load_experiment(self._config, stage="run")))

    def inspect(self, stage="run"):
        """查看所选阶段的有效配置、输入依赖与计划路径，不执行积分。

        Parameters
        ----------
        stage : str, default="run"
            要检查的阶段名（如 ``"basic"``、``"forcing"``、``"integrate"``、``"run"``）。

        Returns
        -------
        dict
            包含计划路径、输入依赖和有效配置的诊断字典。
        """
        from .research import inspect_experiment
        return inspect_experiment(self._config, stage)

    def validate(self, stage="run"):
        """检查配置合法性、输出路径冲突与输入文件依赖（不创建文件）。

        Parameters
        ----------
        stage : str, default="run"
            要校验的阶段名。

        Returns
        -------
        dict
            校验结果诊断字典。
        """
        from .research import inspect_experiment
        return inspect_experiment(self._config, stage, validate=True)

    def status(self):
        """读取已有阶段记录和最后完成的积分步数，不修改实验目录。

        Returns
        -------
        dict
            包含各阶段状态及 ``progress`` (如 ``completed_days``) 的字典。
        """
        from .research import experiment_status
        return experiment_status(self._config)

    def save_config(self, path):
        """将已校验试验配置保存为新的 YAML 或 JSON 文件（不覆盖已有文件）。

        Parameters
        ----------
        path : str or pathlib.Path
            输出配置文件路径。扩展名为 ``.yml``/``.yaml`` 时写 YAML，其余写 JSON。

        Returns
        -------
        pathlib.Path
            写出的配置文件路径。
        """
        path = Path(path)
        config = self.to_config()
        if path.suffix.lower() in (".yml", ".yaml"):
            import yaml
            from .manifest import write_text_exclusive
            path.parent.mkdir(parents=True, exist_ok=True)
            write_text_exclusive(path, yaml.safe_dump(config, sort_keys=False))
        else:
            atomic_json(path, config, exclusive=True)
        return path

    def basic_state(self, *, file=None, source=None, months=None, **settings):
        """设置试验背景态（对应原版 ``ncepsbs``）。

        二选一：传入已有背景文件 ``file=``，或指定气候资料来源 ``source=``
        （如 ``"NCEP"`` 自动使用随包自带的 ``python-lbm-data``）。

        Parameters
        ----------
        file : str or pathlib.Path, optional
            已有背景态 Gtool3 文件路径（如 ``"ncepwin.t42l20"``）。
            不能与 ``source``、``months`` 或 ``**settings`` 同时使用。
        source : {"NCEP", "ERA40"}, optional
            气候资料类型。使用 ``"NCEP"`` 时省略 ``cncep``/``calt`` 会自动定位
            随包配套数据；使用 ``"ERA40"`` 时必须显式传入 ``cecm`` 和 ``calt``。
        months : sequence of int, optional
            按日历顺序排列的连续月份（1–12），例如冬季 ``(12, 1, 2)``、
            夏季 ``(6, 7, 8)``。与 ``kmo``/``navg`` 互斥。
        **settings
            其他 ``basic`` 配置字段，常用包括：

            - ``zonal_mean`` (bool, default ``False``): 生成纬向平均背景（等价 ``ozm``）。
            - ``osw`` (bool, default ``False``): 保留纬向非对称部分。
            - ``onh`` / ``osh`` (bool, default ``False``): 北/南半球镜像对称背景。
            - ``ousez`` (bool, default ``True``): 仅 NCEP；由位势高度推算地面气压。
            - ``smooth_degree`` (int or None, default ``42``): 谱截断阶数 1–42。
            - ``cbs0`` (str, optional): 输出基本态文件路径，默认 ``<workdir>/basic.gt3``。

        Returns
        -------
        LBM
            当前试验对象，支持链式调用。

        Raises
        ------
        ValueError
            参数组合冲突、``months`` 不连续或 ``ERA40`` 缺少 ``cecm`` 时抛出。

        Examples
        --------
        >>> model.basic_state(source="NCEP", months=(12, 1, 2))
        >>> model.basic_state(source="NCEP", months=(6, 7, 8), zonal_mean=True)
        >>> model.basic_state(file="ncepwin.t42l20")
        """
        if file is not None:
            if source is not None or months is not None or settings:
                conflicts = []
                if source is not None:
                    conflicts.append("source= (basic.cncep/basic.cecm)")
                if months is not None:
                    conflicts.append("months= (basic.kmo/basic.navg)")
                conflicts.extend(
                    "zonal_mean= (basic.ozm)" if name == "zonal_mean" else f"basic.{name}"
                    for name in sorted(settings))
                raise ValueError("basic_state(file=...) sets integrate.basic_state and "
                                 "conflicts with " + ", ".join(conflicts))
            self._config.pop("basic", None)
            self._config["integrate"]["basic_state"] = str(Path(file).resolve())
            return self
        if source is None or source.upper() not in ("NCEP", "ERA40"):
            raise ValueError("choose file=, source='NCEP', or source='ERA40'")
        if source.upper() == "NCEP":
            if "cncep" not in settings:
                from .data import resolve_ncep_defaults
                settings = resolve_ncep_defaults(settings)
        elif "cecm" not in settings:
            raise ValueError(f"{source} requires an explicit cecm climatology path")
        if months is not None:
            months = list(months)
            if (not months or len(months) > 12 or
                    any(type(m) is not int or not 1 <= m <= 12 for m in months) or
                    months != [(months[0] - 1 + k) % 12 + 1 for k in range(len(months))]):
                raise ValueError("months must be a contiguous sequence in calendar order")
            if "kmo" in settings or "navg" in settings:
                raise ValueError("basic_state(months=...) conflicts with basic.kmo/basic.navg")
            settings.update(kmo=months[0], navg=len(months))
        if "zonal_mean" in settings:
            if "ozm" in settings:
                raise ValueError("basic_state(zonal_mean=...) conflicts with basic.ozm")
            settings["ozm"] = settings.pop("zonal_mean")
        settings.setdefault("cbs0", str(self.workdir / "basic.gt3"))
        self._config["basic"] = normalize_config({"basic": settings}, Path.cwd())["basic"]
        self._config["integrate"].pop("basic_state", None)
        return self

    def forcing(self, *, file=None, source=None, enabled=True, case=1, **settings):
        """设置已有强迫文件、σ 层 NetCDF 强迫转换，或原版经典强迫参数。

        理想局地加热优先使用更简洁的 :meth:`heating`；二维加热率优先使用
        :meth:`real_heating`。

        Parameters
        ----------
        file : str or pathlib.Path, optional
            已有经典强迫 GRD 文件路径。与 ``source`` 或生成字段互斥。
        source : str, pathlib.Path, xarray.Dataset, or mapping, optional
            待转换的三维 σ 层定常强迫（含 ``v``/``d``/``t``/``p``）。
            与 ``file`` 互斥。
        enabled : bool, default=True
            是否启用定常强迫。设为 ``False`` 可运行无强迫对照试验。
        case : int, default=1
            读取 GRD 强迫文件时的个例编号（从 1 开始）。
        **settings
            原版强迫生成字段（如 ``khpr``、``kvpr``、``xcnt``、``ycnt``、``xdil``、
            ``ydil``、``vamp``、``azmannual``、``otmp``、``out``）或 σ 层转换选项
            （如 ``sigma_convention="model_formula"``、``unit_policy``）。

        Returns
        -------
        LBM
            当前试验对象。

        Raises
        ------
        ValueError
            参数冲突或启用强迫时既无 ``file`` 也无生成/转换参数时抛出。

        Examples
        --------
        >>> model.forcing(file="f.t42.grd", case=1)
        >>> model.forcing(source="tendencies.nc", sigma_convention="model_formula")
        >>> model.forcing(enabled=False)
        """
        if source is not None:
            if file is not None:
                raise ValueError("forcing(source=...) conflicts with file=")
            from .forcing_conversion import serialize_input, serializable_options
            out = settings.pop("out", str(self.workdir / "forcing.grd"))
            conversion = {"mode": "sigma", "source": serialize_input(source, storage_dir=self.workdir / "inputs"),
                          "options": serializable_options(dict(settings, case=case))}
            return self.forcing(out=out, conversion=conversion, enabled=enabled)
        if file is not None:
            if settings:
                raise ValueError("forcing(file=...) sets integrate.steady and conflicts with " +
                                 ", ".join(f"forcing.{name}" for name in sorted(settings)))
            self._config.pop("forcing", None)
            self._config["integrate"]["steady"] = str(Path(file).resolve())
        elif settings:
            settings.setdefault("out", str(self.workdir / "forcing.grd"))
            self._config["forcing"] = normalize_config({"forcing": settings}, Path.cwd())["forcing"]
            self._config["integrate"].pop("steady", None)
        elif enabled:
            raise ValueError("provide file= or forcing generation settings")
        else:
            self._config.pop("forcing", None)
            self._config["integrate"].pop("steady", None)
        self._config["integrate"].update(steady_enabled=enabled, steady_case=case)
        return self

    def heating(self, *, lon=None, lat=None, radius=None, amplitude=None,
                sigma_peak=.5, vdil=17, data=None, vertical=None, **settings):
        """设置理想局地加热/冷却，或传入三维气压层加热场（对应原版 ``mkfrcng``）。

        Parameters
        ----------
        lon : float, optional
            理想热源中心经度（°E）。
        lat : float, optional
            理想热源中心纬度（°N，范围 ``[-90, 90]``）。
        radius : float or tuple of (float, float), optional
            经纬向半宽（度）。传单个数值表示两方向等宽，或传 ``(经向半宽, 纬向半宽)``。
        amplitude : float, optional
            理想加热峰值强度（K/day）。负值表示冷却。
        sigma_peak : float, default=0.5
            高斯垂直廓线峰值所在的 σ 层（越小高度越高）。
        vdil : float, default=17
            高斯垂直宽度系数；增大 ``vdil`` 会使加热层更窄。
        data : xarray.DataArray, str, pathlib.Path, or array-like, optional
            自备三维气压层静态加热资料，维度为 ``(pressure, lat, lon)``。
            使用时必须同时指定 ``vertical="pressure"``。
        vertical : {"pressure"}, optional
            使用 ``data`` 时必须设为 ``"pressure"``；理想热源时省略。
        **settings
            额外强迫参数或气压层转换选项。气压层模式默认
            ``unit_policy="convert"`` 且 ``regrid=True``，地面气压默认取自当前基本态，
            也可显式传 ``surface_pressure``、``terrain`` 等。

        Returns
        -------
        LBM
            当前试验对象。

        Raises
        ------
        ValueError
            理想加热参数缺失/非法，或气压层参数与理想加热参数混用时抛出。

        Examples
        --------
        >>> model.heating(lon=200, lat=10, radius=(30, 15), amplitude=8)
        >>> model.heating(data=ds["Q"], vertical="pressure")
        """
        if data is not None:
            if vertical != "pressure":
                raise ValueError("heating(data=...) requires vertical='pressure'")
            if radius is not None or amplitude is not None or sigma_peak != .5 or vdil != 17:
                raise ValueError("pressure heating conflicts with idealized heating parameters")
            from .forcing_conversion import serialize_input, serializable_options
            out = settings.pop("out", str(self.workdir / "forcing.grd"))
            auxiliaries = {}
            for key in ("surface_pressure", "terrain"):
                value = settings.pop(key, None)
                if value is not None:
                    auxiliaries[key] = serialize_input(value, storage_dir=self.workdir / "inputs")
            settings.setdefault("regrid", True)
            settings.setdefault("unit_policy", "convert")
            if lat is not None:
                settings["lat"] = lat
            if lon is not None:
                settings["lon"] = lon
            conversion = {"mode": "pressure", "source": serialize_input(data, storage_dir=self.workdir / "inputs"),
                          **auxiliaries,
                          "options": serializable_options(settings)}
            return self.forcing(out=out, conversion=conversion)
        if vertical is not None or any(v is None for v in (lon, lat, radius, amplitude)):
            raise ValueError("idealized heating requires lon, lat, radius and amplitude")
        import math
        from numbers import Real
        if isinstance(radius, Real) and not isinstance(radius, bool):
            xdil = ydil = radius
        else:
            try:
                xdil, ydil = radius
            except (TypeError, ValueError) as exc:
                raise ValueError("radius must be a half-width or a pair of longitude and latitude half-widths") from exc
        if not all(math.isfinite(x) for x in (lon, lat, xdil, ydil, amplitude, sigma_peak, vdil)):
            raise ValueError("heating parameters must be finite")
        if not -90 <= lat <= 90 or not 0 < sigma_peak <= 1 or vdil < 0:
            raise ValueError("invalid latitude, sigma peak, or vertical width")
        shape = dict(khpr=1, hamp=1., xcnt=lon % 360, ycnt=lat, xdil=xdil, ydil=ydil,
                     kvpr=2, vamp=amplitude, vcnt=sigma_peak, vdil=vdil, otmp=True)
        conflict = set(shape) & set(settings)
        if conflict:
            labels = {"khpr": "heating() default khpr=1",
                      "kvpr": "heating() default kvpr=2",
                      "hamp": "heating() default hamp=1.0",
                      "xcnt": "heating(lon=...)",
                      "ycnt": "heating(lat=...)",
                      "xdil": "heating(radius=...)",
                      "ydil": "heating(radius=...)",
                      "vamp": "heating(amplitude=...)",
                      "vcnt": "heating(sigma_peak=...)",
                      "vdi": "heating(vdil=...)",
                      "vdil": "heating(vdil=...)"}
            raise ValueError("heating() arguments conflict with forcing fields from **settings: " +
                             ", ".join(f"forcing.{name} conflicts with "
                                       f"{labels.get(name, 'a heating() argument')}"
                                       for name in sorted(conflict)))
        return self.forcing(**shape, **settings)

    def real_heating(self, source, *, units=None, lat=None, lon=None,
                     lat_units=None, lon_units=None, lat_dim=None, lon_dim=None,
                     assume_target=False, metadata=None, variable=None, **settings):
        """使用二维水平加热率场（K/day）配置强迫。

        Parameters
        ----------
        source : numpy.ndarray, xarray.DataArray, str, or pathlib.Path
            二维加热率数组、带坐标的 ``DataArray`` 或 NetCDF 文件路径。
        units : str, optional
            加热率单位（如 ``"K/day"``）；带单位的 ``DataArray`` 可省略。
        lat, lon : array-like, optional
            无坐标 NumPy 数组对应的纬度、经度坐标。
        lat_units, lon_units : str, optional
            纬度、经度单位。
        lat_dim, lon_dim : str, optional
            纬度、经度维度名。
        assume_target : bool, default=False
            确认无坐标的二维数组已位于 T42 网格（64×128，北到南、0°E 向东）时设为 ``True``。
        metadata : dict, optional
            记录数据来源等附加信息。
        variable : str, optional
            ``source`` 为 NetCDF 文件路径时，指定要读取的变量名。
        **settings
            垂直廓线等强迫生成字段，如 ``kvpr=2, vcnt=0.5, vdil=17``。

        Returns
        -------
        LBM
            当前试验对象。

        Examples
        --------
        >>> model.real_heating("heating.nc", variable="Q")
        >>> model.real_heating(q_2d, units="K/day", assume_target=True)
        """
        from .forcing_conversion import serialize_input, serializable_options

        conflict = {"khpr", "real_heat", "real_heat_input", "real_heat_provenance"} & set(settings)
        if conflict:
            raise ValueError("real_heating() arguments conflict with forcing fields from **settings: " +
                             ", ".join(f"forcing.{name} conflicts with real_heating() setting"
                                       for name in sorted(conflict)))
        if variable is not None:
            if not isinstance(source, (str, Path)):
                raise ValueError("variable= requires a NetCDF source path")
            source = {"path": source, "variable": variable}
        options = dict(units=units, lat=lat, lon=lon, lat_units=lat_units, lon_units=lon_units,
                       lat_dim=lat_dim, lon_dim=lon_dim, assume_target=assume_target,
                       metadata=metadata)
        entry = {"source": serialize_input(source, storage_dir=self.workdir / "inputs"),
                 "options": serializable_options(options)}
        return self.forcing(khpr=5, real_heat_input=entry, **settings)

    def output(self, **settings):
        """设置后处理输出选项（对应原版 ``gt2gr`` 阶段）。

        默认输出 20 个标准气压层（``opl=True``）并生成 NetCDF（``netcdf=True``）。

        Parameters
        ----------
        **settings
            ``postprocess`` 配置字段，常用包括：

            - ``opl`` (bool, default ``True``): ``True`` 输出气压层，``False`` 输出原生 σ 层。
            - ``pressure_levels_hpa`` (list of float, optional): 指定输出气压层（hPa）。
            - ``netcdf`` (bool, default ``True``): 是否生成 NetCDF 文件。
            - ``groups`` (list of dict, optional): 一次积分同时输出多组层次（如气压层+σ 层）。

        Returns
        -------
        LBM
            当前试验对象。

        Examples
        --------
        >>> model.output(pressure_levels_hpa=[850, 500, 200])
        >>> model.output(opl=False)
        """
        self._config.setdefault("postprocess", {}).update(settings)
        return self

    def configure(self, **integration_settings):
        """设置积分阶段选项（对应原版 ``tintgr`` / ``SYSIN``）。

        默认配置已对齐原版常用设定：``days=30``、40 分钟常规步长与
        ``intcal=120`` 自适应调步、标准线性阻尼与四阶水平扩散、``backend="auto"``。
        仅在需要修改某项时传入对应字段。

        Parameters
        ----------
        **integration_settings
            ``integrate`` 配置字段，常用包括：

            - ``days`` (int, default ``30``): 积分完整天数。
            - ``time_step`` (dict or TimeStep): 如 ``TimeStep(delt=20, intcal=0)``，
              也兼容 ``{"delt": 20, "tunit": "MIN", "intcal": 0}`` 字典。
            - ``dissipation`` (dict or Dissipation): 阻尼 (``ddragv``, ``ddragd``,
              ``ddragt``) 与扩散参数；也接受 ``Dissipation`` 对象。
            - ``initial`` (str or None): 初始扰动 GRD 文件路径，默认 ``None`` (零扰动)。
            - ``scale`` (float, default ``1.0``): 强迫整体倍率。
            - ``backend`` ({"auto", "python", "cpp"}, default ``"auto"``): 计算后端。
            - ``threads`` (int or None): C++ 后端线程数。
            - ``force_end_day`` (float or None): 指定停止施加定常强迫的模型日。
            - ``checks`` / ``monitor`` (bool, default ``False``): 范围检查 / 峰值风速记录。

        Returns
        -------
        LBM
            当前试验对象。
        """
        from .config import Dissipation, TimeStep
        settings = dict(integration_settings)
        for name, cls in (("time_step", TimeStep), ("dissipation", Dissipation)):
            if name not in settings:
                continue
            value = settings[name]
            if isinstance(value, cls):
                value = value.to_dict()
            if isinstance(value, dict):
                value = _strip_default_settings(value, cls)
            settings[name] = value
        normalized = normalize_config({"integrate": settings}, Path.cwd())
        self._config["integrate"].update(normalized["integrate"])
        return self

    def _time(self, days, dt_minutes):
        if days is not None:
            if self._config["integrate"].get("end_date") is not None:
                raise ValueError("integrate.days from the method argument conflicts with "
                                 "integrate.end_date in the existing configuration")
            self._config["integrate"]["days"] = days
        if dt_minutes is not None:
            self._config["integrate"]["time_step"] = {
                "delt": dt_minutes, "tunit": "MIN", "intcal": 0}

    def prepare_basic(self, *, resume=False):
        """单独执行背景态准备阶段并返回背景文件路径。

        Parameters
        ----------
        resume : bool, default=False
            设为 ``True`` 时复用通过校验的已有生成结果。

        Returns
        -------
        pathlib.Path
            背景态 Gtool3 文件路径。
        """
        if "basic" not in self._config:
            path = existing_stage_input(self._config, "basic")
            if not path.is_file():
                raise FileNotFoundError(f"background file does not exist: {path}")
            return path
        section = self._config["basic"]
        run_experiment({"basic": section}, "basic", resume=resume)
        return Path(section.get("cbs0") or section["cbs"])

    def prepare_forcing(self, *, resume=False):
        """单独执行强迫准备阶段并返回强迫文件路径。

        Parameters
        ----------
        resume : bool, default=False
            设为 ``True`` 时复用通过校验的已有生成结果。

        Returns
        -------
        pathlib.Path or None
            强迫 GRD 文件路径；关闭强迫时返回 ``None``。
        """
        if "forcing" not in self._config:
            path = existing_stage_input(self._config, "forcing")
            if path is not None and not path.is_file():
                raise FileNotFoundError(f"forcing file does not exist: {path}")
            return path
        section = self._config["forcing"]
        from .planning import forcing_stage_config
        stage = forcing_stage_config(self._config)
        if "integrate" in stage and "basic" in self._config:
            path = Path(stage["integrate"]["basic_state"])
            if not path.is_file():
                raise FileNotFoundError(f"background {path} is missing; call prepare_basic() first")
        run_experiment(stage, "forcing", resume=resume)
        return Path(section["out"])

    def integrate(self, *, days=None, dt_minutes=None, resume=False):
        """单独执行积分阶段（不含后处理）。

        Parameters
        ----------
        days : int, optional
            积分时长（天）；省略时沿用当前配置（默认 30）。
        dt_minutes : float, optional
            若传入，则改为固定时间步长（分钟，等价 ``intcal=0``）。
            省略时沿用默认 ``intcal=120`` 自适应调步。
        resume : bool, default=False
            设为 ``True`` 时从原积分目录检查点继续积分。

        Returns
        -------
        Result
            积分阶段的运行结果对象。
        """
        self._time(days, dt_minutes)
        config = self.to_config()
        return Result(run_experiment(config, "integrate", resume=resume))

    def postprocess(self, *, resume=False):
        """单独执行后处理阶段，将积分输出转换为 GRD 与 NetCDF。

        Parameters
        ----------
        resume : bool, default=False
            设为 ``True`` 时复用通过校验的已有结果。

        Returns
        -------
        Result
            后处理阶段的结果对象。
        """
        return Result(run_experiment(self.to_config(), "postprocess", resume=resume))

    def run(self, *, days=None, dt_minutes=None, resume=False):
        """一键执行完整试验：背景态 → 强迫 → 积分 → 后处理。

        Parameters
        ----------
        days : int, optional
            积分时长（天）；省略时沿用当前配置（默认 30）。
            已设置 ``end_date`` 时不能同时指定 ``days``。
        dt_minutes : float, optional
            若传入，则改为固定时间步长（分钟，等价 ``intcal=0``）。
            省略时沿用默认 ``intcal=120`` 自适应调步。
        resume : bool, default=False
            设为 ``True`` 时从原工作目录的检查点续跑。

        Returns
        -------
        Result
            包含运行记录与输出访问方法的结果对象。

        Examples
        --------
        >>> result = model.run(days=1)
        >>> ds = result.to_xarray()
        """
        self._time(days, dt_minutes)
        return Result(run_experiment(self.to_config(), "run", resume=resume))
