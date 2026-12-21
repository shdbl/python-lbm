"""Traceable stage manifests and small atomic-file helpers.

The manifest is written exclusively before a stage starts (status=running)
and replaced atomically with the final status.  Artifacts are never opened
with an overwrite mode; existing outputs therefore block a repeated run.
"""
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import uuid

SCHEMA_VERSION = 1
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def run_id():
    return str(uuid.uuid4())


def sha256_file(path, chunk_size=1 << 20):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def file_record(path, role=None, kind=None):
    path = Path(path)
    info = path.stat()
    record = {"path": str(path.resolve()), "sha256": sha256_file(path),
              "size": info.st_size, "mtime_ns": info.st_mtime_ns}
    if role is not None:
        record["role"] = role
    if kind is not None:
        record["kind"] = kind
    return record


def atomic_json(path, data, *, exclusive=False):
    """Write JSON via a temp file, fsync, and an atomic publish."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    try:
        with temporary.open("x", encoding="utf8") as stream:
            json.dump(data, stream, indent=2, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        if exclusive:
            os.link(temporary, path)
        else:
            os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_text_exclusive(path, text):
    path = Path(path)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    try:
        with temporary.open("x", encoding="utf8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def code_info():
    def git(*args):
        try:
            result = subprocess.run(["git", "-C", str(PROJECT_ROOT), *args],
                                    capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return None
        return result.stdout.strip() if result.returncode == 0 else None
    commit = git("rev-parse", "HEAD")
    dirty = git("status", "--porcelain")
    try:
        package_version = importlib.metadata.version("python-lbm")
    except importlib.metadata.PackageNotFoundError:
        package_version = None
    return {"git_commit": commit, "git_dirty": None if dirty is None else bool(dirty),
            "package_version": package_version}


def dependency_info():
    names = ("numpy", "scipy", "netCDF4", "cftime", "PyYAML", "xarray", "psutil")
    result = {}
    for name in names:
        try:
            result[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            result[name] = None
    return result


def runtime_info():
    from . import _native
    return {"python_version": platform.python_version(),
            "executable": sys.executable,
            "platform": platform.platform(),
            "native_available": _native.HAS_NATIVE,
            "native_version": _native.NATIVE_VERSION,
            "native_compiler": _native.NATIVE_COMPILER}


def environment_info():
    keys = ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS",
            "PYTHON_LBM_NUM_THREADS")
    return {key: os.environ.get(key) for key in keys}
