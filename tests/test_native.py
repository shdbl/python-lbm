"""Tests for the C++ native acceleration kernel, fallback, and native CLI."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest import mock

import numpy as np

import support
from python_lbm import _native
from python_lbm.dynamics import Dynamics, State
from python_lbm.integrator import Stepper
from python_lbm.io import basic, forcing
from python_lbm.run import run


class NativeBackendTests(unittest.TestCase):
    def test_invalid_backend_raises_value_error(self):
        with self.assertRaises(ValueError):
            _native.resolve_backend("cuda")

    def test_cpp_backend_unavailable_raises_runtime_error(self):
        with mock.patch.object(_native, "HAS_NATIVE", False), \
             mock.patch.object(_native, "_IMPORT_ERROR", ImportError("mock missing")):
            self.assertEqual(_native.resolve_backend("auto"), "python")
            self.assertEqual(_native.resolve_backend("python"), "python")
            with self.assertRaises(RuntimeError):
                _native.resolve_backend("cpp")

    def test_native_cli_check(self):
        proc = subprocess.run(
            [sys.executable, "-m", "python_lbm", "native", "check"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("HAS_NATIVE:", proc.stdout)
        self.assertIn("Zig toolchain:", proc.stdout)
        self.assertIn("Default threads:", proc.stdout)
        self.assertIn("PYTHON_LBM_NUM_THREADS", proc.stdout)

    def test_resolve_threads(self):
        original = os.environ.get("PYTHON_LBM_NUM_THREADS")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PYTHON_LBM_NUM_THREADS", None)
            self.assertEqual(_native.resolve_threads(), _native.default_auto_threads())
            os.environ["PYTHON_LBM_NUM_THREADS"] = "4"
            self.assertEqual(_native.resolve_threads(), 4)
            os.environ["PYTHON_LBM_NUM_THREADS"] = " 4 "
            self.assertEqual(_native.resolve_threads(), 4)
            os.environ["PYTHON_LBM_NUM_THREADS"] = ""
            self.assertEqual(_native.resolve_threads(), _native.default_auto_threads())
            for invalid in ("invalid", "0", "-2", "   ", "4.0"):
                with self.subTest(invalid=invalid):
                    os.environ["PYTHON_LBM_NUM_THREADS"] = invalid
                    with self.assertRaisesRegex(ValueError, "PYTHON_LBM_NUM_THREADS"):
                        _native.resolve_threads()
        self.assertEqual(os.environ.get("PYTHON_LBM_NUM_THREADS"), original)
        self.assertEqual(_native.resolve_threads(2), 2)
        with self.assertRaises(ValueError):
            _native.resolve_threads(0)
        with self.assertRaises(ValueError):
            _native.resolve_threads(True)

    @unittest.skipUnless(_native.HAS_NATIVE, "python_lbm._core native extension not built")
    def test_multithread_one_day_bitwise_parity(self):
        root = Path("scratch") / "_test_native_mt_1d"
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        try:
            run(root / "t1", days=1, fast=True, backend="cpp", threads=1)
            run(root / "t4", days=1, fast=True, backend="cpp", threads=4)
            run(root / "t8", days=1, fast=True, backend="cpp", threads=8)
            for t_name in ("t4", "t8"):
                for fname in ("day01.npz", "restart.npz"):
                    with np.load(root / "t1" / fname) as d1, np.load(root / t_name / fname) as dt:
                        for k in d1.files:
                            self.assertEqual(float(np.max(np.abs(d1[k] - dt[k]))), 0.0,
                                             f"{t_name}/{fname} {k}")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    @unittest.skipUnless(_native.HAS_NATIVE, "python_lbm._core native extension not built")
    def test_single_step_parity(self):
        b = State.from_gtool(basic())
        f = forcing()
        d = Dynamics(b)
        py_stepper = Stepper(d)
        cpp_stepper = _native.NativeStepperAdapter(py_stepper, forcing=f)

        a = b.zero()
        p = a
        for step_idx, (dt, startup) in enumerate(((600.0, True), (1200.0, True), (2400.0, False)), start=1):
            a_py, p_py, w_py = py_stepper.step(a, p, dt, f, startup)
            a_c, p_c, w_c = cpp_stepper.step(a, p, dt, f, startup)
            for name, x, y in zip(State._fields, a_py, a_c):
                scale = float(np.linalg.norm(x))
                diff = float(np.linalg.norm(x - y))
                # p = bp * exp(logp) - bp has ~1e-10 relative error on step 1 due to tiny perturbation (~1e-6 of bp ~ 101325)
                tol = 1e-9 if name == "p" else 1e-11
                if scale < 1e-15:
                    self.assertLess(diff, 1e-15,
                                    f"step {step_idx} a.{name} absL2={diff}")
                else:
                    self.assertLess(diff / scale, tol,
                                    f"step {step_idx} a.{name} relL2={diff / scale}")
            for name, x, y in zip(State._fields, p_py, p_c):
                scale = float(np.linalg.norm(x))
                diff = float(np.linalg.norm(x - y))
                if scale < 1e-15:
                    self.assertLess(diff, 1e-15,
                                    f"step {step_idx} b.{name} absL2={diff}")
                else:
                    self.assertLess(diff / scale, 1e-11,
                                    f"step {step_idx} b.{name} relL2={diff / scale}")
            scale = float(np.linalg.norm(w_py))
            diff = float(np.linalg.norm(w_py - w_c))
            if scale < 1e-15:
                self.assertLess(diff, 1e-15, f"step {step_idx} omega absL2={diff}")
            else:
                self.assertLess(diff / scale, 1e-11,
                                f"step {step_idx} omega relL2={diff / scale}")
            a, p = a_py, p_py

    @unittest.skipUnless(_native.HAS_NATIVE, "python_lbm._core native extension not built")
    def test_one_day_run_parity(self):
        root = Path("scratch") / "_test_native_1d"
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        try:
            run(root / "py", days=1, fast=True, backend="python")
            run(root / "cpp", days=1, fast=True, backend="cpp")
            rec_py = json.loads((root / "py" / "run.json").read_text(encoding="utf8"))
            rec_cpp = json.loads((root / "cpp" / "run.json").read_text(encoding="utf8"))
            self.assertEqual(rec_py["backend"], "python")
            self.assertEqual(rec_cpp["backend"], "cpp")
            py_lines = (root / "py" / "steps.csv").read_text(encoding="ascii").splitlines()
            cpp_lines = (root / "cpp" / "steps.csv").read_text(encoding="ascii").splitlines()
            self.assertEqual(len(py_lines), len(cpp_lines))
            self.assertEqual(py_lines[0], cpp_lines[0])
            for lp, lc in zip(py_lines[1:], cpp_lines[1:]):
                sp, tp, dp, wp = lp.split(",")
                sc, tc, dc, wc = lc.split(",")
                self.assertEqual((sp, tp, dp), (sc, tc, dc))
                if wp or wc:
                    self.assertAlmostEqual(float(wp), float(wc), places=11)
            with np.load(root / "py" / "day01.npz") as d_py, \
                 np.load(root / "cpp" / "day01.npz") as d_cpp:
                for k in ("u", "v", "t", "p", "w", "z", "psi", "chi"):
                    rel = float(np.linalg.norm(d_py[k] - d_cpp[k]) / max(np.linalg.norm(d_py[k]), 1e-30))
                    self.assertLess(rel, 1e-11, f"day01 {k} relL2={rel}")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    @unittest.skipUnless(_native.HAS_NATIVE, "python_lbm._core native extension not built")
    def test_env_num_threads_one_day_parity_and_validation(self):
        with mock.patch.dict(os.environ, {"PYTHON_LBM_NUM_THREADS": "-3"}, clear=False):
            with self.assertRaisesRegex(ValueError, "PYTHON_LBM_NUM_THREADS"):
                _native.resolve_threads()
        with self.assertRaises(ValueError):
            _native.resolve_threads(-1)
        with self.assertRaises(ValueError):
            _native.resolve_threads("4")

        root = Path("scratch") / "_test_native_env_mt"
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        try:
            with mock.patch.dict(os.environ, {"PYTHON_LBM_NUM_THREADS": "1"}, clear=False):
                run(root / "env1", days=1, fast=True, backend="cpp")
            with mock.patch.dict(os.environ, {"PYTHON_LBM_NUM_THREADS": "4"}, clear=False):
                run(root / "env4", days=1, fast=True, backend="cpp")
            with np.load(root / "env1" / "day01.npz") as d1, np.load(root / "env4" / "day01.npz") as d4:
                for k in d1.files:
                    self.assertEqual(float(np.max(np.abs(d1[k] - d4[k]))), 0.0, f"env day01 {k}")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    @unittest.skipUnless(_native.HAS_NATIVE, "python_lbm._core native extension not built")
    def test_native_stepper_repeated_pool_and_recreation(self):
        b = State.from_gtool(basic())
        f = forcing()
        d = Dynamics(b)
        py_stepper = Stepper(d)
        a = b.zero()
        prev = a
        reference = None
        for round_idx in range(3):
            adapter = _native.NativeStepperAdapter(py_stepper, forcing=f, nthreads=4)
            current, previous = a, prev
            outputs = []
            for dt, startup in ((600.0, True), (1200.0, True), (2400.0, False)):
                current, previous, omega = adapter.step(current, previous, dt, f, startup)
                outputs.append((current, previous, omega))
            del adapter
            if reference is None:
                reference = outputs
                continue
            for step_idx, ((c_ref, p_ref, w_ref), (c, p, w)) in enumerate(
                    zip(reference, outputs)):
                for name, x, y in zip(State._fields, c_ref, c):
                    self.assertEqual(
                        float(np.max(np.abs(x - y))), 0.0,
                        f"round {round_idx} step {step_idx} a.{name}")
                for name, x, y in zip(State._fields, p_ref, p):
                    self.assertEqual(
                        float(np.max(np.abs(x - y))), 0.0,
                        f"round {round_idx} step {step_idx} b.{name}")
                self.assertEqual(
                    float(np.max(np.abs(w_ref - w))), 0.0,
                    f"round {round_idx} step {step_idx} omega")

    @unittest.skipUnless(_native.HAS_NATIVE, "python_lbm._core native extension not built")
    def test_run_fast_segment_rejects_invalid_float_config(self):
        from python_lbm.config import TimeStep
        from python_lbm.time_control import TimeControl

        b = State.from_gtool(basic())
        f = forcing()
        d = Dynamics(b)
        py_stepper = Stepper(d)
        adapter = _native.NativeStepperAdapter(py_stepper, forcing=f, nthreads=2)
        native = adapter.native
        control = TimeControl.from_options(TimeStep())
        a = b.zero()
        prev = a

        def arrays(state):
            p = state.p[0] if state.p.ndim == 3 else state.p
            return [
                np.ascontiguousarray(state.u, dtype=np.float64),
                np.ascontiguousarray(state.v, dtype=np.float64),
                np.ascontiguousarray(state.t, dtype=np.float64),
                np.ascontiguousarray(p, dtype=np.float64),
                np.ascontiguousarray(state.q, dtype=np.float64),
            ]

        args = arrays(a) + arrays(prev)
        p2 = a.p[0] if a.p.ndim == 3 else a.p
        sums = {
            "u": np.zeros_like(a.u), "v": np.zeros_like(a.v),
            "t": np.zeros_like(a.t), "q": np.zeros_like(a.q),
            "p": np.zeros_like(p2), "w": np.zeros_like(a.u),
            "bu": np.zeros_like(a.u), "bv": np.zeros_like(a.v),
        }
        base = {
            "duration": 0, "last": 0, "clock": 0, "step": 0, "last_check": -1,
            "dt": control.nominal, "stop": 86400, "clock_offset": 0,
            "has_force_end": False, "force_end": 0.0, "monitor": False,
            **control.native_settings(),
        }
        args_before = [value.copy() for value in args]
        sums_before = {key: value.copy() for key, value in sums.items()}
        invalid = {
            "dt": [float("nan"), float("inf"), 0.0, -1.0],
            "safer": [float("nan"), float("inf"), 0.0, -1.0],
            "nominal": [float("nan"), float("inf"), 0.0, -1.0],
            "boundary": [float("nan"), float("inf"), 0.0, -1.0, 30.0],
            "minimum": [float("nan"), float("inf"), 0.0, -1.0],
            "interval_sec": [float("nan"), float("inf"), float("-inf")],
        }
        for key, values in invalid.items():
            for value in values:
                cfg = dict(base)
                cfg[key] = value
                with self.subTest(key=key, value=value):
                    with self.assertRaisesRegex(RuntimeError, key):
                        native.run_fast_segment(*args, sums, cfg)
        for value in (float("nan"), float("inf"), float("-inf")):
            cfg = dict(base)
            cfg["has_force_end"] = True
            cfg["force_end"] = value
            with self.subTest(force_end=value):
                with self.assertRaisesRegex(RuntimeError, "force_end"):
                    native.run_fast_segment(*args, sums, cfg)
        cfg = dict(base)
        cfg["inistp"] = -1
        with self.assertRaisesRegex(RuntimeError, "inistp"):
            native.run_fast_segment(*args, sums, cfg)
        for left, right in zip(args, args_before):
            self.assertTrue(np.array_equal(left, right))
        for key, expected in sums_before.items():
            self.assertTrue(np.array_equal(sums[key], expected), f"sums {key} mutated")
        # A valid call after rejected configs still works from the same state.
        seg = native.run_fast_segment(*args, None, base)
        self.assertGreater(seg["need_dt"], 0.0)

    @unittest.skipUnless(_native.HAS_NATIVE, "python_lbm._core native extension not built")
    def test_batch_forces_single_cpp_thread(self):
        from python_lbm import batch as batch_mod
        root = Path("scratch") / "_test_batch_no_nested_mt"
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        try:
            cfg = {
                "integrate": {
                    "out": "outputs/a",
                    "days": 1,
                    "fast": True,
                    "backend": "cpp",
                    "history": ["p"],
                    "restart": None,
                    "time_step": {"delt": 21600, "tunit": "SEC", "intcal": 0, "inistp": 2},
                }
            }
            (root / "a.json").write_text(json.dumps(cfg, indent=2), encoding="utf8")
            spec = {
                "stage": "integrate",
                "jobs": [{"name": "a", "config": "a.json"}],
                "report": "report.json",
                "max_workers": 1,
                "memory_per_job_bytes": 256 * 1024 * 1024,
                "memory_limit_bytes": 1024 * 1024 * 1024,
            }
            (root / "batch.json").write_text(json.dumps(spec, indent=2), encoding="utf8")
            seen_envs = []
            real_popen = batch_mod.subprocess.Popen

            def spy_popen(*args, **kwargs):
                seen_envs.append(dict(kwargs.get("env") or {}))
                return real_popen(*args, **kwargs)

            with mock.patch.dict(os.environ, {"PYTHON_LBM_NUM_THREADS": "8"}, clear=False), \
                 mock.patch.object(batch_mod.subprocess, "Popen", side_effect=spy_popen):
                report = batch_mod.run_batch(root / "batch.json")
            self.assertEqual(report["status"], "succeeded")
            python_lbm_envs = [e for e in seen_envs if "PYTHON_LBM_NUM_THREADS" in e]
            self.assertEqual(len(python_lbm_envs), 1)
            self.assertEqual(python_lbm_envs[0].get("PYTHON_LBM_NUM_THREADS"), "1")
            manifest = json.loads((root / "outputs" / "a" / "manifest.json").read_text(encoding="utf8"))
            self.assertEqual(manifest["provenance"]["backend"], "cpp")
        finally:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
