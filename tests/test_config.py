import json
import os
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from support import tempdir
from python_lbm.config import (BASIC_FIELDS, CONFIG_FIELDS, DISSIPATION_FIELDS,
                          FORCING_FIELDS, HISTORY_ENTRY_FIELDS,
                          INIT_WINDOW_FIELDS, INTEGRATE_FIELDS, POST_FIELDS,
                          POSTPROCESS_FIELDS, REDISTRIBUTE_FIELDS,
                          RESTART_SCHEDULE_FIELDS, RESERVED_OUTPUTS,
                          TIME_STEP_FIELDS, WORKFLOW_FILES, ConfigError,
                          Dissipation, TimeStep, DRAG_DAYS,
                          dissipation_record, output_name_conflicts,
                          validate_config)
from python_lbm.dynamics import Dynamics, State
from python_lbm.integrator import Stepper, N, DAY
from python_lbm.io import basic, write_records
from python_lbm.vertical import SIG, Implicit, CP, SKAPPA


SECTIONS = {"basic", "forcing", "postprocess", "redistribute"}


def config(integrate=None, **fields):
    data = {"integrate": {"out": "out"} | (integrate or {})}
    for key, value in fields.items():
        if key in SECTIONS:
            data[key] = value
        else:
            data["integrate"][key] = value
    return data


class LegacyConfiguration(unittest.TestCase):
    def test_existing_configs_validate(self):
        project = Path(__file__).resolve().parents[1]
        files = [project/"experiment.example.json", project/"experiment.scheduled.example.json",
                 *sorted((project/"experiments").glob("*.json"))]
        for path in files:
            with self.subTest(path=path.name):
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                original = json.loads(path.read_text(encoding="utf-8-sig"))
                validate_config(data, "run")
                self.assertEqual(data, original)

    def test_default_records_keep_old_fields(self):
        self.assertEqual({name: getattr(TimeStep(), name) for name in
                          ("delt", "tunit", "inistp", "intcal", "dtmin", "dtlcm", "safer")},
            {"delt": 40, "tunit": "MIN", "inistp": 2, "intcal": 120,
             "dtmin": 1, "dtlcm": 60, "safer": .8})
        self.assertEqual(list(dissipation_record(Dissipation())),
                         ["order", "tefold_days", "ddragv", "ddragd", "ddragt",
                          "ddragq", "vdifv", "vdifd", "vdift", "vdifq", "tfil"])
        self.assertEqual(dissipation_record(Dissipation())["ddragv"], DRAG_DAYS)
        advanced = Dissipation(tefv_days=1., orderk=(2,) + (None,)*19)
        self.assertIn("tefv_days", dissipation_record(advanced))
        self.assertNotIn("ray0_days", dissipation_record(advanced))

    def test_default_rates_match_previous_formula(self):
        n = N
        h = (n*(n+1)/(42*43))**2/(0.5*DAY)
        sponge = (1+np.tanh(8000/7000*np.log(SIG[-1]/SIG)))/(30*DAY)
        uv = np.maximum(h-h[1], 0)[:, None]+sponge
        def drag(days):
            ds = np.asarray(days, float)
            return np.divide(1., ds*DAY, out=np.zeros_like(ds), where=ds > 0)
        expected = {"z": uv+drag(DRAG_DAYS), "d": uv+drag(DRAG_DAYS),
                    "t": h[:, None]+drag(DRAG_DAYS), "q": h[:, None]+drag((0,)*20)}
        stepper = Stepper(Dynamics(State.from_gtool(basic())))
        for key, value in expected.items():
            np.testing.assert_array_equal(getattr(stepper, "rate_"+key), value)


