"""Run with python -m python_lbm.verify [candidate.grd] from python-lbm."""
import hashlib
import json
import re
import sys
import numpy as np
from netCDF4 import Dataset
from .io import ROOT, basic, forcing, result


def _checksums_path():
    path = ROOT / "CHECKSUMS.md5"
    if not path.is_file():
        raise RuntimeError(
            "python_lbm.verify requires the python-lbm source tree with its historical "
            f"regression data (missing {path}); installed wheels are for "
            "computation and do not include CHECKSUMS.md5/input/output. Run "
            "python -m python_lbm.verify from a python-lbm source checkout.")
    return path


def _checksum_entries(path=None):
    """Parse CHECKSUMS.md5, skipping blank and ``#`` comment lines.

    Valid entries keep the historical ``<32-hex-md5> <relative path>`` layout;
    malformed non-comment lines raise a ValueError naming the line and file.
    """
    path = _checksums_path() if path is None else path
    entries = []
    for number, line in enumerate(path.read_text(encoding="utf8").splitlines(), 1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        parts = text.split(maxsplit=1)
        if len(parts) != 2 or re.fullmatch(r"[0-9a-fA-F]{32}", parts[0]) is None:
            raise ValueError(
                f"invalid CHECKSUMS.md5 line {number} in {path}: expected "
                f"'<md5-hex> <relative-path>', got {line!r}")
        entries.append((parts[0], parts[1]))
    return entries


def verify(candidate=None):
    for digest, name in _checksum_entries():
        if hashlib.md5((ROOT / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"baseline changed: {name}")
    log = (ROOT / "output/SYSOUT").read_text(errors="replace")
    steps = re.findall(r"STEP=\s+(\d+)\s+TIME=(\S+)", log)
    times = re.findall(r"OUTPUT PSI\s+TIME=\s*(\S+)", log)
    if times != [f"0000/01/{i:02d}-12:00:00" for i in range(1, 31)]:
        raise ValueError("check actual output timestamps")
    if [int(i) for i, _ in steps] != list(range(1, 1773)):
        raise ValueError("unexpected step sequence")
    inputs = basic()
    f = forcing()
    report = dict(steps=len(steps), changes=log.count("TIME STEP CHANGED"),
                  first=times[0], last=times[-1],
                  basic_ranges={k: [float(v.min()), float(v.max())] for k,v in inputs.items()},
                  heating_peak_K_day=float(f["t"].max())*86400,
                  mode="candidate" if candidate else "historical GRD vs NC", fields={})
    with Dataset(ROOT / "output/result.nc") as nc:
        nc.set_auto_mask(False)
        lat = nc["lat"][:]
        if not np.all(np.diff(lat) < 0):
            raise ValueError("expected north to south")
        for k, x in result(candidate or ROOT / "output/result.grd").items():
            y = nc[k][:].astype("f8")
            if x.shape != y.shape:
                raise ValueError(k)
            mask = y == -999
            if not np.array_equal(mask, x == -999) or not np.isfinite(x).all():
                raise ValueError(f"check missing values: {k}")
            diff = x - y
            diff[mask] = 0
            y[mask] = 0
            peak = np.unravel_index(abs(diff).argmax(), diff.shape)
            report["fields"][k] = dict(count=x.size, missing=int(mask.sum()),
                max_abs=float(abs(diff[peak])), rms=float(np.sqrt((diff**2).sum()/(~mask).sum())),
                relative_l2=float(np.sqrt((diff**2).sum()/(y**2).sum())),
                peak_index=list(map(int, peak)) if diff[peak] else None)
    return report


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        data = verify(*args)
    except RuntimeError as exc:
        sys.exit(str(exc))
    print(json.dumps(data, indent=2, allow_nan=False))
    if not args and any(f["max_abs"] for f in data["fields"].values()):
        sys.exit("historical data mismatch")


if __name__ == "__main__":
    main()
