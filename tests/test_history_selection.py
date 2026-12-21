"""NMHIST/NMHISD XSEL/YSEL/ZSEL selection semantics and compatibility."""
import hashlib
import json
from pathlib import Path
import unittest
import warnings

import numpy as np

from support import tempdir

from python_lbm.calendar import date
from python_lbm.config import ConfigError, HISTORY_ENTRY_FIELDS, validate_config
from python_lbm.gtool import record, read
from python_lbm.history import History, _fortran_g10_4
from python_lbm.spectral import gauss64
from python_lbm.vertical import DS


def _config(history_files=None, history_defaults=None, **integrate):
    section = {"out": "out"}
    if history_files is not None:
        section["history_files"] = history_files
    if history_defaults is not None:
        section["history_defaults"] = history_defaults
    section.update(integrate)
    return {"integrate": section}


def _meta(path):
    from python_lbm.io import records
    chunk = next(iter(records(path)))
    return [chunk[i:i+16].decode("ascii", "replace").strip() for i in range(0, 1024, 16)]


def _snapshot(folder, name, spec, fields, *, fact=None):
    if fact is not None:
        spec = dict(spec, fact=fact)
    origin = date([2000, 1, 1, 0, 0, 0])
    hist = History(Path(folder), origin, {name: spec})
    hist.sample(fields, 3600, 0, 3600, None, final=True)
    rows = list(read(Path(folder) / spec.get("file", name)))
    return rows[0][2], _meta(Path(folder) / spec.get("file", name))


def _multi(folder, name, spec, steps):
    origin = date([2000, 1, 1, 0, 0, 0])
    hist = History(Path(folder), origin, {name: spec})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        for index, (before, clock, nxt, fields) in enumerate(steps):
            hist.sample({name: fields}, clock, before, nxt, None,
                        final=(index == len(steps) - 1))
    return list(read(Path(folder) / spec.get("file", name)))


class HistorySelectionConfigTests(unittest.TestCase):
    def test_fields_and_schema_declare_selection(self):
        self.assertTrue({"xsel", "ysel", "zsel"} <= HISTORY_ENTRY_FIELDS)
        schema = json.loads((Path(__file__).resolve().parents[1]
                             / "python_lbm/experiment.schema.json").read_text(encoding="utf8"))
        props = schema["$defs"]["historyEntry"]["properties"]
        self.assertEqual(props["xsel"], {"type": "integer"})
        self.assertEqual(props["ysel"], {"type": "integer"})
        self.assertEqual(props["zsel"], {"type": "integer"})

    def test_config_accepts_integers_and_defaults_inheritance(self):
        validate_config(_config(
            history_files={"u": {"file": "u", "xsel": 0, "ysel": -1, "zsel": 2}},
            history_defaults={"xsel": 0, "ysel": -1, "zsel": -1}))
        validate_config(_config(
            history_files={"u": {"file": "u", "xsel": 129, "ysel": 65, "zsel": 21}}))
        validate_config(_config(history_files={"u": {"file": "u"}}))

    def test_config_rejects_non_integer_selection(self):
        for key in ("xsel", "ysel", "zsel"):
            for value in (True, 1.0, "1", [1], None):
                with self.subTest(key=key, value=value):
                    with self.assertRaises(ConfigError):
                        validate_config(_config(history_files={
                            "u": {"file": "u", key: value}}))
                    with self.assertRaises(ConfigError):
                        validate_config(_config(
                            history_files={"u": {"file": "u"}},
                            history_defaults={key: value}))

    def test_history_inherits_and_overrides_selection(self):
        origin = date([2000, 1, 1, 0, 0, 0])
        with tempdir() as tmp:
            hist = History(tmp, origin,
                           {"u": {"file": "u", "ysel": 2}},
                           {"xsel": 0, "ysel": -1, "zsel": -1})
            self.assertEqual((hist.spec["u"].xsel, hist.spec["u"].ysel,
                              hist.spec["u"].zsel), (0, 2, -1))
        with tempdir() as tmp, self.assertRaises(ValueError):
            History(tmp, origin, {"u": {"file": "u", "xsel": True}})
        with tempdir() as tmp, self.assertRaises(ValueError):
            History(tmp, origin, {"u": {"file": "u", "zsel": 1.5}})


