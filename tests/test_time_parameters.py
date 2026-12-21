"""NMTIME duration resolution and workflow planning regressions."""
import json
import unittest

from python_lbm.calendar import add, date, integration_seconds, unpack
from python_lbm.config import ConfigError, validate_config
from python_lbm.manifest import sha256_file
from python_lbm.planning import _integration_days
from python_lbm.workflow import run_stage
from support import tempdir


class TimeParameterTests(unittest.TestCase):
    def test_fixed_units_and_end_precedence(self):
        origin = date([2001, 12, 31, 0, 0, 0])
        for unit, length in (("SEC", 86400), ("MIN", 1440),
                             ("HOUR", 24), ("DAY", 1)):
            with self.subTest(unit=unit):
                self.assertEqual(integration_seconds(
                    origin, duration=length, duration_unit=unit,
                    end_date=[2001, 1, 1, 0, 0, 0]), 86400)
        self.assertEqual(integration_seconds(
            origin, duration=-999, end_date=[2002, 1, 2, 0, 0, 0]), 172800)

    def test_calendar_duration_carries_and_truncates(self):
        cases = [
            ([2000, 1, 31, 6, 0, 0], 1, "MON", [2000, 3, 2, 6, 0, 0]),
            ([2001, 1, 31, 6, 0, 0], 1.9, "MON", [2001, 3, 3, 6, 0, 0]),
            ([2000, 2, 29, 0, 0, 0], 1, "YEAR", [2001, 3, 1, 0, 0, 0]),
            ([0, 12, 1, 0, 0, 0], 2, "MON", [1, 2, 1, 0, 0, 0]),
        ]
        for start, length, unit, expected in cases:
            with self.subTest(start=start, unit=unit):
                origin = date(start)
                delta = integration_seconds(origin, duration=length, duration_unit=unit)
                self.assertEqual(unpack(add(origin, delta)), expected)

    def test_validation_and_plan_share_duration(self):
        section = {"out": "out", "duration": 48, "duration_unit": "HOUR",
                   "end_date": [0, 1, 1, 0, 0, 0]}
        validate_config({"integrate": section}, "run")
        self.assertEqual(_integration_days(section), 2)
        for settings in ({"duration": True}, {"duration": float("inf")},
                         {"duration": 0}, {"duration": .5},
                         {"duration_unit": "unknown"}, {"days": 3}):
            with self.subTest(settings=settings), self.assertRaises(ConfigError):
                validate_config({"integrate": section | settings}, "run")

    def test_duration_equivalent_to_days_for_both_backends(self):
        from python_lbm._native import HAS_NATIVE
        for backend in ("python", "cpp") if HAS_NATIVE else ("python",):
            with self.subTest(backend=backend), tempdir() as root:
                common = {"days": 1, "fast": True, "backend": backend,
                          "steady_enabled": False,
                          "time_step": {"delt": 240, "intcal": 0}}
                run_stage("integrate", {"integrate": common | {"out": "days"}}, root)
                timed = common | {"out": "duration", "duration": 24,
                                  "duration_unit": "HOUR",
                                  "end_date": [0, 1, 1, 0, 0, 0]}
                result = run_stage("integrate", {"integrate": timed}, root)
                self.assertEqual(result["status"], "succeeded")
                for name in ("day01.npz", "restart.npz", "steps.csv"):
                    self.assertEqual(sha256_file(root / "days" / name),
                                     sha256_file(root / "duration" / name))
                metadata = json.loads((root / "duration/run.json").read_text())
                self.assertEqual(metadata["duration_seconds"], 86400)
                self.assertEqual(metadata["days"], 1)
