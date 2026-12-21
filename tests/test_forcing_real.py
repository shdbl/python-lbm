import os
import shutil
import unittest
from pathlib import Path
import numpy as np

import support
from python_lbm.io import ROOT, forcing, grids, pattern, records
from python_lbm.make_forcing import generate, save, save_matrix
from python_lbm.spectral import gauss64

REF = ROOT / "reference_patterns"
AZMANNUAL = [0., 0., .1, .3, .5, .8, 1., .6, .3, .1] + [0.] * 10
CLASSIC = dict(v=20, d=20, t=20, p=1)


class RealForcingTests(unittest.TestCase):
    def setUp(self):
        # Keep scratch records inside the project so the test also runs under
        # restricted file sandboxes that deny the system temp directory.
        self.tmp = Path(__file__).resolve().parent / f"tmp_forcing_{os.getpid()}"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for path in sorted(self.tmp.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
        self.tmp.rmdir()

    def test_correct_index_default_no_row_wrap(self):
        impulse = np.zeros((64, 128))
        impulse[10, 77] = 2.0
        fields = generate(khpr=5, kvpr=3, vamp=1., real_heat=impulse, s2d=2.)
        t = fields["t"]
        self.assertEqual(t.shape, (20, 64, 128))
        self.assertEqual(np.count_nonzero(t), 20)
        np.testing.assert_array_equal(t[:, 10, 77], np.ones(20, dtype="f4"))
        for key in ("v", "d", "p"):
            self.assertFalse(np.any(fields[key]))
        # Row-end and last-row points must not spill into the next row.
        edge = np.zeros((64, 128))
        edge[5, 127] = 1.0
        edge[63, 127] = 1.0
        out = generate(khpr=5, kvpr=3, vamp=1., real_heat=edge, s2d=1.)["t"]
        self.assertEqual(np.count_nonzero(out), 40)
        np.testing.assert_array_equal(out[:, 5, 127], np.ones(20, dtype="f4"))
        np.testing.assert_array_equal(out[:, 63, 127], np.ones(20, dtype="f4"))
        self.assertFalse(np.any(out[:, 6, 0]))

    def test_kvpr5_vertical_profile(self):
        impulse = np.zeros((64, 128))
        impulse[0, 0] = 1.0
        fields = generate(khpr=5, kvpr=5, azmannual=AZMANNUAL, real_heat=impulse)
        expected = (np.asarray(AZMANNUAL) / 86400).astype("f4")
        for k in range(20):
            self.assertEqual(fields["t"][k, 0, 0], expected[k])
        self.assertEqual(np.count_nonzero(fields["t"]), 8)

    @unittest.skipUnless(REF.is_dir(), "reference real-pattern fixtures not available")
    def test_legacy_fss_matches_archived_frc(self):
        fss = pattern(REF / "real_pattern/fss.grd")
        fields = generate(khpr=5, kvpr=5, azmannual=AZMANNUAL,
                          real_heat=fss, legacy_index=True)
        archived = grids(REF / "forcing/frc.grd", CLASSIC, 1)
        for key in CLASSIC:
            np.testing.assert_array_equal(fields[key], archived[key][0])
        nonzero = np.count_nonzero(fields["t"].reshape(20, -1), axis=1)
        np.testing.assert_array_equal(
            nonzero, [0, 0] + [8129] * 8 + [0] * 10)
        self.assertEqual(np.unravel_index(fields["t"].argmax(), fields["t"].shape), (6, 30, 42))
        self.assertEqual(np.unravel_index(fields["t"].argmin(), fields["t"].shape), (6, 32, 26))
        save(self.tmp / "legacy.grd", fields)
        self.assertEqual((self.tmp / "legacy.grd").read_bytes(),
                         (REF / "forcing/frc.grd").read_bytes())

    @unittest.skipUnless(REF.is_dir(), "reference real-pattern fixtures not available")
    def test_correct_index_geometry(self):
        fss = pattern(REF / "real_pattern/fss.grd")
        fields = generate(khpr=5, kvpr=5, azmannual=AZMANNUAL, real_heat=fss)
        t = fields["t"]
        # Corrected pattern keeps both extrema on their original grid rows/columns.
        self.assertEqual(np.unravel_index(t.argmax(), t.shape)[1:],
                         np.unravel_index(fss.argmax(), fss.shape))
        self.assertEqual(np.unravel_index(t.argmin(), t.shape)[1:],
                         np.unravel_index(fss.argmin(), fss.shape))
        archived = grids(REF / "forcing/frc.grd", CLASSIC, 1)
        legacy = generate(khpr=5, kvpr=5, azmannual=AZMANNUAL,
                          real_heat=fss, legacy_index=True)["t"]
        np.testing.assert_array_equal(t[:, 0], legacy[:, 0])
        self.assertFalse(np.array_equal(t[:, 1], legacy[:, 1]))
        self.assertFalse(np.array_equal(t, archived["t"][0]))

    def test_classic_defaults_unchanged(self):
        fields = generate()
        for key, value in forcing().items():
            np.testing.assert_array_equal(fields[key], value)
        save(self.tmp / "f.grd", fields)
        self.assertEqual((self.tmp / "f.grd").read_bytes(),
                         (ROOT / "input/f.t42.grd").read_bytes())
        save_matrix(self.tmp / "f.mat", fields)
        got = np.frombuffer(list(records(self.tmp / "f.mat"))[0], ">f8")
        want = np.frombuffer(list(records(ROOT / "input/f.t42.mat"))[0], ">f8")
        self.assertLessEqual(np.linalg.norm(got - want) / np.linalg.norm(want), 1e-7)
        self.assertLessEqual(np.abs(got - want).max(), 1e-12)

    def test_khpr2_unchanged(self):
        lat = np.rad2deg(np.arcsin(gauss64()[0][::-1]))[:, None]
        expected = np.broadcast_to(np.abs(lat) <= 30., (64, 128)).astype("f4")
        out = generate(khpr=2, kvpr=3, vamp=1., s2d=1.)["t"][0]
        np.testing.assert_array_equal(out, expected)

    @unittest.skipUnless(REF.is_dir(), "reference real-pattern fixtures not available")
    def test_matrix_layout_and_archived_frc_mat(self):
        fss = pattern(REF / "real_pattern/fss.grd")
        fields = generate(khpr=5, kvpr=5, azmannual=AZMANNUAL,
                          real_heat=fss, legacy_index=True)
        save_matrix(self.tmp / "frc.mat", fields, owall=True)
        packed = list(records(self.tmp / "frc.mat"))
        archived = list(records(REF / "forcing/frc.mat"))
        self.assertEqual(len(packed), 1)
        self.assertEqual(len(archived), 1)
        got = np.frombuffer(packed[0], ">f8")
        want = np.frombuffer(archived[0], ">f8")
        self.assertEqual(got.size, 112728)
        self.assertLessEqual(np.linalg.norm(got - want) / np.linalg.norm(want), 1e-7)
        self.assertLessEqual(np.abs(got - want).max(), 1e-12)
        save_matrix(self.tmp / "frc_split.mat", fields, owall=False)
        split = list(records(self.tmp / "frc_split.mat"))
        self.assertEqual(len(split), 43)
        self.assertEqual([len(x) for x in split],
                         [8 * 61 * 42] + [8 * 61 * 2 * (43 - m) for m in range(1, 43)])
        self.assertEqual(b"".join(split), packed[0])

    @unittest.skipUnless(REF.is_dir(), "reference real-pattern fixtures not available")
    def test_rf_atp_geometry_only(self):
        path = REF / "real_pattern/rf_ATP.t42.grd"
        rf = pattern(path)
        raw = np.frombuffer(list(records(path))[0], ">f8").reshape(64, 128)
        np.testing.assert_array_equal(rf, raw)
        self.assertTrue(np.isfinite(rf).all())
        fields = generate(khpr=5, kvpr=3, vamp=1., real_heat=rf, s2d=1.)
        for level in range(20):
            np.testing.assert_array_equal(fields["t"][level], rf.astype("f4"))
        self.assertFalse(np.array_equal(rf, pattern(REF / "real_pattern/fss.grd")))

    def test_validation_and_explicit_units(self):
        ok = np.zeros((64, 128))
        with self.assertRaises(ValueError):
            generate(khpr=5)
        with self.assertRaises(ValueError):
            generate(khpr=5, real_heat=np.zeros((32, 64)))
        with self.assertRaises(ValueError):
            generate(khpr=5, kvpr=5, real_heat=ok)
        with self.assertRaises(ValueError):
            generate(khpr=5, kvpr=5, real_heat=ok, azmannual=list(range(19)))
        with self.assertRaises(ValueError):
            generate(khpr=5, real_heat=ok, s2d=0)
        with self.assertRaises(ValueError):
            generate(khpr=1, legacy_index=True)
        bad = ok.copy()
        bad[0, 0] = np.nan
        with self.assertRaises(ValueError):
            generate(khpr=5, real_heat=bad)
        one = np.zeros((64, 128))
        one[3, 4] = 1.0
        a = generate(khpr=5, kvpr=3, vamp=1., real_heat=one, s2d=1.)["t"]
        b = generate(khpr=5, kvpr=3, vamp=1., real_heat=one, s2d=2.)["t"]
        np.testing.assert_array_equal(a[:, 3, 4], np.ones(20, dtype="f4"))
        np.testing.assert_allclose(b[:, 3, 4], 0.5)

    def test_ops_zeroes_all_variables_above_surface(self):
        # mkfrcng.f: IF (OPS) KV = 1 applies to every variable, not only
        # surface pressure; v/d/t keep only the K=1 level when OPS is on.
        fields = generate(ovor=True, odiv=True, otmp=True, ops=True,
                          khpr=1, kvpr=1, vamp=1., s2d=1.)
        for key in ("v", "d", "t"):
            self.assertEqual(fields[key].shape, (20, 64, 128))
            self.assertGreater(np.count_nonzero(fields[key][0]), 0)
            self.assertFalse(np.any(fields[key][1:]))
        self.assertGreater(np.count_nonzero(fields["p"]), 0)
        plain = generate(ovor=True, odiv=True, otmp=True, ops=False,
                         khpr=1, kvpr=1, vamp=1., s2d=1.)
        for key in ("v", "d", "t"):
            self.assertTrue(np.all(np.any(plain[key], axis=(1, 2))))


if __name__ == "__main__":
    unittest.main()
