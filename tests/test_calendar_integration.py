"""Calendar configuration and policy-aware runtime integration tests."""
import json
from pathlib import Path
import unittest
import numpy as np

from python_lbm._native import HAS_NATIVE
from python_lbm.calendar import date, unpack
from python_lbm.calendar_policy import CalendarPolicy, policy_from_integration
from python_lbm.config import ConfigError, TimeStep, validate_config
from python_lbm.external import export
from python_lbm.gtool import read, record
from python_lbm.history import History
from python_lbm.io import records, write_records
from python_lbm import netcdf
from python_lbm.planning import _integration_days
from python_lbm.run import run as run_model
from python_lbm.workflow import integrate as integrate_pipeline, run_stage
from python_lbm import workflow as workflow_module
from support import tempdir


class CalendarIntegrationTests(unittest.TestCase):
    @staticmethod
    def _header(path):
        header = next(iter(records(path)))
        return [header[i:i+16].decode("ascii").strip()
                for i in range(0, 1024, 16)]

    def test_policy_history_normalizes_first_begin(self):
        # t15 S03: auto-365 boundary 1199-12-31 must first label 1200/01/00.
        policy = CalendarPolicy(auto=True, gregorian=True, ideal=False)
        origin = date([1199, 12, 31, 0, 0, 0], policy)
        self.assertEqual(policy.date_from_seconds(
            policy.seconds_from_date(unpack(origin)), apply_perpetual=False),
            (1200, 1, 0, 0, 0, 0))
        with tempdir() as root:
            folder = Path(root)
            specs = {"z": {"file": "z"}, "p": {"file": "p"}}
            hist = History(folder, origin, specs)
            self.assertEqual((hist.origin.year, hist.origin.month,
                              hist.origin.day), (1200, 1, 0))
            hist.sample({"z": np.zeros((64, 128)), "p": np.zeros((64, 128))},
                        86400, 0, 86400, None)
            # First z record (1-day interval) must use normalized origin.
            self.assertEqual(self._header(folder / "z")[47], "12000100 000000")
            ship = History(folder, origin, {"p": {
                "file": "p6", "tintv": 6, "tavrg": 6, "tunit": "HOUR"}})
            ship.sample({"p": np.zeros((64, 128))}, 21600, 0, 21600, None)
            self.assertEqual(self._header(folder / "p6")[47], "12000100 000000")

    def test_gtool_headers_use_absolute_hours_and_hour_duration(self):
        policy = CalendarPolicy(auto=True, gregorian=True, ideal=False)
        origin = date([1999, 12, 31, 0, 0, 0], policy)
        when = date([1999, 12, 31, 8, 40, 0], policy)
        grid = np.zeros((20, 64, 128), dtype=np.float32)
        for duration, hours in ((24000., 7), (21600., 6), (19200., 5),
                                (86400., 24)):
            raw, _ = record("U", "m/s", grid, when, origin, duration=duration)
            meta = [raw[i:i+16].decode("ascii").strip()
                    for i in range(0, 1024, 16)]
            self.assertEqual(int(meta[24]), 17531625)
            self.assertEqual(meta[25], "HOUR")
            self.assertEqual(meta[27], str(hours))

    def test_config_activation_and_validation(self):
        base = {"out": "out", "duration": 48, "duration_unit": "HOUR"}
        validate_config({"integrate": base}, "run")
        self.assertIsNone(policy_from_integration(base))
        self.assertFalse(policy_from_integration({"calendar": {}}).perpetual)
        self.assertTrue(policy_from_integration({"calendar": {}}).auto)
        policy = policy_from_integration(
            {"calendar": {"oauto": False, "ogrego": True}, "perpet": [2000, 12, 31, 0, 0, 0]})
        self.assertFalse(policy.auto)
        self.assertTrue(policy.perpetual)
        self.assertEqual(policy.perpet_date, (2000, 12, 31))
        for calendar in (
                {"unknown": 1}, {"isecmn": 30}, {"iminhr": 30}, {"ihrday": 12},
                {"idaymo": 0}, {"imonyr": 0}, {"iyrpp": -1}, {"imonpp": 13},
                {"idaypp": 32}, {"oauto": 1}, {"oauto": True, "idaymo": 0}):
            with self.subTest(calendar=calendar), self.assertRaises(ConfigError):
                validate_config({"integrate": base | {"calendar": calendar}}, "run")
        for perpet in (
                "bad", [2000, 1, 1], [2000, 1, 1, 0, 0, "x"],
                [2000, 13, 1, 0, 0, 0], [2000, 1, 32, 0, 0, 0]):
            with self.subTest(perpet=perpet), self.assertRaises(ConfigError):
                validate_config({"integrate": base | {"perpet": perpet}}, "run")
        validate_config({"integrate": base | {"perpet": None}}, "run")
        validate_config({"integrate": base | {"calendar": {"oauto": False, "ogrego": True}}}, "run")
        validate_config({"integrate": base | {"calendar": {"oauto": True, "idaymo": 10,
                                                          "imonyr": 6}}}, "run")
        self.assertFalse(policy_from_integration({"perpet": [-1, 1, 1, 0, 0, 0]}).perpetual)
        ignored_clock = policy_from_integration(
            {"calendar": {"oauto": False, "ogrego": True, "operpt": True},
             "perpet": [2000, 12, 31, 23, 59, 59]})
        self.assertEqual(ignored_clock.perpet_date, (2000, 12, 31))
        for section in (
                base | {"calendar": {}, "init_window": {"tunit": "day"}},
                base | {"calendar": {}, "history_files": {"u": {"file": "U.grd", "tunit": "day"}}},
                base | {"calendar": {}, "history_defaults": {"tunit": "day"},
                        "history_files": {"u": {"file": "U.grd"}}},
                base | {"calendar": {}, "restart_schedule": {"file": "r.amat", "tunit": "mon"}}):
            with self.subTest(section=section), self.assertRaises(ConfigError) as caught:
                validate_config({"integrate": section}, "run")
            self.assertIn("uppercase", str(caught.exception))

    def test_legacy_default_and_explicit_policy_days(self):
        integration = {"start_date": [0, 12, 1, 0, 0, 0], "duration": 2,
                       "duration_unit": "MON"}
        self.assertEqual(_integration_days(integration), 62)
        explicit = integration | {"calendar": {}}
        policy = policy_from_integration(explicit)
        expected = policy.integration_seconds(
            [0, 12, 1, 0, 0, 0], duration=2, duration_unit="MON") // 86400
        self.assertEqual(expected, 60)
        self.assertEqual(_integration_days(explicit), expected)

    def test_perpetual_month_duration_and_lowercase_units_rejected(self):
        for settings in (
                {"calendar": {"operpt": True, "iyrpp": 1999, "imonpp": 6,
                              "idaypp": 15},
                 "duration": 1, "duration_unit": "MON"},
                {"perpet": [2000, 12, 31, 0, 0, 0], "duration": 1, "duration_unit": "MON"},
                {"calendar": {"operpt": True, "iyrpp": 1999, "imonpp": 6, "idaypp": 15},
                 "duration": 1, "duration_unit": "YEAR"},
                {"calendar": {}, "duration_unit": "day"}):
            with self.subTest(settings=settings), self.assertRaises(ConfigError):
                validate_config({"integrate": {"out": "out"} | settings}, "run")
        validate_config(
            {"integrate": {"out": "out", "duration": 48, "duration_unit": "HOUR",
                           "calendar": {"operpt": True, "iyrpp": 1999,
                                        "imonpp": 6, "idaypp": 15}}}, "run")

    def test_perpetual_history_and_restart_month_units_rejected(self):
        from python_lbm import run as model
        settings = [
            {"calendar": {"operpt": True, "iyrpp": 1999, "imonpp": 6,
                          "idaypp": 15},
             "history_files": {"u": {"file": "U.grd", "tunit": "MON"}}},
            {"calendar": {"operpt": True},
             "history_defaults": {"tunit": "YEAR"},
             "history_files": {"u": {"file": "U.grd"}}},
            {"perpet": [2000, 12, 31, 0, 0, 0],
             "restart_schedule": {"file": "R.amat", "tunit": "YEAR"}},
        ]
        for section in settings:
            with self.subTest(section=section), self.assertRaises(ConfigError):
                validate_config({"integrate": {"out": "out",
                                               "duration": 48,
                                               "duration_unit": "HOUR"}
                                 | section}, "run")
        with tempdir() as root:
            with self.assertRaisesRegex(ValueError, "MON/YEAR history units"):
                model.run(Path(root) / "out", days=1,
                          calendar={"operpt": True},
                          history_files={"u": {"file": "U.grd", "tunit": "MON"}})
            with self.assertRaisesRegex(ValueError, "MON/YEAR restart schedule"):
                model.run(Path(root) / "out2", days=1,
                          calendar={"operpt": True},
                          restart_schedule={"file": "R.amat", "tunit": "YEAR"})
            policy = CalendarPolicy(auto=False, gregorian=True, perpetual=True,
                                    perpet_date=(0, 3, 21))
            with self.assertRaisesRegex(ValueError, "MON/YEAR history units"):
                History(Path(root), date([2000, 1, 1, 0, 0, 0], policy),
                        {"u": {"file": "U.grd", "tunit": "MON"}})

    def test_perpetual_duration_seconds_use_pre_cperpt_end(self):
        policy = CalendarPolicy.from_config({
            "calendar": {"oauto": False, "ogrego": True},
            "perpet": [2000, 12, 31, 0, 0, 0]})
        for duration, unit, expected in (
                (1, "MON", 2678400), (0, "MON", 0), (1, "YEAR", 31622400)):
            with self.subTest(unit=unit, duration=duration):
                self.assertEqual(policy.integration_seconds(
                    [2000, 1, 1, 0, 0, 0], duration=duration,
                    duration_unit=unit), expected)
        section = {
            "out": "out", "start_date": [2000, 1, 1, 0, 0, 0],
            "duration": 1, "duration_unit": "MON",
            "calendar": {"oauto": False, "ogrego": True},
            "perpet": [2000, 12, 31, 0, 0, 0]}
        self.assertEqual(_integration_days(section), 31)

    def test_policy_netcdf_is_explicitly_rejected_and_direct_window_units_checked(self):
        with tempdir() as root:
            with self.assertRaisesRegex(ValueError, "NetCDF output under original"):
                netcdf.export(Path(root), days=1,
                              calendar={"oauto": False, "ogrego": False,
                                        "oideal": True})
            with self.assertRaisesRegex(ValueError,
                                        "init_window.tunit must be uppercase"):
                integrate_pipeline(
                    out=Path(root) / "out", days=1,
                    calendar={"oauto": False, "ogrego": False, "oideal": True},
                    init_window={"tunit": "day"})

    def test_workflow_postprocess_passes_policy_to_netcdf_rejection(self):
        from test_pressure_output import seed_run
        with tempdir() as root:
            folder = Path(root) / "run"
            seed_run(folder)
            config = {
                "integrate": {"out": str(folder),
                              "calendar": {"oauto": False, "ogrego": False,
                                           "oideal": True}},
                "postprocess": {"netcdf": True},
            }
            with self.assertRaisesRegex(ValueError, "NetCDF output under original"):
                run_stage("postprocess", config, root)

    def test_policy_aware_gtool_and_external_export_dates(self):
        calendar = {"oauto": False, "oideal": True}
        policy = CalendarPolicy.from_config({"calendar": calendar})
        origin = date([0, 2, 30, 0, 0, 0], policy)
        when = date([0, 2, 30, 12, 0, 0], policy)
        grid = np.zeros((20, 64, 128), dtype=np.float32)
        with tempdir() as root:
            folder = Path(root)
            source = folder / "U.grd"
            write_records(source, record("U", "m/s", grid, when, origin))
            rows = list(read(source, policy))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][1], when)
            export(folder, {"u": str(source)}, opl=False, calendar=calendar,
                   filename="result.grd")
            metadata = json.loads((folder / "result.grd.json").read_text())
            self.assertEqual(metadata["origin"], [0, 2, 30, 12, 0, 0])
            self.assertEqual(metadata["relative_days"], [0])

    def test_workflow_run_with_calendar_policy_and_history(self):
        calendar = {"oauto": False, "ogrego": False, "oideal": True,
                    "idaymo": 10, "imonyr": 12}
        settings = {
            "out": "out", "days": 1, "fast": True, "backend": "python",
            "steady_enabled": False, "time_step": {"delt": 240, "intcal": 0},
            "start_date": [0, 2, 9, 0, 0, 0], "calendar": calendar,
            "history_files": {"u": {"file": "U.grd"}},
            "restart_schedule": {"file": "Restart.amat", "tintv": 1, "tunit": "MON"},
        }
        with tempdir() as root:
            result = run_stage("integrate", {"integrate": settings}, root)
            self.assertEqual(result["status"], "succeeded")
            metadata = json.loads((Path(root) / "out/run.json").read_text())
            self.assertEqual(metadata["calendar"], calendar)
            self.assertEqual(metadata["start_date"], [0, 2, 9, 0, 0, 0])
            self.assertIn("calendar_policy.py", metadata["numerical_code_hashes"])
            policy = CalendarPolicy.from_config({"calendar": calendar})
            rows = list(read(Path(root) / "out/U.grd", policy))
            self.assertTrue(rows)
            first = rows[0][1]
            self.assertEqual(first.policy, policy)
            self.assertEqual((first.year, first.month, first.day), (0, 2, 9))

    def test_direct_integrate_policy_fsend_and_init_window(self):
        calendar = {"oauto": False, "ogrego": False, "oideal": True,
                    "idaymo": 30, "imonyr": 12}
        common = dict(days=1, fast=True, backend="python", steady_enabled=False,
                      time_step={"delt": 240, "intcal": 0},
                      calendar=calendar, history=("u",),
                      restart="restart.npz")
        with tempdir() as root:
            root = Path(root)
            integrate_pipeline(
                out=root / "fsend", start_date=[0, 2, 28, 0, 0, 0],
                fsend=[0, 3, 2, 0, 0, 0], **common)
            metadata = json.loads(
                (root / "fsend/run.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["force_end"], 345600.0)
            self.assertEqual(metadata["start_date"], [0, 2, 28, 0, 0, 0])
            policy = CalendarPolicy.from_config({"calendar": calendar})
            source = workflow_module.ROOT / "input/ncepwin.t42l20"
            fields = {}
            for name, _, grid in read(source, policy):
                fields.setdefault(name, grid)
            origin = date([0, 1, 1, 0, 0, 0], policy)
            second = date([0, 1, 2, 0, 0, 0], policy)
            chunks = []
            units = {"GAU": "m/s", "GAV": "m/s", "GAT": "K",
                     "GAPS": "hPa", "GAQ": "kg/kg"}
            for when, offset in ((origin, 0.0), (second, 1.0)):
                for name in ("GAU", "GAV", "GAT", "GAPS", "GAQ"):
                    grid = np.asarray(fields[name], dtype=np.float32).copy()
                    if offset and name == "GAU":
                        grid += offset
                    chunks.extend(record(name, units[name], grid, when, origin))
            basic_path = root / "basic-two-times.gt3"
            write_records(basic_path, chunks)
            integrate_pipeline(
                out=root / "window", start_date=[0, 1, 1, 0, 0, 0],
                basic_state=str(basic_path),
                init_window={"tunit": "DAY",
                             "tinit": [0, 1, 2, 0, 0, 0],
                             "dtbfr": 0, "dtaftr": 0}, **common)
            metadata = json.loads(
                (root / "window/run.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["start_date"], [0, 1, 1, 0, 0, 0])
            self.assertTrue((root / "window/day01.npz").is_file())
            self.assertNotEqual(
                metadata["input_hashes"]["basic"],
                json.loads((root / "fsend/run.json").read_text(encoding="utf8"))
                ["input_hashes"]["basic"])

    @unittest.skipUnless(HAS_NATIVE, "C++ native extension not built")
    def test_cpp_policy_multiple_history_records_match_python(self):
        calendar = {"oauto": False, "ogrego": False, "oideal": True,
                    "idaymo": 10, "imonyr": 12}
        history_files = {
            "u": {"file": "U.grd", "tintv": 6, "tunit": "HOUR"},
            "t": {"file": "T.grd", "tintv": 12, "tunit": "HOUR"},
        }
        settings = {
            "out": "py", "days": 1, "fast": True, "backend": "python",
            "steady_enabled": False, "time_step": {"delt": 240, "intcal": 0},
            "start_date": [0, 2, 9, 0, 0, 0], "calendar": calendar,
            "history_files": history_files,
        }
        with tempdir() as root:
            root = Path(root)
            result = run_stage("integrate", {"integrate": settings}, root)
            self.assertEqual(result["status"], "succeeded")
            policy = CalendarPolicy.from_config({"calendar": calendar})
            expected = {}
            for name, filename in (("u", "U.grd"), ("t", "T.grd")):
                rows = list(read(root / "py" / filename, policy))
                self.assertGreater(len(rows), 1, name)
                expected[name] = [
                    (row[0], unpack(row[1]), np.asarray(row[2])) for row in rows
                ]
            result = run_stage(
                "integrate",
                {"integrate": settings | {"out": "cpp", "backend": "cpp",
                                          "threads": 1}}, root)
            self.assertEqual(result["status"], "succeeded")
            metadata = json.loads((root / "cpp/run.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["backend"], "cpp")
            self.assertEqual(metadata["calendar"], calendar)
            self.assertEqual(metadata["history_files"], history_files)
            self.assertIn("native", metadata["numerical_code_hashes"])
            for name, filename in (("u", "U.grd"), ("t", "T.grd")):
                rows = list(read(root / "cpp" / filename, policy))
                actual = [
                    (row[0], unpack(row[1]), np.asarray(row[2])) for row in rows
                ]
                self.assertEqual(len(actual), len(expected[name]), name)
                self.assertEqual([(item, when) for item, when, _ in actual],
                                 [(item, when) for item, when, _ in expected[name]],
                                 name)
                for (_, when, expected_grid), (_, _, actual_grid) in zip(
                        expected[name], actual):
                    self.assertEqual(actual_grid.shape, expected_grid.shape,
                                     f"{name} {when}")
                    np.testing.assert_allclose(
                        actual_grid, expected_grid, rtol=1e-6, atol=1e-7,
                        equal_nan=True, err_msg=f"{name} {when}")

    @unittest.skipUnless(HAS_NATIVE, "C++ native extension not built")
    def test_cpp_policy_resume_same_and_rejects_calendar_perpet_changes(self):
        calendar = {"oauto": False, "ogrego": True}
        common = dict(days=1, fast=True, backend="cpp", threads=1,
                      options=TimeStep(delt=240, tunit="MIN", intcal=0),
                      calendar=calendar, history=("u",), restart="restart.npz")
        with tempdir() as root:
            out = Path(root) / "out"
            run_model(out, **common)
            metadata = json.loads((out/"run.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["backend"], "cpp")
            self.assertEqual(metadata["calendar"], calendar)
            self.assertIsNone(metadata["perpet"])
            names = ("run.json", "steps.csv", "day01.npz", "restart.npz",
                     "resume_state.npz")
            before = {name: (out/name).read_bytes() for name in names
                      if (out/name).is_file()}
            run_model(out, resume=True, **common)
            after = {name: (out/name).read_bytes() for name in names
                     if (out/name).is_file()}
            self.assertEqual(before, after)
            with self.assertRaisesRegex(
                    ValueError, r"parameter mismatch on resume for 'calendar'"):
                run_model(out, resume=True,
                          **{**common, "calendar":
                             {"oauto": False, "ogrego": True, "idaymo": 10}})
            with self.assertRaisesRegex(
                    ValueError, r"parameter mismatch on resume for 'perpet'"):
                run_model(out, resume=True,
                          **{**common, "perpet": [2000, 12, 31, 0, 0, 0]})
            after = {name: (out/name).read_bytes() for name in names
                     if (out/name).is_file()}
            self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
