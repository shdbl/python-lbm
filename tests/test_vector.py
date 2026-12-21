import unittest
from pathlib import Path
import numpy as np
from python_lbm.vector import VectorT42, RADIUS
from python_lbm.restart import restart


class WindTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = VectorT42()

    def test_gradient(self):
        # The Cartesian x coordinate on a sphere in metres.
        lon = 2*np.pi*np.arange(128)/128
        field = RADIUS*self.s.coslat[:,None]*np.cos(lon)
        east,north = self.s.gradient(self.s.analysis(field))
        np.testing.assert_allclose(east, np.broadcast_to(-np.sin(lon),field.shape),
                                   atol=1e-11,rtol=0)
        np.testing.assert_allclose(north,-self.s.mu[:,None]*np.cos(lon),atol=1e-11,rtol=0)

    def test_solid_rotation_and_meridional_flow(self):
        cos = np.broadcast_to(self.s.coslat[:,None],(64,128))
        mu = np.broadcast_to(self.s.mu[:,None],cos.shape)
        z,d = self.s.analyze_wind(12*cos,5*cos)
        np.testing.assert_allclose(self.s.synthesis(z)*RADIUS,24*mu,atol=1e-10,rtol=0)
        np.testing.assert_allclose(self.s.synthesis(d)*RADIUS,-10*mu,atol=1e-10,rtol=0)
        u,v = self.s.wind(z,d)
        np.testing.assert_allclose(u,12*cos,atol=1e-11,rtol=0)
        np.testing.assert_allclose(v,5*cos,atol=1e-11,rtol=0)

    def test_all_wavenumbers(self):
        rng = np.random.default_rng(42)
        def generate():
            c = [rng.normal(size=43-m)+1j*rng.normal(size=43-m) for m in range(43)]
            c[0] = c[0].real
            c[0][0] = 0
            return c
        expected = generate(),generate()
        actual = self.s.analyze_wind(*self.s.wind(*expected))
        for x,y in zip(expected,actual):
            np.testing.assert_allclose(np.concatenate(y),np.concatenate(x),rtol=0,atol=1e-11)

    def test_constant_nullspace(self):
        c = [np.zeros(43-m) for m in range(43)]
        c[0][0] = 1
        for inv in (True,False):
            self.assertFalse(np.any(np.concatenate(self.s.laplacian(c,inv))))

    def test_wk_restart(self):
        path = Path(__file__).resolve().parents[1]/"scratch/Restart.amat"
        if not path.exists():
            self.skipTest("run tools/cache_restart.py first")
        state = restart(path)
        for slot in ("GA","GB"):
            uv = [state[slot+k][2] for k in "UV"]
            for x,y in zip(uv,self.s.wind(*self.s.analyze_wind(*uv))):
                np.testing.assert_allclose(x,y,rtol=0,atol=1e-10)
