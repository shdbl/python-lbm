import json
import unittest
from pathlib import Path

import numpy as np

from support import tempdir
from python_lbm import _native
from python_lbm import vertical as vert
from python_lbm.config import ConfigError, Dissipation, TimeStep, validate_config
from python_lbm.constants import (CONSTANT_FIELDS, CP_DEFAULT, DEFAULT_CONSTANTS,
                             EL_DEFAULT, ER_DEFAULT, GRAV_DEFAULT,
                             PhysicalConstants, RAIR_DEFAULT, RVAP_DEFAULT,
                             coerce_constants)
from python_lbm.dynamics import Dynamics, State
from python_lbm.integrator import Stepper
from python_lbm.io import basic, forcing
from python_lbm.run import diagnostics, run as run_model, timestep
from python_lbm.time_control import TimeControl
from python_lbm.vector import RADIUS, VectorT42


def integrate_config(**fields):
    return {"integrate": {"out": "out"} | fields}


def state_difference(a, b):
    return max(float(np.max(np.abs(getattr(a, name) - getattr(b, name))))
               for name in ("u", "v", "t", "p", "q"))


def rel_l2(reference, candidate):
    reference = np.asarray(reference, dtype="f8")
    candidate = np.asarray(candidate, dtype="f8")
    scale = float(np.linalg.norm(reference))
    difference = float(np.linalg.norm(reference - candidate))
    if scale < 1e-15:
        # A relative error is undefined for an exactly zero (or roundoff-only)
        # reference; use an absolute tolerance in that case.
        return difference
    return difference / scale


class ConstantDefaults(unittest.TestCase):
    def test_effective_defaults_match_archived_globals(self):
        c = PhysicalConstants()
        self.assertEqual(c, DEFAULT_CONSTANTS)
        self.assertEqual((c.cp, c.rair, c.rvap, c.er, c.grav, c.el),
                         (CP_DEFAULT, RAIR_DEFAULT, RVAP_DEFAULT, ER_DEFAULT,
                          GRAV_DEFAULT, EL_DEFAULT))
        self.assertEqual(c.epsv, c.rair / c.rvap)
        self.assertEqual(c.epsvt, 1.0 / c.epsv - 1.0)
        self.assertEqual(c.kappa, c.rair / c.cp)
        self.assertAlmostEqual(c.epsvt, 0.60604788975908, places=15)

        p = vert.default_profile()
        self.assertEqual(p.cp, vert.CP)
        self.assertEqual(p.rair, vert.R)
        self.assertEqual(p.grav, vert.G)
        self.assertEqual(p.epsvt, vert.EPSVT)
        self.assertEqual(p.kappa, vert.KAPPA)
        for name, archived in (("sig", vert.SIG), ("dsm", vert.DSM),
                               ("alpha", vert.ALPHA), ("beta", vert.BETA),
                               ("skappa", vert.SKAPPA), ("atf", vert.ATF),
                               ("btf", vert.BTF), ("ww", vert.WW)):
            np.testing.assert_array_equal(getattr(p, name), archived)

        b = State.from_gtool(basic())
        default_imp = vert.Implicit(b.t)
        prof_imp = vert.Implicit(b.t, profile=p)
        for name in ("gg", "tmtx", "whmtx", "gcmtx"):
            np.testing.assert_array_equal(getattr(default_imp, name),
                                          getattr(prof_imp, name))
        np.testing.assert_array_equal(vert.virtual(b.t, b.q), p.virtual(b.t, b.q))
        np.testing.assert_array_equal(vert.height(vert.virtual(b.t, b.q)),
                                      p.height(p.virtual(b.t, b.q)))

    def test_default_trajectory_unchanged_with_explicit_defaults(self):
        b = State.from_gtool(basic())
        f = forcing()
        d0 = Dynamics(b)
        d1 = Dynamics(b, constants=DEFAULT_CONSTANTS)
        s0 = Stepper(d0, Dissipation(order=2, tefold_days=0.5))
        s1 = Stepper(d1, Dissipation(order=2, tefold_days=0.5))
        new0, prev0, omega0 = s0.step(b.zero(), b.zero(), 2400.0, forcing=f,
                                      startup=False)
        new1, prev1, omega1 = s1.step(b.zero(), b.zero(), 2400.0, forcing=f,
                                      startup=False)
        self.assertEqual(state_difference(new0, new1), 0.0)
        self.assertEqual(state_difference(prev0, prev1), 0.0)
        np.testing.assert_array_equal(omega0, omega1)
        self.assertIs(d0.op, VectorT42())


