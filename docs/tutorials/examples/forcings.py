"""生成并回读 CLASSIC 强迫。可用 map、pressure、sigma 读取自己的 NetCDF。"""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import mkdtemp
import numpy as np
import xarray as xr
from python_lbm import LBM, TARGET_LAT, TARGET_LON
from python_lbm.io import forcing
from python_lbm.vertical import SIG
from python_lbm.sigma_forcing import validate_forcing


def ideal(model, kind):
    # 各方案互相独立。振幅符号决定升温或降温，单位 K/day。
    if kind in ("heat", "cool"):
        model.heating(lon=150, lat=10, radius=(30, 15),
                      amplitude=2 if kind == "heat" else -2, sigma_peak=.5)
    elif kind == "belt":
        # 纬向均匀，中心北纬 10°，南北半宽 5°，垂直为正弦。
        model.forcing(khpr=2, ycnt=10, ydil=5, kvpr=1, vamp=2)
    elif kind == "profile":
        # 逐层给定 20 个值，从近地面到模式顶。下层冷却，中层加热。
        values = [-.5]*4 + [0.]*3 + [1., 1.5, 2., 1.5, 1.] + [0.]*8
        model.forcing(khpr=1, xcnt=150, ycnt=10, xdil=30, ydil=15,
                      kvpr=5, azmannual=values)


def sample(kind):
    # 用 5° 全球网格模拟自己的资料，二维或含气压维。σ 层示例直接用模式网格。
    lat, lon = np.arange(90., -91., -5.), np.arange(0., 360., 5.)
    if kind == "sigma":
        lat, lon = np.asarray(TARGET_LAT), np.asarray(TARGET_LON)
    ds = xr.Dataset(coords={"lat": ("lat", lat, {"units": "degrees_north"}),
                            "lon": ("lon", lon, {"units": "degrees_east"})})
    x, y = np.meshgrid(lon, lat)
    q = 2*np.exp(-((x-150)/20)**2 - ((y-10)/12)**2)
    if kind == "map":
        ds["Q"] = (("lat", "lon"), q, {"units": "K/day"})
    elif kind == "pressure":
        p = np.array([1100., 1000., 850., 500., 200., 100., 50., 10., 1.])
        ds["pressure"] = ("pressure", p, {"units": "hPa"})
        ds["Q"] = (("pressure", "lat", "lon"),
                   q * np.exp(-((p[:, None, None]-500)/300)**2), {"units": "K/day"})
    else:
        # σ 层可以分别指定涡度、散度、温度、对数地面气压倾向。
        ds["sigma"] = ("sigma", np.asarray(SIG), {"units": "1"})
        profile = np.sin(np.pi * np.asarray(SIG)[:, None, None])
        dims = ("sigma", "lat", "lon")
        ds["v"] = (dims, profile * q * 1e-11, {"units": "s-2"})
        ds["d"] = (dims, np.zeros_like(profile*q), {"units": "s-2"})
        ds["t"] = (dims, profile * q / 86400, {"units": "K s-1"})
        ds["p"] = (("lat", "lon"), np.zeros_like(q), {"units": "s-1"})
    return ds


def from_file(model, kind, source, variable):
    if kind == "map":
        # 水平结构取自文件，各层加热率相同。可换成 kvpr=2 的高斯廓线。
        model.real_heating(source, variable=variable, kvpr=3, vamp=1)
    elif kind == "pressure":
        # 使用背景态的地面气压换算到 σ 层，不另加垂直廓线。
        with xr.open_dataset(source) as ds:
            model.heating(data=ds[variable].load(), vertical="pressure",
                          unit_policy="convert", regrid=True)
    else:
        validate_forcing(source, sigma_convention="model_formula")
        model.forcing(source=str(source), sigma_convention="model_formula")


def generate(root, kind, args):
    model = LBM(workdir=root / kind)
    if kind in ("map", "pressure", "sigma"):
        if kind == "pressure":
            model.basic_state(file=args.basic.resolve())
        source = args.source
        if source is None:
            source = root / f"{kind}.nc"
            sample(kind).to_netcdf(source)
        from_file(model, kind, source.resolve(), args.variable)
    else:
        ideal(model, kind)
    # 只生成输入，不积分。GRD 内的温度倾向为 K/s。
    path = model.prepare_forcing()
    fields = forcing(path)
    heat = fields["t"] * 86400.
    print(kind, path, "K/day 范围", heat.min(), heat.max(),
          "涡度倾向绝对最大值 s^-2", abs(fields["v"]).max())


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    kinds = ["heat", "cool", "belt", "profile", "map", "pressure", "sigma"]
    parser.add_argument("kind", choices=kinds + ["all"])
    parser.add_argument("--source", type=Path)
    parser.add_argument("--variable", default="Q")
    parser.add_argument("--basic", type=Path)
    args = parser.parse_args()
    if args.kind in ("all", "pressure") and not args.basic:
        parser.error("气压层转换需要 --basic 背景态文件")
    if args.source and args.kind not in ("map", "pressure", "sigma"):
        parser.error("--source 仅用于 map、pressure 或 sigma")
    if args.variable != "Q" and (not args.source or args.kind == "sigma"):
        parser.error("--variable 仅用于自备二维或气压层文件")
    root = Path(mkdtemp(prefix="forcing_", dir=Path.cwd()))
    print("输出目录", root)
    for kind in (kinds if args.kind == "all" else [args.kind]):
        generate(root, kind, args)
