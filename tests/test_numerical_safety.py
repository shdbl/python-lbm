"""Regression tests for non-default native stepping and invalid states."""
import csv
import unittest
from pathlib import Path

import numpy as np

from python_lbm._native import HAS_NATIVE
from python_lbm.config import TimeStep
from python_lbm.dynamics import State
from python_lbm.io import basic
from python_lbm.run import run
from support import tempdir


class NumericalSafetyTests(unittest.TestCase):
    def test_nonfinite_initial_state_rejected_by_both_backends(self):
        state = State.from_gtool(basic()).zero()
        state.u[0, 0, 0] = np.nan
        with tempdir() as root:
            for backend in ("python", "cpp") if HAS_NATIVE else ("python",):
                with self.subTest(backend=backend):
                    with self.assertRaises(FloatingPointError):
                        run(root / backend, initial=state, fast=True, backend=backend)

    @unittest.skipUnless(HAS_NATIVE, "native extension unavailable")
    def test_fractional_adjustment_interval_matches_python(self):
        state = State.from_gtool(basic()).zero()
        state.u[:] = 80
        options = TimeStep(delt=2/3, tunit="HOUR", intcal=.5,
                           dtmin=1/60, dtlcm=1)
        sequences = []
        with tempdir() as root:
            for backend in ("python", "cpp"):
                out = root / backend
                run(out, initial=state, options=options, fast=True, backend=backend,
                    end_date=[0, 1, 1, 0, 40, 0])
                with (out / "steps.csv").open() as stream:
                    sequences.append([(int(row["step"]), float(row["time_s"]),
                                       float(row["delta_s"]))
                                      for row in csv.DictReader(stream)])
            self.assertEqual(sequences[0], sequences[1])
            self.assertEqual(sequences[0][0][2], 300)
