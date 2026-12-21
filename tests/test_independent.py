"""Independent synthetic cases. None uses historic outputs or the heating file."""
import unittest
import numpy as np
from python_lbm.dynamics import State, Dynamics
from python_lbm.integrator import Stepper, DRAG, vertical_diffusion
from python_lbm.run import trajectory
from python_lbm.vertical import SIG


def still():
    zero = np.zeros((20,64,128))
    return State(zero,zero,zero+270.,zero[0]+1000.,zero)


class IndependentTests(unittest.TestCase):
    def test_uniform_heating_column(self):
        # In the n=0 mode horizontal motion vanishes. Only T evolves.
        b = still()
        rate = (1+SIG)/86400
        a = old = np.zeros(20)
        for i,_,dt,_,_,_,w,new,_ in trajectory(Stepper(Dynamics(b)),
                {"t":np.broadcast_to(rate[:,None,None],b.t.shape)},1):
            column = np.linalg.solve(np.eye(20)-dt*vertical_diffusion(),
                                     (old+2*dt*rate)/(1+2*dt*DRAG))
            if i>2:
                old = (old+18*a)/19
            a = column
            self.assertLess(max(abs(x).max() for x in (new.u,new.v,new.p,w)),1e-9)
            self.assertLess(abs(new.t-column[:,None,None]).max(),1e-10)
        self.assertEqual(i,38)

    def test_local_heat_rotation(self):
        # A shifted off-equator source over an isothermal resting state.
        b = still()
        d = Dynamics(b)
        lat = d.op.mu[:,None]
        lon = np.arange(128)*np.pi/64
        heat = np.exp(-((lat-.53)/.19)**2 + 8*(np.cos(lon)-1))[None,:,:]
        heat = heat*np.exp(-((SIG-.6)/.23)**2)[:,None,None]/86400
        def sample(k):
            stepper = Stepper(d)
            for i,_,_,_,_,_,_,new,_ in trajectory(stepper,{"t":np.roll(heat,k,axis=2)},1):
                if i==8:
                    return new
        x,y = sample(0),sample(21)
        self.assertGreater(abs(x.u).max(),.001)
        for a,b in zip(x,y):
            np.testing.assert_allclose(np.roll(a,21,axis=-1),b,rtol=0,atol=1e-10)

