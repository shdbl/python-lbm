"""P1 30-day time-step sensitivity: monitored runs, daily-field differences and costs.

Five isolated runs share the WK T42L20 case: the original adaptive scheme and
fixed 5/10/15/20-minute steps (INTCAL=0). steps.csv wind_m_s is the per-step
grid-point max perturbation wind of the state at the start of the step. Daily
dayNN.npz fields are time means, so their magnitude is not an instantaneous
peak. Pressure-level diagnostics use the production S2P interpolation.
"""
import argparse
import csv
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
import numpy as np

from .pressure import LEVELS, Pressure
from .spectral import gauss64

REPO = Path(__file__).resolve().parents[1]
RUNS = (
    ("adaptive", "experiments/p1-adaptive.json", "scratch/step-sensitivity/adaptive"),
    ("fixed05", "experiments/p1-fixed05.json", "scratch/step-sensitivity/fixed05"),
    ("fixed10", "experiments/p1-fixed10.json", "scratch/step-sensitivity/fixed10"),
    ("fixed15", "experiments/p1-fixed15.json", "scratch/step-sensitivity/fixed15"),
    ("fixed20", "experiments/p1-fixed20.json", "scratch/step-sensitivity/fixed20"),
)
PAIRS = (
    ("adaptive", "fixed05"),
    ("fixed10", "fixed05"),
    ("fixed15", "fixed05"),
    ("fixed20", "fixed05"),
    ("fixed05", "adaptive"),
    ("fixed10", "adaptive"),
    ("fixed15", "adaptive"),
    ("fixed20", "adaptive"),
)
PERIODS = (("01-05", 1, 5), ("06-30", 6, 30), ("01-30", 1, 30))
LEVEL_NAMES = (850, 500, 200)
VARS = ("u", "v", "t", "z", "w")
WEIGHT = gauss64()[1][::-1, None]
BASELINE = REPO / "scratch/config-regression"


def run_configs():
    """Run the five configs concurrently, each with single-thread BLAS."""
    logs = REPO / "scratch/step-sensitivity/logs"
    logs.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    timing = {}
    running = {}
    for name, config, folder in RUNS:
        log_path = logs / f"{name}.log"
        stream = log_path.open("w", encoding="utf8")
        start = time.perf_counter()
        proc = subprocess.Popen([sys.executable, "-W", "error", "-m", "python_lbm",
                                 "integrate", config], cwd=REPO, env=env,
                                stdout=stream, stderr=subprocess.STDOUT)
        running[name] = (proc, stream, start, config, folder, log_path)
    failed = []
    while running:
        for name, (proc, stream, start, config, folder, log_path) in list(running.items()):
            code = proc.poll()
            if code is None:
                continue
            stream.close()
            seconds = time.perf_counter() - start
            timing[name] = seconds
            del running[name]
            if code:
                failed.append(f"{name} ({code}, {log_path})")
                continue
            folder = REPO / folder
            model_seconds = ((folder / "restart.npz").stat().st_mtime
                             - folder.stat().st_ctime)
            (folder / "timing.json").write_text(json.dumps(
                {"wall_seconds": model_seconds, "process_wall_seconds": seconds,
                 "method": "output folder creation to restart.npz write",
                 "concurrent": True,
                 "command": "python-lbm integrate " + config}, indent=2) + "\n", encoding="utf8")
            print(f"{name}: {model_seconds:.1f} s (process {seconds:.1f} s)", flush=True)
        time.sleep(0.5)
    if failed:
        raise SystemExit("failed: " + ", ".join(failed))
    return timing


def read_steps(folder):
    data = np.atleast_1d(np.genfromtxt(folder / "steps.csv", delimiter=",",
                                       names=True))
    return data


def log_seconds(name):
    path = REPO / "scratch/step-sensitivity/logs" / f"{name}.log"
    if not path.exists():
        return None
    lines = path.read_text(encoding="utf8", errors="replace").strip().splitlines()
    if not lines or len(lines[-1].split()) != 6:
        return None
    return float(lines[-1].split()[-1])