class ConfigurationErrors(unittest.TestCase):
    def bad(self, data, stage="integrate", contains=None):
        with self.assertRaises(ConfigError) as caught:
            validate_config(data, stage)
        if contains:
            self.assertIn(contains, str(caught.exception))
        return caught.exception

    def test_sections_and_unknown_fields(self):
        self.bad({"bogus": {}}, contains="unknown section")
        self.bad(config(bogus=1), contains="integrate.bogus")
        self.bad(config(time_step={"bogus": 1}), contains="integrate.time_step.bogus")
        self.bad(config(basic_state=3), contains="integrate.basic_state")
        self.bad({"integrate": {"out": "x"}, "postprocess": {"opl": 1}},
                 stage="run", contains="postprocess.opl")
        self.bad(config(init_window={"unknown": 1}), contains="init_window.unknown")

    def test_time_step_types_units_and_ranges(self):
        self.bad(config(time_step={"tunit": "WEEK"}), contains="time_step.tunit")
        self.bad(config(time_step={"delt": True}), contains="time_step.delt")
        self.bad(config(time_step={"delt": 0}), contains="time_step.delt")
        self.bad(config(time_step={"inistp": 1.5}), contains="time_step.inistp")
        self.bad(config(time_step={"dtmin": 60, "dtlcm": 30}), contains="time_step.dtlcm")
        self.bad(config(time_step={"safer": 0}), contains="time_step.safer")
        self.bad(config(time_step={"delt": 1, "tunit": "SEC", "inistp": 2}),
                 contains="time_step.inistp")
        validate_config(config(time_step={"delt": 60, "tunit": "SEC", "intcal": 0}))

    def test_dissipation_values_and_layer_order(self):
        self.bad(config(dissipation={"order": 3}), contains="dissipation.order")
        self.bad(config(dissipation={"tefold_days": 0}), contains="tefold_days")
        self.bad(config(dissipation={"tfil": .5}), contains="dissipation.tfil")
        self.bad(config(dissipation={"ddragv": [1]*19}), contains="ddragv")
        self.bad(config(dissipation={"ddragv": [1]*19+[float("nan")]}), contains="ddragv[19]")
        self.bad(config(dissipation={"tefv_days": 0}), contains="tefv_days")
        self.bad(config(dissipation={"tefv_days": "day"}), contains="tefv_days")
        self.bad(config(dissipation={"orderk": [3]+[None]*19}), contains="orderk[0]")
        self.bad(config(dissipation={"tefolk_days": [None]*19}), contains="tefolk_days")
        self.bad(config(dissipation={"raylei_days": [0]+[None]*19}), contains="raylei_days[0]")
        self.bad(config(dissipation={"ray0_days": -1}), contains="ray0_days")
        self.bad(config(dissipation={"z_sclh_m": 0}), contains="z_sclh_m")
        self.bad(config(dissipation={"rzofts_m": "x"}), contains="rzofts_m")
        self.bad(config(dissipation={"ray0_pa": 1}), contains="unknown field")

    def test_new_dissipation_values_validate(self):
        values = {"tefv_days": 1., "tefd_days": 2., "teft_days": 3., "tefq_days": 4.,
                  "orderk": [2]+[None]*19, "tefolk_days": [3]+[None]*19,
                  "tefvk_days": [None, 4]+[None]*18, "tefdk_days": [None]*20,
                  "teftk_days": [None]*20, "tefqk_days": [None]*20,
                  "ray0_days": 60., "ray0d_days": 45.,
                  "raylei_days": [None, 10]+[None]*18,
                  "rayled_days": [None]*20, "z_sclh_m": 9000.,
                  "rz_sclh_m": 6500., "rzofts_m": 1000.}
        validate_config(config(dissipation=values))
        d = Dissipation(**values)
        self.assertEqual(d.tefvk_days[1], 4)

    def test_basic_combinations(self):
        def basic_block(**kw):
            return config(basic={"cncep": "ncep.grd", "calt": "terrain.grd", **kw})
        self.bad({"basic": {"calt": "t"}}, stage="basic", contains="cncep")
        self.bad({"basic": {"cncep": "n", "cecm": "e", "calt": "t"}},
                 stage="basic", contains="cncep")
        self.bad({"basic": {"cncep": "n"}}, stage="basic", contains="basic.calt")
        self.bad({"basic": {"cncep": "n", "calt": "t"}},
                 stage="basic", contains="cbs0 or cbs")
        self.bad({"basic": {"cncep": "n", "calt": "t", "kmo": 13, "cbs": "x"}},
                 stage="basic", contains="basic.kmo")
        self.bad({"basic": {"cncep": "n", "calt": "t", "navg": 0, "cbs": "x"}},
                 stage="basic", contains="basic.navg")
        self.bad({"basic": {"cncep": "n", "calt": "t", "smooth_degree": 43, "cbs": "x"}},
                 stage="basic", contains="smooth_degree")
        self.bad({"basic": {"cncep": "n", "calt": "t", "cbs": "x", "ousez": False}},
                 stage="basic", contains="basic.cncep2")
        self.bad({"basic": {"cncep": "n", "calt": "t", "cbs": "x", "cncep2": "p"}},
                 stage="basic", contains="basic.cncep2")
        self.bad({"basic": {"cecm": "e", "calt": "t", "cbs": "x", "ousez": False}},
                 stage="basic", contains="basic.ousez")
        self.bad({"basic": {"cecm": "e", "cbs": "x"}}, stage="basic", contains="basic.calt")
        self.bad({"basic": {"cecm": "e", "calt": "t", "cbs": "x", "cncep2": "p"}},
                 stage="basic", contains="basic.cncep2")
        validate_config({"basic": {"cncep": "n", "calt": "t", "cbs": "x"}}, "basic")
        validate_config({"basic": {"cncep": "n", "cncep2": "p", "ousez": False, "cbs": "x"}}, "basic")
        validate_config({"basic": {"cecm": "e", "calt": "t", "cbs": "x"}}, "basic")

    def test_forcing_combinations(self):
        def forcing(**kw):
            base = {"out": "f.grd"}
            return {"forcing": base | kw}
        self.bad(forcing(khpr=3), stage="forcing", contains="forcing.khpr")
        self.bad(forcing(khpr=1, xdil=0), stage="forcing", contains="forcing.xdil")
        self.bad(forcing(khpr=2, ydil=0), stage="forcing", contains="forcing.ydil")
        self.bad(forcing(khpr=5), stage="forcing", contains="forcing.real_heat")
        self.bad(forcing(khpr=1, real_heat="p.grd"), stage="forcing", contains="real_heat")
        self.bad(forcing(khpr=5, real_heat="p.grd", kvpr=5), stage="forcing", contains="azmannual")
        self.bad(forcing(khpr=5, real_heat="p.grd", kvpr=5, azmannual=[1]*19),
                 stage="forcing", contains="azmannual")
        self.bad(forcing(khpr=5, real_heat="p.grd", kvpr=2, azmannual=[1]*20),
                 stage="forcing", contains="azmannual")
        self.bad(forcing(khpr=1, legacy_index=True), stage="forcing", contains="legacy_index")
        self.bad(forcing(khpr=1, s2d=0), stage="forcing", contains="forcing.s2d")
        self.bad(forcing(khpr=1, ovor="yes"), stage="forcing", contains="forcing.ovor")
        self.bad({"forcing": {"khpr": 1}}, stage="forcing", contains="forcing.out")
        run = {"integrate": {"out": "out"}, "forcing": {"out": "f.grd", "khpr": 1, "oclassic": False}}
        self.bad(run, stage="run", contains="forcing.oclassic")
        validate_config(forcing(khpr=5, kvpr=5, real_heat="p.grd", azmannual=[1]*20,
                                legacy_index=True), "forcing")
        validate_config(forcing(khpr=2, ydil=30), "forcing")

    def test_integrate_combinations(self):
        self.bad({"integrate": {}}, stage="integrate", contains="integrate.out")
        self.bad(config(basic_state=""), contains="integrate.basic_state")
        self.bad(config(days=True), contains="integrate.days")
        self.bad(config(days=0), contains="integrate.days")
        self.bad(config(scale=float("inf")), contains="integrate.scale")
        self.bad(config(start_date=[0, 1, 1, 0, 0, 0],
                        end_date=[0, 1, 1, 12, 0, 0]), contains="whole number of days")
        self.bad(config(start_date=[0, 1, 2, 0, 0, 0],
                        end_date=[0, 1, 1, 0, 0, 0]), contains="follow start_date")
        self.bad(config(days=2, start_date=[0, 1, 1, 0, 0, 0],
                        end_date=[0, 1, 4, 0, 0, 0]), contains="conflicts")
        self.bad(config(force_end_day=0), contains="force_end_day")
        self.bad(config(force_end_day=1, fsend=[0, 1, 2, 0, 0, 0]),
                 contains="fsend or force_end_day")
        self.bad(config(fsend=[0, 1, 1, 0, 0, 0]), contains="after start_date")
        self.bad(config(fsend=[0, 1, 2]), contains="integrate.fsend")
        self.bad(config(init_window={"tunit": "MON"}), contains="init_window.tunit")
        self.bad(config(init_window={"dtbfr": -1}), contains="init_window.dtbfr")
        self.bad(config(init_window={"tinit": [0, 13, 1, 0, 0, 0]}),
                 contains="init_window.tinit")
        self.bad(config(history=["u", "u"]), contains="duplicate history")
        self.bad(config(history=["bogus"]), contains="unknown history")
        self.bad(config(restart="../x.npz"), contains="integrate.restart")
        self.bad(config(restart="x.dat"), contains="integrate.restart")
        self.bad(config(restart="day01.npz"), contains="daily")
        self.bad(config(history_files={"u": {"file": "day01.npz"}}),
                 contains="daily")
        self.bad(config(restart_schedule={"file": "manifest.json"}),
                 contains="conflicts")
        self.bad(config(restart_schedule={"file": "day01.npz"}),
                 contains="conflicts")
        self.bad(config(history_files={"u": {"file": "../u.gt3"}}),
                 contains="history_files.u.file")
        self.bad(config(history_files={"u": {"file": "x"}, "v": {"file": "x"}}),
                 contains="duplicates history file")
        self.bad(config(history_files={"u": {"file": "steps.csv"}}),
                 contains="conflicts with output")
        self.bad(config(history_files={"u": {"file": "u.gt3", "tunit": "MON", "tavrg": 1.5}}),
                 contains="whole months")
        self.bad(config(history_files={"u": {"file": "u.gt3", "dfmt": "UR2"}}),
                 contains="dfmt")
        self.bad(config(history_files={"u": {"file": "u.gt3", "fact": float("inf")}}),
                 contains="fact")
        self.bad(config(history_files={"u": {"file": "u.gt3", "dfmt": "(F10.2)"}}),
                 contains="formatted ASCII")
        for bad_defaults in (
                {"fact": "2.5"}, {"fact": True}, {"fact": float("nan")},
                {"fact": float("inf")}, {"dfmt": "UR2"},
                {"dfmt": "(F10.2)"}, {"dfmt": "F10.2"}, {"dfmt": 4}):
            with self.subTest(history_defaults=bad_defaults):
                expected = ("fact" if "fact" in bad_defaults
                            else "dfmt" if bad_defaults.get("dfmt") == 4
                            else "formatted ASCII")
                self.bad(config(history_files={"u": {"file": "u.gt3"}},
                                history_defaults=bad_defaults),
                         contains=expected)
        self.bad(config(history_files={"u": {"file": "u.gt3", "square": "yes"}}),
                 contains="square")
        self.bad(config(history_files={"u": {"file": "u.gt3", "psmlt": "yes"}}),
                 contains="psmlt")
        self.bad(config(history_files={"u": {"file": "u.gt3"}},
                        history_defaults={"square": True}),
                 contains="SQUARE is NMHIST-only")
        self.bad(config(history_defaults={"tintv": 12}), contains="requires history_files")
        self.bad(config(history_files={"u": {"file": "u.gt3"}},
                        restart_schedule={"file": "u.gt3"}), contains="conflicts")
        self.bad(config(restart_schedule={"tunit": "WEEK"}), contains="restart_schedule.tunit")
        self.bad(config(restart_schedule={"tintv": 0}), contains="restart_schedule.tintv")
        self.bad(config(tbar0=0), contains="tbar0")
        self.bad(config(day_length_seconds=float("nan")), contains="day_length_seconds")
        validate_config(config(days=2, time_step={"intcal": 0, "delt": 60},
                               dissipation={"tefv_days": 1},
                               terrain="",
                               start_date=[0, 1, 1, 0, 0, 0],
                               end_date=[0, 1, 3, 0, 0, 0],
                               history_files={"u": {"file": "u.gt3", "tunit": "HOUR",
                                                    "square": True, "psmlt": True}},
                               history_defaults={"dfmt": "UR4", "fact": 1.0},
                               restart_schedule={"file": "Restart.amat", "tunit": "DAY"},
                               init_window={"tunit": "DAY", "dtbfr": 0, "dtaftr": 10},
                               tbar0=300., day_length_seconds=86400.))

    def test_postprocess_combinations(self):
        base = config(postprocess={"opl": True, "groups": [{"filename": "a.grd"}]})
        validate_config(base, "run")
        self.bad(config(postprocess={"select": ["u"]}), stage="postprocess",
                 contains="needs sources or integrate.history_files")
        self.bad(config(postprocess={"groups": [{"select": ["u"]}]}), stage="postprocess",
                 contains="needs sources")
        sources = {"u": "u.gt3", "v": "v.gt3"}
        self.bad(config(postprocess={"sources": sources, "select": ["u", "t"]}),
                 stage="postprocess", contains="not in sources: t")
        self.bad(config(history_files={"u": {"file": "u.gt3"}},
                        postprocess={"select": ["t"]}), stage="postprocess",
                 contains="not in history_files: t")
        self.bad(config(postprocess={"fact": {"bogus": 2}}), stage="postprocess",
                 contains="fact.bogus")
        self.bad(config(postprocess={"fact": {"u": "2"}}), stage="postprocess",
                 contains="fact.u")
        self.bad(config(postprocess={"filename": "../a.grd"}), stage="postprocess",
                 contains="filename")
        self.bad(config(postprocess={"netcdf": "yes"}), stage="postprocess",
                 contains="netcdf")
        self.bad(config(postprocess={"groups": [{"filename": "a.grd"}, {"filename": "a.grd"}]}),
                 stage="postprocess", contains="duplicates output")
        self.bad(config(postprocess={"groups": [
                    {"filename": "a.grd", "nc_name": "a.nc"},
                    {"filename": "b.grd", "nc_name": "a.nc"}]}),
                 stage="postprocess", contains="duplicates NetCDF")
        self.bad(config(postprocess={"groups": []}), stage="postprocess",
                 contains="groups")
        self.bad(config(postprocess={"sources": {"u": ""}}), stage="postprocess",
                 contains="sources.u")
        validate_config(config(postprocess={"sources": sources, "select": ["u"],
                                             "fact": {"u": 2.}, "opl": False}), "postprocess")

    def test_pressure_output_options(self):
        validate_config(config(postprocess={"pressure_levels_hpa": [850, 500, 100],
                                             "pressure_interpolation": "linear"}), "run")
        self.bad(config(postprocess={"pressure_levels_hpa": [500, 850]}), stage="run",
                 contains="must be strictly descending")
        self.bad(config(postprocess={"pressure_levels_hpa": [850.0, 849.99999]}), stage="run",
                 contains="must be strictly descending")
        self.bad(config(postprocess={"pressure_levels_hpa": [850, 0]}), stage="run",
                 contains="pressure_levels_hpa[1]")
        self.bad(config(postprocess={"pressure_levels_hpa": [1e300]}), stage="run",
                 contains="single-precision storage")
        self.bad(config(postprocess={"pressure_levels_hpa": [850],
                                     "pressure_interpolation": "cubic"}), stage="run",
                 contains="pressure_interpolation")
        self.bad(config(postprocess={"opl": False, "pressure_levels_hpa": [850]}),
                 stage="run", contains="pressure-level options require opl=true")
        self.bad(config(postprocess={"pressure_levels_hpa": [1000 - index for index in range(101)]}),
                 stage="run", contains="at most 100 values")

    def test_redistribute_combinations(self):
        self.bad({"redistribute": {}}, stage="redistribute", contains="redistribute.cdr")
        self.bad({"redistribute": {"cdr": "in", "cfo": "out", "nmax": 43}},
                 stage="redistribute", contains="redistribute.nmax")
        self.bad({"redistribute": {"cdr": "in", "cfo": "out", "nmax": 2, "mmax": 3}},
                 stage="redistribute", contains="redistribute.ntr")
        self.bad({"redistribute": {"cdr": "in", "cfo": "out", "kmax": 21}},
                 stage="redistribute", contains="redistribute.kmax")
        self.bad({"redistribute": {"cdr": "in", "cfo": "out", "owall": 1}},
                 stage="redistribute", contains="redistribute.owall")
        validate_config({"redistribute": {"cdr": "in", "cfo": "out", "nmax": 42,
                                          "kmax": 20, "owall": False}}, "redistribute")

    def test_stage_requirements(self):
        self.bad({}, stage="basic", contains="needs a basic section")
        self.bad({}, stage="forcing", contains="needs a forcing section")
        self.bad({}, stage="integrate", contains="needs an integrate section")
        self.bad({}, stage="postprocess", contains="needs an integrate section")
        self.bad({}, stage="run", contains="needs an integrate section")
        self.bad({}, stage="redistribute", contains="needs a redistribute section")


