"""Tests for NMHDIF.ORAYCL / RAYCL0 wind-dependent Rayleigh damping.

This module tests the Python implementation of the RAYLC/G2W behavior and its
configuration, run, native-backend and workflow wiring.
"""
import json
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from support import tempdir
from python_lbm import _native
from python_lbm.config import (ConfigError, Dissipation, TimeStep, dissipation_record,
                          DRAG_DAYS)
from python_lbm.dynamics import Dynamics, State, Waves
from python_lbm.integrator import Stepper, rayleigh_coefficients
from python_lbm.io import basic, forcing
from python_lbm.nmdcor import corfrc
from python_lbm.rayleigh import (raycl_grid, wind_rayleigh_spectra,
                            mode_rate_components)
from python_lbm.spectral import ScalarT42

PROJECT = Path(__file__).resolve().parents[1]
KEYAN_PYTHON = Path("D:/Miniconda/envs/keyan/python.exe")
NAIVE_RTOL = 1e-15


def reference_raycl(u129, ray, lat):
    """Literal column-major transcription of dsetd-2.F RAYLC."""
    u129 = np.asarray(u129, dtype=float)
    levels, jdim, idim = u129.shape
    maxnode = jdim * idim
    out = np.zeros_like(u129)
    for k in range(levels):
        gu = np.zeros((jdim, idim))
        gutmp = np.empty_like(gu)
        alatn = np.full(maxnode, -999.0)
        used_nodes = 0
        for i in range(idim):
            inode = 0
            u0 = u129[k, 0, i]
            gutmp[0, i] = u0
            gu[0, i] = 1.0
            for j in range(1, jdim):
                u1 = u0 * u129[k, j, i]
                u0 = u129[k, j, i]
                a = math.copysign(1.0, u1)
                gutmp[j, i] = u129[k, j, i]
                gu[j, i] = 0.0
                if a == -1.0:
                    inode += 1
                    alatn[inode - 1] = lat[j]
            if inode > used_nodes:
                used_nodes = inode
            gu[0, i] = 0.0
        for j in range(jdim):
            for i in range(idim):
                # Entries beyond the largest crossing count stay XMISS and
                # are skipped by the original `IF (ALATN(N).EQ.XMISS) GOTO`.
                for n in range(used_nodes):
                    a = math.tanh(8.0 * (lat[j] - alatn[n])) ** 2
                    r = (1.0 - (2.0 / 3.0) * a) / ray
                    gu[j, i] += max(r, 0.0)
                if gutmp[j, i] < 0.0:
                    gu[j, i] = 1.0 / ray
        out[k] = gu
    return out


def make_basic():
    return State.from_gtool(basic())


class OrayclConfigTests(unittest.TestCase):
    def test_defaults_and_record_fields(self):
        settings = Dissipation()
        self.assertFalse(settings.oraycl)
        self.assertEqual(settings.raycl0_days, 30.0)
        self.assertEqual(list(dissipation_record(settings)),
                         ["order", "tefold_days", "ddragv", "ddragd", "ddragt",
                          "ddragq", "vdifv", "vdifd", "vdift", "vdifq", "tfil"])
        self.assertNotIn("oraycl", dissipation_record(settings))
        on = Dissipation(oraycl=True)
        self.assertEqual(dissipation_record(on)["oraycl"], True)
        self.assertNotIn("raycl0_days", dissipation_record(on))
        changed = Dissipation(oraycl=True, raycl0_days=10.0)
        self.assertEqual(dissipation_record(changed)["raycl0_days"], 10.0)
        off10 = Dissipation(raycl0_days=10.0)
        self.assertEqual(dissipation_record(off10)["raycl0_days"], 10.0)
        self.assertNotIn("oraycl", dissipation_record(off10))
        self.assertIn("oraycl", dissipation_record(on, full=True))

    def test_validation_rejects_invalid_values(self):
        for value in (1, 0, "true", "false", None, [True]):
            with self.subTest(oraycl=value), self.assertRaises(ConfigError):
                Dissipation(oraycl=value)
        for value in (0, 0.0, -1, -1e-9, True, False, "30", None,
                      float("nan"), float("inf"), float("-inf")):
            with self.subTest(raycl0_days=value), self.assertRaises(ConfigError):
                Dissipation(oraycl=True, raycl0_days=value)
        for value in (1e-12, 0.5, 5, 30.0, 1e6):
            self.assertEqual(Dissipation(oraycl=True, raycl0_days=value).raycl0_days,
                             value)
        with self.assertRaises(TypeError):
            Dissipation(unknown_wind_field=True)

    def test_schema_accepts_fields(self):
        from python_lbm.config import validate_config
        config = {"integrate": {"out": "out", "dissipation": {
            "oraycl": True, "raycl0_days": 10.0}}}
        validate_config(config, "integrate")


