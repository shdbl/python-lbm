import unittest
from pathlib import Path
import numpy as np

import support
from python_lbm.io import ROOT, forcing, records
from python_lbm.spectral import ScalarT42, pack_heating
from python_lbm.restart import restart


class Spectral(unittest.TestCase):
    def test_odd(self):
        s = ScalarT42()
        x = np.broadcast_to(s.mu[:,None], (64,128))
        c = s.analysis(x)
        self.assertAlmostEqual(c[0][1].real, 1/np.sqrt(3), places=13)
        np.testing.assert_allclose(s.synthesis(c),x,atol=1e-12,rtol=0)

    def test_all_modes(self):
        s = ScalarT42()
        rng = np.random.default_rng(42)
        c = [rng.normal(size=43-m)+1j*rng.normal(size=43-m) for m in range(43)]
        c[0] = c[0].real
        recovered = s.analysis(s.synthesis(c))
        for a,b in zip(c,recovered):
            np.testing.assert_allclose(a,b,atol=1e-11,rtol=0)

    def test_legacy_matrix(self):
        raw, = records(ROOT / "input/f.t42.mat")
        ref = np.frombuffer(raw,">f8")
        computed = pack_heating(ScalarT42().analysis(forcing()["t"]))
        self.assertEqual(computed.size,112728)
        self.assertLess(np.linalg.norm(computed-ref)/np.linalg.norm(ref), 1e-7)

    def test_restart(self):
        path = Path(__file__).resolve().parents[1]/"scratch/Restart.amat"
        if not path.exists():
            self.skipTest("run tools/cache_restart.py first")
        fields = restart(path)
        self.assertEqual(len(fields),10)
        for t,u,x in fields.values():
            self.assertEqual(t,"00000201 000000")
            self.assertTrue(np.isfinite(x).all())
            self.assertEqual(x.dtype.str,">f8")