def describe_run(name, config, folder):
    folder = REPO / folder
    manifest = json.loads((folder / "run.json").read_text(encoding="utf8"))
    steps = read_steps(folder)
    step = steps["step"].astype(int)
    clock = steps["time_s"].astype(float)
    delta = steps["delta_s"].astype(float)
    wind = steps["wind_m_s"].astype(float)
    if not np.array_equal(step, np.arange(1, len(step) + 1)):
        raise ValueError(f"{name}: step numbers are not consecutive")
    if not (np.isfinite(clock).all() and np.isfinite(delta).all() and (delta > 0).all()):
        raise ValueError(f"{name}: invalid clock or step length")
    if not np.isfinite(wind).all():
        raise ValueError(f"{name}: missing or nonfinite step wind, monitor required")
    stop = int(manifest["duration_seconds"])
    if not np.isclose(clock[-1] + delta[-1], stop):
        raise ValueError(f"{name}: last step does not reach the requested duration")
    inistp = int(manifest["time_step"]["inistp"])
    if not (clock[:inistp] == 0).all() or (clock[inistp] != 0):
        raise ValueError(f"{name}: unexpected startup sub-step clocks")
    startup = [float(x) for x in delta[:inistp]]
    regular = delta[inistp:]
    changes = int(np.count_nonzero(np.diff(regular)))
    peak = int(np.argmax(wind))
    day = np.floor(clock / 86400).astype(int) + 1
    days = int(manifest["days"])
    daily = []
    for d in range(1, days + 1):
        index = np.flatnonzero(day == d)
        if not len(index):
            raise ValueError(f"{name}: day {d} has no steps")
        best = index[int(np.argmax(wind[index]))]
        daily.append(dict(run=name, day=d, max_instantaneous_wind_m_s=float(wind[best]),
                          step=int(step[best]), time_s=float(clock[best]),
                          steps_in_day=int(len(index))))
    timing_file = folder / "timing.json"
    wall = (json.loads(timing_file.read_text(encoding="utf8"))["wall_seconds"]
            if timing_file.exists() else None)
    internal = log_seconds(name)
    time_step = manifest["time_step"]
    config_data = json.loads((REPO / config).read_text(encoding="utf-8-sig"))
    fast = manifest.get("fast", config_data.get("integrate", {}).get("fast", False))
    summary = dict(
        run=name, config=config, folder=str(Path(folder).relative_to(REPO)).replace("\\", "/"),
        name=manifest.get("name"), days=days, fast=bool(fast),
        monitor=manifest.get("monitor"), scheme="adaptive" if time_step["intcal"] > 0 else "fixed",
        delt_min=time_step["delt"], tunit=time_step["tunit"], intcal=time_step["intcal"],
        inistp=inistp, steps=int(len(step)), startup_steps=startup,
        dt_min_regular_s=float(regular.min()), dt_max_regular_s=float(regular.max()),
        dt_changes=changes, end_time_s=float(clock[-1] + delta[-1]),
        peak_instantaneous_wind_m_s=float(wind[peak]), peak_step=int(step[peak]),
        peak_time_s=float(clock[peak]), peak_day=int(day[peak]),
        wall_seconds=wall, log_seconds=internal,
        seconds_per_day=None if wall is None else wall / days,
        seconds_per_step=None if wall is None else wall / len(step),
        finite=True,
    )
    return summary, daily


def load_day(folder, day, converter, indices):
    with np.load(folder / f"day{day:02d}.npz") as data:
        for key in data.files:
            if key != "duration" and not np.isfinite(data[key]).all():
                raise ValueError(f"{folder}: nonfinite {key} on day {day}")
        out = {name: converter.convert(data[name])[indices] for name in VARS}
        p = data["p"]
        out["p"] = p[0] if p.ndim == 3 else p
    return out


