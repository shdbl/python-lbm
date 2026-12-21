"""NMHIST/NMHISD START/END configuration and History sampling semantics."""
import json
from pathlib import Path
import unittest

import numpy as np

from support import tempdir

from python_lbm.calendar import date
from python_lbm.calendar_policy import CalendarPolicy
from python_lbm.config import ConfigError, validate_config
from python_lbm.history import History
from python_lbm.io import records


def _config(history_files=None, history_defaults=None, **integrate):
    section = {"out": "out"}
    if history_files is not None:
        section["history_files"] = history_files
    if history_defaults is not None:
        section["history_defaults"] = history_defaults
    section.update(integrate)
    return {"integrate": section}


def _headers(path):
    rows = []
    if not Path(path).exists():
        return rows
    for chunk in records(path):
        if len(chunk) == 1024:
            meta = [chunk[i:i+16].decode("ascii").strip() for i in range(0, 1024, 16)]
            rows.append((meta[26], meta[47], meta[48], meta[27]))
    return rows


def _run(root, specs, defaults=None, *, policy=None, start=(2000, 1, 1, 0, 0, 0),
         stop_hours=48, dt_minutes=40):
    origin = date(list(start), policy)
    hist = History(Path(root), origin, specs, defaults)
    fields = {name: np.zeros((64, 128)) for name in specs}
    stop = stop_hours * 3600
    dt = dt_minutes * 60
    last = 0
    for clock in range(0, stop, dt):
        next_clock = clock + dt
        hist.sample(fields, clock, last, next_clock, None, final=next_clock == stop)
        last = clock
    return {
        name: _headers(Path(root) / spec.get("file", name))
        for name, spec in specs.items()
    }


def _project(rows):
    """Drop HEAD(28) where a snapshot's pre-existing duration differs from t28."""
    return [(row[0], row[1], row[2]) for row in rows]


class HistoryBoundsConfigTests(unittest.TestCase):
    def test_start_end_accept_six_integers_null_and_negative_year(self):
        validate_config(_config(
            history_files={"p": {
                "file": "P.grd", "start": [2000, 1, 1, 0, 0, 0],
                "end": [2000, 1, 2, 0, 0, 0]}},
            history_defaults={"start": [-999, 0, 0, 0, 0, 0], "end": None}))
        validate_config(_config(
            history_files={"u": {"file": "U.grd"}},
            history_defaults={
                "start": [-1, 0, 0, 0, 0, 0],
                "end": [-123, 0, 0, 0, 0, 0]}))
        for value in (None, [-999, 0, 0, 0, 0, 0], [-1, 0, 0, 0, 0, 0],
                      [2000, 1, 1, 12, 0, 0]):
            with self.subTest(value=value):
                validate_config(_config(history_files={
                    "p": {"file": "P.grd", "start": value}}))
                validate_config(_config(history_files={
                    "p": {"file": "P.grd", "end": value}}))

    def test_start_end_reject_bad_shapes_types_and_dates(self):
        bad_values = (
            [2000, 1, 1, 0, 0], [2000, 1, 1, 0, 0, 0, 0],
            [2000, 1, 1, 0, 0, "0"], [2000, 1, 1, 0, 0, 0.5],
            [True, 1, 1, 0, 0, 0], "2000-01-01", 20000101,
            [2000, 13, 1, 0, 0, 0], [2000, 1, 32, 0, 0, 0],
        )
        for key in ("start", "end"):
            for value in bad_values:
                with self.subTest(key=key, value=value), self.assertRaises(ConfigError):
                    validate_config(_config(history_files={
                        "p": {"file": "P.grd", key: value}}))
                with self.subTest(key=key, value=value, where="history_defaults"), \
                        self.assertRaises(ConfigError):
                    validate_config(_config(
                        history_files={"p": {"file": "P.grd"}},
                        history_defaults={key: value}))

    def test_policy_date_validation_uses_calendar(self):
        # 2000 is valid Gregorian, but the original explicit ideal calendar
        # rejects a 13th month regardless of calendar mode.
        for calendar in (None, {}):
            section = _config(history_files={
                "p": {"file": "P.grd", "start": [2000, 13, 1, 0, 0, 0]}})
            if calendar is not None:
                section["integrate"]["calendar"] = calendar
            with self.assertRaises(ConfigError):
                validate_config(section, "run")

    def test_schema_contains_start_and_end(self):
        schema = json.loads(
            (Path(__file__).resolve().parents[1] / "python_lbm/experiment.schema.json")
            .read_text(encoding="utf8"))
        entry = schema["$defs"]["historyEntry"]["properties"]
        self.assertEqual(entry["start"], {"$ref": "#/$defs/sixIntsOrNull"})
        self.assertEqual(entry["end"], {"$ref": "#/$defs/sixIntsOrNull"})


