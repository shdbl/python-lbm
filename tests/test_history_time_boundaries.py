"""t48 regression tests for history origin normalization, HEAD(25), and NINT."""
import unittest
from pathlib import Path

import numpy as np

from support import tempdir

from python_lbm import calendar_policy, gtool, history, make_basic
from python_lbm.calendar import add, date, seconds, unpack
from python_lbm.calendar_policy import CalendarPolicy
from python_lbm.config import validate_config
from python_lbm.dynamics import State
from python_lbm.gtool import record, write_checkpoint
from python_lbm.history import History
from python_lbm.io import records


def _header(path):
    for chunk in records(path):
        if len(chunk) == 1024:
            return {i: chunk[i * 16:(i + 1) * 16].decode("ascii").strip()
                    for i in range(64)}
    raise AssertionError(f"no Gtool header in {path}")


class OriginBoundaryTests(unittest.TestCase):
    AUTO = CalendarPolicy(auto=True, gregorian=True, ideal=False)
    GREG = CalendarPolicy(auto=False, gregorian=True, ideal=False)

    def test_auto_threshold_origins_keep_absolute_seconds_and_headers(self):
        # Expected values follow the original CSS2YH/CYH2SS semantics:
        # raw absolute seconds are preserved while the displayed origin is
        # normalized through date_from_seconds.
        cases = [
            ("1899-12-31", [1899, 12, 31, 0, 0, 0], (1900, 1, 0),
             "16643988", "19000100 120000", "19000100 000000",
             "19000101 000000"),
            ("1900-01-00", [1900, 1, 0, 0, 0, 0], (1899, 12, 31),
             "16655052", "18991231 120000", "18991231 000000",
             "19000101 000000"),
            ("999-12-31", [999, 12, 31, 0, 0, 0], (1000, 1, 1),
             "8640012", "10000101 120000", "10000101 000000",
             "10000102 000000"),
            ("1000-01-01", [1000, 1, 1, 0, 0, 0], (1000, 1, 1),
             "8760012", "10000101 120000", "10000101 000000",
             "10000102 000000"),
            ("1199-12-31", [1199, 12, 31, 0, 0, 0], (1200, 1, 0),
             "10511988", "12000100 120000", "12000100 000000",
             "12000101 000000"),
        ]
        for label, values, display, head25, head27, head48, head49 in cases:
            with self.subTest(label=label), tempdir() as folder:
                origin = date(values, self.AUTO)
                normalized = add(origin, 0)
                self.assertEqual(seconds(origin, normalized), 0)
                self.assertEqual(tuple(unpack(normalized)[:3]), display)
                root = Path(folder)
                hist = History(root, origin, {
                    "z": {"file": "z", "tintv": 1, "tavrg": 1, "tunit": "DAY"}})
                self.assertEqual(seconds(origin, hist.origin), 0)
                self.assertEqual(tuple(unpack(hist.origin)[:3]), display)
                hist.sample({"z": np.zeros((64, 128))}, 86400, 0, 86400, None)
                self.assertTrue((root / "z").exists())
                header = _header(root / "z")
                self.assertEqual(header[24], head25)
                self.assertEqual(header[26], head27)
                self.assertEqual(header[47], head48)
                self.assertEqual(header[48], head49)

    def test_explicit_gregorian_day_zero_keeps_seconds_and_writes(self):
        origin = date([0, 1, 0, 0, 0, 0], self.GREG)
        self.assertEqual(self.GREG.seconds_from_date(unpack(origin)), -86400)
        normalized = add(origin, 0)
        self.assertEqual(seconds(origin, normalized), 0)
        self.assertEqual(tuple(unpack(normalized)[:3]), (-1, 1, 0))
        with tempdir() as folder:
            root = Path(folder)
            hist = History(root, origin, {
                "z": {"file": "z", "tintv": 1, "tavrg": 1, "tunit": "DAY"}})
            self.assertEqual(seconds(origin, hist.origin), 0)
            self.assertEqual(tuple(unpack(hist.origin)[:3]), (-1, 1, 0))
            # Same three-sample call pattern as the t24 probe.
            for clock in (0, 86400, 172800):
                hist.sample({"z": np.zeros((64, 128))}, clock,
                            max(0, clock - 86400) if clock else 0, clock, None)
            self.assertTrue((root / "z").exists())
            header = _header(root / "z")
            self.assertEqual(header[24], "-12")
            self.assertEqual(header[26], "00000101 -120000")
            self.assertEqual(header[47], "-0010100 000000")
            self.assertEqual(header[48], "00000101 000000")

    def test_validate_config_accepts_boundary_start_dates(self):
        for values, calendar in [
            ([1899, 12, 31, 0, 0, 0], {"oauto": True, "ogrego": True,
                                       "oideal": False}),
            ([999, 12, 31, 0, 0, 0], {"oauto": True, "ogrego": True,
                                      "oideal": False}),
            ([0, 1, 0, 0, 0, 0], {"oauto": False, "ogrego": True,
                                   "oideal": False}),
        ]:
            with self.subTest(values=values):
                validate_config({"integrate": {
                    "out": "out", "start_date": values, "duration": 1,
                    "duration_unit": "DAY", "calendar": calendar}}, "run")