def metrics(x, y):
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    xm, ym = x == -999, y == -999
    valid = np.isfinite(x) & np.isfinite(y) & ~xm & ~ym
    mismatch = int(np.count_nonzero((xm != ym) | ~np.isfinite(x) | ~np.isfinite(y)))
    if not valid.any():
        return None
    d = np.where(valid, x - y, 0.0)
    w = np.broadcast_to(WEIGHT, valid.shape) * valid
    sw = float(w.sum())
    d2 = float((w * d * d).sum())
    ref2 = float((w * np.where(valid, y, 0.0) ** 2).sum())
    return dict(valid=int(valid.sum()), mismatch=mismatch, sw=sw, d2=d2, ref2=ref2,
                rms=math.sqrt(d2 / sw), rel_l2=math.sqrt(d2 / ref2) if ref2 > 0 else math.nan,
                max_abs=float(np.max(np.abs(d))), bias=float((w * d).sum() / sw))


def analyse():
    folders = {name: REPO / folder for name, _, folder in RUNS}
    runs = {}
    daily_wind = []
    for name, config, folder in RUNS:
        summary, daily = describe_run(name, config, folder)
        runs[name] = summary
        daily_wind.extend(daily)
    base = folders["adaptive"]
    ps = np.load(base / "basic_pressure.npy")
    if not np.isfinite(ps).all():
        raise ValueError("nonfinite basic surface pressure")
    converter = Pressure(ps)
    indices = [int(np.flatnonzero(LEVELS == lev)[0]) for lev in LEVEL_NAMES]
    accumulators = {}
    daily_rows = []
    fields = [(v, str(lev)) for v in VARS for lev in LEVEL_NAMES] + [("p", "surface")]
    for day in range(1, 31):
        data = {name: load_day(folders[name], day, converter, indices) for name in folders}
        for cand, ref in PAIRS:
            for var, level in fields:
                if var == "p":
                    x, y = data[cand]["p"], data[ref]["p"]
                else:
                    k = LEVEL_NAMES.index(int(level))
                    x, y = data[cand][var][k], data[ref][var][k]
                m = metrics(x, y)
                if m is None:
                    raise ValueError(f"no valid values for {cand}/{ref} {var}/{level} day {day}")
                daily_rows.append(dict(candidate=cand, reference=ref, day=day,
                                       variable=var, level=level, valid=m["valid"],
                                       mask_mismatch=m["mismatch"],
                                       rms=m["rms"], relative_l2=m["rel_l2"],
                                       max_abs=m["max_abs"], bias=m["bias"]))
                for period, lo, hi in PERIODS:
                    if not lo <= day <= hi:
                        continue
                    key = (cand, ref, period, var, level)
                    a = accumulators.get(key)
                    if a is None:
                        a = accumulators[key] = dict(
                            d2=0., ref2=0., sw=0., valid=0, mismatch=0, ndays=0,
                            max_abs=0., max_abs_day=None, max_rel=0.,
                            max_rel_day=None, max_rms=0., max_rms_day=None,
                            rel_sum=0.)
                    a["d2"] += m["d2"]; a["ref2"] += m["ref2"]; a["sw"] += m["sw"]
                    a["valid"] += m["valid"]; a["mismatch"] += m["mismatch"]
                    a["ndays"] += 1
                    if m["max_abs"] >= a["max_abs"]:
                        a["max_abs"], a["max_abs_day"] = m["max_abs"], day
                    if math.isfinite(m["rel_l2"]):
                        a["rel_sum"] += m["rel_l2"]
                        if m["rel_l2"] >= a["max_rel"]:
                            a["max_rel"], a["max_rel_day"] = m["rel_l2"], day
                    if m["rms"] >= a["max_rms"]:
                        a["max_rms"], a["max_rms_day"] = m["rms"], day
    period_rows = []
    for key, a in sorted(accumulators.items()):
        cand, ref, period, var, level = key
        period_rows.append(dict(
            candidate=cand, reference=ref, period=period, variable=var, level=level,
            valid_points=a["valid"], mask_mismatch=a["mismatch"],
            pooled_rms=math.sqrt(a["d2"] / a["sw"]),
            pooled_relative_l2=math.sqrt(a["d2"] / a["ref2"]) if a["ref2"] > 0 else math.nan,
            max_daily_relative_l2=a["max_rel"], max_daily_relative_l2_day=a["max_rel_day"],
            mean_daily_relative_l2=a["rel_sum"] / a["ndays"],
            max_daily_rms=a["max_rms"], max_daily_rms_day=a["max_rms_day"],
            max_abs_diff=a["max_abs"], max_abs_diff_day=a["max_abs_day"],
        ))
    baseline = check_baseline()
    reports = REPO / "reports"
    write_csv(reports / "timestep-runs.csv", list(runs.values()))
    write_csv(reports / "timestep-daily-wind.csv", daily_wind)
    write_csv(reports / "timestep-daily-differences.csv", daily_rows)
    write_csv(reports / "timestep-period-differences.csv", period_rows)
    summary = dict(runs=runs, baseline_check=baseline, periods=period_rows,
                   notes="wind_m_s is per-step instantaneous grid-point max of the start state; "
                         "dayNN.npz daily fields are time means and their magnitude is not an instantaneous peak")
    (reports / "timestep-summary.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf8")
    print(f"wrote {len(daily_rows)} daily and {len(period_rows)} period rows")
    return summary