class HistorySelectionDataTests(unittest.TestCase):
    def setUp(self):
        self.origin = date([2000, 1, 1, 0, 0, 0])
        k, j, i = np.meshgrid(np.arange(20), np.arange(64), np.arange(128),
                              indexing="ij")
        self.u = 100.0 + 10.0 * k + 0.5 * j + 0.01 * i

    def test_xsel_average_skips_rmiss_and_header_metadata(self):
        field = self.u.copy()
        field[1, 2, :] = -999.0       # entire zonal ring missing at k=2,j=3
        field[0, 0, :3] = -999.0      # partial ring
        with tempdir() as tmp:
            spec = {"file": "u", "tintv": 1, "tavrg": 0, "tunit": "DAY",
                    "xsel": 0, "ysel": -1, "zsel": -1}
            value, meta = _snapshot(tmp, "u", spec, {"u": field})
        self.assertEqual(value.shape, (20, 64, 1))
        expected = np.empty((20, 64, 1))
        for kk in range(20):
            for jj in range(64):
                row = field[kk, jj]
                valid = row[row != -999.0]
                expected[kk, jj, 0] = valid.mean() if valid.size else -999.0
        np.testing.assert_allclose(value, expected, rtol=2e-6, atol=1e-4)
        self.assertEqual(meta[3], "LON=AV")
        self.assertEqual(meta[4], "")
        self.assertEqual(meta[5], "")
        self.assertEqual(meta[16], "LON=AV")
        self.assertEqual(meta[17], "")
        self.assertEqual(meta[18], "")
        self.assertEqual(meta[28:37], ["", "1", "1", "GGLA64", "1", "64",
                                       "CSIG20", "1", "20"])

    def test_ysel_average_uses_gauss_weights_and_skips_rmiss(self):
        field = 100.0 + 0.25 * np.arange(64)[:, None] + 0.01 * np.arange(128)[None, :]
        field[:, 40] = -999.0
        weights = np.asarray(gauss64()[1][::-1], dtype=np.float64) / 2.0
        with tempdir() as tmp:
            spec = {"file": "p", "tintv": 1, "tavrg": 0, "tunit": "DAY",
                    "xsel": -1, "ysel": 0, "zsel": -1}
            value, meta = _snapshot(tmp, "p", spec, {"p": field})
        self.assertEqual(value.shape, (1, 1, 128))
        expected = np.empty((1, 1, 128))
        for i in range(128):
            col = field[:, i]
            valid = col != -999.0
            expected[0, 0, i] = (np.sum(col[valid] * weights[valid]) / weights[valid].sum()
                                 if valid.any() else -999.0)
        np.testing.assert_allclose(value, expected, rtol=2e-6, atol=1e-4)
        self.assertEqual(meta[3], "")
        self.assertEqual(meta[4], "LAT=AV")
        self.assertEqual(meta[5], "")
        self.assertEqual(meta[28:37], ["GLON128", "1", "128", "", "1", "1",
                                       "SFC1", "1", "1"])

    def test_zsel_average_uses_dsig_weights_and_skips_rmiss(self):
        field = self.u.copy()
        field[:, 1, 2] = -999.0       # all levels missing in one column
        field[:2, 0, 0] = -999.0
        with tempdir() as tmp:
            spec = {"file": "u", "tintv": 1, "tavrg": 0, "tunit": "DAY",
                    "xsel": -1, "ysel": -1, "zsel": 0}
            value, meta = _snapshot(tmp, "u", spec, {"u": field})
        self.assertEqual(value.shape, (1, 64, 128))
        expected = np.empty((1, 64, 128))
        for j in range(64):
            for i in range(128):
                col = field[:, j, i]
                valid = col != -999.0
                expected[0, j, i] = (np.sum(col[valid] * DS[valid]) / DS[valid].sum()
                                     if valid.any() else -999.0)
        np.testing.assert_allclose(value, expected, rtol=2e-6, atol=1e-4)
        self.assertEqual(meta[3], "")
        self.assertEqual(meta[4], "")
        self.assertEqual(meta[5], "LEV=AV")
        self.assertEqual(meta[28:37], ["GLON128", "1", "128", "GGLA64", "1", "64",
                                       "", "1", "1"])

    def test_single_index_and_first_index_labels(self):
        for xsel, ysel, zsel, labels, value in [
            (2, 3, 4, ("LON=0.4909E-01", "LAT=1.437", "LEV=0.8999"),
             self.u[3, 2, 1]),
            (1, 1, 1, ("LON=0.000", "LAT=1.534", "LEV=0.9950"),
             self.u[0, 0, 0]),
        ]:
            with self.subTest(xsel=xsel, ysel=ysel, zsel=zsel), tempdir() as tmp:
                spec = {"file": "u", "tintv": 1, "tavrg": 0, "tunit": "DAY",
                        "xsel": xsel, "ysel": ysel, "zsel": zsel}
                out, meta = _snapshot(tmp, "u", spec, {"u": self.u})
                self.assertEqual(out.shape, (1, 1, 1))
                self.assertAlmostEqual(float(out[0, 0, 0]), value, places=3)
                self.assertEqual(meta[3], labels[0])
                self.assertEqual(meta[4], labels[1])
                self.assertEqual(meta[5], labels[2])
                self.assertEqual(meta[16:19], list(labels))
                self.assertEqual(meta[28:37], ["", "1", "1", "", "1", "1",
                                               "", "1", "1"])

    def test_out_of_range_is_rmiss_with_safe_label(self):
        for xsel, ysel, zsel, shape, label_index in [
            (129, -1, -1, (20, 64, 1), 0),
            (-1, 65, -1, (20, 1, 128), 1),
            (-1, -1, 21, (1, 64, 128), 2),
        ]:
            with self.subTest(xsel=xsel, ysel=ysel, zsel=zsel), tempdir() as tmp:
                spec = {"file": "u", "tintv": 1, "tavrg": 0, "tunit": "DAY",
                        "xsel": xsel, "ysel": ysel, "zsel": zsel}
                out, meta = _snapshot(tmp, "u", spec, {"u": self.u})
                self.assertEqual(out.shape, shape)
                self.assertTrue(np.all(out == -999.0))
                prefix = ("LON", "LAT", "LEV")[label_index]
                self.assertEqual(meta[3 + label_index], prefix + "=OUT")
                self.assertEqual(meta[16 + label_index], prefix + "=OUT")

    def test_square_skips_rmiss_before_averaging(self):
        field = self.u.copy()
        field[0, 0, :3] = -999.0
        with tempdir() as tmp:
            spec = {"file": "u", "tintv": 1, "tavrg": 0, "tunit": "DAY",
                    "xsel": 0, "ysel": 3, "zsel": 4, "square": True}
            value, meta = _snapshot(tmp, "u", spec, {"u": field})
        valid = field[3, 2]
        valid = valid[valid != -999.0]
        self.assertAlmostEqual(float(value[0, 0, 0]), float(np.mean(valid ** 2)),
                               delta=abs(float(np.mean(valid ** 2))) * 2e-6 + 1e-4)

    def test_psmlt_then_square_then_selection_then_fact(self):
        p = np.full((64, 128), 1000.0)
        with tempdir() as tmp:
            spec = {"file": "u", "tintv": 1, "tavrg": 0, "tunit": "DAY",
                    "fact": 2.5, "psmlt": True, "square": True,
                    "xsel": 2, "ysel": 3, "zsel": 4}
            value, meta = _snapshot(tmp, "u", spec, {"u": self.u, "p": p})
        expected = ((self.u[3, 2, 1] * 1000.0) ** 2) * 2.5
        self.assertAlmostEqual(float(value[0, 0, 0]), expected,
                               delta=expected * 2e-6)
        self.assertEqual(meta[3:6], ["LON=0.4909E-01", "LAT=1.437", "LEV=0.8999"])

    def test_selected_tavrg_positive_missing_cells_no_warning(self):
        base = np.full((20, 64, 128), 2.0)
        ring = base.copy()
        ring[1, 2, :] = -999.0
        ycol = base.copy()
        ycol[1, :, 2] = -999.0
        zcol = base.copy()
        zcol[:, 2, 3] = -999.0
        cases = [
            ("x-ring", {"xsel": 0, "ysel": -1, "zsel": -1}, ring,
             (20, 64, 1), lambda out: (out[1, 2, 0], out[0, 3, 0])),
            ("y-column", {"xsel": -1, "ysel": 0, "zsel": -1}, ycol,
             (20, 1, 128), lambda out: (out[1, 0, 2], out[0, 0, 3])),
            ("z-column", {"xsel": -1, "ysel": -1, "zsel": 0}, zcol,
             (1, 64, 128), lambda out: (out[0, 2, 3], out[0, 4, 0])),
        ]
        for label, selection, field, shape, pick in cases:
            with self.subTest(label=label), tempdir() as tmp:
                spec = {"file": "u", "tintv": 1, "tavrg": 1, "tunit": "DAY",
                        **selection}
                rows = _multi(Path(tmp), "u", spec,
                              [(0, 3600, 3600, field)])
                self.assertEqual(len(rows), 1)
                out = rows[0][2]
                self.assertEqual(out.shape, shape)
                missing, valid = pick(out)
                self.assertEqual(float(missing), -999.0)
                self.assertEqual(float(valid), 2.0)
        for label, selection, field in (
                ("out-of-range", {"xsel": 129, "ysel": -1, "zsel": -1}, base),
                ("all-missing", {"xsel": 0, "ysel": -1, "zsel": -1},
                 np.full((20, 64, 128), -999.0))):
            with self.subTest(label=label), tempdir() as tmp:
                spec = {"file": "u", "tintv": 1, "tavrg": 1, "tunit": "DAY",
                        **selection}
                rows = _multi(Path(tmp), "u", spec,
                              [(0, 3600, 3600, field)])
                self.assertEqual(len(rows), 1)
                self.assertTrue(np.all(rows[0][2] == -999.0))

    def test_selected_tavrg_positive_negative_and_snapshot_multistep(self):
        first = np.full((20, 64, 128), 2.0)
        second = np.full((20, 64, 128), 4.0)
        first[1, 2, :] = -999.0
        steps = [(0, 3600, 3600, first), (3600, 7200, 7200, second)]
        for tavrg, value in ((1, 3.0), (-1, 6.0), (0, 4.0)):
            with self.subTest(tavrg=tavrg), tempdir() as tmp:
                spec = {"file": "u", "tintv": 1, "tavrg": tavrg,
                        "tunit": "DAY", "xsel": 0, "ysel": -1, "zsel": -1}
                rows = _multi(Path(tmp), "u", spec, steps)
                self.assertEqual(len(rows), 1)
                out = rows[0][2]
                self.assertEqual(out.shape, (20, 64, 1))
                self.assertEqual(float(out[0, 3, 0]), value)
                self.assertEqual(float(out[1, 2, 0]), 4.0)

    def test_selected_diur_tavrg_positive_no_warning(self):
        lon = np.arange(128, dtype=float)
        field = np.broadcast_to(lon[None, None, :], (1, 64, 128)).copy()
        with tempdir() as tmp:
            spec = {"file": "P.grd", "tintv": 1, "tavrg": 1,
                    "tunit": "DAY", "xsel": 0, "diur": 6}
            rows = _multi(Path(tmp), "p", spec,
                          [(0, 3600, 3600, field)])
            self.assertEqual(len(rows), 1)
            value = rows[0][2]
        self.assertEqual(value.shape, (4, 64, 1))
        np.testing.assert_array_equal(value[0], np.full((64, 1), 63.5))
        np.testing.assert_array_equal(value[1:],
                                      np.full((3, 64, 1), -999.0))

    def test_selected_tavrg_positive_zero_tdelt_no_warning(self):
        field = np.ones((64, 128))
        with tempdir() as tmp:
            spec = {"file": "P", "tintv": 1, "tavrg": 1, "tunit": "SEC",
                    "fact": 1.0, "xsel": 0}
            rows = _multi(Path(tmp), "p", spec,
                          [(0, 0.4, 1.0, field)])
        self.assertEqual(len(rows), 1)
        self.assertTrue(np.all(rows[0][2] == -999.0))

    def test_g10_4_negative_scientific_labels_match_gfortran(self):
        expected = {
            -0.024352699669631096: "-.2435E-01",
            -0.07305809553098731: "-.7306E-01",
            0.024352699669631096: "0.2435E-01",
            -1.5335125830545813: "-1.534",
            0.0: "0.000", 0.1: "0.1000", -0.1: "-0.1000",
            1.0: "1.000", -2.0: "-2.000", 999.0: "999.0",
            -999.0: "-999.0",
        }
        for value, text in expected.items():
            with self.subTest(value=value):
                self.assertEqual(_fortran_g10_4(value), text)
        for ysel, label in ((33, "LAT=-.2435E-01"), (34, "LAT=-.7306E-01")):
            with self.subTest(ysel=ysel), tempdir() as tmp:
                spec = {"file": "u", "tintv": 1, "tavrg": 0, "tunit": "DAY",
                        "xsel": 1, "ysel": ysel, "zsel": 1}
                _, meta = _snapshot(tmp, "u", spec, {"u": self.u})
                self.assertEqual(meta[4], label)
                self.assertEqual(meta[17], label)