class RaylcTests(unittest.TestCase):
    def setUp(self):
        self.op = ScalarT42()
        self.lat = np.arcsin(self.op.mu)
        self.ray = 30.0 * 86400.0

    def test_uniform_wind_formulas(self):
        pos = np.full((1, 64, 128), 10.0)
        got = raycl_grid(pos, self.ray, self.op)
        np.testing.assert_array_equal(got, 0.0)
        neg = np.full((1, 64, 128), -5.0)
        got = raycl_grid(neg, self.ray, self.op)
        np.testing.assert_array_equal(got, 1.0 / self.ray)
        # The 129-column grid keeps the duplicated first longitude column.
        self.assertEqual(got.shape, (1, 64, 129))
        np.testing.assert_array_equal(got[:, :, 0], got[:, :, 128])

    def test_single_critical_latitude_and_negative_override(self):
        u = np.empty((1, 64, 128))
        u[:, :32, :] = 10.0
        u[:, 32:, :] = -10.0
        got = raycl_grid(u, self.ray, self.op)
        # Crossing at J=33 -> lat index 32; ALATN is shared by all columns.
        for i in (0, 1, 63, 127, 128):
            for j in range(64):
                if j >= 32 and u[0, j, min(i, 127)] < 0:
                    expected = 1.0 / self.ray
                else:
                    a = math.tanh(8.0 * (self.lat[j] - self.lat[32])) ** 2
                    expected = max((1.0 - (2.0 / 3.0) * a) / self.ray, 0.0)
                self.assertAlmostEqual(got[0, j, i], expected, places=14)

    def test_zero_product_uses_negative_zero_signbit(self):
        u = np.full((1, 64, 128), 5.0)
        u[:, 1, :] = 0.0
        u[:, 2:, :] = -3.0
        got = raycl_grid(u, self.ray, self.op)
        # U(J2)*U(J3) = 0 * -3 = -0.0 -> DSIGN=-1: crossing at J=3 (lat[2]).
        for j in range(64):
            if j >= 2:
                expected = 1.0 / self.ray
            else:
                a = math.tanh(8.0 * (self.lat[j] - self.lat[2])) ** 2
                expected = (1.0 - (2.0 / 3.0) * a) / self.ray
            self.assertAlmostEqual(got[0, j, 0], expected, places=14)

    def test_multi_longitude_shared_alatn_quirk(self):
        # Column 5 has crossings at lat[30], lat[40]; col 0 has one at lat[10].
        # The last column (129th duplicate of col 0) leaves ALATN[0]=lat[10],
        # while the last column with two crossings (col 127) leaves lat[20].
        u = np.empty((64, 129))
        lat = self.lat
        one = np.where(lat > lat[10], 10.0, -10.0)
        two = np.where(lat > lat[20], 10.0, -10.0)
        two[40:] = 10.0
        u[:, :] = one[:, None]
        # column 5: two crossings at lat[30] and lat[40]
        u[:, 5] = np.where(lat > lat[30], 10.0, -10.0)
        u[40:, 5] = 10.0
        # column 127: two crossings at lat[20] and lat[40]
        u[:, 127] = two
        # duplicate the first column exactly
        u[:, 128] = u[:, 0]
        got = raycl_grid(u[None, :, :128], self.ray, self.op)
        ref = reference_raycl(u[None, :, :], self.ray, lat)
        np.testing.assert_allclose(got, ref, rtol=NAIVE_RTOL, atol=0)
        # Col 5 uses the final shared node list, not its own two crossings:
        # node 1 is from the duplicated last column (lat[10]); node 2 is the
        # second crossing of the last column with >=2 crossings (col 127:
        # lat[20], lat[40]).
        for j in range(64):
            if u[j, 5] < 0.0:
                expected = 1.0 / self.ray
            else:
                val = 0.0
                for node in (lat[10], lat[40]):
                    a = math.tanh(8.0 * (lat[j] - node)) ** 2
                    val += max((1.0 - (2.0 / 3.0) * a) / self.ray, 0.0)
                expected = val
            self.assertAlmostEqual(got[0, j, 5], expected, places=14)

    def test_reference_matches_random_and_basic_fields(self):
        rng = np.random.default_rng(7)
        u = rng.normal(scale=8.0, size=(3, 64, 128))
        got = raycl_grid(u, self.ray, self.op)
        ref = reference_raycl(np.concatenate([u, u[:, :, :1]], axis=2),
                              self.ray, self.lat)
        np.testing.assert_allclose(got, ref, rtol=NAIVE_RTOL, atol=0)
        base = basic()["GAU"].astype(float)
        got = raycl_grid(base, self.ray, self.op)
        ref = reference_raycl(np.concatenate([base, base[:, :, :1]], axis=2),
                              self.ray, self.lat)
        np.testing.assert_allclose(got, ref, rtol=NAIVE_RTOL, atol=0)

    def test_wind_rayleigh_spectra_zeroes_levels_and_m0_slot(self):
        u = basic()["GAU"].astype(float)
        raw = self.op.analysis(raycl_grid(u, self.ray, self.op)[:, :, :128])
        got = wind_rayleigh_spectra(u, self.ray, self.op)
        self.assertEqual(len(got), 43)
        for m, (spectrum, base) in enumerate(zip(got, raw)):
            expected = base.copy()
            if m == 0:
                expected = expected.real + 0j
                expected[:4, 1:] = 0.0
            else:
                expected[:4, :] = 0.0
            self.assertEqual(spectrum.shape, (20, 43 - m))
            self.assertEqual(spectrum.dtype, complex)
            if m == 0:
                np.testing.assert_array_equal(spectrum.imag, 0.0)
                np.testing.assert_array_equal(spectrum[:, 0], expected[:, 0])
                np.testing.assert_array_equal(spectrum[:, 1:], expected[:, 1:])
            else:
                np.testing.assert_array_equal(spectrum.real, expected.real)
                np.testing.assert_array_equal(spectrum.imag, expected.imag)

    def test_inputs_are_not_modified(self):
        u = basic()["GAU"].astype(float)
        original = u.copy()
        wind_rayleigh_spectra(u, self.ray, self.op)
        np.testing.assert_array_equal(u, original)
        dyn = Dynamics(make_basic())
        basic_before = dyn.basic.u.copy()
        Stepper(dyn, Dissipation(oraycl=True))
        np.testing.assert_array_equal(dyn.basic.u, basic_before)

    def test_argument_validation(self):
        u = basic()["GAU"].astype(float)
        with self.assertRaises(ValueError):
            raycl_grid(u[:, :, :-1], self.ray, self.op)
        with self.assertRaises(ValueError):
            raycl_grid(u[0], self.ray, self.op)
        with self.assertRaises(ValueError):
            raycl_grid(u, 0.0, self.op)
        with self.assertRaises(ValueError):
            raycl_grid(u, float("nan"), self.op)
        bad = u.copy()
        bad[0, 0, 0] = np.nan
        with self.assertRaises(ValueError):
            raycl_grid(bad, self.ray, self.op)