def check_baseline():
    """Compare the monitored adaptive rerun with the existing regression baseline."""
    old, new = BASELINE, REPO / "scratch/step-sensitivity/adaptive"
    old_steps, new_steps = read_steps(old), read_steps(new)
    old_manifest = json.loads((old / "run.json").read_text(encoding="utf8"))
    new_manifest = json.loads((new / "run.json").read_text(encoding="utf8"))
    result = dict(
        baseline=str(old.relative_to(REPO)).replace("\\", "/"),
        steps_old=int(len(old_steps)), steps_new=int(len(new_steps)),
        time_equal=bool(np.array_equal(old_steps["time_s"], new_steps["time_s"])),
        delta_equal=bool(np.array_equal(old_steps["delta_s"], new_steps["delta_s"])),
        time_step_equal=old_manifest["time_step"] == new_manifest["time_step"],
        dissipation_equal=old_manifest["dissipation"] == new_manifest["dissipation"],
        max_daily_abs=0., max_daily_rel_l2=0., daily_finite=True, days=0,
    )
    for day in range(1, 31):
        with np.load(old / f"day{day:02d}.npz") as a, np.load(new / f"day{day:02d}.npz") as b:
            if set(a.files) != set(b.files):
                raise ValueError("baseline and rerun daily keys differ")
            for key in a.files:
                x, y = a[key], b[key]
                if not (np.isfinite(x).all() and np.isfinite(y).all()):
                    result["daily_finite"] = False
                    raise ValueError(f"nonfinite baseline check {key} day {day}")
                d = float(np.max(np.abs(x - y)))
                n = float(np.linalg.norm(y))
                rel = float(np.linalg.norm(x - y) / n) if n else 0.
                result["max_daily_abs"] = max(result["max_daily_abs"], d)
                result["max_daily_rel_l2"] = max(result["max_daily_rel_l2"], rel)
        result["days"] += 1
    return result


def write_csv(path, rows):
    if not rows:
        raise ValueError(f"no rows for {path}")
    with path.open("w", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: ("%.8g" % v if isinstance(v, float) else v)
                             for k, v in row.items()})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true", help="run the five integrations first")
    args = parser.parse_args()
    if args.run:
        run_configs()
    analyse()


if __name__ == "__main__":
    main()
