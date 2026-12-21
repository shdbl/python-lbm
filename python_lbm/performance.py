"""P8 CPU microbenchmarks, hardware/BLAS facts and serial/parallel comparison.

``micro`` measures the spectral transforms, integration kernels, diagnostics,
representative I/O and single-experiment wall time/peak working set.
``parallel`` runs a reproducible four-experiment batch serially and with
worker processes (isolated output directories) and verifies that every
numerical artifact hash matches.  Timed runs use single-threaded BLAS; the
environment snapshot is stored with every report.
"""
from __future__ import annotations

import argparse
from itertools import count
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import time

import numpy as np

from . import io, netcdf, pressure
from .batch import run_batch
from .config import Dissipation
from .dynamics import Dynamics, State
from .integrator import Stepper
from .manifest import (atomic_json, dependency_info, environment_info,
                       runtime_info, sha256_file, utc_now)
from .run import diagnostics
from .spectral import ScalarT42
from .vector import VectorT42

psutil = None


def _get_psutil():
    global psutil
    if psutil is None:
        try:
            import psutil as _psutil
            psutil = _psutil
        except ImportError:
            psutil = None
    return psutil

PROJECT = Path(__file__).resolve().parents[1]
DATA = PROJECT.parent
SCRATCH = PROJECT / "scratch"
THREAD_KEYS = ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS",
               "NUMEXPR_NUM_THREADS")


def _peak():
    psutil_mod = _get_psutil()
    if psutil_mod is None:
        return None
    info = psutil_mod.Process().memory_info()
    return int(getattr(info, "peak_wset", info.rss))


def _rss():
    psutil_mod = _get_psutil()
    if psutil_mod is None:
        return None
    return int(psutil_mod.Process().memory_info().rss)


