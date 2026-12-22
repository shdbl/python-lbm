"""Experiment loading and the small public Python API (P6).

``load_experiment`` accepts a JSON/YAML path or a mapping and returns the
validated, path-normalized mapping.  ``run_experiment`` sends either form
through the same ``run_stage`` used by the command line.  Relative paths are
resolved against the configuration file's directory (or an explicit
``base_dir`` for in-memory mappings).
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

from .config import ConfigError, validate_config
from .workflow import normalize_config, run_stage

SCHEMA_VERSION = 1
SCHEMA_PATH = Path(__file__).with_name("experiment.schema.json")


class Experiment(dict):
    """Normalized mapping carrying its original declaration and source."""

    def __init__(self, *args, source_path=None, base_dir=None,
                 declared=None, config_format="mapping", **kwargs):
        super().__init__(*args, **kwargs)
        self.source_path = source_path
        self.base_dir = base_dir
        self.declared = declared
        self.format = config_format


def _reject_constant(value):
    raise ConfigError("$", f"invalid JSON constant {value}")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigError("$", f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _load_json(text, source):
    try:
        return json.loads(text, object_pairs_hook=_unique_pairs,
                          parse_constant=_reject_constant)
    except ConfigError as exc:
        if exc.source is None:
            exc.source = source
        raise
    except json.JSONDecodeError as exc:
        raise ConfigError("$", f"invalid JSON: {exc}", source=source) from exc


def _load_yaml(text, source):
    try:
        import yaml
    except ImportError as exc:
        raise ConfigError("$", "PyYAML is required for YAML configurations; "
                          "install PyYAML>=6.0", source=source) from exc

    class LocalLoader(yaml.SafeLoader):
        pass

    def mapping(loader, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise yaml.constructor.ConstructorError(
                    None, None, "configuration mapping keys must be strings",
                    key_node.start_mark)
            if key in result:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate YAML key {key!r}", key_node.start_mark)
            result[key] = loader.construct_object(value_node, deep=deep)
        return result

    LocalLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    # JSON has no timestamp type; keep unquoted dates as strings for parity.
    resolvers = {}
    for first, entries in LocalLoader.yaml_implicit_resolvers.items():
        kept = [(tag, regexp) for tag, regexp in entries
                if tag != "tag:yaml.org,2002:timestamp"]
        if kept:
            resolvers[first] = kept
    LocalLoader.yaml_implicit_resolvers = resolvers
    try:
        return yaml.load(text, Loader=LocalLoader)
    except yaml.YAMLError as exc:
        raise ConfigError("$", f"invalid YAML: {exc}", source=source) from exc


def read_config(path, *, config_format=None):
    """Read one JSON/YAML configuration without resolving any paths."""
    path = Path(path)
    source = str(path.resolve())
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigError("$", f"cannot read configuration: {exc}", source=source) from exc
    suffix = path.suffix.lower()
    fmt = config_format or ("yaml" if suffix in (".yaml", ".yml") else "json")
    if fmt == "yaml":
        return _load_yaml(text, source)
    if fmt == "json":
        return _load_json(text, source)
    raise ConfigError("$", f"unsupported configuration format {fmt!r}", source=source)


def _from_path(path, base_dir, stage):
    path = Path(path)
    raw = read_config(path)
    base = Path(base_dir).resolve() if base_dir is not None else path.resolve().parent
    fmt = "yaml" if path.suffix.lower() in (".yaml", ".yml") else "json"
    try:
        validate_config(raw, stage)
    except ConfigError as exc:
        if exc.source is None:
            exc.source = str(path.resolve())
        raise
    return raw, base, fmt, path.resolve()


def load_experiment(source, *, base_dir=None, stage=None):
    """校验并规范化 JSON/YAML 配置文件或 Python 配置字典。

    所有相对路径按配置文件所在目录 (或显式 ``base_dir`` ) 解析为绝对路径。

    Parameters
    ----------
    source : str, pathlib.Path, or mapping
        配置文件路径或配置字典。
    base_dir : str or pathlib.Path, optional
        解析相对路径的基准目录。
    stage : str, optional
        若指定，同时校验该阶段所需的必需配置段。

    Returns
    -------
    Experiment
        已校验并规范化路径的配置映射对象。
    """
    if isinstance(source, (str, os.PathLike)):
        raw, base, fmt, origin = _from_path(source, base_dir, stage)
        normalized = normalize_config(raw, base)
        return Experiment(normalized, source_path=origin, base_dir=base,
                          declared=copy.deepcopy(raw), config_format=fmt)
    if isinstance(source, dict):
        if isinstance(source, Experiment) and base_dir is None:
            base = source.base_dir or Path.cwd().resolve()
            raw = source.declared if source.declared is not None else copy.deepcopy(dict(source))
            declared = copy.deepcopy(raw)
            origin = source.source_path
            fmt = source.format or "mapping"
            payload = source
        else:
            base = Path(base_dir).resolve() if base_dir is not None else Path.cwd().resolve()
            payload = copy.deepcopy(dict(source))
            raw = payload
            declared = copy.deepcopy(payload)
            origin = None
            fmt = "mapping"
        try:
            validate_config(payload, stage)
        except ConfigError as exc:
            if exc.source is None and origin is not None:
                exc.source = str(origin)
            raise
        normalized = normalize_config(payload, base)
        return Experiment(normalized, source_path=origin, base_dir=base,
                          declared=declared, config_format=fmt)
    raise ConfigError("$", "configuration must be a mapping or a JSON/YAML path")


def run_experiment(experiment_or_path, stage="run", *, base_dir=None, command=None,
                   resume=False):
    """从配置文件路径、原始字典或 :class:`Experiment` 执行指定阶段。

    Parameters
    ----------
    experiment_or_path : str, pathlib.Path, mapping, or Experiment
        试验配置来源。
    stage : str, default="run"
        要执行的阶段（如 ``"basic"``, ``"forcing"``, ``"integrate"``, ``"postprocess"``, ``"run"``）。
    base_dir : str or pathlib.Path, optional
        解析相对路径的基准目录。
    command : str, optional
        写入 manifest 记录的命令行字符串。
    resume : bool, default=False
        设为 ``True`` 时尝试从已有检查点继续运行。

    Returns
    -------
    dict
        阶段执行完成后写入的 manifest 字典。
    """
    if isinstance(experiment_or_path, (str, os.PathLike)):
        path = Path(experiment_or_path)
        raw = read_config(path)
        base = Path(base_dir).resolve() if base_dir is not None else path.resolve().parent
        origin = path.resolve()
        fmt = "yaml" if path.suffix.lower() in (".yaml", ".yml") else "json"
        config = raw
        declared = raw
    elif isinstance(experiment_or_path, dict):
        config = experiment_or_path
        if isinstance(experiment_or_path, Experiment):
            base = (Path(base_dir).resolve() if base_dir is not None
                    else (experiment_or_path.base_dir or Path.cwd().resolve()))
            origin = experiment_or_path.source_path
            fmt = experiment_or_path.format or "mapping"
            declared = (experiment_or_path.declared if experiment_or_path.declared is not None
                        else copy.deepcopy(dict(experiment_or_path)))
        else:
            base = Path(base_dir).resolve() if base_dir is not None else Path.cwd().resolve()
            origin = None
            fmt = "mapping"
            declared = copy.deepcopy(dict(experiment_or_path))
    else:
        raise ConfigError("$", "configuration must be a mapping or a JSON/YAML path")
    try:
        return run_stage(stage, config, base, config_path=origin, command=command,
                         declared_config=declared, config_format=fmt, resume=resume)
    except ConfigError as exc:
        if exc.source is None and origin is not None:
            exc.source = str(origin)
        raise