class EffectiveOptions(unittest.TestCase):
    def test_per_variable_and_per_level_diffusion(self):
        stepper = Stepper(Dynamics(State.from_gtool(basic())),
                          Dissipation(tefv_days=1., orderk=(2,)+(None,)*19))
        base = N*(N+1)/(42*43)
        sponge = (1+np.tanh(8000/7000*np.log(SIG[-1]/SIG)))/(30*DAY)
        drag = 1/(np.asarray(DRAG_DAYS)*DAY)
        def layers(order0, tau0, order1, tau1):
            h = np.empty((43, 20))
            h[:, 0] = base**(order0//2)/(tau0*DAY)
            h[:, 1:] = base[:, None]**(order1//2)/(tau1*DAY)
            return h
        def velocity(h):
            return np.maximum(h-h[1], 0)
        # tefv_days=1 affects only vorticity; orderk[0]=2 affects every variable.
        hz = layers(2, 1., 4, 1.)
        hd = layers(2, .5, 4, .5)
        ht = layers(2, .5, 4, .5)
        np.testing.assert_allclose(stepper.rate_z, velocity(hz)+sponge+drag[None, :])
        np.testing.assert_allclose(stepper.rate_d, velocity(hd)+sponge+drag[None, :])
        np.testing.assert_allclose(stepper.rate_t, ht+drag[None, :])
        overridden = Stepper(Dynamics(State.from_gtool(basic())),
                             Dissipation(tefv_days=1., orderk=(2,)+(None,)*19,
                                         tefolk_days=(4,)+(None,)*19))
        h4 = np.broadcast_to(base[:, None]**1/(4*DAY), (43, 20))
        np.testing.assert_allclose(
            overridden.rate_z[:, 0],
            np.maximum(h4-h4[1], 0)[:, 0]+sponge[0]+drag[0])
        np.testing.assert_allclose(
            overridden.rate_t[:, 0],
            h4[:, 0]+drag[0])

    def test_rayleigh_and_layer_overrides(self):
        b = State.from_gtool(basic())
        default = Stepper(Dynamics(b))
        doubled = Stepper(Dynamics(b), Dissipation(ray0_days=60.))
        layer = Stepper(Dynamics(b), Dissipation(raylei_days=(2.,)+(None,)*19,
                                                 rayled_days=(None, 3.)+(None,)*18))
        base = N*(N+1)/(42*43)
        h = np.broadcast_to(base[:, None]**2/(.5*DAY), (43, 20))
        uv = np.maximum(h-h[1], 0)
        sponge = (1+np.tanh(8000/7000*np.log(SIG[-1]/SIG)))/(30*DAY)
        drag = 1/(np.asarray(DRAG_DAYS)*DAY)
        np.testing.assert_allclose(doubled.rate_z, uv+sponge/2+drag[None, :])
        np.testing.assert_allclose(layer.rate_z[:, 0], uv[:, 0]+1/(2*DAY)+drag[0])
        np.testing.assert_allclose(layer.rate_z[:, 1], uv[:, 1]+sponge[1]+drag[1])
        np.testing.assert_allclose(layer.rate_d[:, 1], uv[:, 1]+1/(3*DAY)+drag[1])
        zero = Stepper(Dynamics(b), Dissipation(ray0_days=0.))
        np.testing.assert_allclose(default.rate_z-zero.rate_z,
                                   np.broadcast_to(sponge, (43, 20)), rtol=0, atol=1e-18)

    def test_tbar_and_day_length(self):
        temp = basic()["GAT"]
        default = Implicit(temp)
        fixed = Implicit(temp, tbar0=300.)
        np.testing.assert_array_equal(fixed.tbar, np.full(20, 300.))
        np.testing.assert_array_equal(fixed.tbarm, np.full(20, 300.))
        np.testing.assert_array_equal(fixed.gg, CP*SKAPPA*300.)
        self.assertFalse(np.array_equal(default.tbar, fixed.tbar))
        with self.assertRaises(ValueError):
            Implicit(temp, tbar0=0)
        with self.assertRaises(ValueError):
            Implicit(temp, tbar0=np.nan)
        b = State.from_gtool(basic())
        ordinary, fast = Dynamics(b), Dynamics(b, day_length_seconds=43200.)
        delta = ordinary.absolute-ordinary.bz
        np.testing.assert_allclose(fast.absolute-fast.bz, 2*delta, rtol=0, atol=1e-17)
        with self.assertRaises(ValueError):
            Dynamics(b, day_length_seconds=0)


class RelativePaths(unittest.TestCase):
    def test_forcing_real_heat_relative_to_config(self):
        from python_lbm.__main__ import main
        with tempdir() as folder:
            root = Path(folder)
            pattern = np.ones((64, 128))
            write_records(root/"pattern.grd", [pattern.astype(">f8").tobytes()])
            config_path = root/"case.json"
            config_path.write_text(json.dumps({
                "forcing": {"out": "forcing.grd", "khpr": 5, "kvpr": 3,
                            "hamp": 1., "real_heat": "pattern.grd",
                            "s2d": 1.}}), encoding="utf8")
            with mock.patch("sys.argv", ["python_lbm", "forcing", str(config_path)]):
                previous = os.getcwd()
                os.chdir(root)
                try:
                    main()
                finally:
                    os.chdir(previous)
            self.assertEqual((root/"forcing.grd").stat().st_size, 61*(32768+8))
            self.assertTrue((root/"forcing.grd").exists())


class SchemaConfigSync(unittest.TestCase):
    def test_allowed_sets_match_schema(self):
        schema = json.loads((Path(__file__).resolve().parents[1] /
                             "python_lbm/experiment.schema.json").read_text(encoding="utf8"))
        defs = schema["$defs"]
        cases = (
            ("top", schema["properties"], CONFIG_FIELDS),
            ("basic", defs["basic"]["properties"], BASIC_FIELDS),
            ("forcing", defs["forcing"]["properties"], FORCING_FIELDS),
            ("integrate", defs["integrate"]["properties"], INTEGRATE_FIELDS),
            ("postprocess", defs["postprocess"]["properties"], POSTPROCESS_FIELDS),
            ("postGroup", defs["postGroup"]["properties"], POST_FIELDS),
            ("redistribute", defs["redistribute"]["properties"], REDISTRIBUTE_FIELDS),
            ("timeStep", defs["timeStep"]["properties"], TIME_STEP_FIELDS),
            ("dissipation", defs["dissipation"]["properties"], DISSIPATION_FIELDS),
            ("historyEntry", defs["historyEntry"]["properties"], HISTORY_ENTRY_FIELDS),
            ("initWindow", defs["initWindow"]["properties"], INIT_WINDOW_FIELDS),
            ("restartSchedule", defs["restartSchedule"]["properties"],
             RESTART_SCHEDULE_FIELDS),
        )
        for name, properties, allowed in cases:
            with self.subTest(name=name):
                self.assertEqual(set(properties), set(allowed))

    def test_reserved_output_names_shared(self):
        from python_lbm import run, workflow
        self.assertEqual(set(workflow.RESERVED), WORKFLOW_FILES)
        self.assertEqual(run.WORKFLOW_FILES, WORKFLOW_FILES)
        for name in sorted(RESERVED_OUTPUTS):
            self.assertTrue(output_name_conflicts(name), name)
        self.assertTrue(output_name_conflicts("day01.npz"))
        self.assertFalse(output_name_conflicts("custom.npz"))
        self.assertTrue(output_name_conflicts("hist.grd", {"hist.grd"}))
        self.assertFalse(output_name_conflicts("hist.grd", {None}))


if __name__ == "__main__":
    unittest.main()
