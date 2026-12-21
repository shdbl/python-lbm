"""Unit and wiring tests for the NMDCOR CORDIF/CORFRC prototype."""
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

import numpy as np

from support import tempdir
from python_lbm import _native
from python_lbm.config import ConfigError, Dissipation, TimeStep, dissipation_record
from python_lbm.dynamics import Dynamics, State
from python_lbm.integrator import Stepper
from python_lbm.nmdcor import (CorrectionSpectra, apply_nmdcor, cordif, corfrc)
from python_lbm.vertical import CP, SIG


def _rel(reference, candidate):
    reference = np.asarray(reference, dtype="f8")
    candidate = np.asarray(candidate, dtype="f8")
    scale = float(np.linalg.norm(reference))
    difference = float(np.linalg.norm(reference - candidate))
    if scale < 1e-15:
        return difference
    return difference / scale


def logp_profiles():
    return [np.zeros(43 - m, dtype=complex) for m in range(43)]


class _SynthesisOp:
    def __init__(self, result):
        self.result = result
        self.spectra = None

    def synthesis(self, spectra):
        self.spectra = spectra
        return self.result


class _WindOp:
    def __init__(self, u, v):
        self.u = u
        self.v = v
        self.vor = None
        self.div = None

    def wind(self, vor, div):
        self.vor = vor
        self.div = div
        return self.u, self.v


class NMDCORConfigTests(unittest.TestCase):
    def test_defaults_are_false_and_legacy_record_is_unchanged(self):
        settings = Dissipation()
        self.assertFalse(settings.otpdif)
        self.assertFalse(settings.oqpdif)
        self.assertFalse(settings.ofrich)
        self.assertFalse(settings.nmdcor_enabled)
        self.assertEqual(list(dissipation_record(settings)),
                         ["order", "tefold_days", "ddragv", "ddragd", "ddragt",
                          "ddragq", "vdifv", "vdifd", "vdift", "vdifq", "tfil"])

    def test_enabled_flags_are_recorded_and_validated(self):
        settings = Dissipation(otpdif=True, oqpdif=True, ofrich=True)
        self.assertTrue(settings.nmdcor_enabled)
        record = dissipation_record(settings)
        self.assertTrue(record["otpdif"])
        self.assertTrue(record["oqpdif"])
        self.assertTrue(record["ofrich"])
        full = dissipation_record(settings, full=True)
        self.assertTrue(full["otpdif"])
        only_t = dissipation_record(Dissipation(otpdif=True))
        self.assertIn("otpdif", only_t)
        self.assertNotIn("oqpdif", only_t)
        self.assertNotIn("ofrich", only_t)

        for name in ("otpdif", "oqpdif", "ofrich"):
            with self.subTest(name=name):
                with self.assertRaises(ConfigError):
                    Dissipation(**{name: 1})
                with self.assertRaises(ConfigError):
                    Dissipation(**{name: "true"})


