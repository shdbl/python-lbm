"""从原版 T42 月气候场生成季节背景，默认冬季，可选择纬向平均。"""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import mkdtemp
from python_lbm import LBM, validate_basic, read_basic


def build(root, args):
    model = LBM(workdir=root)
    options = dict(months=tuple(args.months), zonal_mean=args.zonal,
                   cbs0=str(root / "season.t42l20"))
    if args.dataset == "NCEP":
        # 使用独立地面气压文件时，按原版取起始月记录。
        if args.ps:
            options.update(ousez=False, cncep2=str(args.ps.resolve()))
        else:
            options.update(ousez=True, calt=str(args.terrain.resolve()))
        model.basic_state(source="NCEP", cncep=str(args.data.resolve()), **options)
    else:
        model.basic_state(source="ERA40", cecm=str(args.data.resolve()),
                          calt=str(args.terrain.resolve()), **options)
    path = model.prepare_basic()
    validate_basic(path)
    u = read_basic(path).fields["u"]
    print(path, "同层同纬圈内的最大纬向风差 m/s", (u.max(axis=2)-u.min(axis=2)).max())


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=["NCEP", "ERA40"])
    parser.add_argument("data", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--terrain", type=Path)
    group.add_argument("--ps", type=Path)
    parser.add_argument("--months", nargs="+", type=int, default=[12, 1, 2])
    parser.add_argument("--zonal", action="store_true")
    args = parser.parse_args()
    if args.ps and args.dataset != "NCEP":
        parser.error("ERA40 请使用 --terrain")
    build(Path(mkdtemp(prefix="season_", dir=Path.cwd())), args)
