import unittest
import numpy as np

import support
from python_lbm.config import Dissipation, TimeStep, DRAG_DAYS
from python_lbm.dynamics import Dynamics, State
from python_lbm.integrator import Stepper
from python_lbm.io import basic, forcing
from python_lbm.make_forcing import generate
from python_lbm.run import timestep, trajectory


class ConfiguredRunTests(unittest.TestCase):
    def test_reference_forcing(self):
        fields = generate()
        for key,x in forcing().items():
            np.testing.assert_array_equal(x,fields[key])

    def test_fixed_step_startup(self):
        op = TimeStep(delt=10,intcal=0)
        stepper = Stepper(Dynamics(State.from_gtool(basic())))
        self.assertEqual(timestep(131.59,op),600)
        self.assertEqual(timestep(131.59),900)
        frames = trajectory(stepper,{},1,options=op)
        self.assertEqual([next(frames)[1:3] for _ in range(4)],
                         [(0,150),(0,300),(0,600),(600,600)])

    def test_monitor_keeps_adaptive_schedule(self):
        op = TimeStep()
        stepper = Stepper(Dynamics(State.from_gtool(basic())))
        plain = trajectory(stepper,forcing(),1,options=op)
        watch = trajectory(stepper,forcing(),1,options=op,monitor=True)
        for _ in range(10):
            a,b = next(plain),next(watch)
            self.assertEqual(a[:3],b[:3])
            self.assertTrue(np.isfinite(b[3]))
            if a[3] is not None:
                self.assertEqual(a[3],b[3])

    def test_separate_variable_damping(self):
        d = Dynamics(State.from_gtool(basic()))
        old = Stepper(d)
        changed = Stepper(d,Dissipation(ddragd=(0,)*20))
        np.testing.assert_array_equal(old.rate_z,changed.rate_z)
        np.testing.assert_array_equal(old.rate_t,changed.rate_t)
        delta = np.broadcast_to(np.reciprocal(np.asarray(DRAG_DAYS)*86400.),
                                old.rate_d.shape)
        np.testing.assert_allclose(old.rate_d-changed.rate_d,delta,rtol=1e-14)
