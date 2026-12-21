"""python backgrounds.py [ideal|edit|era5|all] [输入文件]。在新目录写出背景态。"""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import mkdtemp

import numpy as np
import xarray as xr
from python_lbm import (BasicState, inspect_basic, validate_basic, read_basic, convert_basic,
                     write_basic_gtool, write_basic_netcdf, prepare_era5_basic, write_provenance)
from python_lbm.make_basic import SIG20, save


def ideal(root):
    # u、v、t、q 按 σ 层、纬度、经度排列。ps 只有纬度和经度。
    zero = np.zeros((20, 64, 128))
    temp = np.maximum(215., 288. * SIG20 ** .18)
    state = BasicState(fields=dict(u=zero.copy(), v=zero.copy(), q=zero.copy(),
                                   t=zero + temp[:, None, None], ps=np.full((64, 128), 1000.)))
    path = root / "still.t42l20"
    write_basic_gtool(state, path)
    validate_basic(path)
    return path


def edit(root, source):
    # 可从已有 Gtool 或符合基本态格式的 NetCDF 开始，保留原文件。
    print("输入格式", inspect_basic(source)["format"])
    validate_basic(source)
    before = read_basic(source)
    after = read_basic(source)
    # 在北纬 35°、σ=0.25 附近增加西风。利用广播让增量沿经度相同。
    lat = after.coordinates.lat[None, :, None]
    sigma = after.coordinates.sigma[:, None, None]
    jet = 15 * np.exp(-((lat - 35) / 12)**2 - ((sigma - .25) / .15)**2)
    after.fields["u"] = before.fields["u"] + jet
    validate_basic(after)
    write_basic_netcdf(after, root / "jet.nc")
    convert_basic(root / "jet.nc", root / "jet.t42l20", output_format="gtool")
    # 回读真正要送入积分的文件，核对改动范围。
    check = read_basic(root / "jet.t42l20")
    print("西风最大增量 m/s", (check.fields["u"] - before.fields["u"]).max())
    for name in ("v", "t", "q", "ps"):
        np.testing.assert_array_equal(check.fields[name], before.fields[name].astype("f4"))


def sample_era5():
    # 生成只有空间维的教学资料，用于演示 ERA5 预处理所需的变量、坐标与单位。
    levels = np.array([1000., 850., 500., 300., 200., 100.])
    ds = xr.Dataset(coords={"level": ("level", levels, {"units": "hPa"}),
                            "lat": ("lat", np.arange(90., -91., -5.), {"units": "degrees_north"}),
                            "lon": ("lon", np.arange(0., 360., 5.), {"units": "degrees_east"})})
    p = levels[:, None, None]
    surface = np.zeros((37, 72))
    zeros = np.zeros((6, 37, 72))
    for name, values, unit in [("u", zeros, "m s-1"), ("v", zeros, "m s-1"),
                               ("q", zeros, "kg kg-1"), ("t", 288*(p/1000)**.16, "K"),
                               ("z", 287*260*np.log(1000/p), "m2 s-2")]:
        ds[name] = (("level", "lat", "lon"), zeros + values, {"units": unit})
    ds["ps"] = (("lat", "lon"), surface + 100000., {"units": "Pa"})
    ds["terrain"] = (("lat", "lon"), surface, {"units": "m"})
    return ds


def era5(root, source):
    # 自备文件需先完成时段平均，变量名和维度与 sample_era5 一致。
    if source is None:
        source = root / "sample-mean.nc"
        sample_era5().to_netcdf(source)
    with xr.open_dataset(source) as ds:
        fields = {key: ds[key] for key in ("u", "v", "t", "z", "q", "ps")}
        values, record = prepare_era5_basic(fields, levels=ds.level.values,
                                            terrain=ds.terrain, ps_source="direct",
                                            metadata={"source": str(source)})
    save(values, cbs0=root / "mean.t42l20")
    write_provenance(root / "mean.json", record)
    validate_basic(root / "mean.t42l20")
    print("平均地面气压 hPa", values["GAPS"].mean())


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["ideal", "edit", "era5", "all"], nargs="?", default="all")
    parser.add_argument("source", type=Path, nargs="?")
    args = parser.parse_args()
    if args.source and args.task not in ("edit", "era5"):
        parser.error("带文件名时请选择 edit 或 era5")
    root = Path(mkdtemp(prefix="basic_", dir=Path.cwd()))
    print("输出目录", root)
    if args.task == "ideal":
        ideal(root)
    if args.task in ("edit", "all"):
        edit(root, args.source or ideal(root))
    if args.task in ("era5", "all"):
        era5(root, args.source)
