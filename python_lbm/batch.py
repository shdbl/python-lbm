"""Experiment-level parallel execution with isolated outputs and memory limits.

Each job is one experiment configuration executed in its own subprocess with
single-thread BLAS by default.  Output paths are planned before launch, must
not already exist, and must be disjoint across jobs.  A failed job leaves its
own failed manifest/partial artifacts untouched and is recorded in the batch
report; other jobs continue.  Per-job peak working set and CPU time are
sampled while the child runs, so the report can show throughput, memory and
CPU utilisation for serial and parallel schedules.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from .config import ConfigError
from .experiment import read_config
from .manifest import (atomic_json, code_info, dependency_info, environment_info,
                       file_record, runtime_info, utc_now)
from . import workflow

psutil = None


def _get_psutil():
    global psutil
    if psutil is None:
        try:
            import psutil as _psutil
            psutil = _psutil
        except ImportError:  # measurement degrades to wall time only
            psutil = None
    return psutil

PROJECT = Path(__file__).resolve().parents[1]
STAGES = ("basic", "forcing", "integrate", "postprocess", "redistribute", "run")
TOP_KEYS = {"schema_version", "name", "stage", "jobs", "max_workers",
            "memory_limit_bytes", "memory_per_job_bytes", "blas_threads", "report"}
JOB_KEYS = {"name", "config", "stage", "memory_bytes"}
MIB = 1 << 20
DEFAULT_MEMORY_PER_JOB = 256 * MIB
DEFAULT_MEMORY_LIMIT = 2048 * MIB
POLL_SECONDS = 0.05
SAMPLE_SECONDS = 0.5


def _positive_int(value, path):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(path, "must be a positive integer",
                          expected="positive integer", actual=value)
    return value


def _stage(value, path):
    if value not in STAGES:
        raise ConfigError(path, f"must be one of {', '.join(STAGES)}",
                          expected=list(STAGES), actual=value)
    return value


def _unknown_keys(value, allowed, path):
    if not isinstance(value, dict):
        raise ConfigError(path, "must be an object")
    extra = sorted(set(value) - set(allowed))
    if extra:
        raise ConfigError(path, f"unknown field(s): {', '.join(extra)}")


def load_batch(source, *, base_dir=None):
    """读取并校验批次清单（JSON/YAML 文件路径或字典）。

    Parameters
    ----------
    source : str, pathlib.Path, or mapping
        批次清单路径或字典对象。
    base_dir : str or pathlib.Path, optional
        解析相对路径时的基准目录。

    Returns
    -------
    dict
        已校验且规范化的批次配置字典。
    """
    if isinstance(source, (str, os.PathLike)):
        path = Path(source)
        raw = read_config(path)
        base = Path(base_dir).resolve() if base_dir is not None else path.resolve().parent
        origin = path.resolve()
    elif isinstance(source, dict):
        raw = copy.deepcopy(dict(source))
        base = Path(base_dir).resolve() if base_dir is not None else Path.cwd().resolve()
        origin = None
    else:
        raise ConfigError("$", "batch specification must be a mapping or a JSON/YAML path")
    _unknown_keys(raw, TOP_KEYS, "$")
    version = raw.get("schema_version", 1)
    if isinstance(version, bool) or version != 1:
        raise ConfigError("$.schema_version", "must be the integer 1",
                          expected=1, actual=version)
    stage = _stage(raw.get("stage", "run"), "$.stage")
    max_workers = _positive_int(raw.get("max_workers", min(4, os.cpu_count() or 1)),
                                "$.max_workers")
    per_job = _positive_int(raw.get("memory_per_job_bytes", DEFAULT_MEMORY_PER_JOB),
                            "$.memory_per_job_bytes")
    limit = raw.get("memory_limit_bytes", DEFAULT_MEMORY_LIMIT)
    if limit is not None:
        limit = _positive_int(limit, "$.memory_limit_bytes")
        if per_job > limit:
            raise ConfigError("$.memory_per_job_bytes",
                              "must not exceed memory_limit_bytes",
                              expected=f"<= {limit}", actual=per_job)
    blas_threads = _positive_int(raw.get("blas_threads", 1), "$.blas_threads")
    report = raw.get("report")
    if report is None:
        if origin is not None:
            report = str(origin.with_name(origin.stem + ".report.json"))
        else:
            report = str(base / "batch.report.json")
    elif not isinstance(report, (str, os.PathLike)) or not str(report).strip():
        raise ConfigError("$.report", "must be a non-empty path string")
    report = str((base / Path(report)).resolve())
    jobs_raw = raw.get("jobs")
    if not isinstance(jobs_raw, list) or not jobs_raw:
        raise ConfigError("$.jobs", "must be a non-empty list")
    jobs = []
    names = set()
    for index, item in enumerate(jobs_raw):
        prefix = f"$.jobs[{index}]"
        _unknown_keys(item, JOB_KEYS, prefix)
        config = item.get("config")
        if not isinstance(config, (str, os.PathLike)) or not str(config).strip():
            raise ConfigError(prefix + ".config", "must be a non-empty path string")
        config_path = str((base / Path(config)).resolve())
        name = item.get("name", Path(config).stem)
        if not isinstance(name, str) or not name:
            raise ConfigError(prefix + ".name", "must be a non-empty string")
        if Path(name).name != name:
            raise ConfigError(prefix + ".name", "must be a local file-stem name")
        if name in names:
            raise ConfigError(prefix + ".name", f"duplicate job name {name!r}")
        names.add(name)
        job_stage = _stage(item.get("stage", stage), prefix + ".stage")
        memory = _positive_int(item.get("memory_bytes", per_job), prefix + ".memory_bytes")
        if limit is not None and memory > limit:
            raise ConfigError(prefix + ".memory_bytes",
                              "must not exceed memory_limit_bytes",
                              expected=f"<= {limit}", actual=memory)
        jobs.append({"name": name, "config": config_path, "stage": job_stage,
                     "memory_bytes": memory,
                     "_explicit_memory": "memory_bytes" in item})
    name = raw.get("name", origin.stem if origin is not None else "batch")
    return {"schema_version": 1, "name": str(name), "stage": stage,
            "max_workers": max_workers, "memory_limit_bytes": limit,
            "memory_per_job_bytes": per_job, "blas_threads": blas_threads,
            "report": report, "jobs": jobs, "base": str(base),
            "spec_path": str(origin) if origin is not None else None}


def _error_record(exc, stage):
    return {"type": type(exc).__name__, "message": str(exc), "stage": stage}


def _plan_job(job):
    try:
        raw = read_config(job["config"])
        plan = workflow.plan_stage(job["stage"], raw, Path(job["config"]).parent)
        paths = {plan.manifest_path, plan.stdout_path, plan.stderr_path, plan.primary}
        paths.update(path for path, _ in plan.outputs)
        if plan.create_out is not None:
            paths.add(plan.create_out)
        return plan, {Path(p).resolve() for p in paths}
    except Exception as exc:  # config, input or existing-output preflight
        return None, exc


def _contains(folder, path):
    try:
        Path(path).relative_to(folder)
        return True
    except ValueError:
        return False


def _path_conflict(entries):
    """Return the first pair of equal or nested entries, if any."""
    for index, (label, path, is_dir) in enumerate(entries):
        for other, other_path, other_dir in entries[index+1:]:
            if label == other:
                continue
            if (path == other_path
                    or (is_dir and _contains(path, other_path))
                    or (other_dir and _contains(other_path, path))):
                return label, path, other, other_path
    return None


def _job_record(job, log_dir):
    return {
        "name": job["name"], "config": job["config"], "stage": job["stage"],
        "status": "pending", "returncode": None, "started_at": None,
        "finished_at": None, "wall_seconds": None, "model_wall_seconds": None,
        "manifest": None, "output": None,
        "memory_estimate_bytes": job["memory_bytes"], "memory_peak_bytes": None,
        "cpu_user_seconds": 0.0, "cpu_system_seconds": 0.0,
        "cpu_utilization_cores": None, "steps": None, "steps_per_second": None,
        "logs": {"stdout": str(log_dir / (job["name"] + ".stdout.log")),
                 "stderr": str(log_dir / (job["name"] + ".stderr.log"))},
        "error": None,
    }


def _steps(folder):
    path = Path(folder) / "steps.csv"
    if not path.is_file():
        return None
    with path.open("r", encoding="ascii", errors="replace") as stream:
        return max(0, sum(1 for _ in stream) - 1)


def _summary(records, batch, wall, max_concurrent):
    done = [r for r in records if r["status"] in ("succeeded", "failed")]
    succeeded = sum(r["status"] == "succeeded" for r in records)
    failed = sum(r["status"] == "failed" for r in records)
    cancelled = sum(r["status"] == "cancelled" for r in records)
    pending = sum(r["status"] == "pending" for r in records)
    cpu = sum(r["cpu_user_seconds"] + r["cpu_system_seconds"] for r in records)
    steps = sum(r["steps"] or 0 for r in records if r["status"] == "succeeded")
    peaks = [r["memory_peak_bytes"] for r in records if r["memory_peak_bytes"]]
    cores = os.cpu_count() or 1
    return {
        "jobs": len(records), "succeeded": succeeded, "failed": failed,
        "cancelled": cancelled, "pending": pending, "completed": len(done),
        "wall_seconds": round(wall, 3),
        "jobs_per_minute": round(60.0 * len(done) / wall, 3) if wall else None,
        "model_steps": steps,
        "steps_per_second": round(steps / wall, 3) if wall and steps else None,
        "cpu_seconds_total": round(cpu, 3),
        "cpu_utilization_cores": round(cpu / wall, 3) if wall else None,
        "cpu_utilization_percent": round(100.0 * cpu / wall / cores, 2) if wall else None,
        "max_concurrent_jobs": max_concurrent,
        "peak_working_set_bytes": max(peaks) if peaks else None,
        "memory_limit_bytes": batch["memory_limit_bytes"],
        "memory_per_job_bytes": batch["memory_per_job_bytes"],
    }


def run_batch(source, *, base_dir=None, report_path=None, max_workers=None,
              memory_limit_bytes=None, memory_per_job_bytes=None, blas_threads=None):
    """Run every job in a batch specification and return the saved report."""
    batch = load_batch(source, base_dir=base_dir)
    if max_workers is not None:
        batch["max_workers"] = _positive_int(max_workers, "max_workers")
    if memory_per_job_bytes is not None:
        batch["memory_per_job_bytes"] = _positive_int(memory_per_job_bytes,
                                                      "memory_per_job_bytes")
        for job in batch["jobs"]:
            if not job["_explicit_memory"]:
                job["memory_bytes"] = batch["memory_per_job_bytes"]
    if memory_limit_bytes is not None:
        batch["memory_limit_bytes"] = _positive_int(memory_limit_bytes,
                                                    "memory_limit_bytes")
    if blas_threads is not None:
        batch["blas_threads"] = _positive_int(blas_threads, "blas_threads")
    limit = batch["memory_limit_bytes"]
    if limit is not None and any(job["memory_bytes"] > limit for job in batch["jobs"]):
        raise ConfigError("$", "job memory estimate exceeds memory_limit_bytes")
    report_path = Path(report_path) if report_path is not None else Path(batch["report"])
    report_path = report_path.resolve()
    if report_path.exists():
        raise FileExistsError(f"report already exists: {report_path}")
    log_dir = report_path.with_name(report_path.stem + ".logs")
    if log_dir.exists():
        raise FileExistsError(f"batch log directory already exists: {log_dir}")

    plans = {}
    records = []
    failed_jobs = []
    for job in batch["jobs"]:
        plan, result = _plan_job(job)
        record = _job_record(job, log_dir)
        if plan is None:
            record["status"] = "failed"
            record["error"] = _error_record(result, "preflight")
            failed_jobs.append(record)
        else:
            record["manifest"] = str(plan.manifest_path)
            record["output"] = str(plan.primary)
            plans[job["name"]] = plan
        records.append(record)
    entries = []
    for job in batch["jobs"]:
        plan = plans.get(job["name"])
        if plan is None:
            continue
        paths = {plan.manifest_path, plan.stdout_path, plan.stderr_path, plan.primary}
        paths.update(path for path, _ in plan.outputs)
        if plan.create_out is not None:
            paths.add(plan.create_out)
        out_dir = None if plan.create_out is None else Path(plan.create_out).resolve()
        for path in paths:
            path = Path(path).resolve()
            entries.append((f"job {job['name']!r}", path,
                            out_dir is not None and path == out_dir))
    entries.append(("batch report", report_path, False))
    entries.append(("batch logs", log_dir.resolve(), True))
    conflict = _path_conflict(entries)
    if conflict is not None:
        left, left_path, right, right_path = conflict
        raise ConfigError("$.jobs", f"output paths overlap between {left} "
                          f"({left_path}) and {right} ({right_path})")

    shared_inputs = {}
    for job in batch["jobs"]:
        plan = plans.get(job["name"])
        if plan is None:
            continue
        for _, path in plan.inputs:
            key = str(Path(path).resolve())
            if key in shared_inputs:
                continue
            try:
                shared_inputs[key] = file_record(path)
            except OSError:
                # Let the child report the missing/unreadable input itself.
                continue
    code = code_info()
    runtime = runtime_info()
    dependencies = dependency_info()
    env = dict(os.environ)
    for key in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS",
                "NUMEXPR_NUM_THREADS"):
        env[key] = str(batch["blas_threads"])
    env["PYTHON_LBM_NUM_THREADS"] = "1"
    threads = environment_info()
    threads.update({key: env.get(key) for key in threads})

    report_path.parent.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(exist_ok=False)
    context_path = log_dir / "context.json"
    atomic_json(context_path, {
        "schema_version": 1,
        "sampled_at": utc_now(),
        "code": code,
        "runtime": runtime,
        "dependencies": dependencies,
        "environment": threads,
        "inputs": shared_inputs,
    }, exclusive=True)
    started = time.perf_counter()
    report = {
        "schema_version": 1, "name": batch["name"], "spec": batch["spec_path"],
        "status": "running", "started_at": utc_now(), "finished_at": None,
        "wall_seconds": None,
        "settings": {"default_stage": batch["stage"],
                     "max_workers": batch["max_workers"],
                     "memory_limit_bytes": batch["memory_limit_bytes"],
                     "memory_per_job_bytes": batch["memory_per_job_bytes"],
                     "blas_threads": batch["blas_threads"],
                     "report": str(report_path), "logs": str(log_dir),
                     "context": str(context_path)},
        "environment": {"runtime": runtime, "cpu_count": os.cpu_count(),
                        "threads": threads, "dependencies": dependencies,
                        "code": code,
                        "shared_input_hashes": len(shared_inputs),
                        "psutil": getattr(_get_psutil(), "__version__", None)},
        "summary": _summary(records, batch, 0.0, 0),
        "jobs": records,
    }
    atomic_json(report_path, report, exclusive=True)
    env["PYTHON_LBM_BATCH_CONTEXT"] = str(context_path)
    pending = [i for i, r in enumerate(records) if r["status"] == "pending"]
    running = []
    max_concurrent = 0
    report_dirty = False

    def sample(entry, force=False):
        process = entry["process"]
        if process is None:
            return
        now = time.perf_counter()
        if not force and now - entry["last_sample"] < SAMPLE_SECONDS:
            return
        entry["last_sample"] = now
        try:
            info = process.memory_info()
            peak = getattr(info, "peak_wset", info.rss)
            if entry["peak"] is None or peak > entry["peak"]:
                entry["peak"] = peak
            times = process.cpu_times()
            entry["user"] = times.user
            entry["system"] = times.system
        except Exception:
            pass

    def launch(index):
        record = records[index]
        job = batch["jobs"][index]
        stdout = open(record["logs"]["stdout"], "xb")
        stderr = open(record["logs"]["stderr"], "xb")
        command = [sys.executable, "-W", "error", "-m", "python_lbm",
                   job["stage"], job["config"]]
        started_at = time.perf_counter()
        proc = subprocess.Popen(command, cwd=PROJECT, env=env,
                                stdout=stdout, stderr=stderr)
        process = None
        psutil_mod = _get_psutil()
        if psutil_mod is not None:
            try:
                process = psutil_mod.Process(proc.pid)
            except Exception:
                process = None
        entry = {"index": index, "proc": proc, "stdout": stdout, "stderr": stderr,
                 "process": process, "start": started_at,
                 "peak": None, "user": 0.0, "system": 0.0, "last_sample": 0.0}
        running.append(entry)
        record["status"] = "running"
        record["started_at"] = utc_now()

    def finish(entry, code):
        running.remove(entry)
        sample(entry, force=True)
        record = records[entry["index"]]
        entry["stdout"].close()
        entry["stderr"].close()
        wall = time.perf_counter() - entry["start"]
        manifest = None
        manifest_path = record["manifest"]
        if manifest_path and Path(manifest_path).is_file():
            try:
                manifest = json.loads(Path(manifest_path).read_text(encoding="utf8"))
            except Exception:
                manifest = None
        ok = (code == 0 and isinstance(manifest, dict)
              and manifest.get("status") == "succeeded")
        record["status"] = "succeeded" if ok else "failed"
        record["returncode"] = code
        record["finished_at"] = utc_now()
        record["wall_seconds"] = round(wall, 3)
        record["memory_peak_bytes"] = entry["peak"]
        record["cpu_user_seconds"] = round(entry["user"], 4)
        record["cpu_system_seconds"] = round(entry["system"], 4)
        total_cpu = entry["user"] + entry["system"]
        record["cpu_utilization_cores"] = round(total_cpu / wall, 3) if wall else None
        if ok:
            record["model_wall_seconds"] = manifest.get("timing", {}).get("wall_seconds")
            steps = _steps(record["output"])
            record["steps"] = steps
            record["steps_per_second"] = (round(steps / wall, 3)
                                          if steps and wall > 0 else None)
        else:
            if isinstance(manifest, dict) and manifest.get("error"):
                record["error"] = manifest["error"]
            else:
                tail = ""
                try:
                    tail = Path(record["logs"]["stderr"]).read_text(
                        encoding="utf8", errors="replace")[-800:]
                except OSError:
                    pass
                record["error"] = {"type": "ChildProcessError",
                                   "message": tail or f"process exited with code {code}",
                                   "stage": "process", "exit_code": code}
        nonlocal report_dirty
        report_dirty = True

    try:
        while pending or running:
            for entry in list(running):
                sample(entry)
                code = entry["proc"].poll()
                if code is not None:
                    finish(entry, code)
            while pending:
                if len(running) >= batch["max_workers"]:
                    break
                used = (sum(batch["jobs"][e["index"]]["memory_bytes"] for e in running)
                        if limit is not None else 0)
                position = None
                for offset, index in enumerate(pending):
                    job = batch["jobs"][index]
                    if limit is None or used + job["memory_bytes"] <= limit:
                        position = offset
                        break
                if position is None:
                    break
                launch(pending.pop(position))
                max_concurrent = max(max_concurrent, len(running))
            if report_dirty:
                report["summary"] = _summary(
                    records, batch, time.perf_counter() - started, max_concurrent)
                atomic_json(report_path, report, exclusive=False)
                report_dirty = False
            if running:
                time.sleep(POLL_SECONDS)
            elif pending:
                # Cannot happen after validation, but keep a deadlock impossible.
                launch(pending.pop(0))
                max_concurrent = max(max_concurrent, len(running))
    except KeyboardInterrupt:
        for entry in list(running):
            try:
                entry["proc"].terminate()
                entry["proc"].wait(timeout=5)
            except Exception:
                pass
            record = records[entry["index"]]
            entry["stdout"].close()
            entry["stderr"].close()
            record["status"] = "failed"
            record["returncode"] = entry["proc"].returncode
            record["finished_at"] = utc_now()
            record["error"] = {"type": "KeyboardInterrupt",
                               "message": "batch interrupted", "stage": "process"}
        for index in pending:
            records[index]["status"] = "cancelled"
            records[index]["error"] = {"type": "KeyboardInterrupt",
                                       "message": "batch interrupted", "stage": "pending"}
        report["status"] = "failed"
        report["finished_at"] = utc_now()
        wall = time.perf_counter() - started
        report["wall_seconds"] = round(wall, 3)
        report["summary"] = _summary(records, batch, wall, max_concurrent)
        atomic_json(report_path, report, exclusive=False)
        raise
    wall = time.perf_counter() - started
    summary = _summary(records, batch, wall, max_concurrent)
    report["summary"] = summary
    report["status"] = "succeeded" if summary["failed"] == 0 and summary["cancelled"] == 0 else "failed"
    report["finished_at"] = utc_now()
    report["wall_seconds"] = round(wall, 3)
    atomic_json(report_path, report, exclusive=False)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m python_lbm.batch")
    parser.add_argument("spec", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--max-workers", type=int)
    parser.add_argument("--memory-limit-bytes", type=int)
    parser.add_argument("--memory-per-job-bytes", type=int)
    parser.add_argument("--blas-threads", type=int)
    args = parser.parse_args(argv)
    try:
        report = run_batch(args.spec, report_path=args.report,
                           max_workers=args.max_workers,
                           memory_limit_bytes=args.memory_limit_bytes,
                           memory_per_job_bytes=args.memory_per_job_bytes,
                           blas_threads=args.blas_threads)
    except (ConfigError, FileExistsError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2)
    summary = dict(report["summary"],
                   status=report["status"], report=report["settings"]["report"])
    print(json.dumps(summary, indent=2))
    if report["status"] != "succeeded":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
