import unittest

import numpy as np

from support import tempdir

from python_lbm.calendar import date
from python_lbm.calendar_policy import CalendarPolicy
from python_lbm.gtool import read
from python_lbm.history import History, RMISS
from python_lbm.io import records


POLICY = staticmethod(lambda: CalendarPolicy(auto=True, gregorian=True, ideal=False))


def _headers(path):
    header = next(iter(records(path)))
    return [[header[i:i + 16].decode("ascii").strip()
             for i in range(0, 1024, 16)]]


def _sample(root, spec, fields, field="p"):
    origin = date([2000, 1, 1, 0, 0, 0], POLICY())
    history = History(root, origin, {field: spec})
    history.sample(fields, 3600, 0, 3600, None, final=True)
    return history


class HistoryDiurSelectionOrderTests(unittest.TestCase):
    def test_zonal_mean_is_taken_before_diur_bins(self):
        """XAVR runs before DIURAV; the selected column uses UTC ALON."""
        with tempdir() as root:
            lon = np.arange(128, dtype=float)
            fields = {"p": np.broadcast_to(
                lon[None, None, :], (1, 64, 128)).copy()}
            spec = {"file": "P.grd", "tintv": 1, "tavrg": 0, "tunit": "DAY",
                    "xsel": 0, "diur": 6}
            _sample(root, spec, fields)
            headers = _headers(root / "P.grd")
            values = [row[2] for row in read(root / "P.grd")]
        self.assertEqual(len(values), 1)
        value = values[0]
        self.assertEqual(value.shape, (4, 64, 1))
        self.assertEqual(headers[0][3], "LON=AV")
        self.assertEqual(headers[0][28], "")
        self.assertEqual(headers[0][34], "DIUR04")
        self.assertEqual(headers[0][36], "4")
        # 01:00 UTC at the single selected longitude ALON(1)=0 gives bin 1.
        # A zonal mean of the original 128 longitudes is 63.5 everywhere.
        np.testing.assert_array_equal(value[0], np.full((64, 1), 63.5))
        np.testing.assert_array_equal(value[1:],
                                      np.full((3, 64, 1), RMISS))

    def test_zsel_single_layer_then_diur_expands_levels(self):
        """HISIZE sets KMAXD=1 after ZSEL, then DIURAV expands to DIUR bins."""
        with tempdir() as root:
            levels = np.arange(20, dtype=float)[:, None, None]
            fields = {"u": np.broadcast_to(
                levels, (20, 64, 128)).copy()}
            spec = {"file": "U.grd", "tintv": 1, "tavrg": 0, "tunit": "DAY",
                    "zsel": 1, "diur": 6}
            _sample(root, spec, fields, field="u")
            headers = _headers(root / "U.grd")
            values = [row[2] for row in read(root / "U.grd")]
        self.assertEqual(len(values), 1)
        self.assertEqual(values[0].shape, (4, 64, 128))
        self.assertEqual(headers[0][34], "DIUR04")
        self.assertEqual(headers[0][36], "4")
        # Only the selected layer 0 (data value 0) is present in the bins.
        valid = values[0][values[0] != RMISS]
        self.assertTrue(valid.size)
        np.testing.assert_array_equal(valid, np.zeros(valid.size))


if __name__ == "__main__":
    unittest.main()
