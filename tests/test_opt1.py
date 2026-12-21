import unittest
import numpy as np
from python_lbm.spectral import ScalarT42
from python_lbm.vector import VectorT42
from python_lbm.pressure import Pressure, LEVELS, log32
from python_lbm.vertical import SIG


class OperatorCacheTests(unittest.TestCase):
    def test_singletons(self):
        scalar = ScalarT42()
        self.assertIs(ScalarT42(), scalar)
        vector = VectorT42()
        self.assertIs(VectorT42(), vector)
        self.assertIsInstance(vector, ScalarT42)
        self.assertIsNot(scalar, vector)

    def test_divergence_matches_wind(self):
        rng = np.random.default_rng(20261218)
        u = rng.normal(size=(20,64,128))
        v = rng.normal(size=(20,64,128))
        op = VectorT42()
        zeta, div = op.analyze_wind(u, v)
        direct = op.analyze_divergence(u, v)
        self.assertTrue(zeta[0].shape == (20,43))
        for expected, actual in zip(div, direct):
            np.testing.assert_array_equal(actual, expected)

    def test_divergence_leading_batch(self):
        rng = np.random.default_rng(7)
        u = rng.normal(size=(2,20,64,128))
        v = rng.normal(size=(2,20,64,128))
        op = VectorT42()
        batched = op.analyze_divergence(u, v)
        first = op.analyze_divergence(u[0], v[0])
        second = op.analyze_divergence(u[1], v[1])
        for pack, a, b in zip(batched, first, second):
            np.testing.assert_array_equal(pack[0], a)
            np.testing.assert_array_equal(pack[1], b)

    def test_gradient_constant_and_shapes(self):
        op = VectorT42()
        field = np.full((64,128), 3.0)
        spectra = op.analysis(field)
        east, north = op.gradient(spectra)
        self.assertEqual(east.shape, (64,128))
        np.testing.assert_allclose(east, 0, atol=1e-12, rtol=0)
        np.testing.assert_allclose(north, 0, atol=1e-12, rtol=0)
        rng = np.random.default_rng(11)
        stack = [rng.normal(size=(2,43-m)) + 1j*rng.normal(size=(2,43-m))
                 for m in range(43)]
        ex, ey = op.gradient(stack)
        self.assertEqual(ex.shape, (2,64,128))
        self.assertEqual(ey.shape, (2,64,128))


class PressureCacheTests(unittest.TestCase):
    def test_precomputed_convert_matches_direct(self):
        rng = np.random.default_rng(21)
        ps = rng.uniform(600, 1050, size=(3,4)).astype(np.float32)
        data = rng.normal(size=(20,3,4)).astype(np.float32)
        converter = Pressure(ps)
        actual = converter.convert(data)

        x = log32(SIG.astype(np.float32)[:,None]*converter.ps)
        target = log32(LEVELS)[:,None]
        col = np.arange(converter.ps.size)
        upper = np.clip(np.sum(x[:,None,:] >= target, axis=0), 1, 19)
        lower = upper - 1
        h = x[upper, col] - x[lower, col]
        a = (x[upper, col] - target)/h
        b = (target - x[lower, col])/h
        z = data.reshape(x.shape)
        y = np.zeros_like(z)
        u = np.zeros_like(z)
        slope = np.diff(z, axis=0)/np.diff(x, axis=0)
        for k in range(1,19):
            width = x[k+1] - x[k-1]
            f = (x[k] - x[k-1])/width
            p = f*y[k-1] + 2
            y[k] = (f-1)/p
            u[k] = (6*(slope[k]-slope[k-1])/width - f*u[k-1])/p
        for k in range(18,0,-1):
            y[k] = y[k]*y[k+1] + u[k]
        i, j = (lower, col), (upper, col)
        expected = a*z[i] + b*z[j] + (a*(a*a-1)*y[i] + b*(b*b-1)*y[j])*(h*h)/6
        expected = np.where(target > x[0], z[0],
                            np.where(target <= x[-1], z[-1], expected))
        expected[LEVELS[:,None] > converter.ps] = -999
        np.testing.assert_array_equal(actual, expected.reshape(data.shape))

    def test_one_dimensional_ps(self):
        ps = np.array([1000., 900.], dtype=np.float32)
        data = np.linspace(-1, 1, 40, dtype=np.float32).reshape(20,2)
        converter = Pressure(ps)
        out = converter.convert(data)
        self.assertEqual(out.shape, data.shape)
        self.assertEqual(out[0,1], -999)

    def test_custom_pressure_levels_and_linear_interpolation(self):
        ps = np.array([1000., 900.], dtype=np.float32)
        levels = np.array([1100., 850., 500.], dtype=np.float32)
        converter = Pressure(ps, levels, interpolation="linear")
        source = log32(SIG.astype(np.float32)[:, None] * ps)
        actual = converter.convert(source)
        self.assertEqual(actual.shape, (3, 2))
        np.testing.assert_array_equal(actual[0], -999.)
        expected = np.broadcast_to(log32(levels[1:])[:, None], actual[1:].shape)
        np.testing.assert_allclose(actual[1:], expected, atol=2e-6, rtol=0)

    def test_linear_interpolation_is_discriminating_and_differs_from_spline(self):
        ps = np.array([1000., 900.], dtype=np.float32)
        levels = np.array([950., 850., 500., 300.], dtype=np.float32)
        source = np.random.default_rng(20261219).normal(size=(20, 2)).astype(np.float32)
        linear = Pressure(ps, levels, interpolation="linear")
        actual = linear.convert(source)
        z = source
        expected = (linear.a * z.ravel()[linear.flat_low]
                    + linear.b * z.ravel()[linear.flat_high]).reshape(levels.size, ps.size)
        expected = np.where(linear.low, z[0], expected)
        expected = np.where(linear.high, z[-1], expected)
        expected[linear.below] = -999
        np.testing.assert_allclose(actual, expected, atol=2e-6, rtol=0)
        spline = Pressure(ps, levels, interpolation="spline").convert(source)
        interior = ~(linear.low | linear.high | linear.below)
        self.assertGreater(np.max(np.abs(actual[interior] - spline[interior])), 1e-4)

    def test_custom_levels_keep_surface_mask_and_edge_clamp(self):
        ps = np.array([900., 1000.], dtype=np.float32)
        levels = np.array([1000., 950., 850.], dtype=np.float32)
        source = log32(SIG.astype(np.float32)[:, None] * ps)
        actual = Pressure(ps, levels, interpolation="linear").convert(source)
        np.testing.assert_array_equal(actual[:2, 0], -999.)
        self.assertTrue(np.isfinite(actual[2, 0]))
        self.assertEqual(actual[0, 1], source[0, 1])
        np.testing.assert_allclose(actual[1:, 1], np.log(levels[1:]), atol=2e-6, rtol=0)
