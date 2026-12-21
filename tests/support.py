"""Project-local temporary directories and test fixture setup.

``tempdir`` keeps temporary directories inside ``tests/`` so that tests also
work under restricted file sandboxes on Windows.

Some tests use the historical ``input/`` layout next to the repository
(``python_lbm.io.ROOT``).  Those files are not part of the public source
distribution.  When they are absent, the helper below builds small, valid
legacy-layout inputs from the bundled NCEP/ETOPO5 sample data so the public
test suite can run from a clean checkout.  Original regression fixtures, when
present in the parent directory, take precedence and are never modified.
"""
import contextlib
import itertools
import os
from pathlib import Path
import shutil
import time

_counter = itertools.count()

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT.parent
_GENERATED_MARKER = ".python-lbm-test-fixtures"


def sample_file(name):
    """Return a path to one bundled sample data file."""
    from python_lbm.data import data_file

    return data_file(name)


def _first_missing_inputs():
    input_dir = ROOT / "input"
    return [
        name
        for name in ("ncepwin.t42l20", "f.t42.grd", "f.t42.mat")
        if not (input_dir / name).is_file()
    ]


HAS_ORIGINAL_INPUTS = (not _first_missing_inputs()
                       and not (ROOT / "input" / _GENERATED_MARKER).is_file())


def _ensure_input_fixtures():
    missing = _first_missing_inputs()
    if not missing:
        return
    input_dir = ROOT / "input"
    try:
        input_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    try:
        generated = False
        if "ncepwin.t42l20" in missing:
            from python_lbm import make_basic

            fields = make_basic.prepare(
                cncep=sample_file("ncep.clim.y58-97.t42.grd"),
                calt=sample_file("grz.t42"),
                kmo=12,
                navg=3,
            )
            try:
                make_basic.save(fields, cbs0=input_dir / "ncepwin.t42l20")
            except FileExistsError:
                pass
            generated = True
        if "f.t42.grd" in missing or "f.t42.mat" in missing:
            from python_lbm import make_forcing

            fields = make_forcing.generate()
            if "f.t42.grd" in missing:
                try:
                    make_forcing.save(input_dir / "f.t42.grd", fields)
                except FileExistsError:
                    pass
                generated = True
            if "f.t42.mat" in missing:
                try:
                    make_forcing.save_matrix(input_dir / "f.t42.mat", fields)
                except FileExistsError:
                    pass
                generated = True
        if generated:
            try:
                (input_dir / _GENERATED_MARKER).write_text(
                    "created by tests/support.py from bundled sample data\n",
                    encoding="utf8")
            except OSError:
                pass
    except Exception:
        # If the checkout directory is read-only, tests that need the missing
        # fixtures fail with their original path errors; other tests still run.
        pass


_ensure_input_fixtures()


@contextlib.contextmanager
def tempdir():
    # A time suffix keeps stale directories from an earlier process with a
    # reused PID from blocking mkdir on the next run.
    path = (Path(__file__).resolve().parent
            / f"tmp_case_{os.getpid()}_{next(_counter)}_{time.time_ns()}")
    path.mkdir()
    try:
        yield path
    finally:
        for item in sorted(path.rglob("*"), reverse=True):
            if item.is_file():
                item.unlink()
            elif item.is_dir():
                item.rmdir()
        path.rmdir()
