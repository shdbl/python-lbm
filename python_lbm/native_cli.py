"""Native C++ extension inspection, in-place build, and wheel packaging CLI."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ZIG_DIR = Path(os.environ.get("PYTHON_LBM_ZIG_DIR", Path(__file__).resolve().parents[3] / "_tools" / "zig"))


def _find_zig_dir():
    if DEFAULT_ZIG_DIR.is_dir() and (DEFAULT_ZIG_DIR / "zig.exe").is_file():
        return DEFAULT_ZIG_DIR
    zig_exe = shutil.which("zig")
    if zig_exe:
        return Path(zig_exe).resolve().parent
    return None


def _build_env(zig_dir=None):
    env = os.environ.copy()
    env.setdefault("UV_INDEX_URL", "https://pypi.tuna.tsinghua.edu.cn/simple")
    if zig_dir is not None:
        zig_dir = Path(zig_dir)
        tmp_dir = zig_dir / ".tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        env["TEMP"] = str(tmp_dir)
        env["TMP"] = str(tmp_dir)
        cc = zig_dir / "zig-cc.cmd"
        cxx = zig_dir / "zig-cxx.cmd"
        ar = zig_dir / "zig-ar.cmd"
        ranlib = zig_dir / "zig-ranlib.cmd"
        if cc.is_file():
            env["CC"] = str(cc)
        if cxx.is_file():
            env["CXX"] = str(cxx)
        env["CMAKE_GENERATOR"] = "Ninja"
        cmake_args = []
        if ar.is_file():
            cmake_args.append(f"-DCMAKE_AR={ar.as_posix()}")
        if ranlib.is_file():
            cmake_args.append(f"-DCMAKE_RANLIB={ranlib.as_posix()}")
        if cmake_args:
            env["CMAKE_ARGS"] = " ".join(cmake_args)
    return env


def cmd_check(_args):
    from . import _native
    zig_dir = _find_zig_dir()
    print(f"Python:          {sys.version.split()[0]} ({sys.executable})")
    print(f"HAS_NATIVE:      {_native.HAS_NATIVE}")
    if _native.HAS_NATIVE:
        print(f"Native version:  {_native.NATIVE_VERSION}")
        print(f"Native compiler: {_native.NATIVE_COMPILER}")
        print(f"Module path:     {_native._core.__file__}")
    else:
        print(f"Import error:    {_native._IMPORT_ERROR}")
    print(f"Zig toolchain:   {zig_dir if zig_dir is not None else 'not found'}")
    print(f"uv executable:   {shutil.which('uv') or 'not found'}")
    print(f"Default threads: {_native.default_auto_threads()} (resolved={_native.resolve_threads()})")
    print(f"env[PYTHON_LBM_NUM_THREADS]: {os.environ.get('PYTHON_LBM_NUM_THREADS', '<unset>')}")
    for key in ("CC", "CXX", "CMAKE_GENERATOR", "CMAKE_ARGS", "TEMP", "TMP", "UV_INDEX_URL"):
        if key in os.environ:
            print(f"env[{key}]: {os.environ[key]}")
    return 0


def cmd_build(args):
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv executable not found in PATH")
    zig_dir = _find_zig_dir()
    if zig_dir is None:
        raise RuntimeError(f"Zig toolchain not found (checked {DEFAULT_ZIG_DIR} and PATH)")
    env = _build_env(zig_dir)
    py_ver = args.python or f"{sys.version_info.major}.{sys.version_info.minor}"
    tmp_dist = PROJECT_ROOT / "build" / "_inplace_wheel"
    tmp_dist.mkdir(parents=True, exist_ok=True)
    # Remove old wheels in tmp_dist
    for old_whl in tmp_dist.glob("*.whl"):
        old_whl.unlink()

    cmd = [
        uv, "build", "--wheel",
        "--python", py_ver,
        "--out-dir", str(tmp_dist),
        str(PROJECT_ROOT),
    ]
    print(f"Building in-place extension for Python {py_ver} using {zig_dir}...")
    subprocess.run(cmd, env=env, check=True)
    wheels = sorted(tmp_dist.glob("*.whl"))
    if not wheels:
        raise RuntimeError("uv build produced no wheel")
    whl = wheels[-1]
    installed = []
    target_dir = PROJECT_ROOT / "python_lbm"
    with zipfile.ZipFile(whl) as zf:
        for name in zf.namelist():
            if name.startswith("python_lbm/_core") and name.endswith((".pyd", ".so")):
                dest = target_dir / Path(name).name
                dest.write_bytes(zf.read(name))
                installed.append(dest)
    if not installed:
        raise RuntimeError(f"no _core extension found inside {whl}")
    for path in installed:
        print(f"Installed: {path}")
    return 0


def cmd_wheel(args):
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv executable not found in PATH")
    zig_dir = _find_zig_dir()
    if zig_dir is None:
        raise RuntimeError(f"Zig toolchain not found (checked {DEFAULT_ZIG_DIR} and PATH)")
    env = _build_env(zig_dir)
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    versions = args.python or ["3.9", "3.10", "3.11", "3.12"]
    for py_ver in versions:
        cmd = [
            uv, "build", "--wheel",
            "--python", py_ver,
            "--out-dir", str(out_dir),
            str(PROJECT_ROOT),
        ]
        print(f"Building wheel for Python {py_ver} -> {out_dir}")
        subprocess.run(cmd, env=env, check=True)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m python_lbm native")
    sub = parser.add_subparsers(dest="action", required=True)

    p_check = sub.add_parser("check", help="inspect native extension and build toolchain")
    p_check.set_defaults(func=cmd_check)

    p_build = sub.add_parser("build", help="compile _core extension in-place into python_lbm/")
    p_build.add_argument("--python", default=None, help="target Python version (default: current)")
    p_build.set_defaults(func=cmd_build)

    p_wheel = sub.add_parser("wheel", help="build Windows wheels via uv")
    p_wheel.add_argument("--python", nargs="+", default=None,
                         help="Python versions to build (default: 3.9 3.10 3.11 3.12)")
    p_wheel.add_argument("--out-dir", default="dist", help="output directory (default: dist)")
    p_wheel.set_defaults(func=cmd_wheel)

    args = parser.parse_args(argv)
    raise SystemExit(args.func(args))