class StepperOrayclTests(unittest.TestCase):
    def setUp(self):
        self.dynamics = Dynamics(make_basic())
        self.base = Stepper(self.dynamics, Dissipation())
        self.settings = Dissipation(oraycl=True, vdifv=(0,) * 20, vdifd=(0,) * 20)
        self.on = Stepper(self.dynamics, self.settings)
        self.dt = 2400.0

    def test_default_rates_and_state_unchanged(self):
        self.assertIsNone(self.base.oraycl_wr)
        self.assertIsNone(self.base.oraycl_z)
        np.testing.assert_array_equal(self.base.rate_z, self.on.rate_z)
        np.testing.assert_array_equal(self.base.rate_d, self.on.rate_d)
        np.testing.assert_array_equal(self.base.rate_t, self.on.rate_t)
        self.assertEqual(len(self.on.oraycl_wr), 43)
        for m, value in enumerate(self.on.oraycl_wr):
            self.assertEqual(value.shape, (20, 43 - m))
        # WR m=0 slot 1 only; the Nyquist/auxiliary slot is absent.
        np.testing.assert_array_equal(self.on.oraycl_wr[0].imag, 0.0)

    def test_rate_addition_and_component_factors(self):
        f0 = self.base.matrices(self.dt)[2]
        f1 = self.on.matrices(self.dt)[2]
        for m in range(43):
            dr, di = mode_rate_components(self.on.rate_d, self.on.oraycl_d, m)
            zr, zi = mode_rate_components(self.on.rate_z, self.on.oraycl_z, m)
            np.testing.assert_allclose(f1["oraycl_one_d_re"][m],
                                       1 + self.dt * dr, rtol=0, atol=1e-14)
            np.testing.assert_allclose(f1["oraycl_one_d_im"][m],
                                       1 + self.dt * di, rtol=0, atol=1e-14)
            np.testing.assert_allclose(f1["oraycl_two_z_re"][m],
                                       1 + 2 * self.dt * zr, rtol=0, atol=1e-14)
            np.testing.assert_allclose(f1["oraycl_two_z_im"][m],
                                       1 + 2 * self.dt * zi, rtol=0, atol=1e-14)
            self.assertEqual(f1["oraycl_one_d_re"][m].shape, (20, 43 - m))
            self.assertEqual(f1["oraycl_two_z_im"][m].shape, (20, 43 - m))
        # WR actually changes the factors for the no-crossing uniform negative
        # base wind, or for the basic state; require nonzero effect.
        self.assertGreater(np.max(np.abs(f1["oraycl_two_z_re"][0]
                                          - f0["two_z"][:, 0:])), 1e-9)
        self.assertGreater(np.max(np.abs(f1["oraycl_one_d_im"][5]
                                          - f0["one_d"][:, 5:])), 0.0)

    def test_implicit_matrix_uses_m0_real_slot(self):
        from python_lbm.integrator import LAP
        solve, _, _ = self.on.matrices(self.dt)
        a = self.on.dyn.implicit
        ident = np.eye(20)
        mt = 1 + 2 * self.dt * self.on.rate_t
        rate_d = self.on.rate_d + self.on.oraycl_d[0].real.T
        mv = 1 + 2 * self.dt * rate_d
        matrix = (((mv * mt)[:, :, None] * ident)
                  - (self.dt ** 2 * LAP)[:, None, None]
                  * (a.whmtx + mt[:, :, None] * a.gcmtx))
        np.testing.assert_allclose(np.linalg.inv(matrix), solve, rtol=1e-12, atol=1e-18)

    def test_advance_spectral_uses_component_rates(self):
        m, l, k = 5, 7, 4
        nl = 43 - m
        n = m + l
        # Only vorticity at one mode; zero explicit tendencies and diffusion.
        z = np.zeros((20, nl), complex)
        z[k, l] = 0.3 - 0.2j
        zero = np.zeros((20, nl), complex)
        old = Waves([z if index == m else np.zeros((20, 43 - index), complex)
                     for index in range(43)], *[
            [np.zeros((20, 43 - index), complex) for index in range(43)] for _ in range(4)])
        tendency = Waves(*[
            [np.zeros((20, 43 - index), complex) for index in range(43)] for _ in range(5)])
        out = self.on.advance_spectral(old, tendency, self.dt)
        zr, zi = mode_rate_components(self.on.rate_z, self.on.oraycl_z, m)
        expected = z.copy()
        expected[:, l] = (z[:, l].real / (1 + 2 * self.dt * zr[:, l])
                          + 1j * z[:, l].imag / (1 + 2 * self.dt * zi[:, l]))
        np.testing.assert_allclose(out.vor[m], expected, rtol=0, atol=1e-15)
        np.testing.assert_array_equal(out.div[m], zero)

        # Only divergence at one mode; matrix uses the m=0, l=N real slot.
        d = np.zeros((20, nl), complex)
        d[k, l] = 0.1 + 0.25j
        old = Waves(*[
            [d if index == m else np.zeros((20, 43 - index), complex)
             for index in range(43)] for _ in range(1)], *[
            [np.zeros((20, 43 - index), complex) for index in range(43)] for _ in range(4)])
        # Waves positional order is vor, div; build explicitly.
        old = Waves([np.zeros((20, 43 - index), complex) for index in range(43)],
                    [d if index == m else np.zeros((20, 43 - index), complex)
                     for index in range(43)],
                    [np.zeros((20, 43 - index), complex) for index in range(43)],
                    [np.zeros((20, 43 - index), complex) for index in range(43)],
                    [np.zeros((20, 43 - index), complex) for index in range(43)])
        solve, _, _ = self.on.matrices(self.dt)
        dr, di = mode_rate_components(self.on.rate_d, self.on.oraycl_d, m)
        right = np.zeros((20, nl), complex)
        mt = 1 + 2 * self.dt * self.on.rate_t[n, :]
        right[:, l] = mt * ((1 + self.dt * dr[:, l]) * d[:, l].real
                            + 1j * (1 + self.dt * di[:, l]) * d[:, l].imag)
        mean = (solve[m:] @ right.T[:, :, None])[..., 0].T
        expected_d = 2 * mean[:, l] - d[:, l]
        out = self.on.advance_spectral(old, tendency, self.dt)
        np.testing.assert_allclose(out.div[m][:, l], expected_d, rtol=0, atol=1e-15)
        np.testing.assert_array_equal(out.vor[m],
                                      np.zeros((20, nl), complex))

    def test_rayleigh_enable_gating(self):
        _, _, mask_z, mask_d = rayleigh_coefficients(Dissipation(ray0_days=0.0))
        self.assertFalse(mask_z.any())
        self.assertFalse(mask_d.any())
        zero = Stepper(self.dynamics, Dissipation(oraycl=True, ray0_days=0.0))
        self.assertEqual(max(np.max(np.abs(x)) for x in zero.oraycl_z), 0.0)
        self.assertEqual(max(np.max(np.abs(x)) for x in zero.oraycl_d), 0.0)
        # A positive RAYLEI override enables both fields at that level only.
        raylei = (None,) * 5 + (2.0,) + (None,) * 14
        _, _, mask_z, mask_d = rayleigh_coefficients(
            Dissipation(ray0_days=0.0, raylei_days=raylei))
        np.testing.assert_array_equal(np.where(mask_z)[0], [5])
        np.testing.assert_array_equal(np.where(mask_d)[0], [5])
        # RAY0D alone enables only the divergence WO.
        _, _, mask_z, mask_d = rayleigh_coefficients(
            Dissipation(ray0_days=0.0, ray0d_days=10.0))
        self.assertFalse(mask_z.any())
        self.assertTrue(mask_d.all())
        # RAYLED enables only divergence at its level.
        _, _, mask_z, mask_d = rayleigh_coefficients(
            Dissipation(ray0_days=0.0, rayled_days=raylei))
        self.assertFalse(mask_z.any())
        np.testing.assert_array_equal(np.where(mask_d)[0], [5])

    def test_nmdcor_corfrc_uses_component_rates(self):
        rng = np.random.default_rng(4)
        vor = [np.zeros((20, 43 - m), complex) for m in range(43)]
        div = [np.zeros((20, 43 - m), complex) for m in range(43)]
        vor[2][3, 1] = 0.4 - 0.3j
        div[6][2, 4] = -0.2 + 0.5j
        rate_v = rng.normal(size=(43, 20))
        rate_d = rng.normal(size=(43, 20))
        add_v = [rng.normal(size=(20, 43 - m)) * 1e-5
                 + 1j * rng.normal(size=(20, 43 - m)) * 1e-5 for m in range(43)]
        add_d = [rng.normal(size=(20, 43 - m)) * 1e-5
                 + 1j * rng.normal(size=(20, 43 - m)) * 1e-5 for m in range(43)]

        class Op:
            def __init__(self):
                self.u = np.zeros((20, 64, 128))
                self.v = np.zeros((20, 64, 128))

            def wind(self, wvor, wdiv):
                self.vor = wvor
                self.div = wdiv
                return self.u, self.v

        op = Op()
        corfrc(np.zeros((20, 64, 128)), op.u, op.v, vor, div, 450.0,
               rate_v, rate_d, op, oraycl_z=add_v, oraycl_d=add_d)
        for m in range(43):
            base_v = rate_v[m:, :].T
            base_d = rate_d[m:, :].T
            expected_v = -((base_v + add_v[m].real) * vor[m].real
                           + 1j * (base_v + add_v[m].imag) * vor[m].imag)
            expected_d = -((base_d + add_d[m].real) * div[m].real
                           + 1j * (base_d + add_d[m].imag) * div[m].imag)
            np.testing.assert_allclose(op.vor[m], expected_v, rtol=0, atol=1e-15)
            np.testing.assert_allclose(op.div[m], expected_d, rtol=0, atol=1e-15)