class ConstantValidation(unittest.TestCase):
    def test_config_and_schema_accept_constants(self):
        validate_config(integrate_config(constants={}), "integrate")
        validate_config(integrate_config(constants={"cp": 1100.0}), "integrate")
        validate_config(integrate_config(constants={
            "cp": 1100, "rair": 300.0, "rvap": 500.0, "er": 6.5e6,
            "grav": 10.0, "el": 3.0e6}), "integrate")
        schema = json.loads((Path(__file__).resolve().parents[1] /
                             "python_lbm/experiment.schema.json").read_text(encoding="utf8"))
        self.assertEqual(set(schema["$defs"]["physicalConstants"]["properties"]),
                         set(CONSTANT_FIELDS))
        self.assertIn("constants", schema["$defs"]["integrate"]["properties"])

    def test_config_rejects_bad_constants(self):
        cases = (
            ({"constants": {"cp": 0}}, "integrate.constants.cp"),
            ({"constants": {"cp": -1}}, "integrate.constants.cp"),
            ({"constants": {"cp": float("nan")}}, "integrate.constants.cp"),
            ({"constants": {"cp": float("inf")}}, "integrate.constants.cp"),
            ({"constants": {"cp": "1004.6"}}, "integrate.constants.cp"),
            ({"constants": {"cp": True}}, "integrate.constants.cp"),
            ({"constants": {"epsv": 0.6}}, "integrate.constants.epsv"),
            ({"constants": {"epsvt": 0.6}}, "integrate.constants.epsvt"),
            ({"constants": {"unknown": 1.0}}, "integrate.constants.unknown"),
            ({"constants": []}, "integrate.constants"),
            ({"constants": None}, "integrate.constants"),
        )
        for fields, path in cases:
            with self.subTest(fields=fields):
                with self.assertRaises(ConfigError) as caught:
                    validate_config(integrate_config(**fields), "integrate")
                self.assertIn(path, str(caught.exception))

    def test_direct_validation_and_derived_properties(self):
        for name in CONSTANT_FIELDS:
            for bad in (0, -1, float("nan"), float("inf"), True, "1"):
                with self.subTest(name=name, bad=bad):
                    with self.assertRaises(ValueError):
                        PhysicalConstants(**{name: bad})
        c = PhysicalConstants(cp=1004.6, rvap=500.0)
        self.assertEqual(c.cp, 1004.6)  # explicit override is double, not f4-promoted
        self.assertEqual(c.epsv, c.rair / 500.0)
        self.assertEqual(c.epsvt, 1.0 / c.epsv - 1.0)
        self.assertEqual(c.as_record()["cp"], 1004.6)
        self.assertEqual(DEFAULT_CONSTANTS.as_record(), {})
        with self.assertRaises(ValueError):
            coerce_constants({"epsvt": 0.6})
        with self.assertRaises(ValueError):
            coerce_constants({"cp": 0})
        with self.assertRaises(ValueError):
            coerce_constants([])


