"""Locate bundled NCEP/ETOPO5 sample data across wheel and source checkouts."""
from __future__ import annotations

from hashlib import sha256
import importlib
import json
import os
from pathlib import Path

DATA_FILES = (
    "ncep.clim.y58-97.t42.grd",
    "ncep.clim.y58-97.ps.t42.grd",
    "grz.t42",
)
SAMPLE_CLIMATOLOGY = "ncep.clim.y58-97.t42.grd"
SAMPLE_SURFACE_PRESSURE = "ncep.clim.y58-97.ps.t42.grd"
SAMPLE_TERRAIN = "grz.t42"

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]
_SOURCE_BUNDLED_DIR = _PACKAGE_ROOT / "packaging" / "data"

__all__ = ["DATA_FILES", "data_dir", "data_file", "data_provenance", "verify_data"]


def _is_valid_dir(path: Path) -> bool:
    return path.is_dir() and all((path / name).is_file() for name in DATA_FILES)


def data_dir() -> Path:
    """返回随包配套 NCEP/ETOPO5 示例数据目录。

    查找顺序：``PYTHON_LBM_DATA_DIR`` 环境变量 -> 已安装的 ``python_lbm_data``
    数据包 -> 当前目录 ``./data`` -> 源码仓库 ``packaging/data`` 。

    Returns
    -------
    pathlib.Path
        包含配套数据文件的目录路径。

    Raises
    ------
    FileNotFoundError
        未找到有效的配套数据目录时抛出。
    """
    env_dir = os.environ.get("PYTHON_LBM_DATA_DIR", "").strip()
    if env_dir:
        candidate = Path(env_dir).expanduser().resolve()
        if _is_valid_dir(candidate):
            return candidate
        raise FileNotFoundError(
            f"PYTHON_LBM_DATA_DIR does not contain bundled sample files {DATA_FILES}: {candidate}"
        )

    try:
        pkg = importlib.import_module("python_lbm_data")
        candidate = Path(pkg.data_dir())
        if _is_valid_dir(candidate):
            return candidate
    except ImportError:
        pass

    cwd_data = (Path.cwd() / "data").resolve()
    if _is_valid_dir(cwd_data):
        return cwd_data

    if _is_valid_dir(_SOURCE_BUNDLED_DIR):
        return _SOURCE_BUNDLED_DIR

    raise FileNotFoundError(
        "python-lbm bundled sample data not found. Install 'python-lbm-data' "
        "(e.g. `pip install python-lbm-data`), run from the Windows distribution root "
        "containing `data/`, or set PYTHON_LBM_DATA_DIR."
    )


def data_file(name: str, *, verify_hash: bool = False) -> Path:
    """按文件名获取单个配套数据文件路径。

    Parameters
    ----------
    name : str
        配套数据文件名（不含目录路径）。
    verify_hash : bool, default=False
        设为 ``True`` 时校验文件大小与 SHA-256 哈希。

    Returns
    -------
    pathlib.Path
        数据文件的绝对路径。
    """
    filename = str(name)
    if not filename or Path(filename).name != filename:
        raise ValueError(f"bundled data filename must not include directories: {name!r}")
    root = data_dir()
    path = root / filename
    if not path.is_file():
        raise FileNotFoundError(f"bundled data file does not exist: {path}")
    if verify_hash:
        expected = {
            item["file"]: item for item in data_provenance()["outputs"]
        }.get(filename)
        if expected is not None:
            actual_size = path.stat().st_size
            if actual_size != expected["bytes"]:
                raise ValueError(
                    f"bundled data size mismatch for {filename}: "
                    f"expected {expected['bytes']} bytes, got {actual_size}"
                )
            digest = sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1 << 20), b""):
                    digest.update(chunk)
            actual_hash = digest.hexdigest()
            if actual_hash != expected["sha256"]:
                raise ValueError(
                    f"bundled data sha256 mismatch for {filename}: "
                    f"expected {expected['sha256']}, got {actual_hash}"
                )
    return path


def data_provenance() -> dict:
    """读取配套数据的 ``provenance.json`` 元数据。

    Returns
    -------
    dict
        解析后的来源与校验元数据字典。
    """
    root = data_dir()
    path = root / "provenance.json"
    if not path.is_file():
        raise FileNotFoundError(f"bundled data provenance.json not found: {path}")
    return json.loads(path.read_text(encoding="utf8"))


def verify_data() -> dict[str, Path]:
    """校验全部三个配套数据文件的大小与 SHA-256 哈希。

    Returns
    -------
    dict of str to pathlib.Path
        文件名到已校验文件路径的映射。
    """
    return {name: data_file(name, verify_hash=True) for name in DATA_FILES}


def resolve_ncep_defaults(settings: dict) -> dict:
    """Fill missing NCEP bundled paths (`cncep` and `calt` or `cncep2`) in ``settings``."""
    resolved = dict(settings)
    if resolved.get("cncep") is None:
        resolved["cncep"] = str(data_file(SAMPLE_CLIMATOLOGY))
    usez = True if resolved.get("ousez") is None else resolved["ousez"]
    if usez:
        if resolved.get("calt") is None:
            resolved["calt"] = str(data_file(SAMPLE_TERRAIN))
    else:
        if resolved.get("cncep2") is None:
            resolved["cncep2"] = str(data_file(SAMPLE_SURFACE_PRESSURE))
    return resolved
