"""生成 YAML 和 JSON 两组试验，选择是否立即批量运行。"""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import mkdtemp
import json

import yaml
from python_lbm import LBM, Result, load_batch, run_batch


def configure(root, basic, name, latitude):
    # 每个试验有独立的强迫和积分目录，只共享同一份背景态。
    model = LBM(workdir=root / name)
    model.basic_state(file=basic)
    model.heating(lon=180, lat=latitude, radius=(30, 15), amplitude=2)
    model.configure(days=1, threads=2, backend="auto",
                    time_step={"delt": 40, "tunit": "MIN", "intcal": 120})
    model.output(pressure_levels_hpa=[850, 500, 200], pressure_interpolation="linear")
    return model


def plan(root, basic):
    jobs = []
    for name, latitude, suffix in [("equator", 0, "yaml"), ("north", 20, "json")]:
        model = configure(root, basic, name, latitude)
        path = model.save_config(root / f"{name}.{suffix}")
        # 从磁盘读回，检查实际要交给批处理的配置。
        restored = LBM.from_config(path)
        info = restored.inspect()["integration"]
        print(name, info["days"], "天，线程", info["threads"])
        restored.validate()
        jobs.append({"name": name, "config": path.name})
    batch = dict(schema_version=1, name="latitude", stage="run", jobs=jobs,
                 report="report.json", max_workers=2, blas_threads=1)
    # 两份清单描述同一组试验，任选一份运行。
    (root / "batch.yaml").write_text(yaml.safe_dump(batch, sort_keys=False), encoding="utf8")
    (root / "batch.json").write_text(json.dumps(batch, indent=2), encoding="utf8")
    for suffix in ("yaml", "json"):
        load_batch(root / f"batch.{suffix}")


def summarize(root):
    # 从批次报告找出失败的作业，只分析成功的试验。
    report = json.loads((root / "report.json").read_text(encoding="utf8"))
    for job in report["jobs"]:
        print(job["name"], job["status"], job.get("error"))
        if job["status"] == "succeeded":
            result = Result.open(root / job["name"])
            with result.open_xarray() as ds:
                print("三层气温扰动最大值 K", float(ds["t"].max()))
    if report["status"] != "succeeded":
        raise RuntimeError("请查看 report.json 中的失败原因")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["plan", "yaml", "json", "report"])
    parser.add_argument("path", type=Path, help="背景态文件，report 时填写批次目录")
    args = parser.parse_args()
    if args.task == "report":
        summarize(args.path.resolve())
    else:
        root = Path(mkdtemp(prefix="batch_", dir=Path.cwd()))
        print("批次目录", root)
        plan(root, args.path.resolve())
        if args.task != "plan":
            run_batch(root / f"batch.{args.task}")
            summarize(root)
