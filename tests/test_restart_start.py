"""NMRSTR.START scheduling: config/schema validation and run-loop phase tests."""
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from support import tempdir
from python_lbm import run as runner
from python_lbm.calendar import date
from python_lbm.calendar_policy import CalendarPolicy
from python_lbm.config import ConfigError, Dissipation, TimeStep, validate_config
from python_lbm.dynamics import State


def config(integrate=None, **fields):
    data = {"integrate": {"out": "out"} | (integrate or {})}
    data["integrate"].update(fields)
    return data


class RestartStartConfig(unittest.TestCase):
    def test_config_accepts_null_sentinel_and_six_integers(self):
        for start in (None, [-999, 1, 1, 0, 0, 0],
                      [2000, 1, 1, 12, 0, 0]):
            with self.subTest(start=start):
                data = config(restart_schedule={
                    "file": "Restart.amat", "tintv": 1, "tunit": "DAY",
                    "start": start})
                validate_config(data, "run")

    def test_schema_declares_restart_start(self):
        schema = json.loads(
            (Path(__file__).resolve().parents[1] / "python_lbm/experiment.schema.json")
            .read_text(encoding="utf8"))
        self.assertEqual(
            schema["$defs"]["restartSchedule"]["properties"]["start"],
            {"$ref": "#/$defs/sixIntsOrNull"})

    def test_invalid_start_values_are_rejected(self):
        values = (
            [2000, 1, 1, 0, 0], [2000, 1, 1, 0, 0, 0, 0],
            [2000, 13, 1, 0, 0, 0], [2000, 1, 32, 0, 0, 0],
            [2000, 1, 1, 24, 0, 0], [2000, 1, 1, 0, 60, 0],
            [2000, 1, 1, 0, 0, 60], [True, 1, 1, 0, 0, 0],
            [2000.0, 1, 1, 0, 0, 0], "2000-01-01", 2000, {},
        )
        for value in values:
            with self.subTest(value=value):
                with self.assertRaises(ConfigError):
                    validate_config(config(restart_schedule={
                        "file": "Restart.amat", "start": value}), "run")

    def test_policy_calendar_validates_start_and_rejects_lowercase_units(self):
        with self.assertRaises(ConfigError):
            validate_config(config(
                calendar={"oauto": False, "ogrego": False, "oideal": True},
                restart_schedule={"file": "Restart.amat",
                                  "start": [2000, 13, 1, 0, 0, 0]}), "run")
        with self.assertRaises(ConfigError):
            validate_config(config(
                calendar={},
                restart_schedule={"file": "Restart.amat", "tunit": "mon"}), "run")

    def test_history_defaults_are_not_inherited_by_restart_schedule(self):
        data = config(
            history_files={"u": {"file": "u"}},
            history_defaults={"start": [2000, 1, 2, 0, 0, 0]},
            restart_schedule={"file": "Restart.amat", "tintv": 1, "tunit": "DAY"},
        )
        validate_config(data, "run")
        self.assertNotIn("start", data["integrate"]["restart_schedule"])

    def test_direct_run_rejects_invalid_start_and_unknown_fields(self):
        for schedule in (
            {"file": "Restart.amat", "start": [2000, 1, 1, 0, 0]},
            {"file": "Restart.amat", "bogus": 1},
        ):
            with self.subTest(schedule=schedule):
                with self.assertRaises(ValueError):
                    _run_schedule(schedule)


ZERO = State(
    np.zeros((20, 64, 128)), np.zeros((20, 64, 128)), np.zeros((20, 64, 128)),
    np.zeros((64, 128)), np.zeros((20, 64, 128)))
OMEGA = np.zeros((20, 64, 128))


def _fake_trajectory(model, force, days, *, options=TimeStep(), initial=None,
                     initial_previous=None, force_end=None, duration=None,
                     clock_offset=0, monitor=False, start_clock=0,
                     start_step=0, start_last_check=-1, start_dt=None):
    """Two startup steps followed by 40-minute advanced steps, without spectral work."""
    stop = days * 86400 if duration is None else duration
    a = initial if initial is not None else ZERO
    b = initial_previous if initial_previous is not None else a
    dt = 2400
    for i in (1, 2):
        yield i, 0, dt / 2 ** (options.inistp - i + 1), None, a, b, OMEGA, a, a
    i = 2
    clock = 0
    while clock < stop:
        i += 1
        delta = min(dt, stop - clock)
        yield i, clock, delta, None, a, b, OMEGA, a, a
        clock += int(delta)


def _fake_diagnostics(dyn, a, b, omega):
    return {name: ZERO.u for name in ("u", "v", "t", "p", "q", "w", "z", "psi", "chi")}


class _Dummy:
    def __init__(self, *args, **kwargs):
        pass


def _date_tuple(value):
    return (value.year, value.month, value.day,
            value.hour, value.minute, value.second)