class ConstantIsolation(unittest.TestCase):
    def test_profiles_are_per_experiment_and_globals_stay_fixed(self):
        b = State.from_gtool(basic())
        c1 = {"cp": 1100.0, "rair": 305.0, "rvap": 520.0, "er": 6.5e6}
        c2 = {"cp": 980.0, "rair": 280.0, "rvap": 430.0, "er": 6.2e6}
        d0 = Dynamics(b)
        d1 = Dynamics(b, constants=c1)
        d2 = Dynamics(b, constants=c2)
        self.assertEqual(vert.CP, CP_DEFAULT)
        self.assertEqual(vert.R, RAIR_DEFAULT)
        self.assertEqual(vert.G, GRAV_DEFAULT)
        self.assertEqual(vert.EPSVT, DEFAULT_CONSTANTS.epsvt)
        np.testing.assert_array_equal(vert.default_profile().sig, vert.SIG)
        self.assertEqual(VectorT42().radius, RADIUS)
        self.assertEqual(d0.op.radius, RADIUS)
        self.assertEqual(d1.op.radius, 6.5e6)
        self.assertEqual(d2.op.radius, 6.2e6)
        self.assertIsNot(d1.profile, d2.profile)
        self.assertFalse(np.array_equal(d1.profile.sig, d2.profile.sig))
        self.assertNotEqual(d1.profile.kappa, d0.profile.kappa)

    def test_interleaved_steps_are_identical_to_fresh_experiments(self):
        b = State.from_gtool(basic())
        f = forcing()
        c1 = {"cp": 1100.0, "rair": 305.0, "rvap": 520.0, "er": 6.5e6,
              "grav": 10.0}
        c2 = {"cp": 980.0, "rair": 280.0, "rvap": 430.0, "er": 6.2e6,
              "grav": 9.5}
        steppers = [Stepper(Dynamics(b, constants=c), Dissipation(order=2,
                                                                  tefold_days=0.5))
                    for c in (None, c1, c2)]
        results = []
        for s in steppers:
            results.append(s.step(b.zero(), b.zero(), 2400.0, forcing=f,
                                  startup=False))
        fresh = []
        for c in (None, c1, c2):
            s = Stepper(Dynamics(b, constants=c), Dissipation(order=2,
                                                               tefold_days=0.5))
            fresh.append(s.step(b.zero(), b.zero(), 2400.0, forcing=f,
                                startup=False))
        for (new, prev, omega), (new_f, prev_f, omega_f) in zip(results, fresh):
            self.assertEqual(state_difference(new, new_f), 0.0)
            self.assertEqual(state_difference(prev, prev_f), 0.0)
            np.testing.assert_array_equal(omega, omega_f)
        self.assertEqual(vert.CP, CP_DEFAULT)
        np.testing.assert_array_equal(vert.default_profile().sig, vert.SIG)

    def test_operator_radius_mismatch_is_rejected(self):
        b = State.from_gtool(basic())
        with self.assertRaisesRegex(ValueError, "operator radius"):
            Dynamics(b, op=VectorT42(), constants={"er": 6.5e6})
        custom = Dynamics(b, op=VectorT42(radius=6.5e6), constants={"er": 6.5e6})
        self.assertEqual(custom.op.radius, 6.5e6)
        self.assertEqual(VectorT42().radius, RADIUS)


