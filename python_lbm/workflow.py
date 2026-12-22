"""Stage dispatch, path resolution, isolation and traceable manifests."""
from __future__ import annotations

import copy
from contextlib import contextmanager, redirect_stdout, redirect_stderr
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback

import numpy as np

from .calendar import date, seconds
from .config import (ConfigError, Dissipation, TimeStep, WORKFLOW_FILES,
                     is_daily_output, validate_config)
from .io import ROOT, forcing
from .manifest import (SCHEMA_VERSION, atomic_json, code_info, dependency_info,
                       environment_info, file_record, run_id, runtime_info,
                       sha256_file, utc_now)

from .planning import (
    StagePlan, resolve_config, normalize_config, plan_stage, _plan,
    _integration_settings, _basic_outputs, _forcing_outputs, _run_outputs,
    _basic_inputs, _forcing_inputs, forcing_stage_config, _postprocess_outputs, _postprocess_inputs,
    _post_specs, _ensure_parents,
)

RESERVED = ("manifest.json", "stdout.log", "stderr.log")


def _canonical_sha(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf8")
    ).hexdigest()


def _verify_existing_inputs(existing_inputs, expected_records, *, require_all=False):
    """Ensure every expected input exists and matches the recorded sha256."""
    by_role_path = {(item.get("role"), item.get("path")): item for item in existing_inputs}
    expected_keys = {(rec["role"], rec["path"]) for rec in expected_records}
    for key in by_role_path:
        if key in expected_keys:
            continue
        if require_all or (key[0] in ("forcing_conversion:sidecar", "forcing_conversion:background:sidecar") and
                           any(role.startswith("forcing_conversion:") for role, _ in expected_keys)):
            raise ValueError(f"input mismatch on resume for {key[0]} ({key[1]})")
    for rec in expected_records:
        key = (rec["role"], rec["path"])
        prev = by_role_path.get(key)
        if prev is None or prev.get("sha256") != rec.get("sha256"):
            raise ValueError(
                f"input mismatch on resume for {rec['role']} ({rec['path']})"
            )


def _verify_recorded_outputs(outputs_records, required_paths=None):
    """Ensure every recorded (or required) output file exists and matches its sha256."""
    by_path = {str(Path(item["path"]).resolve()): item for item in outputs_records}
    targets = list(by_path.keys()) if required_paths is None else [
        str(Path(p).resolve()) for p in required_paths
    ]
    for target in targets:
        item = by_path.get(target)
        if item is None:
            raise FileNotFoundError(f"missing recorded output metadata for {target}")
        path = Path(target)
        if not path.is_file():
            raise FileNotFoundError(f"recorded output missing on disk: {path}")
        if sha256_file(path) != item.get("sha256"):
            raise ValueError(f"output hash mismatch on resume for {path}")


def _stage_subconfig_match(manifest, section_key, normalized_section):
    prev_norm = (manifest.get("config") or {}).get("normalized") or {}
    return _canonical_sha(prev_norm.get(section_key)) == _canonical_sha(normalized_section)


