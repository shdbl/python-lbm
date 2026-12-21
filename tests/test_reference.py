import unittest
from pathlib import Path
import numpy as np
from python_lbm.io import ROOT, forcing, records, write_grids, basic
from python_lbm.verify import verify
from support import tempdir


class Reference(unittest.TestCase):
    def test_roundtrip(self):
        f = forcing()
        for k in ("v", "d", "p"):
            self.assertFalse(np.any(f[k]))
        self.assertEqual(np.unravel_index(f["t"].argmax(), f["t"].shape)[0], 8)
        with tempdir() as folder:
            out = Path(folder) / "forcing.grd"
            write_grids(out, {k:v[None] for k,v in f.items()}, dict(v=20,d=20,t=20,p=1), 1)
            self.assertEqual(out.read_bytes(), (ROOT / "input/f.t42.grd").read_bytes())
            with self.assertRaises(FileExistsError):
                write_grids(out, {}, {}, 1)

    def test_corrupt(self):
        with tempdir() as folder:
            path = Path(folder) / "short"
            path.write_bytes(bytes([0,0,0,1,5,0,0,0,2]))
            with self.assertRaises(ValueError):
                list(records(path))

    def test_basic(self):
        self.assertEqual(basic()["GAPS"].shape, (1,64,128))
        self.assertTrue(all(np.isfinite(v).all() for v in basic().values()))

    @unittest.skipUnless((ROOT / "CHECKSUMS.md5").is_file(),
                         "historical checksum manifest not available")
    def test_history(self):
        report = verify()
        self.assertEqual(sum(v["count"] for v in report["fields"].values()), 34652160)
        for v in report["fields"].values():
            self.assertEqual(v["max_abs"], 0)