class HistoryStartEndTests(unittest.TestCase):
    POLICY = staticmethod(lambda: CalendarPolicy(auto=True, gregorian=True, ideal=False))

    def test_default_start_end_unchanged(self):
        specs = {
            "u": {"file": "u", "tintv": 12, "tavrg": 6, "tunit": "HOUR"},
            "z": {"file": "z", "tintv": 1, "tavrg": 1, "tunit": "DAY"},
            "p": {"file": "p", "tintv": 6, "tavrg": 6, "tunit": "HOUR"},
            "t": {"file": "t", "tintv": 24, "tavrg": 24, "tunit": "HOUR"},
        }
        expected = {
            "u": [
                ("20000101 084000", "20000101 052000", "20000101 112000", "7"),
                ("20000101 204000", "20000101 172000", "20000101 232000", "7"),
                ("20000102 084000", "20000102 052000", "20000102 112000", "7"),
                ("20000102 204000", "20000102 172000", "20000102 232000", "7"),
            ],
            "z": [
                ("20000101 120000", "20000101 000000", "20000101 232000", "23"),
                ("20000102 120000", "20000102 000000", "20000102 232000", "24"),
            ],
            "p": [
                ("20000101 030000", "20000101 000000", "20000101 052000", "5"),
                ("20000101 090000", "20000101 060000", "20000101 112000", "6"),
                ("20000101 150000", "20000101 120000", "20000101 172000", "6"),
                ("20000101 210000", "20000101 180000", "20000101 232000", "6"),
                ("20000102 030000", "20000102 000000", "20000102 052000", "6"),
                ("20000102 090000", "20000102 060000", "20000102 112000", "6"),
                ("20000102 150000", "20000102 120000", "20000102 172000", "6"),
                ("20000102 210000", "20000102 180000", "20000102 232000", "6"),
            ],
            "t": [
                ("20000101 120000", "20000101 000000", "20000101 232000", "23"),
                ("20000102 120000", "20000102 000000", "20000102 232000", "24"),
            ],
        }
        with tempdir() as root:
            got = _run(root, specs, policy=self.POLICY())
        self.assertEqual(got, expected)

    def test_midrun_start_phase_and_first_windows_match_t28(self):
        specs = {
            "u": {"file": "u", "tintv": 12, "tavrg": 6, "tunit": "HOUR",
                  "start": [2000, 1, 1, 12, 0, 0]},
            "z": {"file": "z", "tintv": 1, "tavrg": 1, "tunit": "DAY",
                  "start": [2000, 1, 1, 12, 0, 0]},
            "p": {"file": "p", "tintv": 6, "tavrg": 6, "tunit": "HOUR",
                  "start": [2000, 1, 1, 12, 0, 0]},
        }
        expected = {
            "u": [
                ("20000101 204000", "20000101 172000", "20000101 232000", "7"),
                ("20000102 084000", "20000102 052000", "20000102 112000", "7"),
                ("20000102 204000", "20000102 172000", "20000102 232000", "7"),
            ],
            "z": [
                ("20000101 180000", "20000101 000000", "20000102 112000", "35"),
                ("20000102 180000", "20000102 120000", "20000102 232000", "12"),
            ],
            "p": [
                ("20000101 120000", "20000101 060000", "20000101 172000", "11"),
                ("20000101 210000", "20000101 180000", "20000101 232000", "6"),
                ("20000102 030000", "20000102 000000", "20000102 052000", "6"),
                ("20000102 090000", "20000102 060000", "20000102 112000", "6"),
                ("20000102 150000", "20000102 120000", "20000102 172000", "6"),
                ("20000102 210000", "20000102 180000", "20000102 232000", "6"),
            ],
        }
        for policy in (self.POLICY(), None):
            with self.subTest(policy=policy), tempdir() as root:
                got = _run(root, specs, policy=policy)
                self.assertEqual(got, expected)

    def test_negative_start_years_match_default(self):
        specs = {
            "u": {"file": "u", "tintv": 12, "tavrg": 6, "tunit": "HOUR",
                  "start": [-999, 0, 0, 0, 0, 0]},
            "p": {"file": "p", "tintv": 6, "tavrg": 6, "tunit": "HOUR",
                  "start": [-1, 0, 0, 0, 0, 0]},
            "z": {"file": "z", "tintv": 1, "tavrg": 1, "tunit": "DAY",
                  "start": [-123, 0, 0, 0, 0, 0]},
        }
        default_specs = {name: {k: v for k, v in spec.items() if k != "start"}
                         for name, spec in specs.items()}
        with tempdir() as root:
            got = _run(root, specs, policy=self.POLICY())
        with tempdir() as root:
            baseline = _run(root, default_specs, policy=self.POLICY())
        for name in specs:
            self.assertEqual(got[name], baseline[name])
        self.assertEqual(len(got["u"]), 4)
        self.assertEqual(len(got["p"]), 8)
        self.assertEqual(len(got["z"]), 2)

    def test_clean_end_stops_at_record_time_without_original_defect(self):
        d01 = {
            "u": {"file": "u", "tintv": 12, "tavrg": 6, "tunit": "HOUR"},
            "z": {"file": "z", "tintv": 1, "tavrg": 1, "tunit": "DAY"},
            "p": {"file": "p", "tintv": 6, "tavrg": 6, "tunit": "HOUR"},
        }
        exact = {
            "u": {**d01["u"], "end": [2000, 1, 1, 12, 0, 0]},
            "z": {**d01["z"], "end": [2000, 1, 2, 0, 0, 0]},
            "p": {**d01["p"], "end": [2000, 1, 1, 6, 0, 0]},
        }
        before = {
            "u": {**d01["u"], "end": [2000, 1, 1, 0, 30, 0]},
            "z": {**d01["z"], "end": [1999, 12, 31, 0, 0, 0]},
            "p": {**d01["p"], "end": [2000, 1, 1, 3, 0, 0]},
        }
        combo = {
            "u": {**d01["u"], "start": [2000, 1, 1, 12, 0, 0],
                  "end": [2000, 1, 2, 0, 0, 0]},
            "p": {**d01["p"], "start": [2000, 1, 1, 12, 0, 0],
                  "end": [2000, 1, 2, 6, 0, 0]},
            "z": {**d01["z"], "start": [2000, 1, 1, 12, 0, 0],
                  "end": [2000, 1, 2, 12, 0, 0]},
        }
        with tempdir() as root:
            baseline = _run(root, d01, policy=self.POLICY())
        with tempdir() as root:
            got_exact = _run(root, exact, policy=self.POLICY())
        with tempdir() as root:
            got_before = _run(root, before, policy=self.POLICY())
        with tempdir() as root:
            got_combo = _run(root, combo, policy=self.POLICY())
        for name in ("u", "z", "p"):
            self.assertEqual(len(got_exact[name]), 1, name)
            self.assertEqual(got_exact[name][0], baseline[name][0], name)
            self.assertEqual(got_before[name], [], name)
        self.assertEqual({k: len(v) for k, v in got_combo.items()},
                         {"u": 1, "p": 3, "z": 1})
        # START phase matches D06 first rows; END records are not corrupted.
        self.assertEqual(got_combo["u"][0][0], "20000101 204000")
        self.assertEqual(got_combo["p"][0][0], "20000101 120000")
        self.assertEqual(got_combo["z"][0][0], "20000101 180000")

    def test_snapshot_start_end_and_first_windows(self):
        with tempdir() as root:
            default_z = _run(root, {
                "z": {"file": "z", "tintv": 12, "tavrg": 0, "tunit": "HOUR"}},
                policy=self.POLICY())
        self.assertEqual(_project(default_z["z"]), [
            ("20000101 120000", "20000101 112000", "20000101 112000"),
            ("20000102 000000", "20000101 232000", "20000101 232000"),
            ("20000102 120000", "20000102 112000", "20000102 112000"),
            ("20000103 000000", "20000102 232000", "20000102 232000"),
        ])
        with tempdir() as root:
            started = _run(root, {
                "t": {"file": "t", "tintv": 12, "tavrg": 0, "tunit": "HOUR",
                      "start": [2000, 1, 1, 6, 0, 0]}}, policy=self.POLICY())
        self.assertEqual(_project(started["t"]), [
            ("20000101 180000", "20000101 172000", "20000101 172000"),
            ("20000102 060000", "20000102 052000", "20000102 052000"),
            ("20000102 180000", "20000102 172000", "20000102 172000"),
        ])
        with tempdir() as root:
            ended = _run(root, {
                "p": {"file": "p", "tintv": 6, "tavrg": 0, "tunit": "HOUR",
                      "end": [2000, 1, 1, 6, 0, 0]}}, policy=self.POLICY())
        self.assertEqual(_project(ended["p"]), [
            ("20000101 060000", "20000101 052000", "20000101 052000"),
        ])

    def test_nmhisd_inheritance_and_overrides(self):
        specs = {
            "u": {"file": "u"},
            "p": {"file": "p", "start": [-999, 0, 0, 0, 0, 0],
                  "tintv": 6, "tavrg": 0, "tunit": "HOUR"},
            "t": {"file": "t", "end": [-999, 0, 0, 0, 0, 0],
                  "tintv": 24, "tavrg": 24, "tunit": "HOUR"},
            "z": {"file": "z", "tintv": 1, "tavrg": 1, "tunit": "DAY",
                  "start": [2000, 1, 1, 0, 0, 0],
                  "end": [2000, 1, 2, 0, 0, 0]},
        }
        defaults = {"tintv": 12, "tavrg": 6, "tunit": "HOUR",
                    "start": [2000, 1, 1, 12, 0, 0],
                    "end": [2000, 1, 2, 12, 0, 0]}
        with tempdir() as root:
            got = _run(root, specs, defaults, policy=self.POLICY())
        self.assertEqual({k: len(v) for k, v in got.items()},
                         {"u": 2, "p": 6, "t": 2, "z": 1})
        # u inherits NMHISD START=12/END=next-day-12; its first window is D06.
        self.assertEqual(got["u"][0],
                         ("20000101 204000", "20000101 172000", "20000101 232000", "7"))
        self.assertEqual(got["u"][1][0], "20000102 084000")
        # p overrides START to registration, retains inherited END; snapshot.
        self.assertEqual(_project(got["p"][:1]), [
            ("20000101 060000", "20000101 052000", "20000101 052000")])
        self.assertEqual(got["p"][-1][0], "20000102 120000")
        # t overrides END to no-end and inherits START=12 from NMHISD.
        self.assertEqual(got["t"], [
            ("20000101 180000", "20000101 000000", "20000102 112000", "35"),
            ("20000102 180000", "20000102 120000", "20000102 232000", "12"),
        ])
        self.assertEqual(got["z"], [
            ("20000101 120000", "20000101 000000", "20000101 232000", "23"),
        ])

    def test_null_and_negative_override_inherited_defaults(self):
        defaults = {"tintv": 12, "tavrg": 6, "tunit": "HOUR",
                    "start": [2000, 1, 1, 12, 0, 0],
                    "end": [2000, 1, 2, 12, 0, 0]}
        with tempdir() as root:
            got = _run(root, {"u": {"file": "u", "start": None, "end": None}},
                       defaults, policy=self.POLICY())
        self.assertEqual(len(got["u"]), 4)
        self.assertEqual(got["u"][0][0], "20000101 084000")
        with tempdir() as root:
            got = _run(root, {"u": {"file": "u", "start": [-1, 0, 0, 0, 0, 0]}},
                       defaults, policy=self.POLICY())
        self.assertEqual(len(got["u"]), 3)  # END still inherited; clean stop at 36h
        self.assertEqual(got["u"][0][0], "20000101 084000")

    def test_mon_year_short_average_start(self):
        for start in ([1999, 12, 1, 0, 0, 0], [1999, 1, 1, 0, 0, 0]):
            specs = {
                "p": {"file": "p", "tintv": 1, "tavrg": 0, "tunit": "MON",
                      "start": start},
                "t": {"file": "t", "tintv": 1, "tavrg": 1, "tunit": "MON",
                      "start": start},
            }
            with self.subTest(start=start), tempdir() as root:
                got = _run(root, specs, policy=self.POLICY())
                self.assertEqual(_project(got["p"]), [
                    ("20000101 012000", "20000101 004000", "20000101 004000")])
                self.assertEqual(got["t"], [
                    ("20000101 004000", "20000101 000000", "20000101 004000", "1"),
                    ("20000102 004000", "20000101 012000", "20000102 232000", "47"),
                ])

    def test_workflow_integrate_writes_explicit_start_end_history(self):
        from python_lbm.workflow import run_stage
        settings = {
            "out": "out", "days": 1, "fast": True, "backend": "python",
            "steady_enabled": False, "time_step": {"delt": 40, "intcal": 0},
            "start_date": [2000, 1, 1, 0, 0, 0], "calendar": {},
            "history_files": {"p": {
                "file": "P.grd", "tintv": 6, "tavrg": 6, "tunit": "HOUR",
                "start": [2000, 1, 1, 0, 0, 0],
                "end": [2000, 1, 1, 12, 0, 0]}},
        }
        with tempdir() as root:
            result = run_stage("integrate", {"integrate": settings}, root)
            self.assertEqual(result["status"], "succeeded")
            rows = _headers(Path(root) / "out/P.grd")
        self.assertEqual(len(rows), 2)
        self.assertEqual([row[0] for row in rows],
                         ["20000101 030000", "20000101 090000"])


if __name__ == "__main__":
    unittest.main()
