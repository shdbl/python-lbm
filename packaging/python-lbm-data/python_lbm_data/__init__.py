"""Bundled sample climatology and terrain dataset for python-lbm."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path

__version__ = "0.1.0"

DATA_FILES = (
    "ncep.clim.y58-97.t42.grd",
    "ncep.clim.y58-97.ps.t42.grd",
    "grz.t42",
)

_PACKAGE_DATA_DIR = Path(__file__).resolve().parent / "data"

__all__ = ["DATA_FILES", "__version__", "data_dir", "data_file", "provenance", "verify"]


def data_dir() -> Path:
    """Return the installed directory containing the bundled python-lbm sample files."""
    return _PACKAGE_DATA_DIR


def data_file(name: str, *, verify_hash: bool = False) -> Path:
    """Return the path to one bundled file and optionally verify its SHA-256."""
    filename = str(name)
    if not filename or Path(filename).name != filename:
        raise ValueError(f"bundled data filename must not include directories: {name!r}")
    path = _PACKAGE_DATA_DIR / filename
    if not path.is_file():
        raise FileNotFoundError(f"bundled data file does not exist: {filename}")
    if verify_hash:
        expected = {
            item["file"]: item for item in provenance()["outputs"]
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


def provenance() -> dict:
    """Return the parsed provenance.json metadata for the bundled dataset."""
    return json.loads((_PACKAGE_DATA_DIR / "provenance.json").read_text(encoding="utf8"))


def verify() -> dict[str, Path]:
    """Verify sizes and SHA-256 digests of all bundled output files."""
    return {name: data_file(name, verify_hash=True) for name in DATA_FILES}
