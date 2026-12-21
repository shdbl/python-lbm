"""Build the pure-data wheel (`python-lbm-data`) from packaging/data."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
from shutil import copy2, rmtree
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DATA_SOURCE = ROOT / "packaging" / "data"
PKG_SOURCE = ROOT / "packaging" / "python-lbm-data"
EXPECTED_DATA = {
    "ncep.clim.y58-97.t42.grd",
    "ncep.clim.y58-97.ps.t42.grd",
    "grz.t42",
}
EXTRA_FILES = ("README.md", "provenance.json", "comparison.json")
TOOL_FILES = ("build_example_data.py",)


def verify_source_data(data_dir: Path = DATA_SOURCE) -> dict:
    provenance = json.loads((data_dir / "provenance.json").read_text(encoding="utf8"))
    comparison = json.loads((data_dir / "comparison.json").read_text(encoding="utf8"))
    if {item["file"] for item in provenance["outputs"]} != EXPECTED_DATA:
        raise ValueError("provenance.json outputs do not match expected data files")
    for entry in provenance["outputs"]:
        path = data_dir / entry["file"]
        if not path.is_file():
            raise FileNotFoundError(path)
        if path.stat().st_size != entry["bytes"]:
            raise ValueError(f"size mismatch for {path}")
        if sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError(f"sha256 mismatch for {path}")
        ref = comparison["files"][entry["file"]]
        if ref["reconstructed_sha256"] != entry["sha256"]:
            raise ValueError(f"comparison.json reconstructed_sha256 mismatch for {path}")
        if ref["original_sha256"] == entry["sha256"]:
            raise ValueError(f"original hash matched bundled file: {path}")
    return provenance


def build_data_wheel(out_dir: Path, *, build_sdist: bool = False) -> list[Path]:
    verify_source_data(DATA_SOURCE)
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="python-lbm-data-build-") as tmp:
        stage = Path(tmp) / "python-lbm-data"
        pkg = stage / "python_lbm_data"
        pkg_data = pkg / "data"
        pkg_data.mkdir(parents=True)
        for rel in ("pyproject.toml", "README.md", "python_lbm_data/__init__.py"):
            copy2(PKG_SOURCE / rel, stage / rel)
        copy2(ROOT / "LICENSE", stage / "LICENSE")
        for name in sorted(EXPECTED_DATA) + list(EXTRA_FILES):
            copy2(DATA_SOURCE / name, pkg_data / name)
        for name in TOOL_FILES:
            copy2(ROOT / "tools" / name, pkg_data / name)
        args = [sys.executable, "-m", "build", "--no-isolation"]
        if not build_sdist:
            args.append("--wheel")
        args.extend(["--outdir", str(out_dir), str(stage)])
        subprocess.run(args, check=True)
        rmtree(stage / "build", ignore_errors=True)
    produced = sorted(out_dir.glob("python_lbm_data-*.whl"))
    if not produced:
        raise RuntimeError(f"no python_lbm_data wheel built in {out_dir}")
    for whl in produced:
        with ZipFile(whl) as zf:
            if zf.testzip() is not None:
                raise RuntimeError(f"corrupted wheel: {whl}")
            names = set(zf.namelist())
            for name in sorted(EXPECTED_DATA) + list(EXTRA_FILES) + list(TOOL_FILES):
                member = f"python_lbm_data/data/{name}"
                if member not in names:
                    raise RuntimeError(f"missing {member} in {whl}")
    return produced


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "dist" / "python_lbm")
    parser.add_argument("--sdist", action="store_true", help="also build source distribution")
    args = parser.parse_args(argv)
    wheels = build_data_wheel(args.out_dir, build_sdist=args.sdist)
    for path in wheels:
        print(path, path.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