class OrayclBackendTests(unittest.TestCase):
    def test_native_builder_refuses_oraycl(self):
        class Dummy:
            pass
        dummy = Dummy()
        dummy.settings = Dissipation(oraycl=True)
        with self.assertRaisesRegex(NotImplementedError, "Rayleigh"):
            _native.create_native_stepper(dummy)

    def test_run_refuses_cpp_before_output(self):
        from python_lbm.run import run
        with tempdir() as temporary:
            out = Path(temporary) / "out"
            with mock.patch("python_lbm._native.resolve_backend", return_value="cpp"):
                for extra in ({}, {"fast": True}):
                    with self.subTest(extra=extra):
                        with self.assertRaisesRegex(NotImplementedError, "Rayleigh"):
                            run(out, days=1, dissipation=Dissipation(oraycl=True),
                                **extra)
                        self.assertFalse(out.exists())

    @unittest.skipUnless(_native.HAS_NATIVE, "native extension required for real auto->cpp")
    def test_real_auto_and_cpp_reject_before_outputs(self):
        from python_lbm.run import run
        self.assertEqual(_native.resolve_backend("auto"), "cpp")
        for options in ({"backend": "auto"}, {"backend": "auto", "fast": True},
                        {"backend": "cpp", "fast": True}):
            with self.subTest(options=options), tempdir() as temporary:
                out = Path(temporary) / "out"
                with self.assertRaisesRegex(NotImplementedError, "Rayleigh"):
                    run(out, days=1, dissipation=Dissipation(oraycl=True), **options)
                self.assertFalse(out.exists())

    @unittest.skipUnless(_native.HAS_NATIVE,
                         "native extension required for explicit cpp refusal path")
    def test_workflow_model_and_cli_refuse_before_outputs(self):
        from python_lbm.__main__ import main
        from python_lbm.model import LBM
        from python_lbm.workflow import run_stage
        with tempdir() as temporary:
            root = Path(temporary)
            out = root / "wf_out"
            config = {"integrate": {
                "out": str(out), "days": 1, "backend": "cpp", "fast": True,
                "dissipation": {"oraycl": True},
            }}
            with self.assertRaisesRegex(NotImplementedError, "Rayleigh"):
                run_stage("integrate", config, root)
            self.assertFalse(out.exists())
            self.assertEqual(list(root.rglob("manifest.json")), [])
            auto_out = root / "auto_out"
            auto_config = {"integrate": {
                "out": str(auto_out), "days": 1, "fast": True,
                "dissipation": {"oraycl": True},
            }}
            with mock.patch("python_lbm._native.resolve_backend", return_value="cpp"):
                with self.assertRaisesRegex(NotImplementedError, "Rayleigh"):
                    run_stage("integrate", auto_config, root)
            self.assertFalse(auto_out.exists())
            self.assertEqual(list(root.rglob("manifest.json")), [])

            model = LBM(workdir=root / "case")
            model.configure(backend="cpp", dissipation={"oraycl": True})
            with self.assertRaisesRegex(NotImplementedError, "Rayleigh"):
                model.run()
            self.assertFalse((root / "case").exists())
            self.assertEqual(list(root.rglob("manifest.json")), [])

            cli_out = root / "cli_out"
            cli_config = root / "cli.json"
            cli_config.write_text(json.dumps({"integrate": {
                "out": str(cli_out), "days": 1, "backend": "cpp", "fast": True,
                "dissipation": {"oraycl": True},
            }}), encoding="utf-8")
            with mock.patch.object(sys, "argv",
                                   ["python_lbm", "integrate", str(cli_config)]):
                with self.assertRaisesRegex(NotImplementedError, "Rayleigh"):
                    main()
            self.assertFalse(cli_out.exists())
            self.assertEqual(list(root.rglob("manifest.json")), [])