def _run_schedule(schedule, *, calendar=None, days=2):
    calls = []

    def write(path, a, b, when, origin, *, overwrite=False):
        calls.append((_date_tuple(when), overwrite))

    with tempdir() as root:
        out = root / "run"
        with mock.patch.object(runner, "trajectory", _fake_trajectory), \
                mock.patch.object(runner, "diagnostics", _fake_diagnostics), \
                mock.patch.object(runner, "Stepper", _Dummy), \
                mock.patch.object(runner, "Dynamics", _Dummy), \
                mock.patch.object(runner, "write_checkpoint", write):
            with contextlib.redirect_stdout(io.StringIO()):
                runner.run(
                    out, days=days,
                    start_date=[2000, 1, 1, 0, 0, 0],
                    end_date=[2000, 1, 3, 0, 0, 0],
                    calendar=calendar,
                    basic_state=ZERO, steady={}, backend="python", fast=True,
                    history=("u",), restart=None, restart_schedule=schedule,
                    options=TimeStep(delt=40, tunit="MIN", inistp=2, intcal=0),
                    dissipation=Dissipation())
    return calls


class RestartStartRun(unittest.TestCase):
    def test_default_and_explicit_minus999_are_equivalent(self):
        common = {"file": "Restart.amat", "tintv": 1, "tunit": "DAY",
                  "overwt": False}
        default = _run_schedule(common)
        explicit = _run_schedule(common | {"start": [-999, 1, 1, 0, 0, 0]})
        expected = [((2000, 1, 2, 0, 0, 0), False),
                    ((2000, 1, 3, 0, 0, 0), False)]
        self.assertEqual(default, expected)
        self.assertEqual(explicit, default)

    def test_delayed_start_writes_at_start_then_interval_and_final(self):
        calls = _run_schedule({"file": "Restart.amat", "tintv": 1,
                               "tunit": "DAY", "overwt": False,
                               "start": [2000, 1, 1, 12, 0, 0]})
        self.assertEqual(
            calls,
            [((2000, 1, 1, 12, 0, 0), False),
             ((2000, 1, 2, 12, 0, 0), False),
             ((2000, 1, 3, 0, 0, 0), False)])

    def test_start_after_and_equal_to_stop(self):
        after = _run_schedule({"file": "Restart.amat", "tintv": 1,
                               "tunit": "DAY", "overwt": False,
                               "start": [2000, 1, 4, 0, 0, 0]})
        equal = _run_schedule({"file": "Restart.amat", "tintv": 1,
                               "tunit": "DAY", "overwt": False,
                               "start": [2000, 1, 3, 0, 0, 0]})
        self.assertEqual(after, [((2000, 1, 3, 0, 0, 0), False)])
        self.assertEqual(equal, [((2000, 1, 3, 0, 0, 0), False)])

    def test_overwt_flags_for_scheduled_and_final_writes(self):
        base = {"file": "Restart.amat", "tintv": 1, "tunit": "DAY"}
        replaced = _run_schedule(base | {"overwt": True})
        appended = _run_schedule(base | {"overwt": False})
        self.assertEqual(
            replaced,
            [((2000, 1, 2, 0, 0, 0), True),
             ((2000, 1, 3, 0, 0, 0), True)])
        self.assertEqual(
            appended,
            [((2000, 1, 2, 0, 0, 0), False),
             ((2000, 1, 3, 0, 0, 0), False)])

    def test_month_and_year_phase_from_past_explicit_start(self):
        for unit, start in (("MON", [1999, 12, 1, 0, 0, 0]),
                            ("YEAR", [1999, 1, 1, 0, 0, 0])):
            with self.subTest(unit=unit):
                calls = _run_schedule({"file": "Restart.amat", "tintv": 1,
                                       "tunit": unit, "overwt": False,
                                       "start": start})
                self.assertEqual(
                    calls,
                    [((2000, 1, 1, 0, 40, 0), False),
                     ((2000, 1, 3, 0, 0, 0), False)])

    def test_restart_due_month_and_year_boundaries(self):
        policy = CalendarPolicy(auto=False, gregorian=True)
        origin = date([2000, 1, 1, 0, 0, 0], policy)
        jan31 = date([2000, 1, 31, 0, 0, 0], policy)
        feb1 = date([2000, 2, 1, 0, 0, 0], policy)
        dec31 = date([2000, 12, 31, 0, 0, 0], policy)
        next_jan1 = date([2001, 1, 1, 0, 0, 0], policy)
        self.assertFalse(runner._restart_due(
            jan31, origin, origin, 1, "MON", policy))
        self.assertTrue(runner._restart_due(
            feb1, origin, origin, 1, "MON", policy))
        self.assertFalse(runner._restart_due(
            dec31, origin, origin, 1, "YEAR", policy))
        self.assertTrue(runner._restart_due(
            next_jan1, origin, origin, 1, "YEAR", policy))


if __name__ == "__main__":
    unittest.main()
