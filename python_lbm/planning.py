"""Resolve experiment paths and plan stage inputs and outputs without execution."""
from __future__ import annotations

import copy
from dataclasses import dataclass
import json
import os
from pathlib import Path

from .calendar import date, integration_seconds
from .config import ConfigError, validate_config
from .io import ROOT, pressure_source


def resolve_config(config, base):
    """Return a copy with every file/directory setting resolved against base."""
    data = copy.deepcopy(config)
    base = Path(base)

    def resolve(key, section):
        value = section.get(key)
        if isinstance(value, (str, os.PathLike)) and str(value):
            section[key] = str((base/Path(value)).resolve())
        elif value == "" and key == "terrain":
            section[key] = None

    for key in ("cncep", "cncep2", "cecm", "calt", "cbs0", "cbs", "intermediates"):
        if isinstance(data.get("basic"), dict):
            resolve(key, data["basic"])
    for key in ("out", "cfm", "real_heat"):
        if isinstance(data.get("forcing"), dict):
            resolve(key, data["forcing"])
    if isinstance(data.get("forcing"), dict) and "real_heat_input" in data["forcing"]:
        from .forcing_conversion import resolve_input
        entry = data["forcing"]["real_heat_input"]
        if isinstance(entry, dict) and "source" in entry:
            entry["source"] = resolve_input(entry["source"], base)
    if isinstance(data.get("forcing"), dict) and "conversion" in data["forcing"]:
        from .forcing_conversion import resolve_conversion
        resolve_conversion(data["forcing"]["conversion"], base)
    for key in ("out", "basic_state", "steady", "initial", "terrain"):
        if isinstance(data.get("integrate"), dict):
            resolve(key, data["integrate"])
    if isinstance(data.get("postprocess"), dict):
        def resolve_sources(section):
            sources = section.get("sources")
            if isinstance(sources, dict):
                section["sources"] = {k: str((base/Path(v)).resolve())
                                      if isinstance(v, (str, os.PathLike)) and str(v) else v
                                      for k, v in sources.items()}
        resolve_sources(data["postprocess"])
        groups = data["postprocess"].get("groups")
        if isinstance(groups, list):
            for group in groups:
                if isinstance(group, dict):
                    resolve_sources(group)
    for key in ("cdr", "cfo"):
        if isinstance(data.get("redistribute"), dict):
            resolve(key, data["redistribute"])
    return data


def normalize_config(config, base):
    """Return the declared configuration with all file paths made absolute."""
    return resolve_config(config, base)


@dataclass
class StagePlan:
    stage: str
    config: dict
    base: Path
    manifest_path: Path
    stdout_path: Path
    stderr_path: Path
    primary: Path
    outputs: list
    inputs: list
    create_out: Path | None = None


def _integration_settings(config):
    integration = dict(config.get("integrate", {}))
    if "basic" in config and config["basic"].get("cbs0") is not None:
        integration.setdefault("basic_state", config["basic"]["cbs0"])
    if "forcing" in config and "steady" not in integration:
        integration["steady"] = config["forcing"]["out"]
    return integration


def existing_stage_input(config, stage):
    """Effective existing file for a preparation stage with no generator."""
    integration = config.get("integrate", {})
    if stage == "basic":
        return Path(integration.get("basic_state") or ROOT/"input/ncepwin.t42l20")
    if stage == "forcing":
        if not integration.get("steady_enabled", True):
            return None
        return Path(integration.get("steady") or ROOT/"input/f.t42.grd")
    raise ValueError(f"not a preparation stage: {stage}")


def _basic_outputs(config):
    basic_section = config.get("basic", {})
    result = []
    for key, kind in (("cbs0", "basic_grd"), ("cbs", "basic_columns"),
                      ("intermediates", "basic_intermediates")):
        if basic_section.get(key) is not None:
            result.append((Path(basic_section[key]), kind))
    return result


def _history_sources(folder, integration):
    """Resolve per-field history filenames exactly as History does."""
    defaults = dict(integration.get("history_defaults") or {})
    result = {}
    for field, entry in (integration.get("history_files") or {}).items():
        effective = {"file": field} | defaults | (entry or {})
        result[field] = Path(folder)/effective["file"]
    return result


