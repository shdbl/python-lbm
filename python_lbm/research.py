"""Read-only research preflight using the actual workflow planner."""
from dataclasses import asdict
from pathlib import Path

from .experiment import load_experiment
from .planning import (_integration_days, _integration_settings, _plan,
                       existing_stage_input, forcing_stage_config)
from .workflow import _check_stage_capabilities


def _stage_config(config, stage):
    if stage == "forcing" and "forcing" in config:
        return forcing_stage_config(config)
    if stage == "basic" and "basic" in config:
        return {"basic": config["basic"]}
    return config


def _snapshot_references(value):
    if isinstance(value, dict):
        if value.get("kind") == "netcdf_snapshot":
            yield value
        else:
            for child in value.values():
                yield from _snapshot_references(child)
    elif isinstance(value, list):
        for child in value:
            yield from _snapshot_references(child)


def inspect_experiment(source, stage="run", *, base_dir=None, validate=False):
    """Report a stage's actual configuration, dependencies and planned paths.

    Validation checks fresh execution paths and snapshot identities. Dataset
    decoding, conversions and numerical checks remain part of execution.
    """
    from ._native import resolve_backend, resolve_threads
    from .config import Dissipation, TimeStep
    from .io import ROOT
    from .manifest import sha256_file

    config = load_experiment(source, base_dir=base_dir)
    if stage in ("basic", "forcing") and stage not in config:
        path = existing_stage_input(config, stage)
        role = "basic_state" if stage == "basic" else "steady"
        inputs = [] if path is None else [{"role": role, "path": str(path), "exists": path.is_file()}]
        if validate and path is not None and not path.is_file():
            raise FileNotFoundError(f"missing input file: {role}: {path}")
        return {"stage": stage, "config": dict(config), "inputs": inputs, "outputs": [],
                "manifest": None, "manifest_exists": False,
                "primary": str(path) if path is not None else None}
    selected = load_experiment(_stage_config(config, stage), stage=stage)
    if validate:
        _check_stage_capabilities(stage, selected)
    plan = _plan(stage, selected, config.base_dir, check_outputs=validate)
    inputs = [{"role": role, "path": str(path), "exists": path.is_file()}
              for role, path in plan.inputs]
    if validate:
        missing = [item for item in inputs if not item["exists"]]
        if missing:
            raise FileNotFoundError("missing input files: " + "; ".join(
                f"{item['role']}: {item['path']}" for item in missing))
        # Only identities for snapshots actually needed by the selected stage.
        input_paths = {item["path"] for item in inputs}
        for reference in _snapshot_references(selected.get("forcing", {})):
            if reference["path"] in input_paths:
                if sha256_file(reference["path"]) != reference["sha256"]:
                    raise ValueError(f"input snapshot hash mismatch: {reference['path']}")
    report = {"stage": stage, "config": dict(selected), "inputs": inputs,
              "outputs": [{"kind": kind, "path": str(path), "exists": path.exists()}
                          for path, kind in plan.outputs],
              "manifest": str(plan.manifest_path),
              "manifest_exists": plan.manifest_path.is_file(),
              "primary": str(plan.primary)}
    if stage in ("integrate", "run"):
        effective = _integration_settings(selected)
        options = TimeStep(**(effective.get("time_step") or {}))
        backend = resolve_backend(effective.get("backend", "auto"))
        report["integration"] = {
            "days": _integration_days(effective),
            "time_step": asdict(options),
            "adaptive": options.intcal > 0,
            "nominal_step_seconds": options.seconds(options.delt),
            "dissipation": asdict(Dissipation(**(effective.get("dissipation") or {}))),
            "backend": backend,
            "threads": resolve_threads(effective.get("threads")) if backend == "cpp" else None,
            "basic_state": str(effective.get("basic_state") or ROOT/"input/ncepwin.t42l20"),
            "steady": (str(effective.get("steady") or ROOT/"input/f.t42.grd")
                       if effective.get("steady_enabled", True) else None),
        }
    return report


def _recorded_stage(path):
    import json
    if not path.is_file():
        return {"status": "not_started", "manifest": str(path)}
    record = json.loads(path.read_text(encoding="utf8"))
    return {"status": record["status"], "stage": record["stage"],
            "manifest": str(path), "error": record.get("error")}


def _available_input(path):
    return {"status": ("disabled" if path is None else "available" if path.is_file() else "missing"),
            "path": str(path) if path is not None else None}


def _step_progress(folder):
    """Read only completed CSV rows, including when another process is writing."""
    import math
    progress = {"last_step": None, "last_step_time_seconds": None,
                "last_step_seconds": None, "max_sampled_wind_m_s": None,
                "completed_days": 0}
    progress["completed_days"] = sum(
        path.is_file() and path.stem[3:].isdigit() for path in folder.glob("day*.npz"))
    steps = folder / "steps.csv"
    if not steps.is_file():
        return progress
    with steps.open(encoding="ascii") as stream:
        if stream.readline().strip() != "step,time_s,delta_s,wind_m_s":
            return progress
        for line in stream:
            if not line.endswith("\n"):
                break
            step, clock, delta, wind = line.strip().split(",")
            progress.update(last_step=int(step), last_step_time_seconds=float(clock),
                            last_step_seconds=float(delta))
            if wind:
                sample = float(wind)
                previous = progress["max_sampled_wind_m_s"]
                if math.isfinite(sample) and (previous is None or sample > previous):
                    progress["max_sampled_wind_m_s"] = sample
    return progress


def experiment_status(config):
    """Read recorded status from existing files without changing the experiment."""
    config = load_experiment(config)
    integration = _integration_settings(config)
    folder = Path(integration["out"])
    result = {"integration": _recorded_stage(folder / "manifest.json"),
              "postprocess": _recorded_stage(folder / "postprocess.manifest.json"),
              "progress": _step_progress(folder), "requested_days": _integration_days(integration)}
    if "basic" in config:
        section = config["basic"]
        path = Path(section.get("cbs0") or section["cbs"])
        result["basic"] = _recorded_stage(path.with_name(path.name + ".manifest.json"))
    else:
        result["basic"] = _available_input(existing_stage_input(config, "basic"))
    if "forcing" in config:
        path = Path(config["forcing"]["out"])
        result["forcing"] = _recorded_stage(path.with_name(path.name + ".manifest.json"))
    else:
        result["forcing"] = _available_input(existing_stage_input(config, "forcing"))
    if (result["postprocess"]["status"] == "not_started"
            and result["integration"]["status"] == "succeeded"
            and result["integration"]["stage"] == "run"):
        result["postprocess"] = dict(result["integration"])
    return result
