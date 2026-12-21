"""运行 python experiments.py all 或选择一项试验。无需外部气象资料。"""
import argparse
from pathlib import Path
from tempfile import mkdtemp

import numpy as np
from python_lbm import LBM, Result, TARGET_LAT, TARGET_LON, regrid_field, validate_basic
from python_lbm.io import FIELDS, grids
from python_lbm.make_basic import SIG20, save
from python_lbm.pressure import LEVELS


def background(path):
    # 无风、干燥、平坦地面。上下层温度不同，同一层水平温度一致。
    zeros = np.zeros((20, 64, 128))
    temperature = np.maximum(215., 288. * SIG20 ** 0.18)
    save({"GAU": zeros, "GAV": zeros, "GAQ": zeros,
          "GAT": zeros + temperature[:, None, None],
          "GAPS": np.full((1, 64, 128), 1000.)}, cbs0=path)
    validate_basic(path)


def pattern():
    # 假设收到一张全球 5° 网格的加热率图，西边加热，东边冷却。
    lat, lon = np.arange(90., -91., -5.), np.arange(0., 360., 5.)
    x, y = np.meshgrid(lon, lat)
    q = np.exp(-(y / 12)**2) * (np.exp(-((x-150)/20)**2) - np.exp(-((x-210)/20)**2))
    field, _ = regrid_field(q, lat=lat, lon=lon, lat_units="degrees_north",
                            lon_units="degrees_east", units="K/day")
    return field


def pressure_field():
    # 给每个格点增加气压维，覆盖模式顶和地面，明确物理单位。
    import xarray as xr
    levels = np.array([1100., 1000., 850., 500., 200., 100., 50., 10., 1.])
    profile = np.exp(-((levels - 500.) / 300.) ** 2)
    return xr.DataArray(profile[:, None, None] * pattern(), dims=("pressure", "lat", "lon"),
                        coords={"pressure": ("pressure", levels, {"units": "hPa"}),
                                "lat": ("lat", np.asarray(TARGET_LAT), {"units": "degrees_north"}),
                                "lon": ("lon", np.asarray(TARGET_LON), {"units": "degrees_east"})},
                        attrs={"units": "K/day"})


def setup(model: LBM, case):
    # 每组只改一项。无加热组直接关闭强迫。
    if case == "control":
        model.forcing(enabled=False)
    elif case in ("map", "warm", "cool"):
        # 在同一个目标网格分离正负部分，三次都用随高度不变的加热率。
        field = pattern()
        if case == "warm":
            field = np.maximum(field, 0)
        elif case == "cool":
            field = np.minimum(field, 0)
        model.real_heating(field, units="K/day", assume_target=True, kvpr=3, vamp=1)
    elif case == "pressure":
        model.heating(data=pressure_field(), vertical="pressure")
    else:
        model.heating(lon=180, lat=20 if case == "north" else 0,
                      radius=(30, 15), amplitude=4 if case == "double" else 2,
                      sigma_peak=.3 if case == "high" else .5, vdil=17)


def read(folder, days):
    # 重新打开已有试验。格点文件按日、气压层、纬度、经度排列。
    result = Result.open(folder)
    fields = grids(folder / "integration/result.grd", FIELDS, days=days)
    return result, fields


def layer(fields, name, pressure):
    values = fields[name][:, list(LEVELS).index(pressure)].astype(float)
    values[values == -999] = np.nan
    if not np.isfinite(values).any(axis=(1, 2)).all():
        raise ValueError(f"{name} 在 {pressure} hPa 有整日缺测")
    return values


def diagnose(fields):
    # 每天分别计算全球最大升温、最大水平风速扰动、最强上升处的气压速度。
    temp = layer(fields, "t", 500)
    speed = np.hypot(layer(fields, "u", 200), layer(fields, "v", 200))
    omega = layer(fields, "w", 500)
    for day in range(len(temp)):
        print(f"第 {day+1} 天  T500 最大 {np.nanmax(temp[day]):.4f} K  "
              f"风扰动 200 hPa 最大 {np.nanmax(speed[day]):.4f} m/s  "
              f"ω500 最小 {np.nanmin(omega[day]):.6g} hPa/s")
    return temp[0]


def run(root, case, days):
    folder = root / case
    model = LBM(workdir=folder)
    model.basic_state(file=root / "background.t42l20")
    setup(model, case)
    model.configure(days=days, time_step={"delt": 40, "tunit": "MIN", "intcal": 120})
    model.output(netcdf=False)
    print(case, model.inspect()["integration"]["days"], "天")
    model.validate()
    model.run()
    print("已完成天数", model.status()["progress"]["completed_days"])
    result, fields = read(folder, days)
    if case != "control":
        report = result.heating_report()
        print("强迫峰值", report["scaled_peak"], "K/day，σ =", report["sigma"])
    return diagnose(fields)


def main(task):
    root = Path(mkdtemp(prefix="LBM_", dir=Path.cwd()))
    print("试验目录", root)
    background(root / "background.t42l20")
    # 用同一次基准试验做对照。只比较第 1 天，避免混入时间差异。
    if task not in ("map", "pressure", "sum"):
        base = run(root, "base", 3 if task in ("all", "daily") else 1)
    for case in ("control", "double", "north", "high", "map", "pressure"):
        if task not in ("all", case) and not (task == "sum" and case == "map"):
            continue
        response = run(root, case, 1)
        if case == "map" and task in ("sum", "all"):
            warm = run(root, "warm", 1)
            cool = run(root, "cool", 1)
            # 比较相同格点的场，不能直接相加两个不同位置的最大值。
            residual = response - (warm + cool)
            print(f"叠加残差最大绝对值 {np.nanmax(abs(residual)):.3g} K")
        elif case == "double":
            error = np.linalg.norm(response - 2 * base) / np.linalg.norm(2 * base)
            print(f"相对两倍基准场的偏差 {100*error:.5g}%")
        elif case in ("north", "high"):
            print(f"差值场最大绝对值 {np.nanmax(abs(response - base)):.4f} K")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices="all daily control double north high map sum pressure".split())
    main(parser.parse_args().task)