class GtoolCompatibilityTests(unittest.TestCase):
    def test_default_record_is_byte_identical_to_live_baseline(self):
        origin = date([2000, 1, 1, 0, 0, 0])
        # python_lbm.calendar.add is imported lazily here for readability.
        from python_lbm.calendar import add
        when = add(origin, 4500)
        grid = np.arange(2 * 64 * 128, dtype=np.float64).reshape(2, 64, 128)
        chunks = record("U", "m/s", grid, when, origin, when, when, 0, precision=4)
        # Only the 16-byte producer slot changed.
        self.assertEqual(chunks[0][16:32], b"python-lbm".rjust(16))
        self.assertEqual(hashlib.sha256(chunks[1]).hexdigest(),
                         "30a6a0351683023af9028ca460e96684e8b000cd8406d2afbfce017ec1c508ce")

    def test_axes_record_roundtrip(self):
        origin = date([2000, 1, 1, 0, 0, 0])
        with tempdir() as tmp:
            path = Path(tmp) / "X.grd"
            grid = np.arange(2 * 3 * 4, dtype=np.float64).reshape(2, 3, 4)
            axes = [("", "=AV", 1), ("", "=1.437", 1), ("", "=0.8999", 1)]
            with path.open("wb") as stream:
                import struct
                for chunk in record("U", "m/s", grid[0, 1, 2].reshape(1, 1, 1),
                                    origin, origin, origin, origin, 0, axes=axes):
                    stream.write(struct.pack(">I", len(chunk)) + chunk
                                 + struct.pack(">I", len(chunk)))
            rows = list(read(path))
            self.assertEqual(rows[0][2].shape, (1, 1, 1))
            self.assertEqual(float(rows[0][2][0, 0, 0]), 6.0)


if __name__ == "__main__":
    unittest.main()