class OrayclRunTests(unittest.TestCase):
    def test_python_fast_effect_record_hash_and_resume_mismatch(self):
        from python_lbm.run import run
        options = TimeStep(delt=40, tunit="MIN", intcal=0)
        common = dict(days=1, fast=True, backend="python", options=options)
        with tempdir() as temporary:
            root = Path(temporary)
            baseline = root / "baseline"
            run(baseline, dissipation=Dissipation(), **common)
            record = json.loads((baseline / "run.json").read_text(encoding="utf-8"))
            self.assertNotIn("oraycl", record["dissipation"])
            self.assertNotIn("raycl0_days", record["dissipation"])
            self.assertIn("rayleigh.py", record["numerical_code_hashes"])
            from python_lbm.manifest import sha256_file
            self.assertEqual(record["numerical_code_hashes"]["rayleigh.py"],
                             sha256_file(PROJECT / "python_lbm/rayleigh.py"))
            with self.assertRaisesRegex(
                    ValueError, r"parameter mismatch on resume for 'dissipation'"):
                run(baseline, dissipation=Dissipation(oraycl=True),
                    resume=True, **common)
            changed = root / "changed"
            run(changed, dissipation=Dissipation(oraycl=True, raycl0_days=10.0), **common)
            meta = json.loads((changed / "run.json").read_text(encoding="utf-8"))
            self.assertTrue(meta["dissipation"]["oraycl"])
            self.assertEqual(meta["dissipation"]["raycl0_days"], 10.0)
            with np.load(baseline / "day01.npz") as old, \
                    np.load(changed / "day01.npz") as new:
                self.assertGreater(np.max(np.abs(new["u"] - old["u"])), 1e-8)

    def test_interrupted_oraycl_resume_matches_continuous(self):
        from python_lbm import run as model_run
        from python_lbm.run import run
        options = TimeStep(delt=40, tunit="MIN", intcal=0)
        common = dict(days=2, fast=True, backend="python", options=options,
                      dissipation=Dissipation(oraycl=True))
        with tempdir() as temporary:
            root = Path(temporary)
            continuous = root / "continuous"
            run(continuous, **common)
            resumed = root / "resumed"
            save = model_run._save_npz_atomic

            def interrupt(path, **arrays):
                save(path, **arrays)
                if path.name == "resume_state.npz" and int(arrays["day"]) == 1:
                    raise InterruptedError("test interruption")

            with mock.patch.object(model_run, "_save_npz_atomic", interrupt):
                with self.assertRaises(InterruptedError):
                    run(resumed, **common)
            self.assertTrue((resumed / "resume_state.npz").is_file())
            run(resumed, resume=True, **common)
            for name in ("day01.npz", "day02.npz"):
                with np.load(continuous / name) as a, np.load(resumed / name) as b:
                    self.assertEqual(set(a.files), set(b.files))
                    for key in a.files:
                        np.testing.assert_array_equal(a[key], b[key])
            self.assertEqual((continuous / "steps.csv").read_text(encoding="ascii"),
                             (resumed / "steps.csv").read_text(encoding="ascii"))


if __name__ == "__main__":
    unittest.main()