def _try_reuse_standalone_substage(stage_name, section_key, normalized, outputs_with_kinds,
                                  expected_inputs):
    """Check if a standalone sub-stage (basic/forcing) already succeeded with matching config/inputs/outputs."""
    if not outputs_with_kinds:
        return False
    primary = Path(outputs_with_kinds[0][0])
    manifest_path = primary.with_name(primary.name + ".manifest.json")
    if not manifest_path.is_file():
        return False
    try:
        sub_manifest = json.loads(manifest_path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return False
    if sub_manifest.get("status") != "succeeded":
        return False
    if not _stage_subconfig_match(sub_manifest, section_key, normalized.get(section_key)):
        return False
    if stage_name == "forcing":
        from .forcing_conversion import uses_background
        if uses_background(normalized["forcing"].get("conversion", {})):
            if not _stage_subconfig_match(sub_manifest, "integrate",
                                          forcing_stage_config(normalized)["integrate"]):
                return False
    # Verify inputs
    try:
        _verify_existing_inputs(sub_manifest.get("inputs", []), expected_inputs, require_all=True)
        _verify_recorded_outputs(
            sub_manifest.get("outputs", []),
            [p for p, _ in outputs_with_kinds],
        )
    except (FileNotFoundError, ValueError):
        return False
    return True


def _try_reuse_from_parent_outputs(normalized, section_key, outputs_with_kinds, expected_inputs):
    """Check if basic/forcing outputs exist and match an existing succeeded/failed run manifest."""
    return False


def _hash_inputs(inputs, result, cache=None):
    for role, path in inputs:
        resolved = str(path.resolve())
        record = {"role": role, "path": resolved}
        result.append(record)
        try:
            cached = cache.get(resolved) if isinstance(cache, dict) else None
            if isinstance(cached, dict):
                info = path.stat()
                if (cached.get("sha256") and cached.get("size") == info.st_size
                        and cached.get("mtime_ns") == info.st_mtime_ns):
                    record.update({key: cached[key]
                                   for key in ("sha256", "size", "mtime_ns")})
                    continue
            record.update(file_record(path))
        except Exception as exc:
            record["error"] = f"{type(exc).__name__}: {exc}"
            raise


def _batch_context():
    path = os.environ.get("PYTHON_LBM_BATCH_CONTEXT")
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class _Tee:
    def __init__(self, target, stream):
        self.target = target
        self.stream = stream

    def write(self, text):
        self.target.write(text)
        self.stream.write(text)
        return len(text)

    def flush(self):
        self.target.flush()
        self.stream.flush()

    def isatty(self):
        return getattr(self.target, "isatty", lambda: False)()

    def __getattr__(self, name):
        return getattr(self.target, name)


def _output_kind(path):
    name = path.name
    if name.endswith(".log"):
        return "log"
    if name == "run.json":
        return "run_metadata"
    if name == "steps.csv":
        return "steps"
    if name == "basic_pressure.npy":
        return "basic_pressure"
    if name == "resume_state.npz":
        return "checkpoint"
    if is_daily_output(name):
        return "daily_state"
    if name.endswith(".npz"):
        return "restart"
    if name.endswith(".nc"):
        return "netcdf"
    if name.endswith(".json"):
        return "metadata"
    if name.endswith(".grd"):
        return "grid"
    if name.endswith(".mat"):
        return "matrix"
    return "artifact"


def _collect_outputs(plan):
    manifest = plan.manifest_path.resolve()
    found = {}
    def add(path, kind=None):
        path = Path(path)
        if path.resolve() == manifest or not path.is_file():
            return
        if path in found:
            if kind is not None and found[path]["kind"] == "artifact":
                found[path]["kind"] = kind
            return
        record = file_record(path, kind=kind or _output_kind(path))
        found[path] = record
    for path, kind in plan.outputs:
        add(path, kind)
    if plan.stage in ("integrate", "run") and plan.create_out is not None:
        if plan.create_out.is_dir():
            for path in sorted(plan.create_out.rglob("*")):
                if path.is_file():
                    add(path, _output_kind(path))
    return [found[path] for path in sorted(found, key=str)]


def _error_record(exc, plan):
    frames = traceback.extract_tb(exc.__traceback__)
    where = f"{frames[-1].filename}:{frames[-1].lineno}" if frames else ""
    return {"type": type(exc).__name__, "message": str(exc), "where": where,
            "traceback_file": str(plan.stderr_path.resolve()), "exit_code": 1}


def _load_existing_manifest(path):
    if not path.is_file():
        raise FileNotFoundError(f"cannot resume; manifest does not exist: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot resume; invalid manifest {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"cannot resume; invalid manifest {path}")
    return data


def _reuse_non_integrate_stage(stage, normalized, plan, canonical_sha, input_records):
    existing = _load_existing_manifest(plan.manifest_path)
    if existing.get("status") != "succeeded":
        raise FileExistsError(
            f"cannot resume stage {stage!r} with status {existing.get('status')!r}; "
            "use a clean output path"
        )
    prev_sha = (existing.get("config") or {}).get("canonical_sha256")
    if prev_sha != canonical_sha:
        raise ValueError(
            f"configuration mismatch on resume for stage {stage!r}"
        )
    _verify_existing_inputs(existing.get("inputs", []), input_records, require_all=True)
    _verify_recorded_outputs(
        existing.get("outputs", []),
        [p for p, _ in plan.outputs],
    )
    reused = copy.deepcopy(existing)
    reused["resumed"] = True
    reused["skipped_stages"] = [stage]
    return reused


def _can_reuse_run_substage(stage_name, section_key, normalized, existing_parent_manifest,
                            outputs_with_kinds, expected_inputs):
    """Return True if a sub-stage (basic/forcing) can be safely skipped on resume."""
    if not outputs_with_kinds:
        return False
    # 1. Check standalone <primary>.manifest.json first
    if _try_reuse_standalone_substage(
            stage_name, section_key, normalized, outputs_with_kinds, expected_inputs):
        return True
    # 2. Check if the parent run manifest recorded these outputs & matching section
    if existing_parent_manifest is not None:
        if not _stage_subconfig_match(
                existing_parent_manifest, section_key, normalized.get(section_key)):
            return False
        try:
            _verify_existing_inputs(
                existing_parent_manifest.get("inputs", []), expected_inputs
            )
            _verify_recorded_outputs(
                existing_parent_manifest.get("outputs", []),
                [p for p, _ in outputs_with_kinds],
            )
            return True
        except (FileNotFoundError, ValueError):
            return False
    return False


def _missing_outputs(outputs_with_kinds):
    return [Path(p) for p, _ in outputs_with_kinds if not Path(p).is_file()]


def _check_stage_capabilities(stage, normalized):
    """Check execution capabilities without creating any artifacts."""
    from .constants import DEFAULT_CONSTANTS, coerce_constants
    custom_constants = (coerce_constants((normalized.get("integrate") or {})
                                         .get("constants")) != DEFAULT_CONSTANTS)
    if custom_constants:
        unsupported = []
        if stage in ("basic", "forcing", "postprocess", "run"):
            unsupported = [stage]
        if unsupported:
            raise NotImplementedError(
                "non-default NMPCON physical constants (integrate.constants) are "
                "not implemented for workflow stage(s): "
                + ", ".join(unsupported)
                + "; custom constants require the integrate stage "
                "(run_stage('integrate'), LBM.integrate() or CLI integrate); "
                "the automatic run postprocess is not constants-aware")

    integration_section = normalized.get("integrate") or {}
    if stage in ("integrate", "run") and integration_section:
        dissipation = integration_section.get("dissipation") or {}
        oraycl_enabled = (
            isinstance(dissipation, dict)
            and bool(dissipation.get("oraycl", False))
        )
        if oraycl_enabled:
            backend = integration_section.get("backend", "auto")
            from ._native import resolve_backend
            if resolve_backend(backend) == "cpp":
                raise NotImplementedError(
                    "wind-dependent Rayleigh damping (dissipation.oraycl / "
                    "NMHDIF.ORAYCL) is not implemented in the C++ native kernel; "
                    "use backend='python' for these experiments or disable oraycl")


def run_stage(stage, config, base, *, config_path=None, command=None,
              declared_config=None, config_format=None, resume=False):
    """校验并执行单个工作流阶段，返回该阶段的 manifest 字典。

    Parameters
    ----------
    stage : {"basic", "forcing", "integrate", "postprocess", "redistribute", "run"}
        要执行的阶段名称。
    config : dict
        原始试验配置字典。
    base : str or pathlib.Path
        解析相对路径时的基准目录。
    resume : bool, default=False
        设为 ``True`` 时尝试从已有检查点继续。

    Returns
    -------
    dict
        记录状态、输入输出哈希和产物的 manifest 字典。
    """
    validate_config(config, stage)
    base = Path(base)
    declared = copy.deepcopy(config if declared_config is None else declared_config)
    normalized = normalize_config(config, base)
    canonical_sha = _canonical_sha(normalized)
    _check_stage_capabilities(stage, normalized)

    if not resume:
        plan = _plan(stage, normalized, base, check_outputs=True)
        _ensure_parents(plan)
        return _run_fresh_stage(
            stage, config, normalized, declared, plan,
            config_path=config_path, command=command, config_format=config_format,
            canonical_sha=canonical_sha,
        )

    plan = _plan(stage, normalized, base, check_outputs=False)
    context = _batch_context()
    input_records = []
    _hash_inputs(plan.inputs, input_records, context.get("inputs") if context else None)

    if stage == "postprocess":
        existing_post = _load_existing_manifest(plan.manifest_path)
        if (existing_post.get("config") or {}).get("canonical_sha256") != canonical_sha:
            raise ValueError("configuration mismatch on resume for stage 'postprocess'")
        _verify_existing_inputs(existing_post.get("inputs", []), input_records, require_all=True)
        if _missing_outputs(_postprocess_outputs(normalized, _integration_settings(normalized))):
            return _run_resumed_stage(
                stage, config, normalized, declared, plan, existing_post,
                config_path=config_path, command=command, config_format=config_format,
                canonical_sha=canonical_sha, input_records=input_records,
                skip_integrate=True,
            )
    if stage in ("basic", "forcing", "redistribute", "postprocess"):
        return _reuse_non_integrate_stage(
            stage, normalized, plan, canonical_sha, input_records
        )

    # stage in ("integrate", "run") with resume=True
    integration = _integration_settings(normalized)
    out = Path(integration["out"])
    existing = _load_existing_manifest(plan.manifest_path) if plan.manifest_path.is_file() else None

    if existing is not None:
        prev_sha = (existing.get("config") or {}).get("canonical_sha256")
        if prev_sha != canonical_sha:
            raise ValueError(
                f"configuration mismatch on resume for stage {stage!r}"
            )
        # Verify external inputs that were present before interruption/completion.
        # Note: for stage == "run", if basic/forcing were already run, their inputs
        # are in `input_records`. For `basic_state` / `steady` generated by basic/forcing,
        # they are not in `_integration_inputs` when stage == "run".
        _verify_existing_inputs(existing.get("inputs", []), input_records, require_all=True)
        checkpoint = out / "resume_state.npz"
        if checkpoint.is_file() and any(
                Path(item["path"]).resolve() == checkpoint.resolve()
                for item in existing.get("outputs", [])):
            _verify_recorded_outputs(existing["outputs"], [checkpoint])

        if existing.get("status") == "succeeded":
            run_outs = _run_outputs(integration)
            post_outs = _postprocess_outputs(normalized, integration) if stage == "run" else []
            expected_outs = list(run_outs)
            if stage == "run":
                if "basic" in normalized:
                    expected_outs.extend(_basic_outputs(normalized))
                if "forcing" in normalized:
                    expected_outs.extend(_forcing_outputs(normalized))
                recorded_paths = {item["path"] for item in existing.get("outputs", [])}
                expected_outs.extend((path, kind) for path, kind in plan.outputs
                                     if kind in ("stage_manifest", "stage_log")
                                     and str(path.resolve()) in recorded_paths)
                expected_outs.extend(post_outs)
            try:
                _verify_recorded_outputs(
                    existing.get("outputs", []),
                    [p for p, _ in expected_outs],
                )
                reused = copy.deepcopy(existing)
                reused["resumed"] = True
                skipped = []
                if stage == "run":
                    if "basic" in normalized:
                        skipped.append("basic")
                    if "forcing" in normalized:
                        skipped.append("forcing")
                    skipped.extend(["integrate", "postprocess"])
                else:
                    skipped.append("integrate")
                reused["skipped_stages"] = skipped
                return reused
            except (FileNotFoundError, ValueError):
                # If stage == "run" and only postprocess outputs are missing while
                # integrate outputs are intact, run postprocess only.
                if stage == "run" and not _missing_outputs(run_outs):
                    post_paths = {Path(p) for p, _ in post_outs}
                    _verify_recorded_outputs(
                        existing.get("outputs", []),
                        [p for p, _ in expected_outs
                         if Path(p) not in post_paths or Path(p).exists()],
                    )
                    skipped = []
                    if "basic" in normalized:
                        skipped.append("basic")
                    if "forcing" in normalized:
                        skipped.append("forcing")
                    skipped.append("integrate")
                    return _run_resumed_stage(
                        stage, config, normalized, declared, plan, existing,
                        config_path=config_path, command=command,
                        config_format=config_format, canonical_sha=canonical_sha,
                        input_records=input_records,
                        skip_basic=("basic" in normalized),
                        skip_forcing=("forcing" in normalized),
                        skip_integrate=True,
                        skipped_stages=skipped,
                    )
                raise

    # Status is running or failed (or manifest missing while basic/forcing succeeded)
    skip_basic = False
    skip_forcing = False
    skipped_stages = []
    if stage == "run":
        if "basic" in normalized:
            b_outs = _basic_outputs(normalized)
            b_in_recs = []
            _hash_inputs(_basic_inputs(normalized), b_in_recs,
                         context.get("inputs") if context else None)
            if _can_reuse_run_substage("basic", "basic", normalized, existing, b_outs, b_in_recs):
                skip_basic = True
                skipped_stages.append("basic")
            elif existing is None and any(Path(p).exists() for p, _ in b_outs):
                raise FileExistsError(
                    "basic outputs already exist without a valid matching manifest"
                )
        if "forcing" in normalized:
            f_outs = _forcing_outputs(normalized)
            f_in_recs = []
            forcing_inputs = _forcing_inputs(normalized)
            background_ready = all(path.is_file() for role, path in forcing_inputs
                                   if role == "forcing_conversion:background")
            if background_ready:
                _hash_inputs(forcing_inputs, f_in_recs,
                             context.get("inputs") if context else None)
            if background_ready and _can_reuse_run_substage("forcing", "forcing", normalized, existing, f_outs, f_in_recs):
                skip_forcing = True
                skipped_stages.append("forcing")
            elif existing is None and any(Path(p).exists() for p, _ in f_outs):
                raise FileExistsError(
                    "forcing outputs already exist without a valid matching manifest"
                )

    if existing is None:
        # Fresh integrate/run with reusable basic/forcing sub-stages
        if out.exists():
            raise FileExistsError(f"output directory already exists without manifest: {out}")
        _ensure_parents_for_resumed(plan, skip_basic=skip_basic, skip_forcing=skip_forcing)
        return _run_fresh_stage(
            stage, config, normalized, declared, plan,
            config_path=config_path, command=command, config_format=config_format,
            canonical_sha=canonical_sha,
            skip_basic=skip_basic, skip_forcing=skip_forcing,
            skipped_stages=skipped_stages,
        )

    # Check if integrate itself already completed all days
    skip_integrate = False
    run_outs = _run_outputs(integration)
    if not _missing_outputs(run_outs):
        # Verify run_outs if they were recorded
        recorded_paths = {str(Path(item["path"]).resolve())
                          for item in existing.get("outputs", [])}
        if all(str(Path(p).resolve()) in recorded_paths for p, _ in run_outs):
            _verify_recorded_outputs(existing.get("outputs", []), [p for p, _ in run_outs])
            skip_integrate = True
            skipped_stages.append("integrate")

    # Verify generated basic/forcing files if they are being skipped in a run stage
    if skip_basic and "basic" in normalized:
        b_outs = _basic_outputs(normalized)
        for p, _ in b_outs:
            if not Path(p).is_file():
                raise FileNotFoundError(f"skipped basic output missing: {p}")
    if skip_forcing and "forcing" in normalized:
        f_outs = _forcing_outputs(normalized)
        for p, _ in f_outs:
            if not Path(p).is_file():
                raise FileNotFoundError(f"skipped forcing output missing: {p}")

    return _run_resumed_stage(
        stage, config, normalized, declared, plan, existing,
        config_path=config_path, command=command,
        config_format=config_format, canonical_sha=canonical_sha,
        input_records=input_records,
        skip_basic=skip_basic, skip_forcing=skip_forcing,
        skip_integrate=skip_integrate,
        skipped_stages=skipped_stages,
    )


def _ensure_parents_for_resumed(plan, *, skip_basic=False, skip_forcing=False):
    if plan.create_out is not None:
        plan.create_out.mkdir(parents=True, exist_ok=True)
    for path, kind in plan.outputs:
        if skip_basic and kind in ("basic_grd", "basic_columns", "basic_intermediates"):
            continue
        if skip_forcing and kind in ("forcing_grd", "forcing_matrix", "forcing_provenance", "forcing_real_heat_provenance"):
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
    plan.manifest_path.parent.mkdir(parents=True, exist_ok=True)


def _build_manifest(stage, config, normalized, declared, plan, *,
                    config_path=None, command=None, config_format=None,
                    canonical_sha=None, existing=None):
    started_at = utc_now()
    config_path = None if config_path is None else Path(config_path).resolve()
    config_sha = (sha256_file(config_path) if config_path is not None and config_path.exists()
                  else None)
    if config_sha is None:
        config_sha = hashlib.sha256(json.dumps(declared, sort_keys=True,
                                               ensure_ascii=False).encode("utf8")).hexdigest()
    if canonical_sha is None:
        canonical_sha = _canonical_sha(normalized)
    declared_sha = hashlib.sha256(json.dumps(declared, sort_keys=True,
                                             ensure_ascii=False).encode("utf8")).hexdigest()
    if config_format is None:
        if config_path is None:
            config_format = "mapping"
        else:
            config_format = "yaml" if config_path.suffix.lower() in (".yaml", ".yml") else "json"
    context = _batch_context()
    def sampled(key, fallback):
        value = context.get(key) if context else None
        return value if isinstance(value, dict) else fallback()
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "run_id": existing.get("run_id") if existing else run_id(),
        "name": ((config.get("integrate", {}).get("name") or plan.primary.name)
                 if stage in ("integrate", "run") else plan.primary.name),
        "stage": stage,
        "status": "running",
        "started_at": existing.get("started_at") if existing else started_at,
        "finished_at": None,
        "command": list(command) if command is not None else None,
        "cwd": str(Path.cwd()),
        "config": {
            "path": str(config_path) if config_path is not None else None,
            "format": config_format,
            "sha256": config_sha,
            "canonical_sha256": canonical_sha,
            "declared_sha256": declared_sha,
            "declared": declared,
            "normalized": normalized,
        },
        "code": sampled("code", code_info),
        "runtime": sampled("runtime", runtime_info),
        "dependencies": sampled("dependencies", dependency_info),
        "environment": sampled("environment", environment_info),
        "inputs": [],
        "outputs": [],
        "logs": {"stdout": str(plan.stdout_path.resolve()),
                 "stderr": str(plan.stderr_path.resolve())},
        "timing": {"wall_seconds": None},
        "error": None,
        "provenance": {"generator": "python_lbm.workflow", "schema_version": SCHEMA_VERSION},
    }
    return manifest, context


@contextmanager
def _stage_execution(plan, manifest, started, *, exclusive):
    """Own log resources and record stage success or failure once."""
    mode = "x" if exclusive else "a"
    with plan.stdout_path.open(mode, encoding="utf8") as stdout_log, \
            plan.stderr_path.open(mode, encoding="utf8") as stderr_log:
        atomic_json(plan.manifest_path, manifest, exclusive=exclusive)
        try:
            with redirect_stdout(_Tee(sys.stdout, stdout_log)), \
                    redirect_stderr(_Tee(sys.stderr, stderr_log)):
                yield
        except BaseException as exc:
            try:
                stderr_log.write(traceback.format_exc())
                stderr_log.flush()
            except Exception:
                pass
            manifest["status"] = "failed"
            manifest["error"] = _error_record(exc, plan)
            manifest["finished_at"] = utc_now()
            manifest["timing"]["wall_seconds"] = round(time.perf_counter()-started, 3)
            try:
                manifest["outputs"] = _collect_outputs(plan)
            except Exception:
                manifest["outputs"] = []
            atomic_json(plan.manifest_path, manifest, exclusive=False)
            raise
    manifest["status"] = "succeeded"
    manifest["finished_at"] = utc_now()
    manifest["timing"]["wall_seconds"] = round(time.perf_counter()-started, 3)
    manifest["outputs"] = _collect_outputs(plan)
    run_json = plan.create_out / "run.json" if plan.create_out is not None else None
    if run_json is not None and run_json.is_file():
        try:
            manifest["provenance"]["backend"] = json.loads(
                run_json.read_text(encoding="utf8")).get("backend")
        except (OSError, ValueError):
            pass
    atomic_json(plan.manifest_path, manifest, exclusive=False)


def _run_fresh_stage(stage, config, normalized, declared, plan, *,
                     config_path=None, command=None, config_format=None,
                     canonical_sha=None, skip_basic=False, skip_forcing=False,
                     skipped_stages=None):
    started = time.perf_counter()
    manifest, context = _build_manifest(
        stage, config, normalized, declared, plan,
        config_path=config_path, command=command, config_format=config_format,
        canonical_sha=canonical_sha,
    )
    if skipped_stages:
        manifest["resumed"] = True
        manifest["skipped_stages"] = list(skipped_stages)
    with _stage_execution(plan, manifest, started, exclusive=True):
        _hash_inputs(plan.inputs, manifest["inputs"],
                     context.get("inputs") if context else None)
        atomic_json(plan.manifest_path, manifest, exclusive=False)
        _execute(stage, normalized, plan,
                 skip_basic=skip_basic, skip_forcing=skip_forcing)
    return manifest


def _run_resumed_stage(stage, config, normalized, declared, plan, existing, *,
                       config_path=None, command=None, config_format=None,
                       canonical_sha=None, input_records=None,
                       skip_basic=False, skip_forcing=False,
                       skip_integrate=False, skipped_stages=None):
    started = time.perf_counter()
    integration = _integration_settings(normalized)
    reusable_post = set()
    if stage in ("run", "postprocess"):
        reusable_post = {Path(p) for p, _ in _postprocess_outputs(normalized, integration)
                         if Path(p).is_file()}
        _verify_recorded_outputs(existing.get("outputs", []), reusable_post)
    manifest, _ = _build_manifest(
        stage, config, normalized, declared, plan,
        config_path=config_path, command=command, config_format=config_format,
        canonical_sha=canonical_sha, existing=existing,
    )
    manifest["resumed"] = True
    manifest["skipped_stages"] = list(skipped_stages or [])
    manifest["inputs"] = list(input_records or [])
    _ensure_parents_for_resumed(plan, skip_basic=skip_basic, skip_forcing=skip_forcing)
    integration_started = any(Path(path).exists() for path, _ in _run_outputs(integration))
    integration_started = integration_started or (Path(integration["out"]) / "resume_state.npz").exists()
    with _stage_execution(plan, manifest, started, exclusive=False):
        _execute(stage, normalized, plan,
                 skip_basic=skip_basic, skip_forcing=skip_forcing,
                 skip_integrate=skip_integrate,
                 resume_integrate=not skip_integrate and integration_started,
                 reusable_post=reusable_post)
    return manifest


def _execute(stage, config, plan, *, skip_basic=False, skip_forcing=False,
             skip_integrate=False, resume_integrate=False, reusable_post=()):
    if stage == "redistribute":
        from .redistribute import redistribute
        redistribute(**config["redistribute"])
        return
    if stage == "run":
        for substage, skip in (("basic", skip_basic), ("forcing", skip_forcing)):
            if substage in config and not skip:
                child = forcing_stage_config(config) if substage == "forcing" else {substage: config[substage]}
                run_stage(substage, child, plan.base)
        skip_basic = skip_forcing = True
    if stage in ("basic", "run") and "basic" in config and not skip_basic:
        from . import make_basic
        params = dict(config["basic"])
        cbs0 = params.pop("cbs0", None)
        cbs = params.pop("cbs", None)
        make_basic.save(make_basic.prepare(**params), cbs0=cbs0, cbs=cbs)
    integration = _integration_settings(config)
    if stage in ("forcing", "run") and "forcing" in config and not skip_forcing:
        params = dict(config["forcing"])
        dest = params.pop("out")
        if "conversion" in params:
            from .forcing_conversion import execute_conversion
            execute_conversion(params["conversion"], dest,
                               background=forcing_stage_config(config).get("integrate"))
        else:
            from .make_forcing import generate, save, save_matrix
            cfm = params.pop("cfm", None)
            owall = params.pop("owall", True)
            params.pop("real_heat_provenance", None)
            deferred = params.pop("real_heat_input", None)
            provenance = None
            if deferred is not None:
                from .real_heating_input import prepare_real_heating
                params["real_heat"], provenance = prepare_real_heating(deferred)
            fields = generate(**params)
            if stage == "run" and "q" in fields and integration.get("steady") is None:
                raise ValueError("non-CLASSIC forcing generation is supported as a separate stage")
            save(dest, fields)
            if provenance is not None:
                from .real_heating_input import write_real_heating_provenance
                try:
                    write_real_heating_provenance(dest, provenance)
                except BaseException:
                    Path(dest).unlink(missing_ok=True)
                    raise
            if cfm:
                save_matrix(cfm, fields, owall=owall)
    if stage in ("integrate", "run") and not skip_integrate:
        integrate(**integration, _out_ready=True, resume=resume_integrate)
    if stage in ("postprocess", "run"):
        _postprocess(config, integration, reusable=reusable_post)


def _postprocess(config, integration, *, reusable=()):
    from . import external, netcdf, pressure
    folder, specs = _post_specs(config, integration)
    run_manifest = folder/"run.json"
    if run_manifest.exists():
        daily_count = json.loads(run_manifest.read_text(encoding="utf8"))["days"]
    else:
        daily_count = integration.get("days", 30)
    for spec in specs:
        post = {k: v for k, v in spec["post"].items()
                if k not in ("netcdf", "nc_name", "sources", "select")}
        write_nc, nc_name = spec["write_nc"], spec["nc_name"]
        sources = spec["sources"]
        own_history = spec["external"] and spec["post"].get("sources") is None
        filename = spec["filename"]
        grd = folder / filename
        meta = folder / (filename + ".json")
        needs_metadata = pressure.metadata_required(
            post.get("pressure_levels_hpa"),
            post.get("pressure_boundary", "gt2gr"),
            post.get("pressure_coordinate_name"),
            post.get("pressure_interpolation", "spline"))
        if sources is None and not needs_metadata and meta.exists():
            raise ValueError(
                f"pressure output metadata exists for default-level output: {meta}; "
                "remove it or specify matching pressure options")
        count = daily_count
        if sources is None:
            if grd not in reusable:
                pressure.export(folder, count, **post)
            elif needs_metadata and not meta.exists():
                levels = post.get("pressure_levels_hpa")
                if levels is None:
                    levels = pressure.LEVELS
                pressure.write_metadata(folder, filename, count,
                                        levels,
                                        post.get("pressure_interpolation", "spline"),
                                        post.get("pressure_boundary", "gt2gr"),
                                        post.get("pressure_bcrit", -1.0),
                                        post.get("pressure_coordinate_name"))
        elif grd in reusable and meta in reusable:
            count = len(json.loads(meta.read_text(encoding="utf8"))["relative_days"])
        elif grd in reusable or meta in reusable:
            # Reconstruct a missing half of the external GRD/metadata pair
            # from the original streams, checking the surviving half.
            temporary = f".recover-{time.time_ns()}-{filename}"
            new_grd, new_meta = folder / temporary, folder / (temporary + ".json")
            try:
                count = external.export(folder, sources,
                                        basic_state=integration.get("basic_state"),
                                        prefer_snapshot=own_history,
                                        calendar=integration.get("calendar"),
                                        perpet=integration.get("perpet"),
                                        **(post | {"filename": temporary}))
                for old, new in ((grd, new_grd), (meta, new_meta)):
                    if old in reusable and sha256_file(old) != sha256_file(new):
                        raise ValueError(f"reconstructed postprocess output differs: {old}")
                for old, new in ((grd, new_grd), (meta, new_meta)):
                    if old not in reusable:
                        os.link(new, old)
            finally:
                new_grd.unlink(missing_ok=True)
                new_meta.unlink(missing_ok=True)
        else:
            count = external.export(folder, sources,
                                    basic_state=integration.get("basic_state"),
                                    prefer_snapshot=own_history,
                                    calendar=integration.get("calendar"),
                                    perpet=integration.get("perpet"), **post)
        if write_nc and folder / nc_name not in reusable:
            netcdf.export(folder, count, nc_name=nc_name,
                          calendar=integration.get("calendar"),
                          perpet=integration.get("perpet"), **post)


def integrate(*, out, days=30, time_step=None, dissipation=None, basic_state=None,
              constants=None,
              steady=None, steady_case=1, steady_enabled=True, initial=None,
              initial_case=1, initial_vordiv=True, force_end_day=None, terrain=None,
              start_date=None, end_date=None, fsend=None, init_window=None,
              tbar0=None, day_length_seconds=86400., _out_ready=False, resume=False,
              calendar=None, perpet=None, **output):
    from .dynamics import State
    from .gtool import read_terrain
    from . import run as model
    from .calendar_policy import policy_from_integration
    from .constants import coerce_constants
    from .vector import RADIUS, VectorT42
    policy = policy_from_integration({"calendar": calendar, "perpet": perpet})
    settings_constants = coerce_constants(constants)
    origin = date(start_date or [0, 1, 1, 0, 0, 0], policy)
    if fsend is not None and fsend[0] >= 0:
        if force_end_day is not None:
            raise ValueError("use fsend or force_end_day")
        force_end_day = seconds(origin, date(fsend, policy), policy=policy)/86400
    from .basic_selection import read_basic_fields
    ref = State.from_gtool(read_basic_fields(basic_state, start_date=start_date,
                                            init_window=init_window, calendar=calendar,
                                            perpet=perpet))
    fields = {}
    if steady_enabled:
        steady_path = steady or ROOT/"input/f.t42.grd"
        if Path(str(steady_path) + ".provenance.json").is_file():
            from .forcing_v1 import read_forcing_grd
            verified = read_forcing_grd(steady_path, case=steady_case)
            from .forcing_v2 import _sha256
            background = verified.provenance.get("user_metadata", {}).get(
                "pressure_heating", {}).get("source", {}).get("surface_pressure", {}).get("background")
            if background is not None and background["pressure_sha256"] != _sha256(ref.p):
                raise ValueError("forcing background pressure differs from integration background; regenerate forcing")
        from .real_heating_input import verify_real_heating_provenance
        verify_real_heating_provenance(steady_path)
        fields = {name: np.array(value, copy=True)
                  for name, value in forcing(steady_path, steady_case).items()}
    anomaly = previous = None
    if initial is not None:
        fields0 = {name: np.array(value, copy=True)
                   for name, value in forcing(initial, initial_case).items()}
        # RDIFRC copies all inputs to B before the first DYNTRM converts A.
        u, v = fields0["v"].astype(float), fields0["d"].astype(float)
        previous = State(u, v, fields0["t"].astype(float), fields0["p"][0].astype(float),
                         ref.zero().q)
        anomaly = previous
        if initial_vordiv:
            op = (VectorT42() if settings_constants.er == RADIUS
                  else VectorT42(radius=settings_constants.er))
            u, v = op.wind(op.analysis(u), op.analysis(v))
            anomaly = previous._replace(u=u, v=v)
    topography = None
    if terrain is not None:
        topography = read_terrain(terrain)
    model.run(Path(out), days, options=TimeStep(**(time_step or {})),
              dissipation=Dissipation(**(dissipation or {})),
              constants=constants, basic_state=ref,
              steady=fields, initial=anomaly, initial_previous=previous,
              terrain=topography, start_date=start_date, end_date=end_date,
              force_end=None if force_end_day is None else 86400*force_end_day,
              tbar0=tbar0, day_length_seconds=day_length_seconds,
              calendar=calendar, perpet=perpet,
              _out_ready=_out_ready, resume=resume, **output)
