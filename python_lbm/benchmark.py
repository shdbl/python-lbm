"""Alternating runs of the same 1-day case, no archive reads during timing."""
import contextlib
import io
import json
import os
import platform
from pathlib import Path
import statistics
import tempfile
import time
import numpy as np
from .run import run


def benchmark():
    trials = []
    with tempfile.TemporaryDirectory(dir=Path("scratch")) as root:
        for i in range(5):
            elapsed = {}
            for fast in (bool(i%2),not bool(i%2)):
                mode = "fast" if fast else "reference"
                with contextlib.redirect_stdout(io.StringIO()):
                    start = time.perf_counter()
                    run(Path(root)/f"{i}-{mode}",days=1,fast=fast)
                    elapsed[mode] = time.perf_counter()-start
            for name in ("day01.npz","restart.npz"):
                with np.load(Path(root)/f"{i}-reference"/name) as a, np.load(
                        Path(root)/f"{i}-fast"/name) as b:
                    for k in a.files:
                        np.testing.assert_allclose(a[k],b[k],rtol=1e-11,atol=1e-7)
            if i:
                trials.append(elapsed)
    medians = {k:statistics.median(t[k] for t in trials) for k in trials[0]}
    return dict(python=platform.python_version(),numpy=np.__version__,cpu=platform.processor(),
                threads={k:os.environ.get(k) for k in ("OPENBLAS_NUM_THREADS","MKL_NUM_THREADS")},
                trials_seconds=trials,median_seconds=medians,
                speedup=medians["reference"]/medians["fast"])


if __name__=="__main__":
    print(json.dumps(benchmark(),indent=2))