class ConstantEffects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = State.from_gtool(basic())
        cls.f = forcing()

    def _step(self, constants=None, current=None):
        s = Stepper(Dynamics(self.b, constants=constants),
                    Dissipation(order=2, tefold_days=0.5))
        a = self.b.zero() if current is None else current
        return s.step(a, a, 2400.0, forcing=self.f, startup=False)

    def test_cp_rair_rvap_er_grav_el_effects(self):
        base_new, base_prev, _ = self._step()
        for name, value in (("cp", 1100.0), ("rair", 300.0), ("er", 6.5e6)):
            with self.subTest(name=name):
                new, _, _ = self._step({name: value})
                self.assertGreater(state_difference(new, base_new), 0.0)

        q_current = self.b.zero()._replace(
            q=np.full_like(self.b.q, 0.01), t=np.full_like(self.b.t, 0.1))
        q0, _, _ = self._step(current=q_current)
        q1, _, _ = self._step({"rvap": 500.0}, current=q_current)
        self.assertGreater(state_difference(q1, q0), 0.0)
        with self.assertRaises(AssertionError):
            np.testing.assert_array_equal(q1.t, q0.t)

        # GRAV is used by GHYDRO; EL has no current Python consumer.
        g_new, g_prev, _ = self._step({"grav": 10.0})
        self.assertEqual(state_difference(g_new, base_new), 0.0)
        d0 = Dynamics(self.b)
        dg = Dynamics(self.b, constants={"grav": 10.0})
        z0 = diagnostics(d0, base_new, base_prev, self.b.zero().q)
        zg = diagnostics(dg, g_new, g_prev, self.b.zero().q)
        self.assertGreater(float(np.max(np.abs(zg["z"] - z0["z"]))), 0.0)
        el_constants = coerce_constants({"el": 3.0e6})
        self.assertNotEqual(el_constants, DEFAULT_CONSTANTS)
        self.assertEqual(el_constants.as_record()["el"], 3.0e6)
        el_new, _, _ = self._step({"el": 3.0e6})
        # EL is config-only (coverage implemented_partial, no physics
        # consumer): it is recorded but must not alter integration/diagnostics.
        self.assertEqual(state_difference(el_new, base_new), 0.0)
        el_dyn = Dynamics(self.b, constants={"el": 3e6})
        self.assertEqual(el_dyn.profile.el, 3e6)
        z_el = diagnostics(el_dyn, el_new, base_prev, self.b.zero().q)
        self.assertEqual(float(np.max(np.abs(z_el["z"] - z0["z"]))), 0.0)

    def test_layer_coordinates_and_derived_eps(self):
        p0 = vert.VerticalProfile()
        pcp = vert.VerticalProfile({"cp": 1100.0})
        pra = vert.VerticalProfile({"rair": 300.0})
        prv = vert.VerticalProfile({"rvap": 500.0})
        self.assertFalse(np.array_equal(pcp.sig, p0.sig))
        self.assertFalse(np.array_equal(pra.sig, p0.sig))
        np.testing.assert_array_equal(prv.sig, p0.sig)
        self.assertEqual(prv.epsvt, 1.0 / (RAIR_DEFAULT / 500.0) - 1.0)
        self.assertEqual(pra.epsv, 300.0 / RVAP_DEFAULT)
        self.assertEqual(pcp.epsv, DEFAULT_CONSTANTS.epsv)
        self.assertEqual(prv.kappa, DEFAULT_CONSTANTS.kappa)
        for p in (pcp, pra, prv):
            np.testing.assert_array_equal(p.ww, vert.VerticalProfile(p.constants).ww)

    def test_er_drives_operator_and_auto_timestep(self):
        b = self.b
        d0 = Dynamics(b)
        dc = Dynamics(b, constants={"er": 6.5e6})
        self.assertEqual(dc.op.radius, 6.5e6)
        self.assertIsNot(dc.op, d0.op)
        self.assertFalse(np.array_equal(dc.op.eigen[1:], d0.op.eigen[1:]))
        options = TimeStep(delt=40, tunit="MIN", intcal=120)
        default_dt = timestep(134.9, options)
        custom_dt = timestep(134.9, options, constants={"er": 6.5e6})
        self.assertEqual(custom_dt, TimeControl.from_options(
            options, radius=6.5e6).step_size(134.9))
        self.assertNotEqual(custom_dt, default_dt)
        self.assertEqual(timestep(134.9, options,
                                   constants=DEFAULT_CONSTANTS), default_dt)

    def test_nmdcor_uses_profile_cp_and_sigma(self):
        custom = {"cp": 1100.0, "rair": 300.0, "rvap": 500.0}
        s_corr = Stepper(
            Dynamics(self.b, constants=custom),
            Dissipation(order=2, tefold_days=0.5, otpdif=True, ofrich=True))
        s_base = Stepper(
            Dynamics(self.b, constants=custom),
            Dissipation(order=2, tefold_days=0.5))
        a = self.b.zero()
        new_corr, _, _ = s_corr.step(a, a, 2400.0, forcing=self.f, startup=False)
        new_base, _, _ = s_base.step(a, a, 2400.0, forcing=self.f, startup=False)
        self.assertTrue(np.isfinite(new_corr.t).all())
        self.assertGreater(state_difference(new_corr, new_base), 0.0)


