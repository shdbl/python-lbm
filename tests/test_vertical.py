import unittest
import numpy as np

import support
from python_lbm import vertical as v
from python_lbm.io import ROOT, basic


class VerticalTests(unittest.TestCase):
    @unittest.skipUnless((ROOT / "source/lbm2.t42ml20ctintgr").is_file(),
                         "original reference executable not available")
    def test_executable_levels(self):
        b = (ROOT/"source/lbm2.t42ml20ctintgr").read_bytes()
        self.assertIn(v.HALF.astype("<f8").tobytes(), b)
        self.assertTrue(np.all(v.HALF[:-1] > v.SIG))
        self.assertTrue(np.all(v.SIG > v.HALF[1:]))
        self.assertEqual(v.DS.sum(),1)
        np.testing.assert_allclose(v.SKAPPA,v.KAPPA,atol=2e-14,rtol=0)

    def test_constant_theta(self):
        # Exact discrete hydrostatic integral for a constant potential temperature.
        t = 280*v.SIG**v.KAPPA
        np.testing.assert_allclose(v.height(t,123.),123+v.CP*(280-t)/v.G,atol=5e-11,rtol=0)

    def test_virtual(self):
        t,q = 270.,.005
        dt,dq = 1.3,.002
        self.assertAlmostEqual(v.virtual(t,q,dt,dq),
            (v.virtual(t+dt,q+dq)-v.virtual(t-dt,q-dq))/2,places=12)

    def test_hydrostatic_recurrence(self):
        rng = np.random.default_rng(32)
        x = rng.normal(size=(20,5))+1j*rng.normal(size=(20,5))
        phi = v.geopotential(x)
        np.testing.assert_allclose(np.diff(phi,axis=0),v.CP*(
            v.ALPHA[1:,None]*x[1:]+v.BETA[:-1,None]*x[:-1]),atol=1e-12,rtol=0)

    def test_implicit(self):
        a = v.Implicit(basic()["GAT"])
        div = np.random.default_rng(0).standard_normal(20)
        upper = np.r_[np.cumsum((div*v.DS)[::-1])[::-1],0.]
        flux = v.HALF*upper[0]-upper
        adv = np.diff(np.r_[0.,a.tbarm[1:]*flux[1:-1],0.])-a.tbar*np.diff(flux)
        comp = (v.ALPHA*upper[:-1]+v.BETA*upper[1:])*a.tbar
        expected = (comp-adv)/v.DS
        np.testing.assert_allclose(a.tmtx@div,expected,atol=1e-10,rtol=0)
        np.testing.assert_allclose(a.whmtx@div,v.geopotential(expected),atol=2e-8,rtol=0)
        np.testing.assert_allclose(a.gcmtx@div,v.R*a.tbar*upper[0],rtol=1e-12)
