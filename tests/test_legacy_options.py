import unittest
from pathlib import Path
import numpy as np
from support import tempdir

from python_lbm import calendar
from python_lbm.calendar_policy import CalendarPolicy
from python_lbm.external import export
from python_lbm.gtool import read, write_checkpoint
from python_lbm.history import History
from python_lbm.io import records, write_records, grids
from python_lbm.redistribute import redistribute
from python_lbm.dynamics import State


class LegacyOptions(unittest.TestCase):
    @staticmethod
    def _meta(path):
        headers = []
        for chunk in records(path):
            if len(chunk) == 1024:
                headers.append([chunk[i:i+16].decode("ascii").strip()
                                for i in range(0, 1024, 16)])
        return headers

    def test_history_fact_and_dfmt_precision(self):
        with tempdir() as folder:
            root = Path(folder)
            origin = calendar.date([0, 1, 1, 0, 0, 0])
            hist = History(root, origin, {"p": {
                "file": "PS", "tintv": 12, "tavrg": 6, "tunit": "HOUR",
                "fact": 2.5, "dfmt": "UR8"}}, None)
            for h in range(12):
                hist.sample({"p": np.full((64, 128), h)}, h*3600,
                            max(0, h-1)*3600, (h+1)*3600, None)
            raw = next(iter(records(root / "PS")))
            meta = [raw[i:i+16].decode("ascii").strip()
                    for i in range(0, 1024, 16)]
            self.assertEqual(meta[37], "UR8")
            (_, _, value), = read(root / "PS")
            np.testing.assert_array_equal(value, 20)
            snap = History(root, origin, {"p": {
                "file": "PS0", "tintv": 1, "tavrg": 0, "tunit": "HOUR",
                "fact": -0.5}}, None)
            snap.sample({"p": np.full((64, 128), 8)}, 3600, 0, 3600, None)
            (_, _, value), = read(root / "PS0")
            np.testing.assert_array_equal(value, -4)

    def test_history_square_before_average_and_snapshot(self):
        with tempdir() as folder:
            root = Path(folder)
            origin = calendar.date([0, 1, 1, 0, 0, 0])
            hist = History(root, origin, {"p": {
                "file": "PS", "tintv": 2, "tavrg": 2, "tunit": "HOUR",
                "square": True, "fact": 2.0}}, None)
            hist.sample({"p": np.full((64, 128), 2.0)}, 1800, 0, 3600, None)
            hist.sample({"p": np.full((64, 128), 3.0)}, 3600, 1800, 5400, None)
            hist.sample({"p": np.full((64, 128), 0.0)}, 5400, 5400, 7200, None)
            (_, _, value), = read(root / "PS")
            # mean of squares (4 + 9)/2 = 6.5, then FACT=2 -> 13.
            np.testing.assert_array_equal(value, 13)
            snap = History(root, origin, {"p": {
                "file": "PS0", "tintv": 1, "tavrg": 0, "tunit": "HOUR",
                "square": True}}, None)
            snap.sample({"p": np.full((64, 128), 4.0)}, 3600, 0, 3600, None)
            (_, _, value), = read(root / "PS0")
            np.testing.assert_array_equal(value, 16)

    def test_history_psmlt_scales_3d_and_p(self):
        with tempdir() as folder:
            root = Path(folder)
            origin = calendar.date([0, 1, 1, 0, 0, 0])
            hist = History(root, origin, {
                "u": {"file": "U", "square": True, "fact": 0.5, "psmlt": True},
                "p": {"file": "PS", "psmlt": True},
            }, {"tintv": 1, "tavrg": 0, "tunit": "HOUR"})
            hist.sample({"u": np.ones((20, 64, 128)),
                         "p": np.full((1, 64, 128), 2.0)},
                        3600, 0, 3600, None)
            (_, _, u), = read(root / "U")
            (_, _, p), = read(root / "PS")
            # U: 1 * Ps(2), squared -> 4, * fact 0.5 -> 2.
            # PS: the single-layer p field is also multiplied by Ps -> 2*2 = 4
            # (original OPSMLT applies PSMLT to p too; t32 confirmed p^2).
            np.testing.assert_array_equal(u, 2)
            np.testing.assert_array_equal(p, 4)

    def test_history_constructor_rejects_defaults_square(self):
        with tempdir() as folder:
            origin = calendar.date([0, 1, 1, 0, 0, 0])
            for value in (True, False):
                with self.subTest(value=value), self.assertRaisesRegex(
                        ValueError, "SQUARE is NMHIST-only"):
                    History(Path(folder), origin, {"u": {"file": "U"}},
                            {"square": value})

    def test_history_six_of_twelve_hours_and_external_export(self):
        with tempdir() as folder:
            root = Path(folder)
            origin = calendar.date([0,1,31,0,0,0])
            hist = History(root,origin,{"p":{"file":"PS"}},
                           {"tintv":12,"tavrg":6,"tunit":"HOUR"})
            for h in range(12):
                field = {"p":np.full((64,128),h)}
                hist.sample(field,h*3600,max(0,h-1)*3600,(h+1)*3600,None)
            (key,when,value), = read(root/"PS")
            self.assertEqual(key,"PS")
            self.assertEqual((when.hour,when.minute),(8,30))
            np.testing.assert_array_equal(value,8)
            count = export(root,{"p":root/"PS"},opl=False,fact={"p":2})
            self.assertEqual(count,1)
            np.testing.assert_array_equal(grids(root/"result.grd",{"p":1},1)["p"],16)

    def test_calendar_and_gtool_checkpoint_modes(self):
        self.assertEqual(calendar.stamp(calendar.date([0,1,32,12,0,0])),"00000201 120000")
        origin = calendar.date([0,1,1,0,0,0])
        start = np.zeros((20,64,128))
        state = State(start,start,start,start[0],start)
        with tempdir() as folder:
            dest = Path(folder)/"Restart.amat"
            for hours in (24,48):
                write_checkpoint(dest,state,state,calendar.add(origin,hours*3600),origin)
            self.assertEqual(sum(1 for _ in read(dest)),20)
            write_checkpoint(dest,state,state,calendar.add(origin,72*3600),origin,overwrite=True)
            self.assertEqual(sum(1 for _ in read(dest)),10)

    def test_z_diagnostics_exclude_terrain_like_ddiag(self):
        with tempdir() as folder:
            root = Path(folder)
            origin = calendar.date([0,1,1,0,0,0])
            hist = History(root,origin,{"z":{"file":"z"}},{"tintv":1,"tavrg":1,"tunit":"DAY"})
            terrain = np.full((64,128),500.0)
            z_pert = np.ones((20,64,128))*12.5
            hist.sample({"z":z_pert},86400,0,86400,terrain,final=True)
            (key,when,value), = read(root/"z")
            self.assertEqual(key,"Z")
            np.testing.assert_allclose(value,12.5)

    def test_redistribution_by_wave(self):
        with tempdir() as folder:
            root = Path(folder)
            for key in "vdtp":
                (root/f"MAT_{key}1").mkdir()
                for m in (0,1):
                    n = m+1
                    write_records(root/f"MAT_{key}1"/f"AMATRIX{m}",
                                  [np.ones(4*n,dtype=">f8").tobytes()]*n)
            out=root/"all.mat"
            redistribute(cdr=root,cfo=out,nmax=1,kmax=1)
            recs=list(records(out))
            self.assertEqual(len(recs),12)
            np.testing.assert_array_equal(np.frombuffer(recs[0],">f8"),-1e7)
            np.testing.assert_array_equal(np.frombuffer(recs[2],">f8"),-1000)

    def test_history_defaults_inheritance_override_and_field_isolation(self):
        with tempdir() as folder:
            root = Path(folder)
            origin = calendar.date([0, 1, 31, 0, 0, 0])
            hist = History(root, origin, {
                "p": {"file": "P"},
                "u": {"file": "U", "fact": 3.0, "dfmt": "UR4"},
                "t": {"file": "T", "tunit": "HOUR"},
            }, {"tintv": 1, "tavrg": 0, "tunit": "HOUR",
                "fact": 2.0, "dfmt": "UR8"})
            self.assertEqual(hist.spec["p"].fact, 2.0)
            self.assertEqual(hist.spec["p"].dfmt, "UR8")
            self.assertEqual(hist.spec["u"].fact, 3.0)
            self.assertEqual(hist.spec["u"].dfmt, "UR4")
            self.assertEqual(hist.spec["t"].fact, 2.0)
            self.assertEqual(hist.spec["t"].dfmt, "UR8")
            for hh in range(1, 4):
                hist.sample({
                    "p": np.full((64, 128), 8.0 + hh),
                    "u": np.full((20, 64, 128), 8.0 + hh),
                    "t": np.full((20, 64, 128), 8.0 + hh),
                }, hh*3600, (hh-1)*3600, hh*3600, None)
            expected = {
                "p": ("P", "UR8", 65536, ">f8", [18.0, 20.0, 22.0]),
                "u": ("U", "UR4", 655360, ">f4", [27.0, 30.0, 33.0]),
                "t": ("T", "UR8", 1310720, ">f8", [18.0, 20.0, 22.0]),
            }
            for field, (name, precision, data_size, dtype, values) in expected.items():
                with self.subTest(field=field):
                    path = root / name
                    headers = self._meta(path)
                    self.assertEqual([h[37] for h in headers], [precision] * 3)
                    self.assertEqual([h[27] for h in headers], ["1", "1", "1"])
                    chunks = list(records(path))
                    sizes = [len(c) for c in chunks if len(c) != 1024]
                    self.assertEqual(sizes, [data_size] * 3)
                    rows = list(read(path))
                    self.assertEqual([float(v.flat[0]) for _, _, v in rows], values)
                    self.assertEqual(str(rows[0][2].dtype), dtype)

    def test_history_default_ur4_fact_one_bytes_and_explicit_ur8(self):
        with tempdir() as folder:
            root = Path(folder)
            origin = calendar.date([0, 1, 1, 0, 0, 0])
            value = np.full((64, 128), 1.234567890123)
            default = History(root, origin, {
                "p": {"file": "P", "tintv": 1, "tavrg": 0, "tunit": "HOUR"}}, None)
            default.sample({"p": value}, 3600, 0, 3600, None)
            explicit = History(root, origin, {
                "p": {"file": "P-explicit", "tintv": 1, "tavrg": 0,
                      "tunit": "HOUR", "fact": 1.0}}, None)
            explicit.sample({"p": value}, 3600, 0, 3600, None)
            self.assertEqual((root / "P").read_bytes(),
                             (root / "P-explicit").read_bytes())

            headers = self._meta(root / "P")
            self.assertEqual(headers[0][37], "UR4")
            self.assertEqual(headers[0][27], "1")
            chunks = list(records(root / "P"))
            self.assertEqual([len(c) for c in chunks if len(c) != 1024], [32768])
            rows = list(read(root / "P"))
            self.assertEqual(str(rows[0][2].dtype), ">f4")
            self.assertEqual(float(rows[0][2].flat[0]),
                             float(np.float32(1.234567890123)))

            wide = History(root, origin, {
                "p": {"file": "P8", "tintv": 1, "tavrg": 0, "tunit": "HOUR",
                      "dfmt": "UR8"}})
            wide.sample({"p": value}, 3600, 0, 3600, None)
            headers = self._meta(root / "P8")
            self.assertEqual(headers[0][37], "UR8")
            chunks = list(records(root / "P8"))
            self.assertEqual([len(c) for c in chunks if len(c) != 1024], [65536])
            rows = list(read(root / "P8"))
            self.assertEqual(str(rows[0][2].dtype), ">f8")
            self.assertEqual(float(rows[0][2].flat[0]), 1.234567890123)

    def test_history_negative_tavrg_snapshot_head28_and_fact(self):
        with tempdir() as folder:
            root = Path(folder)
            origin = calendar.date([0, 1, 31, 0, 0, 0])
            cases = [
                ("avg", 2, 2.5, [3.75, 8.75], ["2", "2"]),
                ("neg", -2, 2.5, [7.5, 17.5], ["2", "2"]),
                ("snap", 0, 2.5, [5.0, 10.0], ["1", "1"]),
            ]
            for label, tavrg, fact, values, heads in cases:
                with self.subTest(label=label):
                    hist = History(root, origin, {"p": {
                        "file": label, "tintv": 2, "tavrg": tavrg,
                        "tunit": "HOUR", "fact": fact}})
                    for hh in range(1, 5):
                        hist.sample({"p": np.full((64, 128), float(hh))},
                                    hh*3600, (hh-1)*3600, hh*3600, None)
                    headers = self._meta(root / label)
                    self.assertEqual([h[27] for h in headers], heads)
                    rows = list(read(root / label))
                    self.assertEqual([float(v.flat[0]) for _, _, v in rows], values)

    def test_history_t26_like_head28_patterns_policy_and_legacy(self):
        for policy in (CalendarPolicy(auto=True, gregorian=True, ideal=False),
                       None):
            with self.subTest(policy=policy), tempdir() as folder:
                root = Path(folder)
                origin = calendar.date([2000, 1, 1, 0, 0, 0], policy)
                hist = History(root, origin, {
                    "p": {"file": "P", "tintv": 12, "tavrg": 6,
                          "tunit": "HOUR", "fact": 1.0, "dfmt": "UR8"},
                    "u": {"file": "U", "tintv": 12, "tavrg": -6,
                          "tunit": "HOUR", "fact": 1.0, "dfmt": "UR8"},
                    "t": {"file": "T", "tintv": 12, "tavrg": 0,
                          "tunit": "HOUR", "fact": 1.0, "dfmt": "UR8"},
                })
                fields = {
                    "p": np.zeros((64, 128)),
                    "u": np.zeros((20, 64, 128)),
                    "t": np.zeros((20, 64, 128)),
                }
                last = 0
                for step in range(72):
                    clock = step * 2400
                    next_clock = clock + 2400
                    hist.sample(fields, clock, last, next_clock, None,
                                final=next_clock == 172800)
                    last = clock
                for name, expected_count in (("P", 4), ("U", 4), ("T", 4)):
                    headers = self._meta(root / name)
                    self.assertEqual(len(headers), expected_count)
                self.assertEqual([h[27] for h in self._meta(root / "P")],
                                 ["7", "7", "7", "7"])
                self.assertEqual([h[27] for h in self._meta(root / "U")],
                                 ["7", "7", "7", "7"])
                self.assertEqual([h[27] for h in self._meta(root / "T")],
                                 ["1", "1", "1", "1"])
                if policy is not None:
                    self.assertEqual(
                        [h[26] for h in self._meta(root / "P")],
                        ["20000101 084000", "20000101 204000",
                         "20000102 084000", "20000102 204000"])
                    self.assertEqual(
                        [h[26] for h in self._meta(root / "U")],
                        ["20000101 120000", "20000102 000000",
                         "20000102 120000", "20000103 000000"])
                    self.assertEqual(
                        [h[26] for h in self._meta(root / "T")],
                        ["20000101 120000", "20000102 000000",
                         "20000102 120000", "20000103 000000"])

    def test_history_explicit_end_and_final_head28(self):
        policy = CalendarPolicy(auto=True, gregorian=True, ideal=False)
        with tempdir() as folder:
            root = Path(folder)
            origin = calendar.date([2000, 1, 1, 0, 0, 0], policy)
            hist = History(root, origin, {
                "p": {"file": "P", "tintv": 12, "tavrg": -6,
                      "tunit": "HOUR", "fact": 1.0,
                      "end": [2000, 1, 3, 0, 0, 0]},
                "u": {"file": "U", "tintv": 12, "tavrg": 0,
                      "tunit": "HOUR", "fact": 1.0,
                      "end": [2000, 1, 3, 0, 0, 0]},
            })
            fields = {"p": np.zeros((64, 128)),
                      "u": np.zeros((20, 64, 128))}
            last = 0
            for step in range(72):
                clock = step * 2400
                next_clock = clock + 2400
                hist.sample(fields, clock, last, next_clock, None,
                            final=next_clock == 172800)
                last = clock
            self.assertEqual([h[27] for h in self._meta(root / "P")],
                             ["7", "7", "7", "7"])
            self.assertEqual([h[27] for h in self._meta(root / "U")],
                             ["1", "1", "1", "1"])

            final = History(root, origin, {
                "p": {"file": "F", "tintv": 12, "tavrg": -6,
                      "tunit": "HOUR"}})
            final.sample({"p": np.ones((64, 128))}, 3600, 0, 8*3600, None)
            final.sample({"p": np.ones((64, 128))}, 7200, 3600, 7200, None,
                         final=True)
            headers = self._meta(root / "F")
            self.assertEqual(len(headers), 1)
            self.assertEqual(headers[0][27], "2")
            self.assertEqual(headers[0][26], "20000101 020000")
            rows = list(read(root / "F"))
            self.assertEqual([float(v.flat[0]) for _, _, v in rows], [2.0])

    def test_history_noninteger_tdelt_weights_and_raw_head28(self):
        policy = CalendarPolicy(auto=True, gregorian=True, ideal=False)
        with tempdir() as folder:
            root = Path(folder)
            origin = calendar.date([2000, 1, 1, 0, 0, 0], policy)
            hist = History(root, origin, {"p": {
                "file": "W", "tintv": 4, "tavrg": 4,
                "tunit": "SEC", "fact": 1.0}})
            zero = np.zeros((64, 128))
            ten = np.full((64, 128), 10.0)
            hist.sample({"p": zero}, 0.0, 0.0, 1.4, None)
            hist.sample({"p": zero}, 1.4, 0.0, 2.8, None)
            hist.sample({"p": ten}, 4.0, 1.4, 4.0, None)
            rows = list(read(root / "W"))
            self.assertEqual([float(v.flat[0]) for _, _, v in rows], [7.5])
            headers = self._meta(root / "W")
            self.assertEqual(headers[0][27], "0")

            hour = History(root, origin, {"p": {
                "file": "H", "tintv": 1, "tavrg": 1,
                "tunit": "HOUR", "fact": 1.0}})
            hour.sample({"p": np.ones((64, 128))}, 0.0, 0.0, 1799.6, None)
            hour.sample({"p": np.ones((64, 128))}, 1799.6, 0.0, 3600.0, None)
            headers = self._meta(root / "H")
            self.assertEqual(headers[0][27], "0")
            self.assertEqual([float(v.flat[0]) for _, _, v in read(root / "H")],
                             [1.0])

    def test_history_invalid_fact_and_dfmt_rejected(self):
        origin = calendar.date([0, 1, 1, 0, 0, 0])
        for kw, contains in (
            ({"dfmt": "(F10.2)"}, "dfmt"),
            ({"dfmt": "UR2"}, "dfmt"),
            ({"fact": float("inf")}, "fact"),
            ({"fact": float("nan")}, "fact"),
        ):
            with self.subTest(kw=kw), tempdir() as folder:
                with self.assertRaisesRegex(ValueError, contains):
                    History(Path(folder), origin, {"p": {"file": "P", **kw}})