class S03HistoryTests(unittest.TestCase):
    def test_u_first_begin_matches_t25_s03(self):
        policy = CalendarPolicy(auto=True, gregorian=True, ideal=False)
        with tempdir() as folder:
            root = Path(folder)
            origin = date([1199, 12, 31, 0, 0, 0], policy)
            hist = History(root, origin, {
                "u": {"file": "u", "tintv": 12, "tavrg": 6, "tunit": "HOUR"}})
            # Reproduce the Python model's history sample clock sequence:
            # 40-minute steps, first two startup samples, then a sample at
            # clock=0 before the first advanced sample.
            last = 0
            for step in range(36):
                clock = step * 2400
                next_clock = clock + 2400
                hist.sample({"u": np.zeros((20, 64, 128))}, clock, last,
                            next_clock, None, final=next_clock == 86400)
                last = clock
            header = _header(root / "u")
            self.assertEqual(header[26], "12000100 084000")
            self.assertEqual(header[47], "12000100 052000")
            self.assertEqual(header[48], "12000100 112000")
            self.assertEqual(header[24], "10511985")
            self.assertEqual(header[27], "7")


class FractionalMidpointTests(unittest.TestCase):
    GREG = CalendarPolicy(auto=False, gregorian=True, ideal=False)

    def test_policy_fractional_midpoint_head25_uses_unrounded_seconds(self):
        cases = [
            ("00:29:59", [2000, 1, 1, 0, 29, 59], "17531640",
             "20000101 003000", "20000101 002959", "20000101 003000"),
            ("00:28:00", [2000, 1, 1, 0, 28, 0], "17531640",
             "20000101 002801", "20000101 002800", "20000101 002801"),
            ("00:59:59", [2000, 1, 1, 0, 59, 59], "17531641",
             "20000101 010000", "20000101 005959", "20000101 010000"),
        ]
        for label, values, head25, head27, head48, head49 in cases:
            with self.subTest(label=label), tempdir() as folder:
                root = Path(folder)
                origin = date(values, self.GREG)
                hist = History(root, origin, {
                    "z": {"file": "z", "tintv": 1, "tavrg": 1,
                          "tunit": "SEC"}})
                hist.sample({"z": np.zeros((64, 128))}, 1, 0, 1, None)
                header = _header(root / "z")
                self.assertEqual(header[24], head25)
                self.assertEqual(header[26], head27)
                self.assertEqual(header[47], head48)
                self.assertEqual(header[48], head49)