class RunAndWorkflowPlumbing(unittest.TestCase):
    def test_run_records_custom_constants_and_default_absent(self):
        opts = TimeStep(delt=60, tunit="MIN", intcal=0)
        with tempdir() as root:
            default_out = root / "default"
            custom_out = root / "custom"
            run_model(default_out, days=1, options=opts,
                      dissipation=Dissipation(order=2, tefold_days=0.5),
                      backend="python", history=("t",), restart="restart.npz")
            run_model(custom_out, days=1, options=opts,
                      dissipation=Dissipation(order=2, tefold_days=0.5),
                      backend="python", history=("t",), restart="restart.npz",
                      constants={"cp": 1100.0})
            default_record = json.loads((default_out / "run.json").read_text())
            custom_record = json.loads((custom_out / "run.json").read_text())
            self.assertNotIn("constants", default_record)
            self.assertEqual(set(custom_record["constants"]), set(CONSTANT_FIELDS))
            self.assertEqual(custom_record["constants"]["cp"], 1100.0)
            self.assertEqual(custom_record["constants"]["el"], EL_DEFAULT)
            self.assertIn("constants.py", custom_record["numerical_code_hashes"])
            self.assertNotEqual(
                float(np.max(np.abs(np.load(default_out / "day01.npz")["t"] -
                                     np.load(custom_out / "day01.npz")["t"]))),
                0.0)

    def test_workflow_run_with_postprocess_still_rejects_custom_constants(self):
        from python_lbm.workflow import run_stage
        with tempdir() as temporary:
            root = Path(temporary)
            out = root / "out"
            config = {
                "integrate": {
                    "out": str(out), "days": 1, "backend": "cpp", "fast": True,
                    "constants": {"cp": 1100.0},
                },
                "postprocess": {},
            }
            with self.assertRaisesRegex(NotImplementedError,
                                        "not implemented for workflow stage"):
                run_stage("run", config, root)
            self.assertFalse(out.exists())
            self.assertEqual(list(root.rglob("manifest.json")), [])

    def test_workflow_integrate_only_run_rejects_custom_constants(self):
        from python_lbm.workflow import run_stage
        with tempdir() as temporary:
            root = Path(temporary)
            out = root / "out"
            config = {
                "integrate": {
                    "out": str(out), "days": 1, "backend": "python",
                    "constants": {"cp": 1100.0},
                },
            }
            with self.assertRaisesRegex(
                    NotImplementedError,
                    "not implemented for workflow stage\\(s\\): run"):
                run_stage("run", config, root)
            self.assertFalse(out.exists())
            self.assertEqual(list(root.rglob("manifest.json")), [])

    def test_workflow_config_path_records_constants(self):
        from python_lbm.experiment import run_experiment
        with tempdir() as root:
            out = root / "out"
            config = {
                "integrate": {
                    "out": str(out), "days": 1, "backend": "python",
                    "constants": {"cp": 1100.0},
                    "time_step": {"delt": 60, "tunit": "MIN", "intcal": 0},
                    "dissipation": {"order": 2, "tefold_days": 0.5},
                    "history": ["t"], "restart": "restart.npz",
                }
            }
            run_experiment(config, stage="integrate")
            record = json.loads((out / "run.json").read_text())
            self.assertEqual(record["constants"]["cp"], 1100.0)
            self.assertEqual(record["constants"]["rair"], RAIR_DEFAULT)

    def test_workflow_rejects_custom_constants_for_unsupported_stages(self):
        from python_lbm.workflow import run_stage
        with tempdir() as root:
            config = {
                "integrate": {
                    "out": str(root / "out"), "days": 1,
                    "constants": {"cp": 1100.0},
                },
                "postprocess": {},
            }
            with self.assertRaisesRegex(NotImplementedError,
                                        "not implemented for workflow stage"):
                run_stage("postprocess", config, root)
            self.assertFalse((root / "out").exists())


