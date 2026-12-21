"""The descriptive names must remain interchangeable with existing scripts."""
import unittest
from python_lbm import forcing_v1, forcing_v2, sigma_forcing, pressure_heating


class PublicForcingNames(unittest.TestCase):
    def test_same_functions_and_types(self):
        for legacy, public in [(forcing_v1, sigma_forcing), (forcing_v2, pressure_heating)]:
            self.assertEqual(set(legacy.__all__), set(public.__all__))
            for name in legacy.__all__:
                self.assertIs(getattr(legacy, name), getattr(public, name))