class GtoolHeaderAndNintTests(unittest.TestCase):
    def test_fortran_nint_matches_gfortran_edges(self):
        # Values and expected NINT outputs from the t24 gfortran 4.8.5 probe
        # (remote_nint.out.txt): only values immediately below a half-integer
        # differed from the old floor(value+0.5) implementation.
        expected = {
            0.5: 1, -0.5: -1, 1.5: 2, -1.5: -2,
            0.49999999999999994: 0, -0.49999999999999994: 0,
            7.5: 8, -7.5: -8, 6.5: 7, -6.5: -7,
        }
        for function in (gtool._nint, calendar_policy._nint, history._nint):
            with self.subTest(function=function.__module__):
                for value, result in expected.items():
                    self.assertEqual(function(value), result,
                                     msg=f"{function.__module__}({value!r})")

    def test_legacy_record_headers_and_ties(self):
        origin = date([1999, 12, 31, 0, 0, 0])
        when = date([1999, 12, 31, 8, 40, 0])
        grid = np.zeros((20, 64, 128), dtype=np.float32)
        for duration, hours in ((24000, 7), (1800, 1), (-1800, -1),
                                (21600, 6)):
            with self.subTest(duration=duration):
                raw, _ = record("U", "m/s", grid, when, origin,
                                duration=duration)
                header = {i: raw[i * 16:(i + 1) * 16].decode("ascii").strip()
                          for i in range(64)}
                self.assertEqual(header[24], "17531625")
                self.assertEqual(header[25], "HOUR")
                self.assertEqual(header[26], "19991231 084000")
                self.assertEqual(header[27], str(hours))
                self.assertEqual(header[47], "19991231 084000")
                self.assertEqual(header[48], "19991231 084000")

    def test_legacy_history_fractional_midpoint_unchanged(self):
        # Legacy datetime carries the 0.5 s directly; this pins the path
        # selected when no calendar policy is configured.
        origin = date([2000, 1, 1, 0, 29, 59])
        with tempdir() as folder:
            root = Path(folder)
            hist = History(root, origin, {
                "z": {"file": "z", "tintv": 1, "tavrg": 1, "tunit": "SEC"}})
            hist.sample({"z": np.zeros((64, 128))}, 1, 0, 1, None)
            header = _header(root / "z")
            self.assertEqual(header[24], "17531640")
            self.assertEqual(header[48], "20000101 003000")

    def test_make_basic_and_checkpoint_headers(self):
        with tempdir() as folder:
            root = Path(folder)
            fields = {name: np.zeros((1 if name == "GAPS" else 20, 64, 128),
                                     dtype=np.float32)
                      for name in ("GAU", "GAV", "GAT", "GAPS", "GAQ")}
            make_basic.save(fields, cbs0=root / "bs.gt3")
            header = _header(root / "bs.gt3")
            self.assertEqual(header[24], "0")
            self.assertEqual(header[25], "HOUR")
            self.assertEqual(header[26], "00000101 000000")
            self.assertEqual(header[27], "0")
            self.assertEqual(header[47], "00000101 000000")
            self.assertEqual(header[48], "00000101 000000")

            zeros = np.zeros((20, 64, 128))
            state = State(zeros, zeros, zeros, zeros[0], zeros)
            policy = CalendarPolicy(auto=False, gregorian=True, ideal=False)
            origin = date([1999, 12, 31, 0, 0, 0], policy)
            when = date([2000, 1, 1, 0, 0, 0], policy)
            write_checkpoint(root / "ck-policy", state, state, when, origin,
                             overwrite=True)
            header = _header(root / "ck-policy")
            self.assertEqual(header[24], "17531640")
            self.assertEqual(header[26], "20000101 000000")
            self.assertEqual(header[27], "0")
            self.assertEqual(header[47], "20000101 000000")
            self.assertEqual(header[48], "20000101 000000")

            write_checkpoint(root / "ck-legacy", state, state,
                             date([2000, 1, 1, 0, 0, 0]),
                             date([1999, 12, 31, 0, 0, 0]), overwrite=True)
            header = _header(root / "ck-legacy")
            self.assertEqual(header[24], "17531640")
            self.assertEqual(header[26], "20000101 000000")
            self.assertEqual(header[27], "0")
            self.assertEqual(header[47], "20000101 000000")
            self.assertEqual(header[48], "20000101 000000")


if __name__ == "__main__":
    unittest.main()
