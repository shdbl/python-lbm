"""用已有背景态和强迫，分阶段积分、输出并读取结果。"""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import mkdtemp
from python_lbm import LBM, Result


def setup(root, args):
    model = LBM(workdir=root)
    model.basic_state(file=args.basic.resolve())
    model.forcing(file=args.forcing.resolve(), case=1)
    # 同一个强迫文件可以按比例放大或减弱，不改原文件。
    model.configure(days=1, start_date=[2001, 1, 1, 0, 0, 0], scale=args.scale,
                    backend="auto", threads=2, time_step={"delt": 20, "tunit": "MIN", "intcal": 0})
    if args.history:
        # 保留 Gtool 历史和周期重启输出。该选项不能同时使用每日断点续跑。
        model.configure(history_files={"t": {"file": "temperature.hist"}},
                        history_defaults={"tintv": 1, "tunit": "DAY"},
                        restart_schedule={"file": "Restart.amat", "tintv": 1, "tunit": "DAY"})
        model.output(opl=False, select=["t"])
    else:
        # 一次积分，分别保存气压层和模式层。
        model.output(groups=[
            dict(opl=True, pressure_levels_hpa=[850, 500, 200], pressure_interpolation="linear",
                 filename="pressure.grd", nc_name="pressure.nc"),
            dict(opl=False, filename="sigma.grd", nc_name="sigma.nc")])
    return model


def execute(root, model, history):
    config = model.save_config(root / "case.yaml")
    model.validate()
    model.integrate()
    print("完成天数", model.status()["progress"]["completed_days"])
    model.postprocess()
    result = Result.open(root)
    for filename in (["prediction.nc"] if history else ["pressure.nc", "sigma.nc"]):
        with result.open_xarray(name=filename) as ds:
            print(filename, ds["t"].dims, ds["t"].shape)
    print("重读配置", LBM.from_config(config).status()["integration"]["status"])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("basic", type=Path)
    parser.add_argument("forcing", type=Path)
    parser.add_argument("--scale", type=float, default=1.)
    parser.add_argument("--history", action="store_true")
    args = parser.parse_args()
    root = Path(mkdtemp(prefix="run_", dir=Path.cwd()))
    print("试验目录", root)
    execute(root, setup(root, args), args.history)
