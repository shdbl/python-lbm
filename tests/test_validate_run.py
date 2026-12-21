"""Historical wind checks are selected by archival step numbers."""
import unittest
import numpy as np
from python_lbm.validate_run import _historical_step_checks


class HistoricalMonitorTests(unittest.TestCase):
    def test_dense_and_sparse_monitors_match_same_checks(self):
        log = """STEP= 1 TIME=0000/01/01-00:00:00
        MAX.EDDY-WIND : 0.0
        STEP= 2 TIME=0000/01/01-00:10:00
        STEP= 3 TIME=0000/01/01-00:20:00
        MAX.EDDY-WIND : 2.5"""
        dense = np.array([[1,0,600,0],[2,600,600,1.2],[3,1200,600,2.5]])
        sparse = dense.copy()
        sparse[1,3] = np.nan
        for steps in (dense,sparse):
            times,winds,checks = _historical_step_checks(log,steps)
            np.testing.assert_array_equal(times,[0,600,1200])
            np.testing.assert_array_equal(winds,checks)
        sparse[2,3] = np.nan
        with self.assertRaisesRegex(ValueError,"time-step history diverged"):
            _historical_step_checks(log,sparse)
