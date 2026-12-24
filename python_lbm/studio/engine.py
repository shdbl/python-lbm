"""Translate the narrow Studio request format to the public LBM API."""
from __future__ import annotations

import json
import math
import os
import sys
import time
import traceback
from pathlib import Path

import numpy as np

from .. import LBM
from ..pressure import LEVELS, Pressure

DEFAULTS = {
    "name": "西太平洋加热", "month": 12, "months": 3, "zonal": False,
    "lon": 145, "lat": 15, "rx": 30, "ry": 15, "amplitude": 8,
    "sigma": .5, "width": 17, "days": 15, "dt": 40, "adaptive": True,
    "scale": 1., "end": 0, "diffusion": .5, "backend": "auto", "threads": 0,
    "checks": False, "netcdf": True, "display": 0, "interval": 24, "replay": 200,
    "forcing": "heat", "profile": 2,
}
LIMITS = {
    "month": (1, 12), "months": (1, 12), "lon": (-180, 360), "lat": (-90, 90),
    "rx": (.1, 180), "ry": (.1, 90), "amplitude": (-100, 100),
    "sigma": (.01, 1), "width": (0, 200), "days": (1, 365),
    "dt": (1, 60), "scale": (-100, 100), "end": (0, 365),
    "diffusion": (.01, 100), "threads": (0, min(64, os.cpu_count() or 1)),
}
FIELDS = ("u", "v", "z", "t", "w", "p", "psi", "chi")


def validate(values):
    if not isinstance(values, dict) or values.keys() - DEFAULTS.keys():
        raise ValueError("配置中包含不支持的字段")
    cfg = {**DEFAULTS, **values}
    if type(cfg["replay"]) is not int or cfg["replay"] and cfg["replay"] not in LEVELS:
        raise ValueError("请选择有效的回放气压层或关闭回放记录")
    if cfg["forcing"] not in ("heat", "band", "vorticity", "divergence", "none"):
        raise ValueError("未知强迫类型")
    if type(cfg["profile"]) is not int or cfg["profile"] not in (1, 2, 3):
        raise ValueError("无效的垂直廓线")
    for key, name in (("interval", "保存频率"), ("display", "画面更新")):
        if type(cfg[key]) is not int or cfg[key] not in (0, 1, 3, 6, 24):
            raise ValueError(name + "可选每步、1、3、6 小时或仅日平均")
    name = cfg["name"]
    if not isinstance(name, str) or not name.strip() or len(name) > 36 or not name.isprintable():
        raise ValueError("试验名称需要 1 至 36 个可打印字符")
    if cfg["backend"] not in ("auto", "cpp", "python"):
        raise ValueError("未知计算后端")
    for key in ("adaptive", "zonal", "checks", "netcdf"):
        if type(cfg[key]) is not bool:
            raise ValueError(f"{key} 需要布尔值")
    for key, (low, high) in LIMITS.items():
        x = cfg[key]
        if key in ("dt", "days", "threads", "month", "months") and type(x) is not int:
            raise ValueError(f"{key} 需要整数")
        if type(x) not in (float, int) or not low <= x <= high or not math.isfinite(x):
            raise ValueError(f"{key} 需要在 {low} 和 {high} 之间")
    if cfg["end"] > cfg["days"]:
        raise ValueError("强迫截止日不能超过积分天数")
    if 1440 % cfg["dt"]:
        raise ValueError("步长需要能整除 1440 分钟")
    return cfg


def build(path, values):
    c = validate(values)
    model = LBM(workdir=path)
    months = [(c["month"] - 1 + i) % 12 + 1 for i in range(c["months"])]
    model.basic_state(source="NCEP", months=months, zonal_mean=c["zonal"])
    kind = c["forcing"]
    if kind == "none":
        model.forcing(enabled=False)
    else:
        # mkfrcng divides all components by seconds/day. The UI specifies
        # vorticity and divergence tendencies in 1e-5 s^-1 per day.
        factor = 1.e-5 if kind in ("vorticity", "divergence") else 1.
        model.forcing(khpr=2 if kind == "band" else 1, xcnt=c["lon"] % 360, ycnt=c["lat"],
                      xdil=c["rx"], ydil=c["ry"], hamp=1., kvpr=c["profile"],
                      vamp=c["amplitude"] * factor, vcnt=c["sigma"], vdil=c["width"],
                      otmp=kind in ("heat", "band"), ovor=kind == "vorticity",
                      odiv=kind == "divergence")
    model.configure(days=c["days"], name=c["name"], fast=True,
                    time_step={"delt": c["dt"], "tunit": "MIN",
                               "intcal": 120 if c["adaptive"] else 0},
                    dissipation={"tefold_days": c["diffusion"]},
                    backend=c["backend"], threads=c["threads"] or None,
                    checks=c["checks"], scale=c["scale"], force_end_day=c["end"] or None)
    model.output(netcdf=c["netcdf"])
    return model


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def frame(folder, day, level, field):
    """One little-endian float32 plane per component, north to south like NetCDF."""
    if level not in LEVELS or field not in (*FIELDS, "speed") or day < 1:
        raise ValueError("无效的层次、变量或日期")
    converter = Pressure(np.load(folder / "basic_pressure.npy", allow_pickle=False), [level])
    with np.load(folder / f"day{day:02d}.npz", allow_pickle=False) as daily:
        def plane(key):
            if key not in daily:
                return np.full((64, 128), np.nan, dtype="f4")
            a = daily[key] if key == "p" else converter.convert(daily[key])[0]
            return np.where(a == -999, np.nan, a)

        u, v = plane("u"), plane("v")
        if field == "speed":
            value = np.hypot(u, v)
        elif field in daily:
            value = u if field == "u" else v if field == "v" else plane(field)
        else:
            raise ValueError("此试验未输出该变量")
        return np.stack([u, v, value]).astype("<f4").tobytes()


def execute(path, stream=None):
    # Child owns the workflow and its stdout redirects. The HTTP process only
    # reads atomically published days and never imports the native stepper state.
    try:
        import psutil
        save(path / "worker.json", {"pid": os.getpid(), "born": psutil.Process().create_time()})
        from ..run import step_observer
        from .preview import Preview
        cfg = validate(read_json(path / "settings.json"))
        model = build(path, cfg)
        model.save_config(path / "experiment.json")
        print(f"准备 NCEP 基本态 · {cfg['forcing']} · {cfg['days']} 天", flush=True)
        if cfg["interval"] == 24 and not cfg["replay"] and stream is None:
            model.run()
        else:
            with Preview(path, cfg, stream) as writer:
                token = step_observer.set(writer)
                try:
                    model.run()
                finally:
                    step_observer.reset(token)
        print("积分与后处理完成", flush=True)
        save(path / "finished.json", {"state": "done", "time": time.time()})
    except Exception as exc:
        traceback.print_exc()
        save(path / "finished.json", {"state": "error", "time": time.time(), "error": str(exc)})
        raise SystemExit(1)


if __name__ == "__main__":
    directory = Path(sys.argv[1]).resolve()
    # Keep the native NetCDF path ASCII even under a Unicode archive root.
    # Only the dedicated worker may change directories, never the HTTP server.
    if os.name == "nt" and not str(directory).isascii():
        os.chdir(directory)
    if "--live" in sys.argv[2:]:
        # Reserve the inherited pipe for binary frames only. Forward normal
        # stdout (including native prints) to the worker's existing log file.
        with os.fdopen(os.dup(sys.stdout.fileno()), "wb") as pipe:
            os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
            execute(directory, pipe)
    else:
        execute(directory)