def _integration_days(integration):
    from .calendar_policy import policy_from_integration
    policy = policy_from_integration(integration)
    origin = date(integration.get("start_date") or [0, 1, 1, 0, 0, 0], policy)
    stop = integration_seconds(
        origin, days=integration.get("days", 30),
        end_date=integration.get("end_date"), duration=integration.get("duration"),
        duration_unit=integration.get("duration_unit", "DAY"), policy=policy)
    return int(stop // 86400)


def _run_outputs(integration):
    """Every file written by run.py inside its exclusive output folder."""
    folder = Path(integration["out"])
    result = [(folder/"run.json", "run_metadata"),
              (folder/"steps.csv", "steps"),
              (folder/"basic_pressure.npy", "basic_pressure")]
    for day in range(1, _integration_days(integration)+1):
        result.append((folder/f"day{day:02d}.npz", "daily_state"))
    restart = integration.get("restart", "restart.npz")
    if restart is not None:
        result.append((folder/restart, "restart"))
    for path in _history_sources(folder, integration).values():
        result.append((path, "history"))
    if integration.get("restart_schedule"):
        result.append((folder/integration["restart_schedule"].get("file", "Restart.amat"),
                       "restart"))
    return result


def _forcing_outputs(config):
    forcing_section = config["forcing"]
    result = [(Path(forcing_section["out"]), "forcing_grd")]
    if "conversion" in forcing_section:
        result.append((Path(forcing_section["out"] + ".provenance.json"), "forcing_provenance"))
    if "real_heat_input" in forcing_section:
        from .real_heating_input import provenance_path
        result.append((provenance_path(forcing_section["out"]), "forcing_real_heat_provenance"))
    if forcing_section.get("cfm") is not None:
        result.append((Path(forcing_section["cfm"]), "forcing_matrix"))
    return result


def _post_specs(config, integration):
    options = dict(config.get("postprocess", {}))
    groups = options.pop("groups", [{}])
    folder = Path(integration["out"])
    specs = []
    for group in groups:
        post = options | group
        filename = post.get("filename", "result.grd")
        nc_name = post.get("nc_name", "prediction.nc")
        write_nc = post.get("netcdf", True)
        sources = post.get("sources")
        history_sources = None
        if sources is None and integration.get("history_files"):
            history_sources = _history_sources(folder, integration)
        external_used = sources is not None or history_sources is not None
        effective = None
        if external_used:
            source_map = sources if sources is not None else history_sources
            select = post.get("select")
            effective = ({k: source_map[k] for k in select}
                         if select is not None else dict(source_map))
        specs.append(dict(post=post, filename=filename, nc_name=nc_name,
                          write_nc=write_nc, external=external_used, sources=effective))
    return folder, specs


def _postprocess_outputs(config, integration):
    from .pressure import metadata_required
    folder, specs = _post_specs(config, integration)
    result = []
    for spec in specs:
        result.append((folder/spec["filename"], "result_grd"))
        post = spec["post"]
        if spec["external"] or metadata_required(
                post.get("pressure_levels_hpa"),
                post.get("pressure_boundary", "gt2gr"),
                post.get("pressure_coordinate_name"),
                post.get("pressure_interpolation", "spline")):
            result.append((folder/(spec["filename"]+".json"), "metadata"))
        if spec["write_nc"]:
            result.append((folder/spec["nc_name"], "netcdf"))
    return result


def _add_inputs(result, role, path):
    if path is not None:
        result.append((role, Path(path)))


def _basic_inputs(config):
    result = []
    basic_section = config["basic"]
    if basic_section.get("cncep") is not None:
        _add_inputs(result, "cncep", basic_section["cncep"])
    if basic_section.get("cecm") is not None:
        _add_inputs(result, "cecm", basic_section["cecm"])
    for key in ("cncep2", "calt"):
        if basic_section.get(key) is not None:
            _add_inputs(result, "terrain" if key == "calt" else key, basic_section[key])
    return result


def _add_basic_dependency(result, role, path):
    _add_inputs(result, role, path)
    candidate = Path(str(path) + ".provenance.json")
    if candidate.is_file():
        _add_inputs(result, role + ":sidecar", candidate)


def forcing_stage_config(config):
    """Bind auto pressure to the effective background, independently of run duration."""
    from .forcing_conversion import uses_background
    stage = {"forcing": config["forcing"]}
    if uses_background(config["forcing"].get("conversion", {})):
        integration = _integration_settings(config)
        if "basic" in config and not integration.get("basic_state"):
            raise ValueError("automatic pressure requires a Gtool basic.cbs0 output or integrate.basic_state")
        stage["integrate"] = {key: integration[key] for key in
                              ("start_date", "init_window", "calendar", "perpet")
                              if key in integration}
        stage["integrate"]["basic_state"] = str(
            integration.get("basic_state") or ROOT/"input/ncepwin.t42l20")
    return stage


def _forcing_inputs(config, *, include_background=True):
    if "conversion" in config["forcing"]:
        from .forcing_conversion import conversion_inputs, uses_background
        conversion = config["forcing"]["conversion"]
        result = conversion_inputs(conversion)
        if include_background and uses_background(conversion):
            selection = forcing_stage_config(config)["integrate"]
            _add_basic_dependency(result, "forcing_conversion:background", selection["basic_state"])
        return result
    if "real_heat_input" in config["forcing"]:
        from .forcing_conversion import input_records
        return input_records(config["forcing"]["real_heat_input"]["source"], "real_heat_source")
    result = []
    pattern = config["forcing"].get("real_heat")
    if isinstance(pattern, (str, os.PathLike)):
        _add_inputs(result, "real_heat", pattern)
    return result


def _postprocess_inputs(config, integration, standalone):
    result = []
    folder, specs = _post_specs(config, integration)
    daily_added = False
    for spec in specs:
        if spec["external"] and (standalone or spec["post"].get("sources") is not None):
            for name, path in spec["sources"].items():
                _add_inputs(result, "postprocess_source:"+name, path)
        if standalone and not spec["external"] and not daily_added:
            run_path = folder/"run.json"
            days = _integration_days(integration)
            if run_path.is_file():
                try:
                    days = int(json.loads(run_path.read_text(encoding="utf8"))["days"])
                except (KeyError, TypeError, ValueError, OSError):
                    pass
            _add_inputs(result, "run_metadata", run_path)
            for day in range(1, days+1):
                _add_inputs(result, f"daily_state:day{day:02d}",
                            folder/f"day{day:02d}.npz")
            daily_added = True
        if spec["post"].get("opl", True):
            if standalone:
                explicit = integration.get("basic_state") if spec["external"] else None
                own_history = spec["external"] and spec["post"].get("sources") is None
                role, path = pressure_source(folder, explicit_basic=explicit,
                                             prefer_snapshot=own_history)
                if role == "basic_pressure":
                    _add_inputs(result, role, path)
                else:
                    _add_basic_dependency(result, role, path)
    return result


def _integration_inputs(config, integration, stage):
    result = []
    original = config.get("integrate", {})
    if stage == "run" and "basic" in config:
        result.extend(_basic_inputs(config))
    generated_basic = (stage == "run" and "basic" in config
                       and config["basic"].get("cbs0") is not None
                       and "basic_state" not in original)
    if stage == "run" and "forcing" in config:
        result.extend(_forcing_inputs(config, include_background=not generated_basic))
    if not generated_basic:
        _add_basic_dependency(result, "basic_state",
                              integration.get("basic_state") or ROOT/"input/ncepwin.t42l20")
    generated_steady = (stage == "run" and "forcing" in config
                        and "steady" not in original)
    if not generated_steady and integration.get("steady_enabled", True):
        steady = integration.get("steady") or ROOT/"input/f.t42.grd"
        _add_inputs(result, "steady", steady)
        sidecar = Path(str(steady) + ".provenance.json")
        converted = "conversion" in config.get("forcing", {}) and "steady" not in original
        if sidecar.is_file() or converted:
            _add_inputs(result, "steady_provenance", sidecar)
        from .real_heating_input import provenance_path
        heat_sidecar = provenance_path(steady)
        deferred = "real_heat_input" in config.get("forcing", {}) and "steady" not in original
        if heat_sidecar.is_file() or deferred:
            _add_inputs(result, "steady_real_heat_provenance", heat_sidecar)
    for key in ("initial", "terrain"):
        if integration.get(key) is not None:
            _add_inputs(result, key, integration[key])
    if stage == "run":
        result.extend(_postprocess_inputs(config, integration, standalone=False))
    return result


def _redistribute_inputs(config):
    section = config["redistribute"]
    cdr = Path(section["cdr"])
    nmax = section.get("nmax", 42)
    ntr = section.get("ntr", nmax)
    mmax = section.get("mmax", nmax)
    kmax = section.get("kmax", 20)
    oclassic = section.get("oclassic", True)
    names = [("v", kmax), ("d", kmax), ("t", kmax), ("p", 1)]
    if not oclassic:
        names.append(("q", kmax))
    result = []
    for m in range(ntr+1):
        for key, levels in names:
            for k in range(1, levels+1):
                result.append(("AMATRIX", cdr/f"MAT_{key}{k}"/f"AMATRIX{m}"))
    return result


def _check_outputs(plan):
    seen = {}
    if plan.create_out is not None and plan.create_out.exists():
        raise FileExistsError(f"output directory already exists: {plan.create_out}")
    for path, kind in plan.outputs:
        path = Path(path)
        if path == plan.manifest_path:
            raise ValueError(f"output name conflicts with manifest: {path}")
        if path in seen:
            raise ValueError(f"duplicate output path: {path}")
        seen[path] = kind
        if path.exists():
            raise FileExistsError(f"output already exists: {path}")
    if plan.manifest_path.exists():
        raise FileExistsError(f"manifest already exists: {plan.manifest_path}")


def _plan(stage, config, base, *, check_outputs=True):
    if stage == "redistribute":
        cfo = Path(config["redistribute"]["cfo"])
        primary = cfo
        manifest = cfo.with_name(cfo.name+".manifest.json")
        stdout = cfo.with_name(cfo.name+".stdout.log")
        stderr = cfo.with_name(cfo.name+".stderr.log")
        outputs = [(cfo, "redistribute_matrix"), (stdout, "log"), (stderr, "log")]
        inputs = _redistribute_inputs(config)
    elif stage == "basic":
        basic_section = config["basic"]
        primary = Path(basic_section.get("cbs0") or basic_section["cbs"])
        manifest = primary.with_name(primary.name+".manifest.json")
        stdout = primary.with_name(primary.name+".stdout.log")
        stderr = primary.with_name(primary.name+".stderr.log")
        outputs = _basic_outputs(config) + [(stdout, "log"), (stderr, "log")]
        inputs = _basic_inputs(config)
    elif stage == "forcing":
        dest = Path(config["forcing"]["out"])
        primary = dest
        manifest = dest.with_name(dest.name+".manifest.json")
        stdout = dest.with_name(dest.name+".stdout.log")
        stderr = dest.with_name(dest.name+".stderr.log")
        outputs = _forcing_outputs(config) + [(stdout, "log"), (stderr, "log")]
        inputs = _forcing_inputs(config)
    elif stage == "postprocess":
        integration = _integration_settings(config)
        folder = Path(integration["out"])
        if not folder.is_dir():
            raise FileNotFoundError(f"postprocess output directory does not exist: {folder}")
        primary = folder
        manifest = folder/"postprocess.manifest.json"
        stdout = folder/"postprocess.stdout.log"
        stderr = folder/"postprocess.stderr.log"
        outputs = (_postprocess_outputs(config, integration)
                   + [(stdout, "log"), (stderr, "log")])
        inputs = _postprocess_inputs(config, integration, standalone=True)
    elif stage in ("integrate", "run"):
        integration = _integration_settings(config)
        out = Path(integration["out"])
        primary = out
        manifest = out/"manifest.json"
        stdout = out/"stdout.log"
        stderr = out/"stderr.log"
        outputs = [(stdout, "log"), (stderr, "log")]
        outputs.extend(_run_outputs(integration))
        if stage == "run":
            for substage in ("basic", "forcing"):
                if substage in config:
                    child = _plan(substage, {substage: config[substage]}, base,
                                  check_outputs=False)
                    outputs.extend((path, "stage_log" if kind == "log" else kind)
                                   for path, kind in child.outputs)
                    outputs.append((child.manifest_path, "stage_manifest"))
            outputs.extend(_postprocess_outputs(config, integration))
        inputs = _integration_inputs(config, integration, stage)
    else:
        raise ConfigError("$", f"unknown stage {stage!r}")
    plan = StagePlan(stage, config, Path(base), manifest, stdout, stderr, primary,
                     outputs, inputs, out if stage in ("integrate", "run") else None)
    if check_outputs:
        _check_outputs(plan)
    return plan


def plan_stage(stage, config, base):
    """Validate and plan one stage without creating files or directories.

    Raises the same ConfigError / FileExistsError as ``run_stage`` does before
    execution.  Batch runners use the returned ``StagePlan`` for output
    collision checks and exclusive-output preflight.
    """
    validate_config(config, stage)
    return _plan(stage, normalize_config(config, base), base)


def _ensure_parents(plan):
    if plan.create_out is not None:
        plan.create_out.mkdir(parents=True, exist_ok=False)
    for path, _ in plan.outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
    plan.manifest_path.parent.mkdir(parents=True, exist_ok=True)
