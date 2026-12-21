import os
import shutil
import struct
import tarfile
import unittest
from pathlib import Path
import numpy as np
from scipy.interpolate import CubicSpline

import support
from python_lbm import make_basic
from python_lbm.data import data_file
from python_lbm.gtool import read as gtool_read
from python_lbm.io import ROOT, basic, grids, records, write_records
from python_lbm.spectral import ScalarT42

REPO = Path(__file__).resolve().parents[1]
SCRATCH = REPO / "scratch"
ORDER = ("GAU", "GAV", "GAT", "GAPS", "GAQ")


def tempdir():
    path = Path(__file__).resolve().parent / f"tmp_basic_{os.getpid()}"
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir()
    return path


def remove(path):
    for item in sorted(path.rglob("*"), reverse=True):
        if item.is_file():
            item.unlink()
    path.rmdir()


def parse_records(data):
    out, pos = [], 0
    while pos < len(data):
        if pos + 4 > len(data):
            raise ValueError("short record marker")
        size = struct.unpack(">I", data[pos:pos + 4])[0]
        if pos + 8 + size > len(data):
            raise ValueError("truncated record")
        if data[pos + 4 + size:pos + 8 + size] != data[pos:pos + 4]:
            raise ValueError("record marker mismatch")
        out.append(data[pos + 4:pos + 4 + size])
        pos += 8 + size
    return out


def archive_basic(tar, member):
    chunks = parse_records(tar.extractfile(member).read())
    fields = {}
    for i, name in enumerate(ORDER):
        header, payload = chunks[2 * i:2 * i + 2]
        if len(header) != 1024 or header[32:48].decode("ascii").strip() != name:
            raise ValueError(name)
        fields[name] = np.frombuffer(payload, ">f4").reshape(
            1 if name == "GAPS" else 20, 64, 128)
    return fields


def metrics(a, b):
    x, y = np.asarray(a, "f8").ravel(), np.asarray(b, "f8").ravel()
    d = x - y
    den = y @ y
    rel = float(np.sqrt(d @ d / den)) if den else float("nan")
    corr = float(np.corrcoef(x, y)[0, 1]) if x.std() and y.std() else float("nan")
    return dict(max_abs=float(np.abs(d).max()), rel_l2=rel,
                corr=corr, candidate_norm=float(np.sqrt(x @ x)),
                reference_norm=float(np.sqrt(den)))


def level_metrics(a, b):
    out = []
    for k in range(a.shape[0]):
        m = metrics(a[k], b[k])
        if m["reference_norm"] == 0:
            m["rel_l2"] = 0.0 if m["candidate_norm"] == 0 else float("inf")
            m["corr"] = 1.0 if m["candidate_norm"] == 0 else float("nan")
        out.append(m)
    return out


def fortran_spline(x, z, xi):
    """Literal ncepsbs.f SPLINE for descending x."""
    n = len(x)
    y2 = np.zeros(n)
    u = np.zeros(n)
    for k in range(1, n - 1):
        sig = (x[k] - x[k - 1]) / (x[k + 1] - x[k - 1])
        p = sig * y2[k - 1] + 2.0
        y2[k] = (sig - 1.0) / p
        u[k] = (6.0 * ((z[k + 1] - z[k]) / (x[k + 1] - x[k])
                        - (z[k] - z[k - 1]) / (x[k] - x[k - 1]))
                / (x[k + 1] - x[k - 1]) - sig * u[k - 1]) / p
    y2[n - 1] = 0.0  # QN = UN = 0 in the Fortran routine
    for k in range(n - 2, -1, -1):
        y2[k] = y2[k] * y2[k + 1] + u[k]
    if xi > x[0]:
        return z[0]
    if xi < x[-1]:
        return z[-1]
    ku = next(k for k in range(n) if x[k] < xi)
    h = x[ku] - x[ku - 1]
    a = (x[ku] - xi) / h
    b = (xi - x[ku - 1]) / h
    return (a * z[ku - 1] + b * z[ku]
            + (a * (a * a - 1) * y2[ku - 1] + b * (b * b - 1) * y2[ku]) * h * h / 6.0)


class BasicHelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        self.addCleanup(lambda: remove(self.tmp) if self.tmp.exists() else None)

    def test_month_window_wraps_across_year(self):
        self.assertEqual(list(make_basic.month_window(12, 3)), [11, 0, 1])
        self.assertEqual(list(make_basic.month_window(11, 4)), [10, 11, 0, 1])
        self.assertEqual(list(make_basic.month_window(1, 12)), list(range(12)))
        self.assertEqual(list(make_basic.month_window(6, 3)), [5, 6, 7])
        for kmo, navg in ((0, 3), (13, 1), (1, 0), (1, 13)):
            with self.assertRaises(ValueError):
                make_basic.month_window(kmo, navg)

    def test_hemisphere_switches_follow_fortran_copy_order(self):
        north = np.arange(64, dtype="f4")[:, None] + np.zeros((64, 128), "f4")
        for onh, osh in ((True, False), (False, True), (True, True)):
            actual = make_basic.mirror_hemisphere(north, onh, osh)
            np.testing.assert_array_equal(actual, actual[::-1])
            keep = slice(0, 32) if onh else slice(32, 64)
            np.testing.assert_array_equal(actual[keep], north[keep])
        np.testing.assert_array_equal(north[:, 0], np.arange(64))

    def test_hemisphere_switches_in_full_basic_state(self):
        ncep = data_file("ncep.clim.y58-97.t42.grd")
        terrain = data_file("grz.t42")
        cases = [
            {"cncep": ncep, "calt": terrain},
            {"cncep": ncep,
             "cncep2": data_file("ncep.clim.y58-97.ps.t42.grd"), "ousez": False},
        ]
        era = SCRATCH / "ERA40.clim.t42.grd"
        if era.is_file():
            cases.append({"cecm": era, "calt": terrain})
        for settings in cases:
            original = make_basic.prepare(**settings, smooth_degree=None)
            for onh, osh in ((True, False), (False, True)):
                with self.subTest(settings=settings, onh=onh, osh=osh):
                    mirrored = make_basic.prepare(**settings, onh=onh, osh=osh,
                                                  smooth_degree=None)
                    for name, value in original.items():
                        expected = make_basic.mirror_hemisphere(value, onh, osh)
                        np.testing.assert_array_equal(mirrored[name], expected)

    def test_layout_orientation_and_float32_accumulation(self):
        ncep = data_file("ncep.clim.y58-97.t42.grd")
        monthly = grids(ncep, make_basic.NCEP, 12)
        self.assertEqual(sum(make_basic.NCEP.values()), 96)
        self.assertEqual(sum(make_basic.ERA40.values()), 116)
        months = make_basic.month_window(11, 4)
        avg = make_basic._average(ncep, make_basic.NCEP, months)
        expected = np.zeros((17, 64, 128), dtype="f4")
        for m in months:  # Fortran order ISSN = 11, 12, 1, 2
            expected += monthly["t"][m, :, ::-1, :] / np.float32(4)
        np.testing.assert_array_equal(avg["t"], expected)
        one = make_basic._average(ncep, make_basic.NCEP, np.array([0]))
        # Row 0 is the northernmost latitude: input row JMAX is reversed.
        np.testing.assert_array_equal(one["t"][0], monthly["t"][0, 0, ::-1, :])
        np.testing.assert_array_equal(one["q"][0], monthly["q"][0, 0, ::-1, :])
        ps = grids(data_file("ncep.clim.y58-97.ps.t42.grd"), {"p": 1}, 12)
        self.assertEqual(ps["p"].shape, (12, 1, 64, 128))

    def test_grid_record_layout_and_bad_files(self):
        ncep = data_file("ncep.clim.y58-97.t42.grd")
        self.assertEqual(ncep.stat().st_size, 12 * 96 * (32768 + 8))
        era = SCRATCH / "ERA40.clim.t42.grd"
        if era.is_file():
            self.assertEqual(era.stat().st_size, 12 * 116 * (32768 + 8))
        with self.assertRaises(ValueError):
            grids(ncep, {"t": 17}, 12)
        plain = self.tmp / "one.grd"
        write_records(plain, [np.zeros((64, 128), ">f4").tobytes()])
        raw = bytearray(plain.read_bytes())
        raw[:4] = b"\0\0\0\0"
        plain.write_bytes(raw)
        with self.assertRaises(ValueError):
            grids(plain, {"p": 1}, 1)
        trunc = self.tmp / "trunc.grd"
        trunc.write_bytes(plain.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            grids(trunc, {"p": 1}, 1)

    def test_missing_value_rejected(self):
        path = self.tmp / "monthly.grd"
        day = np.zeros((64, 128), ">f4")
        bad = day.copy()
        bad[3, 4] = np.float32(-9.999e20)
        chunks = [day.tobytes() for _ in range(12)]
        chunks[1] = bad.tobytes()
        write_records(path, chunks)
        with self.assertRaises(ValueError):
            make_basic._average(path, {"t": 1}, np.array([0, 1]))
        nan = day.copy()
        nan[0, 0] = np.nan
        chunks[1] = nan.tobytes()
        path2 = self.tmp / "monthly2.grd"
        write_records(path2, chunks)
        with self.assertRaises(ValueError):
            make_basic._average(path2, {"t": 1}, np.array([0, 1]))

    def test_z2ps_endpoints_and_float32_formula(self):
        levels = [1000, 500, 100]
        height = np.broadcast_to(np.array([100, 5000, 16000], "f4")[:, None, None],
                                 (3, 2, 2)).copy()
        terrain = np.array([[500, 0], [20000, 250]], dtype="f4")
        out = make_basic.z2ps(height, terrain, levels)
        self.assertEqual(out.shape, (2, 2))
        # (row, col, 0-based lower level, upper level, fallback)
        cases = {(0, 0): 1, (0, 1): 0, (1, 0): 2, (1, 1): 1}
        lv = np.asarray(levels, "f4")
        lp = np.log(lv)
        for (i, j), lower in cases.items():
            ka = np.clip((lower + 1), 2, 3)  # 1-based first-above level
            al = lp[ka - 2]
            bl = lp[ka - 1] - al
            lo, hi = height[ka - 2, i, j], height[ka - 1, i, j]
            expected = np.exp(al + bl * (terrain[i, j] - lo) / (hi - lo))
            self.assertEqual(out[i, j], np.float32(expected))

    def test_scipy_natural_spline_matches_fortran_spline(self):
        rng = np.random.default_rng(7)
        x = np.log(np.array(make_basic.NCEP_LEVELS, float))  # descending
        z = rng.normal(size=(17, 5))
        xi = np.log(rng.uniform(15.0, 900.0, size=12))
        spline = CubicSpline(x[::-1], z[::-1], axis=0, bc_type="natural")
        got = spline(xi)
        want = np.array([[fortran_spline(x, z[:, j], v) for j in range(5)] for v in xi])
        self.assertLessEqual(np.abs(got - want).max(), 1e-12)

    def test_p2s_endpoint_clamp_and_q_zero_padding(self):
        field = np.broadcast_to((np.arange(17, dtype="f4") + 1)[:, None, None],
                                (17, 2, 2)).copy()
        ps = np.array([[2000.0, 5.0], [1000.0, 500.0]], "f4")
        out = make_basic.p2s(field, ps)
        self.assertEqual(out.shape, (20, 2, 2))
        # ps*sigma(1) > 1000 hPa -> bottom pressure-level value.
        self.assertEqual(out[0, 0, 0], field[0, 0, 0])
        # ps*sigma(1) < 10 hPa -> top pressure-level value for every sigma layer.
        self.assertEqual(out[0, 0, 1], field[-1, 0, 1])
        np.testing.assert_array_equal(out[:, 0, 1], field[-1, 0, 1])
        # Eight NCEP Q levels occupy 1000..300 hPa; 250..10 hPa are zero padded.
        q8 = np.zeros((8, 2, 2), "f4")
        q8[0] = 1.0
        padded = np.pad(q8, ((0, 9), (0, 0), (0, 0)))
        p_full = make_basic.p2s(q8, ps)
        p_pad = make_basic.p2s(padded, ps)
        np.testing.assert_array_equal(p_full, p_pad)
        self.assertGreater(p_full[0, 0, 0], 0.9)
        self.assertEqual(p_full[-1, 0, 1], 0.0)

    def test_slp_branches(self):
        ts = np.array([285.0, 310.0, 230.0, 270.0], "f4")
        qs = np.array([0.0, 0.02, 0.0, 0.005], "f4")
        slp = np.array([1000.0, 1010.0, 990.0, 1005.0], "f4")
        zs = np.array([2000.0, 100.0, 50.0, 10.0], "f4")
        got = make_basic.slp_to_ps(ts, qs, slp, zs)
        expected = []
        for t, q, s, z in zip(ts.astype(float), qs.astype(float),
                              slp.astype(float), zs.astype(float)):
            eps = 1.0 / make_basic.EPSV - 1.0
            lapse = make_basic.TLAPSX
            tvs = t * (1.0 + eps * q) * (
                1.0 + lapse * make_basic.RAIR / make_basic.GRAV
                * (1.0 / make_basic.SIG20[0] - 1.0))
            tv0 = tvs + z * lapse
            if tv0 > 290.5 and tvs <= 290.5:
                lapse = (290.5 - tvs) / z
            elif tv0 > 290.5 and tvs > 290.5:
                lapse = 0.0
                tvs = 0.5 * (290.5 + tvs)
            elif tvs < 255.0:
                tvs = 0.5 * (255.0 + tvs)
            tvx = lapse * z / tvs
            tvx = 1.0 - tvx / 2.0 + tvx * tvx / 3.0
            tvx = np.exp(make_basic.GRAV * z / (make_basic.RAIR * tvs) * tvx)
            expected.append(np.float32(s / np.float32(tvx)))
        np.testing.assert_array_equal(got, np.array(expected, "f4"))

    def test_specsm_only_filters_first_3d_level(self):
        rng = np.random.default_rng(11)
        x = rng.normal(size=(64, 128))
        s42 = make_basic.smooth(x, 42)
        power = np.abs(np.fft.rfft(s42, axis=-1)) ** 2
        self.assertLess(power[..., 43:].sum() / power.sum(), 1e-12)
        s21 = make_basic.smooth(x, 21)
        op = ScalarT42()
        analysed = op.analysis(s21)
        top = max(np.abs(modes).max() for modes in analysed)
        for m, modes in enumerate(analysed):
            first_forbidden = max(0, 22 - m)
            high = np.abs(modes[..., first_forbidden:]).max(initial=0.0)
            self.assertLess(high, 1e-6 * top)
        pure = np.cos(2 * np.pi * 50 * np.arange(128) / 128)[None, :] * np.ones((64, 1))
        self.assertLess(np.abs(make_basic.smooth(pure, 42)).max(), 1e-12)
        np.testing.assert_array_equal(make_basic.smooth(pure, None), pure.astype("f4"))
        y = rng.normal(size=(20, 64, 128)).astype("f4")
        z = make_basic.specsm(y, 42)
        np.testing.assert_array_equal(z[0], make_basic.smooth(y[0].astype("f4"), 42))
        np.testing.assert_array_equal(z[1:], y[1:])
        np.testing.assert_array_equal(make_basic.specsm(y[0].astype("f4"), 42),
                                      make_basic.smooth(y[0].astype("f4"), 42))
        for bad in (0, 43, True, 1.5):
            with self.assertRaises(ValueError):
                make_basic.smooth(x, bad)

    def test_save_gtool_and_grads_roundtrip(self):
        rng = np.random.default_rng(5)
        fields = {name: rng.normal(size=(1 if name == "GAPS" else 20, 64, 128)).astype("f4")
                  for name in ORDER}
        gt3, grd = self.tmp / "bs.gt3", self.tmp / "bs.grd"
        make_basic.save(fields, cbs0=gt3, cbs=grd)
        self.assertEqual(gt3.stat().st_size, 2659408)
        self.assertEqual(grd.stat().st_size, 81 * (32768 + 8))
        chunks = list(records(gt3))
        self.assertEqual(len(chunks), 10)
        self.assertEqual([len(x) for x in chunks],
                         [1024, 655360, 1024, 655360, 1024, 655360, 1024, 32768, 1024, 655360])
        for i, name in enumerate(ORDER):
            header = chunks[2 * i]
            self.assertEqual(header[16:32], b"Python climatol.")
            self.assertEqual(header[32:48].decode("ascii").strip(), name)
            labels = (b"GLON128", b"GGLA64", b"CSIG20") if name != "GAPS" else (
                b"GLON128", b"GGLA64", b"SFC1")
            for label in labels:
                self.assertIn(label, header)
            np.testing.assert_array_equal(
                np.frombuffer(chunks[2 * i + 1], ">f4").reshape(fields[name].shape),
                fields[name])
        got = basic(gt3)
        for name in ORDER:
            np.testing.assert_array_equal(got[name], fields[name])
        stream = list(gtool_read(gt3))
        self.assertEqual([item[0] for item in stream], list(ORDER))
        for (_, _, value), name in zip(stream, ORDER):
            np.testing.assert_array_equal(value, fields[name])
        grads = grids(grd, dict(u=20, v=20, t=20, p=1, q=20), 1)
        for key, name in zip(("u", "v", "t", "p", "q"), ORDER):
            np.testing.assert_array_equal(grads[key][0], fields[name])

    def test_prepare_validation(self):
        with self.assertRaises(ValueError):
            make_basic.prepare()
        with self.assertRaises(ValueError):
            make_basic.prepare(cncep="a", cecm="b")
        with self.assertRaises(ValueError):
            make_basic.prepare(cncep="a", calt=None)
        with self.assertRaises(ValueError):
            make_basic.prepare(cncep="a", calt="c", ousez=False)
        with self.assertRaises(ValueError):
            make_basic.prepare(cecm="b", cncep2="p", calt="c")
        with self.assertRaises(ValueError):
            make_basic.prepare(cncep="a", calt="c", smooth_degree=43)


@unittest.skipUnless((ROOT / "source/ln_solver2.3.tar.gz").is_file()
                     and (SCRATCH / "ERA40.clim.t42.grd").is_file(),
                     "original reference archive and ERA40 fixture not available")
class BasicRealDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempdir()
        cls.ncep = make_basic.prepare(
            cncep=data_file("ncep.clim.y58-97.t42.grd"),
            calt=data_file("grz.t42"), kmo=12, navg=3,
            intermediates=cls.tmp / "ncep.npz")
        cls.ncep_ps = make_basic.prepare(
            cncep=data_file("ncep.clim.y58-97.t42.grd"),
            cncep2=data_file("ncep.clim.y58-97.ps.t42.grd"),
            calt=data_file("grz.t42"), kmo=12, navg=3, ousez=False)
        cls.era = make_basic.prepare(
            cecm=SCRATCH / "ERA40.clim.t42.grd",
            calt=data_file("grz.t42"), kmo=12, navg=3,
            intermediates=cls.tmp / "era.npz")
        cls.saved = basic(ROOT / "input/ncepwin.t42l20")
        with tarfile.open(ROOT / "source/ln_solver2.3.tar.gz") as tar:
            cls.archive_ncep = archive_basic(tar, "ln_solver/bs/gt3/ncepwin.t42l20")
            cls.archive_era = archive_basic(tar, "ln_solver/bs/gt3/erawin.t42l20")

    @classmethod
    def tearDownClass(cls):
        remove(cls.tmp)

    def test_ncep_rebuild_matches_saved_and_archived(self):
        for name in ORDER:
            for ref in (self.saved, self.archive_ncep):
                m = metrics(self.ncep[name], ref[name])
                self.assertLessEqual(m["rel_l2"], 1e-6, (name, m))
                self.assertLessEqual(m["max_abs"], 5e-4, (name, m))
                self.assertGreater(m["corr"], 0.999999, (name, m))
                for level in level_metrics(self.ncep[name], ref[name]):
                    self.assertLessEqual(level["rel_l2"], 1e-5, (name, level))
        # input/ncepwin.t42l20 and the archived Fortran state differ only by ULPs.
        for name in ORDER:
            m = metrics(self.saved[name], self.archive_ncep[name])
            self.assertLessEqual(m["max_abs"], 1e-3, (name, m))

    def test_era_slp_chain_and_archived_limits(self):
        # erawin.t42l20 agrees at the smoothed bottom level and in Ps; upper
        # levels still differ from the ecmsbs.f chain (archive vintage/unknown
        # generator, ctl comment cites era.p2s.f). Do not tune to it.
        for name, limit, corr in (("GAU", 0.03, 0.999), ("GAV", 0.08, 0.997),
                                  ("GAT", 1e-3, 0.99999), ("GAPS", 1e-6, 0.999999)):
            m = metrics(self.era[name], self.archive_era[name])
            self.assertLessEqual(m["rel_l2"], limit, (name, m))
            self.assertGreater(m["corr"], corr, (name, m))
        for name in ("GAU", "GAV", "GAT"):
            bottom = level_metrics(self.era[name], self.archive_era[name])[0]
            self.assertLessEqual(bottom["rel_l2"], 1e-5, (name, bottom))
        self.assertEqual(np.abs(self.archive_era["GAQ"]).max(), 0.0)
        self.assertTrue(np.isfinite(self.era["GAQ"]).all())
        self.assertGreater(np.abs(self.era["GAQ"]).max(), 0.0)

    def test_housez_false_uses_start_month_ps_record(self):
        raw = grids(data_file("ncep.clim.y58-97.ps.t42.grd"), {"p": 1}, 12)["p"]
        expected = make_basic.smooth(raw[11, 0, ::-1, :], 42)
        np.testing.assert_array_equal(self.ncep_ps["GAPS"][0], expected)
        self.assertFalse(np.array_equal(self.ncep_ps["GAPS"], self.ncep["GAPS"]))
        self.assertEqual(self.ncep_ps["GAPS"].shape, (1, 64, 128))
        self.assertEqual(self.ncep_ps["GAU"].shape, (20, 64, 128))

    def test_intermediate_fields(self):
        with np.load(self.tmp / "ncep.npz", allow_pickle=False) as data:
            self.assertEqual(data["smooth_degree"], 42)
            np.testing.assert_array_equal(data["months"], [11, 0, 1])
            for key in ("u", "v", "t", "q", "z"):
                self.assertEqual(data["avg_" + key].shape,
                                 (make_basic.NCEP[key], 64, 128))
            np.testing.assert_array_equal(data["ps"], self.ncep["GAPS"][0])
            np.testing.assert_array_equal(data["sigma_GAU_raw"][1:],
                                          self.ncep["GAU"][1:])
            np.testing.assert_array_equal(
                self.ncep["GAU"][0],
                make_basic.smooth(data["sigma_GAU_raw"][0], 42))
        with np.load(self.tmp / "era.npz", allow_pickle=False) as data:
            np.testing.assert_array_equal(data["months"], [11, 0, 1])
            np.testing.assert_array_equal(data["ps"], self.era["GAPS"][0])
            for key in ("ps_z", "ps_first", "ps_slp", "ts", "qs"):
                self.assertTrue(np.isfinite(data[key]).all(), key)
            self.assertFalse(np.array_equal(data["ps_first"], data["ps_slp"]))
            self.assertFalse(np.array_equal(data["ps_slp"], data["ps"]))
            self.assertEqual(data["avg_slp"].shape, (1, 64, 128))
            self.assertEqual(data["ts"].shape, (64, 128))

if __name__ == "__main__":
    unittest.main()