class CordifTests(unittest.TestCase):
    def test_spectral_weights_use_total_wavenumber_and_level_axes(self):
        fake_field = np.zeros((20, 64, 128))
        op = _SynthesisOp(np.zeros((20, 64, 128)))
        logp = logp_profiles()
        logp[0][2] = 0.5 + 0j       # m=0, n=2
        logp[2][5 - 2] = -0.25 + 0.1j  # m=2, n=5
        rate = np.zeros((43, 20))
        rate[2, :] = np.arange(1, 21) * 1e-6
        rate[5, 7] = 3e-5

        cordif(fake_field, logp, 600.0, rate, op)

        self.assertEqual(len(op.spectra), 43)
        expected = []
        for m, coeff in enumerate(logp):
            weights = rate[m:, :].T
            expected.append(-(coeff[None, :] * weights)
                            * (SIG[:, None] * (2.0 * 600.0)))
        for got, want in zip(op.spectra, expected):
            self.assertEqual(got.shape, want.shape)
            np.testing.assert_allclose(got, want, rtol=0, atol=1e-18)

    def test_vertical_gradient_is_in_place_bottom_to_top(self):
        rng = np.random.default_rng(12)
        field = rng.normal(size=(20, 64, 128))
        gtpdif = rng.normal(size=(20, 64, 128))
        op = _SynthesisOp(gtpdif)
        logp = logp_profiles()
        rate = np.ones((43, 20)) * 1e-5
        original = field.copy()

        got = cordif(field, logp, 300.0, rate, op)

        expected = original.copy()
        for k in range(20):
            kp = min(k + 1, 19)
            km = max(k - 1, 0)
            gdds = ((expected[kp] - expected[km])
                    / (SIG[kp] - SIG[km]))
            expected[k] -= gdds * gtpdif[k]
        np.testing.assert_allclose(got, expected, rtol=0, atol=1e-14)
        np.testing.assert_array_equal(field, original)

        # The original sequential update is not the same as using one frozen
        # gradient; this guards against a subtle vectorization change.
        frozen = original.copy()
        for k in range(20):
            kp = min(k + 1, 19)
            km = max(k - 1, 0)
            frozen[k] -= ((original[kp] - original[km])
                          / (SIG[kp] - SIG[km])) * gtpdif[k]
        self.assertGreater(np.max(np.abs(got - frozen)), 1e-8)

    def test_one_level_returns_copy_before_spectral_work(self):
        field = np.ones((1, 4, 5))
        op = _SynthesisOp(np.zeros_like(field))
        got = cordif(field, [], 600.0, np.zeros((43, 20)), op)
        self.assertIsNone(op.spectra)
        np.testing.assert_array_equal(got, field)
        self.assertIsNot(got, field)

    def test_accepts_one_level_leading_singleton(self):
        logp = logp_profiles()
        logp[0][2] = 0.5
        nested = [value[None, :] for value in logp]
        op_a = _SynthesisOp(np.zeros((20, 64, 128)))
        op_b = _SynthesisOp(np.zeros((20, 64, 128)))
        field = np.zeros((20, 64, 128))
        rate = np.ones((43, 20)) * 1e-5
        a = cordif(field, logp, 600.0, rate, op_a)
        b = cordif(field, nested, 600.0, rate, op_b)
        np.testing.assert_array_equal(a, b)

    def test_rejects_wrong_field_rank(self):
        with self.assertRaises(ValueError):
            cordif(np.zeros((64, 128)), logp_profiles(), 600.0,
                   np.ones((43, 20)), _SynthesisOp(np.zeros((20, 64, 128))))


class CorfrcTests(unittest.TestCase):
    def test_diffusive_work_fields_and_heating_formula(self):
        rng = np.random.default_rng(3)
        vor = [np.zeros((20, 43 - m), dtype=complex) for m in range(43)]
        div = [np.zeros((20, 43 - m), dtype=complex) for m in range(43)]
        vor[0][1, 2] = 0.4 - 0.2j
        div[1][4, 3] = -0.3 + 0.1j
        vor[42][0, 0] = 0.7
        div[42][0, 0] = -0.6
        rate_v = rng.normal(size=(43, 20))
        rate_d = rng.normal(size=(43, 20))
        gtu = rng.normal(size=(20, 64, 128))
        gtv = rng.normal(size=(20, 64, 128))
        t = rng.normal(size=(20, 64, 128))
        u = rng.normal(size=(20, 64, 128))
        v = rng.normal(size=(20, 64, 128))
        op = _WindOp(gtu, gtv)

        got = corfrc(t, u, v, vor, div, 450.0, rate_v, rate_d, op)

        for m in range(43):
            expected_vor = -rate_v[m:, :].T * vor[m]
            expected_div = -rate_d[m:, :].T * div[m]
            np.testing.assert_allclose(op.vor[m], expected_vor,
                                       rtol=0, atol=1e-15)
            np.testing.assert_allclose(op.div[m], expected_div,
                                       rtol=0, atol=1e-15)
        expected = t - (u * gtu + v * gtv) / CP * (2.0 * 450.0)
        np.testing.assert_allclose(got, expected, rtol=0, atol=1e-12)

    def test_does_not_overwrite_input_spectra(self):
        vor = [np.zeros((20, 43 - m), dtype=complex) for m in range(43)]
        div = [np.zeros((20, 43 - m), dtype=complex) for m in range(43)]
        vor[0][0, 1] = 2.0
        div[0][0, 1] = 3.0
        original_vor = [x.copy() for x in vor]
        original_div = [x.copy() for x in div]
        zero = np.zeros((20, 64, 128))
        op = _WindOp(zero, zero)
        corfrc(np.zeros_like(zero), zero, zero, vor, div, 60.0,
               np.ones((43, 20)), np.ones((43, 20)), op)
        for a, b in zip(vor, original_vor):
            np.testing.assert_array_equal(a, b)
        for a, b in zip(div, original_div):
            np.testing.assert_array_equal(a, b)


class ApplyTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(21)
        self.t = rng.normal(size=(20, 64, 128))
        self.q = rng.normal(size=(20, 64, 128))
        self.u = rng.normal(size=(20, 64, 128))
        self.v = rng.normal(size=(20, 64, 128))
        p = rng.normal(scale=1e-3, size=(64, 128))
        self.state = State(self.u, self.v, self.t, p, self.q)
        self.logp = logp_profiles()
        self.logp[0][2] = 0.3
        vor = [np.zeros((20, 43 - m), dtype=complex) for m in range(43)]
        div = [np.zeros((20, 43 - m), dtype=complex) for m in range(43)]
        vor[1][3, 2] = 0.2
        div[2][4, 1] = -0.1
        self.spectra = CorrectionSpectra(vor, div, self.logp)
        self.rates = dict(rate_v=np.ones((43, 20)) * 1e-4,
                          rate_d=np.ones((43, 20)) * 1e-4,
                          rate_t=np.ones((43, 20)) * 1e-4,
                          rate_q=np.ones((43, 20)) * 1e-4)

    def _op(self):
        return _SynthesisOp(np.ones((20, 64, 128)) * 1e-3)

    def test_all_false_returns_the_same_state(self):
        got = apply_nmdcor(self.state, self.spectra, 300.0, Dissipation(),
                           self._op(), **self.rates)
        self.assertIs(got, self.state)

    def test_flags_touch_only_their_targets(self):
        op = self._op()
        t_only = apply_nmdcor(self.state, self.spectra, 300.0,
                              Dissipation(otpdif=True), op, **self.rates)
        self.assertIsNot(t_only.t, self.state.t)
        self.assertIs(t_only.q, self.state.q)
        self.assertIs(t_only.u, self.state.u)
        self.assertIs(t_only.v, self.state.v)

        q_only = apply_nmdcor(self.state, self.spectra, 300.0,
                              Dissipation(oqpdif=True), op, **self.rates)
        self.assertIs(q_only.t, self.state.t)
        self.assertIsNot(q_only.q, self.state.q)

        r_only = apply_nmdcor(self.state, self.spectra, 300.0,
                              Dissipation(ofrich=True),
                              _WindOp(np.zeros((20, 64, 128)),
                                      np.zeros((20, 64, 128))),
                              **self.rates)
        self.assertIsNot(r_only.t, self.state.t)
        self.assertIs(r_only.q, self.state.q)
        np.testing.assert_array_equal(self.state.t, self.t)


