import unittest
import numpy as np

import support
from python_lbm.run import Dynamics, State, Stepper, trajectory, basic, forcing, timestep
from python_lbm.dynamics import continuity
from python_lbm.vertical import DS, SIG, Implicit
from python_lbm.pressure import Pressure,LEVELS
from python_lbm.integrator import vertical_diffusion


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = Dynamics(State.from_gtool(basic()))

    def test_seam(self):
        data = np.zeros((20,64,128))
        data[:,:,0]=129
        np.testing.assert_array_equal(Implicit(data).tbar,2)

    def test_continuity(self):
        div = np.random.default_rng(0).normal(size=(20,4,8))
        out = continuity(div,0.)
        np.testing.assert_array_equal(out.sigma_dot[[0,-1]],0)
        np.testing.assert_allclose(np.diff(out.sigma_dot,axis=0)/DS[:,None,None],
                                   div+out.logp_dot,atol=2e-13)

    def test_pressure(self):
        ps = np.array([1000,900],dtype="f4")
        p = Pressure(ps)
        z = np.log(SIG[:,None]*ps).astype("f4")
        y = p.convert(z)
        self.assertEqual(y[0,1],-999)
        np.testing.assert_allclose(y[2:-1],np.log(np.clip(LEVELS[2:-1,None],SIG[-1]*ps,SIG[0]*ps)),
                                   atol=1e-6,rtol=0)
        np.testing.assert_array_equal(y[-1],z[-1])

    def test_uniform_diffusion(self):
        np.testing.assert_allclose(vertical_diffusion()@np.ones(20),0,atol=1e-18)

    @unittest.skipUnless(support.HAS_ORIGINAL_INPUTS,
                         "regression value requires the original reference basic state")
    def test_steps(self):
        self.assertEqual([timestep(v) for v in (0,54,70,120)], [2400,1800,1200,900])
        tr=trajectory(Stepper(self.model),forcing(),1)
        for i,clock,dt,wind,*_ in tr:
            if i==2:
                self.assertAlmostEqual(wind,0.0183197779711039,places=12)
            if i==6:
                self.assertEqual(clock,7200)
                self.assertAlmostEqual(wind,0.561203379010353,places=11)
                return
        self.fail("missing sixth step")

    def test_no_forcing(self):
        zero=self.model.basic.zero()
        updated,_,w=Stepper(self.model).step(zero,zero,600,startup=True)
        for x in (*updated,w):
            np.testing.assert_array_equal(x,0)