def _temporary_dir(scratch, prefix):
    """Create a normal project-local directory (no 0o700 tempfile ACL)."""
    scratch = Path(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    path = scratch / f".{prefix}-{os.getpid()}-{time.time_ns()}"
    path.mkdir()
    return path


def hardware_info():
    physical = None
    affinity = None
    total = available = None
    psutil_mod = _get_psutil()
    if psutil_mod is not None:
        physical = psutil_mod.cpu_count(logical=False)
        try:
            total = int(psutil_mod.virtual_memory().total)
            available = int(psutil_mod.virtual_memory().available)
        except Exception:
            pass
        try:
            process = psutil_mod.Process()
            if hasattr(process, "cpu_affinity"):
                affinity = len(process.cpu_affinity())
        except Exception:
            pass
    return {
        "cpu": os.environ.get("PROCESSOR_IDENTIFIER") or "",
        "cpu_count_logical": os.cpu_count(),
        "cpu_count_physical": physical,
        "cpu_affinity_count": affinity,
        "memory_total_bytes": total,
        "memory_available_bytes": available,
        "runtime": runtime_info(),
        "dependencies": dependency_info(),
        "threads": {key: os.environ.get(key) for key in THREAD_KEYS},
    }


def measure(fn, repeats, rounds=5, warmup=1):
    """Return median/min/max seconds per call over interleaved rounds."""
    for _ in range(warmup):
        fn()
    samples = []
    for _ in range(rounds):
        started = time.perf_counter()
        for _ in range(repeats):
            fn()
        samples.append((time.perf_counter() - started) / repeats)
    return {"median_seconds": round(statistics.median(samples), 9),
            "min_seconds": round(min(samples), 9),
            "max_seconds": round(max(samples), 9),
            "rounds": rounds, "repeats": repeats}


def spectral_benchmark(repeats=10, rounds=5):
    scalar = ScalarT42()
    vector = VectorT42()
    rng = np.random.default_rng(20261218)
    grid = rng.normal(size=(20, 64, 128))
    u = rng.normal(size=(20, 64, 128))
    v = rng.normal(size=(20, 64, 128))
    spectra = scalar.analysis(grid)
    z, d = vector.analyze_wind(u, v)
    return {
        "scalar_analysis": measure(lambda: scalar.analysis(grid), repeats, rounds),
        "scalar_synthesis": measure(lambda: scalar.synthesis(spectra), repeats, rounds),
        "wind_analysis": measure(lambda: vector.analyze_wind(u, v), repeats, rounds),
        "wind_synthesis": measure(lambda: vector.wind(z, d), repeats, rounds),
        "gradient": measure(lambda: vector.gradient(spectra), repeats, rounds),
        "laplacian": measure(lambda: vector.laplacian(spectra), repeats, rounds),
    }


def integration_benchmark(repeats=3, rounds=3, diagnostic_repeats=5,
                          diagnostic_rounds=5):
    basic_state = State.from_gtool(io.basic())
    dyn = Dynamics(basic_state)
    steady = io.forcing()
    forcing = {key: value.astype(float) for key, value in steady.items()}
    stepper = Stepper(dyn, Dissipation())
    zero = dyn.basic.zero()
    new, prev, omega = stepper.step(zero, zero, 600.0, forcing, startup=False)
    return {
        "tendency": measure(lambda: dyn.tendency(zero, forcing), repeats, rounds),
        "step": measure(lambda: stepper.step(zero, zero, 600.0, forcing,
                                             startup=False), repeats, rounds),
        "diagnostics": measure(lambda: diagnostics(dyn, new, prev, omega),
                               diagnostic_repeats, diagnostic_rounds),
    }


def io_benchmark(scratch=None):
    scratch = Path(scratch) if scratch is not None else SCRATCH
    scratch.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(20261219)
    names = ("u", "v", "t", "p", "w", "z", "psi", "chi")
    daily = {name: rng.normal(size=(1, 64, 128) if name == "p"
                             else (20, 64, 128)) for name in names}
    basic_state = State.from_gtool(io.basic())
    tmp = _temporary_dir(scratch, "io")
    try:
        folder = Path(tmp) / "out"
        folder.mkdir()
        (folder / "run.json").write_text(
            json.dumps({"history": list(io.FIELDS)}), encoding="utf8")
        np.save(folder / "basic_pressure.npy", basic_state.p)
        np.savez(folder / "day01.npz", duration=86400, **daily)
        fields = {name: (daily[name][None] if name == "p"
                         else daily[name][None]) for name in io.FIELDS}
        grids_index = count()
        npz_path = Path(tmp) / "bench_day01.npz"

        def write_grids_once():
            io.write_grids(Path(tmp) / f"grids{next(grids_index)}.grd",
                           fields, io.FIELDS, 1)

        write_grids_once()
        grid_path = Path(tmp) / "grids0.grd"
        pressure_index = count()

        def pressure_once():
            pressure.export(folder, days=1,
                            filename=f"result{next(pressure_index)}.grd")

        pressure.export(folder, days=1, filename="result.grd")
        nc_index = count()

        def netcdf_once():
            netcdf.export(folder, days=1, filename="result.grd",
                          nc_name=f"pred{next(nc_index)}.nc")

        def read_npz():
            with np.load(npz_path) as data:
                return sum(float(np.sum(data[key])) for key in names)

        def read_grids():
            data = io.grids(grid_path, io.FIELDS, 1)
            return sum(float(np.sum(value)) for value in data.values())

        result = {
            "read_basic": measure(lambda: io.basic(), 5, 3),
            "read_forcing": measure(lambda: io.forcing(), 5, 3),
            "write_daily_npz": measure(
                lambda: np.savez(npz_path, duration=86400, **daily), 3, 3),
            "read_daily_npz": measure(read_npz, 3, 3),
            "write_grids_1day": measure(write_grids_once, 2, 3),
            "read_grids_1day": measure(read_grids, 3, 3),
            "pressure_export_1day": measure(pressure_once, 1, 3),
            "netcdf_export_1day": measure(netcdf_once, 1, 3),
            "sizes_bytes": {"daily_npz": (folder / "day01.npz").stat().st_size,
                            "grids_1day": grid_path.stat().st_size},
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return result


def _thread_env(threads=1):
    env = dict(os.environ)
    for key in THREAD_KEYS:
        env[key] = str(threads)
    return env


def run_once(days=1, fast=True, scratch=None):
    scratch = Path(scratch) if scratch is not None else SCRATCH
    scratch.mkdir(parents=True, exist_ok=True)
    tmp = _temporary_dir(scratch, "run")
    try:
        out = Path(tmp) / "run"
        sidecar = Path(tmp) / "timing.json"
        child = (f"import contextlib, io, json, time\n"
                 f"from pathlib import Path\n"
                 f"from python_lbm.run import run\n"
                 f"t0 = time.perf_counter()\n"
                 f"with contextlib.redirect_stdout(io.StringIO()):\n"
                 f"    run(Path({str(out)!r}), days={days}, fast={fast})\n"
                 f"Path({str(sidecar)!r}).write_text(json.dumps("
                 f"{{'run_wall_seconds': time.perf_counter()-t0}}), "
                 f"encoding='utf8')\n")
        stdout = Path(tmp) / "stdout.log"
        stderr = Path(tmp) / "stderr.log"
        started = time.perf_counter()
        with stdout.open("wb") as so, stderr.open("wb") as se:
            proc = subprocess.Popen([sys.executable, "-W", "error", "-c", child],
                                    cwd=PROJECT, env=_thread_env(1),
                                    stdout=so, stderr=se)
            psutil_mod = _get_psutil()
            process = psutil_mod.Process(proc.pid) if psutil_mod is not None else None
            peak = 0
            user = system = 0.0
            while proc.poll() is None:
                if process is not None:
                    try:
                        info = process.memory_info()
                        peak = max(peak, getattr(info, "peak_wset", info.rss))
                        times = process.cpu_times()
                        user, system = times.user, times.system
                    except Exception:
                        pass
                time.sleep(0.02)
            code = proc.wait()
            wall = time.perf_counter() - started
        if code != 0:
            tail = stderr.read_text(encoding="utf8", errors="replace")[-1200:]
            raise RuntimeError(f"single-experiment run failed ({code}): {tail}")
        cpu = user + system
        run_wall = None
        try:
            run_wall = json.loads(sidecar.read_text(encoding="utf8"))["run_wall_seconds"]
        except Exception:
            pass
        result = {"days": days, "fast": fast, "wall_seconds": round(wall, 3),
                "run_wall_seconds": round(run_wall, 3) if run_wall is not None else None,
                "peak_working_set_bytes": peak or None,
                "cpu_seconds": round(cpu, 3),
                "cpu_utilization_cores": round(cpu / wall, 3) if wall else None}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return result


def micro_benchmark(include_runs=True, scratch=None, run_rounds=2):
    started = time.perf_counter()
    spectral = spectral_benchmark()
    integration = integration_benchmark()
    diagnostics_bench = integration.pop("diagnostics")
    io_result = io_benchmark(scratch)
    memory = {"process_peak_working_set_bytes": _peak(),
              "process_rss_bytes": _rss()}
    runs = {}
    if include_runs:
        for _ in range(run_rounds):
            for fast in (True, False):
                key = "1day_fast" if fast else "1day_reference"
                runs.setdefault(key, {"days": 1, "fast": fast,
                                      "rounds": run_rounds, "samples": []})
                runs[key]["samples"].append(run_once(1, fast, scratch))
        for key, value in runs.items():
            samples = value["samples"]
            walls = [item["wall_seconds"] for item in samples]
            runs_wall = [item["run_wall_seconds"] for item in samples
                         if item["run_wall_seconds"] is not None]
            peaks = [item["peak_working_set_bytes"] for item in samples
                     if item["peak_working_set_bytes"]]
            cpus = [item["cpu_utilization_cores"] for item in samples
                    if item["cpu_utilization_cores"]]
            value["median_wall_seconds"] = round(statistics.median(walls), 3)
            value["median_run_wall_seconds"] = (
                round(statistics.median(runs_wall), 3) if runs_wall else None)
            value["peak_working_set_bytes"] = max(peaks) if peaks else None
            value["median_cpu_utilization_cores"] = (
                round(statistics.median(cpus), 3) if cpus else None)
    return {
        "schema_version": 1, "kind": "micro", "generated_at": utc_now(),
        "wall_seconds": round(time.perf_counter() - started, 3),
        "hardware": hardware_info(),
        "spectral": spectral, "integration": integration,
        "diagnostics": diagnostics_bench, "io": io_result,
        "memory": memory, "runs": runs,
    }


DEFAULT_CASES = (("scale100", 1.0), ("scale095", 0.95),
                 ("scale105", 1.05), ("scale090", 0.90))


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf8")


def _artifact_hashes(record):
    manifest_path = Path(record["manifest"])
    if not manifest_path.is_file():
        return {}
    manifest = json.loads(manifest_path.read_text(encoding="utf8"))
    output = Path(record["output"]).resolve()
    result = {}
    for item in manifest.get("outputs", []):
        path = Path(item["path"]).resolve()
        name = path.name
        if name.endswith(".log") or name.endswith(".manifest.json"):
            continue
        try:
            relative = str(path.relative_to(output))
        except ValueError:
            relative = str(path)
        result[relative] = item["sha256"]
    return result


def parallel_comparison(root=None, workers=4, cases=None, days=1,
                        memory_per_job_bytes=256 * 1024 * 1024,
                        memory_limit_bytes=2048 * 1024 * 1024):
    if cases is None:
        cases = DEFAULT_CASES
    if root is None:
        root = SCRATCH / f"p8-parallel-{time.strftime('%Y%m%d-%H%M%S')}"
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=False)
    specs = {}
    for mode in ("serial", "parallel"):
        base = root / mode
        (base / "configs").mkdir(parents=True)
        jobs = []
        for name, scale in cases:
            out = base / "outputs" / name
            config = {"integrate": {
                "out": str(out),
                "basic_state": str(DATA / "input/ncepwin.t42l20"),
                "steady": str(DATA / "input/f.t42.grd"),
                "days": days, "name": f"P8 {name}", "scale": scale,
                "fast": True}}
            _write_json(base / "configs" / f"{name}.json", config)
            jobs.append({"name": name, "config": f"configs/{name}.json",
                         "stage": "integrate"})
        spec = {"schema_version": 1, "name": f"p8-{mode}", "stage": "integrate",
                "jobs": jobs, "max_workers": 1 if mode == "serial" else workers,
                "memory_per_job_bytes": memory_per_job_bytes,
                "memory_limit_bytes": memory_limit_bytes,
                "blas_threads": 1, "report": "batch-report.json"}
        path = base / "batch.json"
        _write_json(path, spec)
        specs[mode] = path
    serial = run_batch(specs["serial"])
    parallel = run_batch(specs["parallel"])
    jobs = {}
    all_identical = True
    for name, _ in cases:
        serial_job = next(job for job in serial["jobs"] if job["name"] == name)
        parallel_job = next(job for job in parallel["jobs"] if job["name"] == name)
        ok = serial_job["status"] == "succeeded" and parallel_job["status"] == "succeeded"
        left = _artifact_hashes(serial_job) if ok else {}
        right = _artifact_hashes(parallel_job) if ok else {}
        differences = sorted(
            key for key in set(left) | set(right)
            if left.get(key) != right.get(key))
        identical = ok and not differences
        all_identical = all_identical and identical
        jobs[name] = {"identical": identical, "differences": differences,
                      "artifacts": sorted(left) if ok else [],
                      "sha256": left if ok else {}}
    speedup = {}
    if serial["wall_seconds"] and parallel["wall_seconds"]:
        speedup["wall_ratio"] = round(serial["wall_seconds"] / parallel["wall_seconds"], 3)
    for key in ("jobs_per_minute", "steps_per_second"):
        a, b = serial["summary"].get(key), parallel["summary"].get(key)
        if a and b:
            speedup[key + "_ratio"] = round(b / a, 3)
    return {
        "schema_version": 1, "kind": "parallel", "generated_at": utc_now(),
        "root": str(root), "workers": workers,
        "cases": [{"name": name, "scale": scale, "days": days,
                   "stage": "integrate", "fast": True} for name, scale in cases],
        "serial_report": str(specs["serial"].with_name("batch-report.json")),
        "parallel_report": str(specs["parallel"].with_name("batch-report.json")),
        "serial": {"summary": serial["summary"], "status": serial["status"]},
        "parallel": {"summary": parallel["summary"], "status": parallel["status"]},
        "speedup": speedup,
        "consistency": {"all_identical": all_identical, "jobs": jobs},
        "hardware": hardware_info(),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m python_lbm.performance")
    parser.add_argument("mode", nargs="?", choices=("micro", "parallel"),
                        default="micro")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--days", type=int, default=1)
    parser.add_argument("--no-runs", action="store_true")
    args = parser.parse_args(argv)
    if args.mode == "micro":
        result = micro_benchmark(include_runs=not args.no_runs)
    else:
        result = parallel_comparison(root=args.root, workers=args.workers,
                                     days=args.days)
    if args.out is not None:
        atomic_json(args.out, result, exclusive=True)
        print(json.dumps({"out": str(args.out), "kind": result["kind"],
                          "wall_seconds": result.get("wall_seconds"),
                          "status": result.get("parallel", {}).get("status"),
                          "speedup": result.get("speedup")}, indent=2))
    else:
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