class StepperWiringTests(unittest.TestCase):
    @staticmethod
    def synthetic_state():
        rng = np.random.default_rng(9)
        zero = np.zeros((20, 64, 128))
        base = State(zero, zero, zero + 270.0, zero[0] + 1000.0, zero)
        a = State(rng.normal(scale=1e-4, size=(20, 64, 128)),
                  rng.normal(scale=1e-4, size=(20, 64, 128)),
                  rng.normal(scale=1e-2, size=(20, 64, 128)),
                  rng.normal(scale=1e-2, size=(64, 128)),
                  rng.normal(scale=1e-5, size=(20, 64, 128)))
        return base, a

    def test_enabled_corrections_change_the_expected_new_field(self):
        base, state = self.synthetic_state()
        dyn = Dynamics(base)
        kwargs = dict(order=2, tefold_days=.5)
        for name, candidates in (("otpdif", ("t",)),
                                 ("oqpdif", ("q",)),
                                 ("ofrich", ("t",))):
            with self.subTest(name=name):
                base_step = Stepper(dyn, Dissipation(**kwargs)).step(
                    state, state, 600.0, None, startup=False)
                changed = Stepper(dyn, Dissipation(**kwargs, **{name: True})).step(
                    state, state, 600.0, None, startup=False)
                for field in ("u", "v", "t", "p", "q"):
                    old = getattr(base_step[0], field)
                    new = getattr(changed[0], field)
                    if field in candidates:
                        self.assertGreater(np.max(np.abs(new - old)), 0.0)
                    else:
                        np.testing.assert_array_equal(new, old)
                # The previous-slot output (DADVNC equivalent) is not
                # modified by corrections to the new A state.
                for field in ("u", "v", "t", "p", "q"):
                    np.testing.assert_array_equal(
                        getattr(base_step[1], field),
                        getattr(changed[1], field))

    @unittest.skipUnless(_native.HAS_NATIVE, "python_lbm._core native extension not built")
    def test_cpp_native_stepper_matches_python_with_corrections(self):
        from python_lbm._native import NativeStepperAdapter
        from python_lbm.io import basic, forcing

        b = State.from_gtool(basic())
        f = forcing()
        steps = ((600.0, True), (1200.0, True), (2400.0, False), (2400.0, False))
        cases = (
            ("otpdif", {"otpdif": True}, ("t",)),
            ("oqpdif", {"oqpdif": True}, ("q",)),
            ("ofrich", {"ofrich": True}, ("t",)),
            ("all", {"otpdif": True, "oqpdif": True, "ofrich": True}, ("t", "q")),
        )

        def cpp_final(flags, threads=1):
            py = Stepper(Dynamics(b), Dissipation(order=2, tefold_days=0.5, **flags))
            adapter = NativeStepperAdapter(py, forcing=f, nthreads=threads)
            a = b.zero()
            p = a
            out = []
            for dt, startup in steps:
                a, p, w = adapter.step(a, p, dt, f, startup)
                out.append((a, p, w))
            return out

        baseline_cpp = cpp_final({})
        for name, flags, targets in cases:
            with self.subTest(name=name):
                py = Stepper(Dynamics(b), Dissipation(order=2, tefold_days=0.5, **flags))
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
                        self.assertLess(_rel(x, y), tol, f"{name} new {field}")
                        xp = getattr(p_py, field)
                        yp = getattr(p_c, field)
                        self.assertLess(_rel(xp, yp), 1e-11,
                                        f"{name} prev {field}")
                    self.assertLess(_rel(w_py, w_c), 1e-11, f"{name} omega")
                    a, p = a_py, p_py
                corrected = cpp_final(flags)
                for field in targets:
                    self.assertGreater(
                        float(np.max(np.abs(
                            getattr(corrected[-1][0], field)
                            - getattr(baseline_cpp[-1][0], field)))), 0.0,
                        f"{name} C++ correction did not change new {field}")

        single = cpp_final(cases[-1][1], 1)
        multi = cpp_final(cases[-1][1], 4)
        for (a1, p1, w1), (a4, p4, w4) in zip(single, multi):
            for field in ("u", "v", "t", "p", "q"):
                np.testing.assert_array_equal(getattr(a1, field), getattr(a4, field))
                np.testing.assert_array_equal(getattr(p1, field), getattr(p4, field))
            np.testing.assert_array_equal(w1, w4)

    @unittest.skipUnless(_native.HAS_NATIVE, "python_lbm._core native extension not built")
    def test_cpp_auto_and_fast_run_matches_python_with_corrections(self):
        from python_lbm.run import run

        self.assertEqual(_native.resolve_backend("auto"), "cpp")
        options = TimeStep(delt=40, tunit="MIN", intcal=0)
        dissipation = Dissipation(order=2, tefold_days=0.5,
                                  otpdif=True, oqpdif=True, ofrich=True)
        common = dict(days=1, options=options, dissipation=dissipation,
                      history=("t",), restart="restart.npz")
        with tempdir() as temporary:
            root = Path(temporary)
            reference = root / "python"
            run(reference, backend="python", fast=True, **common)
            outputs = []
            for label, backend_options in (
                    ("auto", {"backend": "auto"}),
                    ("auto_fast", {"backend": "auto", "fast": True}),
                    ("cpp_fast", {"backend": "cpp", "fast": True})):
                out = root / label
                run(out, **backend_options, **common)
                record = json.loads((out / "run.json").read_text(encoding="utf-8"))
                self.assertEqual(record["backend"], "cpp", label)
                for flag in ("otpdif", "oqpdif", "ofrich"):
                    self.assertTrue(record["dissipation"].get(flag), f"{label} {flag}")
                self.assertIn("nmdcor.py", record["numerical_code_hashes"])
                with np.load(reference / "day01.npz") as rp, \
                        np.load(out / "day01.npz") as cp:
                    self.assertLess(_rel(rp["t"], cp["t"]), 1e-11, label)
                with np.load(reference / "restart.npz") as rp, \
                        np.load(out / "restart.npz") as cp:
                    self.assertEqual(sorted(rp.files), sorted(cp.files))
                    for key in rp.files:
                        self.assertLess(_rel(rp[key], cp[key]), 1e-11,
                                        f"{label}:{key}")
                outputs.append(out)
            with self.assertRaisesRegex(
                    ValueError, r"parameter mismatch on resume for 'dissipation'"):
                run(outputs[-1], backend="cpp", fast=True, resume=True,
                    days=1, options=options,
                    dissipation=Dissipation(order=2, tefold_days=0.5,
                                            otpdif=True, oqpdif=True),
                    history=("t",), restart="restart.npz")

    @unittest.skipUnless(_native.HAS_NATIVE, "python_lbm._core native extension not built")
    def test_workflow_model_and_cli_support_cpp_corrections(self):
        from python_lbm.__main__ import main
        from python_lbm.model import LBM
        from python_lbm.run import run as run_model
        from python_lbm.workflow import run_stage

        options = TimeStep(delt=40, tunit="MIN", intcal=0)
        dissipation = {"order": 2, "tefold_days": 0.5,
                       "otpdif": True, "oqpdif": True, "ofrich": True}
        with tempdir() as temporary:
            root = Path(temporary)
            reference = root / "python"
            run_model(reference, days=1, fast=True, backend="python", options=options,
                      dissipation=Dissipation(order=2, tefold_days=0.5,
                                              otpdif=True, oqpdif=True, ofrich=True),
                      history=("t",), restart="restart.npz")

            def integration(out):
                return {"out": str(out), "days": 1, "fast": True, "backend": "cpp",
                        "threads": 2,
                        "time_step": {"delt": 40, "tunit": "MIN", "intcal": 0},
                        "dissipation": dissipation, "history": ["t"],
                        "restart": "restart.npz"}

            wf_out = root / "wf_out"
            manifest = run_stage("integrate", {"integrate": integration(wf_out)}, root)
            self.assertEqual(manifest["status"], "succeeded")
            model_out = root / "model" / "integration"
            model = LBM.from_config({"integrate": integration(model_out)})
            model.run()
            cli_root = root / "cli"
            cli_root.mkdir()
            cli_out = root / "cli_out"
            cli_config = cli_root / "config.json"
            cli_config.write_text(json.dumps({"integrate": integration(cli_out)}),
                                  encoding="utf-8")
            with mock.patch.object(sys, "argv",
                                   ["python_lbm", "integrate", str(cli_config)]):
                main()
            for name, out in (("workflow", wf_out), ("model", model_out),
                              ("cli", cli_out)):
                record = json.loads((out / "run.json").read_text(encoding="utf-8"))
                self.assertEqual(record["backend"], "cpp", name)
                self.assertEqual(record["threads"], 2, name)
                for flag in ("otpdif", "oqpdif", "ofrich"):
                    self.assertTrue(record["dissipation"].get(flag), f"{name} {flag}")
                self.assertIn("nmdcor.py", record["numerical_code_hashes"])
                with np.load(reference / "day01.npz") as rp, \
                        np.load(out / "day01.npz") as cp:
                    self.assertLess(_rel(rp["t"], cp["t"]), 1e-11, name)
                with np.load(reference / "restart.npz") as rp, \
                        np.load(out / "restart.npz") as cp:
                    for key in rp.files:
                        self.assertLess(_rel(rp[key], cp[key]), 1e-11,
                                        f"{name}:{key}")

    def test_python_fast_applies_corrections_and_resume_rejects_flag_change(self):
        from python_lbm.run import run

        options = TimeStep(delt=40, tunit="MIN", intcal=0)
        common = dict(days=1, fast=True, backend="python", options=options)
        with tempdir() as temporary:
            root = Path(temporary)
            baseline = root / "baseline"
            run(baseline, dissipation=Dissipation(), **common)
            record = json.loads((baseline / "run.json").read_text(encoding="utf-8"))
            self.assertIn("nmdcor.py", record["numerical_code_hashes"])
            with self.assertRaisesRegex(
                    ValueError, r"parameter mismatch on resume for 'dissipation'"):
                run(baseline, dissipation=Dissipation(otpdif=True),
                    resume=True, **common)
            corrected = root / "corrected"
            run(corrected, dissipation=Dissipation(otpdif=True), **common)
            with np.load(baseline / "day01.npz") as old, \
                    np.load(corrected / "day01.npz") as new:
                self.assertGreater(np.max(np.abs(new["t"] - old["t"])), 1e-8)


if __name__ == "__main__":
    unittest.main()