@unittest.skipUnless(_native.HAS_NATIVE, "python_lbm._core native extension not built")
class NativeCustomConstants(unittest.TestCase):
    def test_native_single_step_parity_and_thread_bitwise(self):
        from python_lbm._native import NativeStepperAdapter

        b = State.from_gtool(basic())
        f = forcing()
        cases = (
            ("default", None),
            ("cp", {"cp": 1100.0}),
            ("rair", {"rair": 300.0}),
            ("rvap", {"rvap": 500.0}),
            ("er", {"er": 6.5e6}),
            ("grav", {"grav": 10.0}),
            ("el", {"el": 3.0e6}),
            ("combo", {"cp": 1100.0, "rair": 300.0, "rvap": 500.0,
                       "er": 6.5e6, "grav": 10.0, "el": 3.0e6}),
        )
        steps = ((600.0, True), (1200.0, True), (2400.0, False), (2400.0, False))

        def run_cpp(constants, threads):
            py = Stepper(Dynamics(b, constants=constants),
                         Dissipation(order=2, tefold_days=0.5))
            adapter = NativeStepperAdapter(py, forcing=f, nthreads=threads)
            a = b.zero()
            p = a
            out = []
            for dt, startup in steps:
                a, p, w = adapter.step(a, p, dt, f, startup)
                out.append((a, p, w))
            return out

        for name, constants in cases:
            with self.subTest(name=name):
                py = Stepper(Dynamics(b, constants=constants),
                             Dissipation(order=2, tefold_days=0.5))
                adapter = NativeStepperAdapter(py, forcing=f, nthreads=1)
                a = b.zero()
                p = a
                for dt, startup in steps:
                    a_py, p_py, w_py = py.step(a, p, dt, f, startup)
                    a_c, p_c, w_c = adapter.step(a, p, dt, f, startup)
                    for field in ("u", "v", "t", "p", "q"):
                        x = getattr(a_py, field)
                        y = getattr(a_c, field)
                        tol = 1e-9 if field == "p" else 1e-11
                        self.assertLess(rel_l2(x, y), tol,
                                        f"{name} new {field} relL2")
                        xp = getattr(p_py, field)
                        yp = getattr(p_c, field)
                        self.assertLess(rel_l2(xp, yp), 1e-11,
                                        f"{name} prev {field} relL2")
                    self.assertLess(rel_l2(w_py, w_c), 1e-11,
                                    f"{name} omega relL2")
                    a, p = a_py, p_py

        one = run_cpp(cases[-1][1], 1)
        four = run_cpp(cases[-1][1], 4)
        for (a1, p1, w1), (a4, p4, w4) in zip(one, four):
            for field in ("u", "v", "t", "p", "q"):
                np.testing.assert_array_equal(getattr(a1, field), getattr(a4, field))
                np.testing.assert_array_equal(getattr(p1, field), getattr(p4, field))
            np.testing.assert_array_equal(w1, w4)

    def test_native_auto_timestep_uses_custom_er(self):
        b = State.from_gtool(basic())
        zero = b.zero()
        state = zero._replace(u=np.full_like(b.u, 51.3), v=zero.v.copy())
        opts = TimeStep(delt=40, tunit="MIN", intcal=120, safer=0.8)
        with tempdir() as temporary:
            root = Path(temporary)
            for label, er in (("default", None), ("custom", 6.5e6)):
                constants = None if er is None else {"er": er}
                schedules = {}
                for backend in ("python", "cpp"):
                    out = root / f"{label}_{backend}"
                    run_model(out, days=1, duration=7200, duration_unit="SEC",
                              fast=True, backend=backend, threads=1, options=opts,
                              dissipation=Dissipation(order=2, tefold_days=0.5),
                              constants=constants, initial=state,
                              initial_previous=state, history=("u",),
                              restart="restart.npz")
                    schedules[backend] = [
                        line.split(",")
                        for line in (out / "steps.csv").read_text(
                            encoding="ascii").splitlines()[1:]
                    ]
                self.assertEqual([row[:3] for row in schedules["python"]],
                                 [row[:3] for row in schedules["cpp"]], label)
                expected_first = "450.0" if er is None else "600.0"
                self.assertEqual(schedules["python"][0][2], expected_first)
                self.assertEqual(schedules["cpp"][0][2], expected_first)
                for rp, rc in zip(schedules["python"], schedules["cpp"]):
                    if rp[3] or rc[3]:
                        self.assertAlmostEqual(float(rp[3]), float(rc[3]), places=11)
                with np.load(root / f"{label}_python/restart.npz") as a, \
                        np.load(root / f"{label}_cpp/restart.npz") as c:
                    self.assertEqual(a.files, c.files)
                    for key in a.files:
                        self.assertLess(rel_l2(a[key], c[key]), 1e-11,
                                        f"{label} {key}")

    def test_cpp_run_custom_constants_matches_python_and_resume(self):
        opts = TimeStep(delt=40, tunit="MIN", intcal=0)
        constants = {"cp": 1100.0}
        common = dict(days=1, fast=True, options=opts,
                      dissipation=Dissipation(order=2, tefold_days=0.5),
                      history=("t",), restart="restart.npz",
                      constants=constants)
        with tempdir() as temporary:
            root = Path(temporary)
            py_out = root / "py"
            out = root / "cpp"
            run_model(py_out, backend="python", **common)
            run_model(out, backend="cpp", threads=2, **common)
            with np.load(py_out / "day01.npz") as a, np.load(out / "day01.npz") as b:
                self.assertLess(rel_l2(a["t"], b["t"]), 1e-11)
            with np.load(py_out / "restart.npz") as a, np.load(out / "restart.npz") as b:
                self.assertEqual(a.files, b.files)
                for key in a.files:
                    self.assertLess(rel_l2(a[key], b[key]), 1e-11, key)
            record = json.loads((out / "run.json").read_text(encoding="utf8"))
            self.assertEqual(record["backend"], "cpp")
            self.assertEqual(record["threads"], 2)
            self.assertEqual(set(record["constants"]), set(CONSTANT_FIELDS))
            self.assertEqual(record["constants"]["cp"], 1100.0)
            self.assertIn("constants.py", record["numerical_code_hashes"])
            self.assertIn("native", record["numerical_code_hashes"])

            names = ("run.json", "steps.csv", "day01.npz", "restart.npz",
                     "resume_state.npz")
            before = {name: (out / name).read_bytes() for name in names
                      if (out / name).is_file()}
            run_model(out, backend="cpp", threads=2, resume=True, **common)
            after = {name: (out / name).read_bytes() for name in before}
            self.assertEqual(before, after)
            with self.assertRaisesRegex(
                    ValueError, r"parameter mismatch on resume for 'constants'"):
                run_model(out, backend="cpp", threads=2, resume=True,
                          **{**common, "constants": {"cp": 1200.0}})
            with self.assertRaisesRegex(
                    ValueError, r"parameter mismatch on resume for 'backend'"):
                run_model(out, backend="python", resume=True, **common)


if __name__ == "__main__":
    unittest.main()
