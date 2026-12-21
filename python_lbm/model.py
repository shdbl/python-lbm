"""High-level research interface over the validated experiment workflow."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import shutil

from .experiment import load_experiment, run_experiment
from .manifest import atomic_json
from .planning import existing_stage_input, normalize_config


class Result:
    """已完成试验的运行记录与输出文件访问接口。"""

    def __init__(self, manifest):
        self.manifest = copy.deepcopy(manifest)

    @classmethod
    def open(cls, source):
        """从试验目录、积分目录或成功 manifest 文件重新打开已完成结果。"""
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
        """返回运行记录中已规范化配置的独立副本。"""
        return copy.deepcopy(self.manifest["config"]["normalized"])

    def paths(self, kind=None):
        """返回产物路径元组；传入 kind 时只返回对应类型。"""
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
        """返回生成的 NetCDF 路径；指定 path 时以独占方式复制到新路径。"""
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
        """校验并按需打开 NetCDF 数据集；使用后请关闭返回的 Dataset。"""
        import xarray as xr
        options.setdefault("decode_timedelta", False)
        return xr.open_dataset(self._netcdf(name), **options)

    def to_xarray(self, *, name=None, **options):
        """加载完整的内存 xarray Dataset 并关闭底层文件。"""
        with self.open_xarray(name=name, **options) as dataset:
            return dataset.load()

    def heating_report(self):
        """校验强迫文件并返回实际离散格点上的温度强迫极值报告（K/day）。"""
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
    """Construct a T42L20 CLASSIC experiment using small research methods.

    All execution is delegated to run_experiment, including provenance,
    input validation and exclusive output creation.
    """

    def __init__(self, resolution="T42L20", workdir="lbm-experiment"):
        if resolution.upper() != "T42L20":
            raise ValueError("the CLASSIC backend currently supports T42L20")
        self.workdir = Path(workdir).resolve()
        self._config = {
            "integrate": {"out": str(self.workdir / "integration")},
            "postprocess": {"opl": True, "netcdf": True},
        }

    @classmethod
    def from_config(cls, source, *, base_dir=None):
        config = load_experiment(source, base_dir=base_dir)
        model = cls(workdir=Path(config["integrate"]["out"]).parent)
        model._config = copy.deepcopy(dict(config))
        return model

    def to_config(self):
        """返回完整试验配置的独立已校验字典副本。"""
        return copy.deepcopy(dict(load_experiment(self._config, stage="run")))

    def inspect(self, stage="run"):
        """查看所选阶段的有效配置、输入依赖与计划路径，不执行积分。"""
        from .research import inspect_experiment
        return inspect_experiment(self._config, stage)

    def validate(self, stage="run"):
        """检查配置合法性、新建输出路径冲突与输入文件依赖。"""
        from .research import inspect_experiment
        return inspect_experiment(self._config, stage, validate=True)

    def status(self):
        """读取已有阶段记录和最后完成的积分步数，不修改实验目录。"""
        from .research import experiment_status
        return experiment_status(self._config)

    def save_config(self, path):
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
        """Configure idealized heating or a static pressure-level data field."""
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
        """Configure a 2-D K/day input; preparation happens in the forcing stage."""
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
        """Configure the complete postprocess section using its public fields."""
        self._config.setdefault("postprocess", {}).update(settings)
        return self

    def configure(self, **integration_settings):
        """Set any advanced integrate fields, including dissipation and backend."""
        normalized = normalize_config({"integrate": integration_settings}, Path.cwd())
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
        if "basic" not in self._config:
            path = existing_stage_input(self._config, "basic")
            if not path.is_file():
                raise FileNotFoundError(f"background file does not exist: {path}")
            return path
        section = self._config["basic"]
        run_experiment({"basic": section}, "basic", resume=resume)
        return Path(section.get("cbs0") or section["cbs"])

    def prepare_forcing(self, *, resume=False):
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
        self._time(days, dt_minutes)
        config = self.to_config()
        return Result(run_experiment(config, "integrate", resume=resume))

    def postprocess(self, *, resume=False):
        return Result(run_experiment(self.to_config(), "postprocess", resume=resume))

    def run(self, *, days=None, dt_minutes=None, resume=False):
        self._time(days, dt_minutes)
        return Result(run_experiment(self.to_config(), "run", resume=resume))
