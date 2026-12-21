"""NMHIST/NMHISD DIUR (diurnal binning) configuration and sampling semantics."""
import json
import math
from pathlib import Path
import unittest

import numpy as np

from support import tempdir

from python_lbm.calendar import date
from python_lbm.calendar_policy import CalendarPolicy
from python_lbm.config import ConfigError, validate_config
from python_lbm.gtool import read, record
from python_lbm.history import History, RMISS, _diur_bins
from python_lbm.io import records


POLICY = staticmethod(lambda: CalendarPolicy(auto=True, gregorian=True, ideal=False))


def _config(history_files=None, history_defaults=None):
    section = {"out": "out"}
    if history_files is not None:
        section["history_files"] = history_files
    if history_defaults is not None:
        section["history_defaults"] = history_defaults
    return {"integrate": section}


def _read_file(path):
    headers = []
    for chunk in records(path):
        if len(chunk) == 1024:
            headers.append([chunk[i:i + 16].decode("ascii").strip()
                            for i in range(0, 1024, 16)])
    values = [row[2] for row in read(path)]
    return headers, values


def _layer_list(bins):
    """Return the (1-based) layer holding data for each I, or 0 if missing."""
    found = []
    for i in range(bins.shape[-1]):
        column = bins[..., i]
        present = column != RMISS
        layers = np.unique(np.nonzero(present)[0])
        if layers.size == 0:
            found.append(0)
        elif layers.size == 1 and present[layers[0]].all():
            found.append(int(layers[0]) + 1)
        else:
            found.append(-1)
    return found


def _hour_lons(hours, day_hours=24):
    return [2.0 * math.pi * hour / day_hours for hour in hours]


def _sample(root, spec, fields, *, field="p", clock=3600, before=0,
            next_clock=3600, final=True, policy=None, defaults=None):
    origin = date([2000, 1, 1, 0, 0, 0], policy if policy is not None else POLICY())
    history = History(root, origin, {field: spec}, defaults)
    history.sample(fields, clock, before, next_clock, None, final=final)
    return history


class HistoryDiurConfigTests(unittest.TestCase):
    def test_diur_accepts_integers_defaults_and_overrides(self):
        for value in (0, 1, -1, 6, -24, 25):
            validate_config(_config(history_files={"p": {"file": "P.grd", "diur": value}}))
            validate_config(_config(
                history_files={"p": {"file": "P.grd"}},
                history_defaults={"diur": value}))
        validate_config(_config(
            history_files={"p": {"file": "P.grd", "diur": -3}},
            history_defaults={"diur": 6}))

    def test_diur_rejects_bool_float_string_and_collections(self):
        bad_values = (True, False, 1.0, 1.5, "6", None, [6], {"diur": 6})
        for value in bad_values:
            with self.subTest(value=value):
                with self.assertRaises(ConfigError):
                    validate_config(_config(history_files={
                        "p": {"file": "P.grd", "diur": value}}))
                with self.assertRaises(ConfigError):
                    validate_config(_config(
                        history_files={"p": {"file": "P.grd"}},
                        history_defaults={"diur": value}))
        # The schema is part of the public contract and is used by config
        # preflight tooling.
        schema = json.loads(
            (Path(__file__).resolve().parents[1] / "python_lbm/experiment.schema.json")
            .read_text(encoding="utf8"))
        self.assertEqual(
            schema["$defs"]["historyEntry"]["properties"]["diur"],
            {"type": "integer"})

    def test_history_defaults_inherit_and_field_overrides(self):
        with tempdir() as root:
            origin = date([2000, 1, 1, 0, 0, 0], POLICY())
            history = History(
                root, origin,
                {"p": {"file": "p.grd", "diur": -3},
                 "u": {"file": "u.grd"}},
                {"diur": 6})
        self.assertEqual(history.spec["p"].diur, -3)
        self.assertEqual(history.spec["u"].diur, 6)

    def test_history_constructor_rejects_noninteger_diur(self):
        with tempdir() as root:
            origin = date([2000, 1, 1, 0, 0, 0], POLICY())
            for value in (True, 1.0, "6", None):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    History(root, origin, {"p": {"file": "P.grd", "diur": value}})


class DiurFormulaTests(unittest.TestCase):
    def test_positive_and_negative_divisor_bins(self):
        grid = np.arange(1 * 2 * 9, dtype=float).reshape(1, 2, 9)
        bins, axis = _diur_bins(
            grid, 6, 0.0, 86400, 3600,
            _hour_lons([0, 3, 6, 9, 12, 15, 18, 21, 24]))
        self.assertEqual(axis, "DIUR04")
        self.assertEqual(_layer_list(bins), [1, 2, 2, 3, 3, 4, 4, 1, 1])

        grid = np.arange(1 * 2 * 7, dtype=float).reshape(1, 2, 7)
        bins, axis = _diur_bins(
            grid, -6, 0.0, 86400, 3600,
            _hour_lons([0, 3, 6, 9, 12, 18, 24]))
        self.assertEqual(axis, "DIUR04")
        self.assertEqual(_layer_list(bins), [1, 0, 2, 0, 3, 4, 1])

        # IHR=24 is reduced by the local-hour formula's MOD(ISEC,NSECDY),
        # not simply modulo 24; negative -6 still keeps hour 24 because
        # MOD(24,6)==0 and maps it to layer 1 after K-KMAXD.
        self.assertEqual(_layer_list(bins)[-1], 1)

    def test_nondivisor_layers_and_visible_oob_drop(self):
        grid = np.arange(1 * 2 * 6, dtype=float).reshape(1, 2, 6)
        bins, axis = _diur_bins(
            grid, 5, 0.0, 86400, 3600,
            _hour_lons([0, 3, 5, 12, 21, 23.75]))
        self.assertEqual(axis, "DIUR04")
        self.assertEqual(_layer_list(bins), [1, 2, 2, 3, 1, 2])
        bins, axis = _diur_bins(
            grid, -5, 0.0, 86400, 3600,
            _hour_lons([0, 3, 5, 12, 21, 23.75]))
        self.assertEqual(axis, "DIUR04")
        self.assertEqual(_layer_list(bins), [1, 0, 2, 0, 0, 0])

        # |DIUR|=13: hour 24 needs K=3 with KMAXD=1 after one subtraction.
        # DIURAV writes that out-of-range layer in the raw driver; HSTADX
        # only reads layers 1..KMAXD, so the visible Python result is missing.
        grid = np.arange(1 * 2 * 3, dtype=float).reshape(1, 2, 3)
        bins, axis = _diur_bins(
            grid, 13, 0.0, 86400, 3600, _hour_lons([0, 12, 23.75]))
        self.assertEqual(axis, "DIUR01")
        self.assertEqual(_layer_list(bins), [1, 1, 0])

    def test_time_and_local_solar_hour_rounding_boundaries(self):
        grid = np.arange(1 * 2 * 1, dtype=float).reshape(1, 2, 1)
        for time_sec, diur, expected in (
                (1799.4, 1, 1), (1799.6, 1, 2), (1800.0, 1, 2),
                (1800.0, -6, 0), (10800.0, 6, 2),
                (84599.0, -6, 0), (84600.0, -6, 1),
                (86399.0, 5, 2), (86400.0, 5, 1),
                (86399.0, -6, 1), (90000.0, 1, 2)):
            with self.subTest(time_sec=time_sec, diur=diur):
                bins, _ = _diur_bins(
                    grid, diur, time_sec, 86400, 3600, [0.0])
                self.assertEqual(_layer_list(bins), [expected])

    def test_nonstandard_clock_factors_and_ixsel(self):
        grid = np.arange(1 * 2 * 4, dtype=float).reshape(1, 2, 4)
        bins, axis = _diur_bins(
            grid, 6, 0.0, 43200, 3600,
            _hour_lons([0, 3, 6, 9], day_hours=12))
        self.assertEqual(axis, "DIUR02")
        self.assertEqual(_layer_list(bins), [1, 2, 2, 1])

        # For a positive IXSEL, original DIURAV uses ALON(IXSEL) for every I.
        lons = _hour_lons([0, 6, 12, 18])
        bins, _ = _diur_bins(grid, 6, 0.0, 86400, 3600,
                             lons, ixsel=2)
        self.assertEqual(_layer_list(bins), [2, 2, 2, 2])

    def test_kmaxd_one_layer_or_default_returns_none(self):
        two_layers = np.zeros((2, 64, 128))
        self.assertEqual(_diur_bins(two_layers, 6, 0.0, 86400, 3600),
                         (None, None))
        one_layer = np.zeros((1, 64, 128))
        self.assertEqual(_diur_bins(one_layer, 0, 0.0, 86400, 3600),
                         (None, None))


class HistoryDiurIntegrationTests(unittest.TestCase):
    def test_snapshot_applies_bins_fact_and_hisd_metadata(self):
        with tempdir() as root:
            fields = {
                "p": np.broadcast_to(
                    np.arange(128, dtype=float)[None, None, :],
                    (1, 64, 128)).copy()}
            spec = {"file": "P.grd", "tintv": 12, "tavrg": 0,
                    "tunit": "HOUR", "diur": 6, "fact": 2.0}
            _sample(root, spec, fields, policy=POLICY())
            headers, values = _read_file(root / "P.grd")
        self.assertEqual(len(headers), 1)
        self.assertEqual(headers[0][34], "DIUR04")
        self.assertEqual(headers[0][36], "4")
        self.assertEqual(len(values), 1)
        value = values[0]
        self.assertEqual(value.shape, (4, 64, 128))
        # At 01:00 UTC a T42 longitude I has local hour 1+24*I/128;
        # NINT(ISEC/NSECHR) is evaluated from rounded absolute seconds.
        for i in (0, 16, 48, 80, 112):
            present = np.flatnonzero(value[:, 0, i] != RMISS)
            self.assertEqual(present.size, 1)
            col = value[present[0], :, i]
            np.testing.assert_array_equal(col, np.full(64, 2.0 * i))
        self.assertTrue(np.any(value == RMISS))
        # Missing bins must stay RMISS, not RMISS * fact.
        self.assertFalse(np.any(value == RMISS * 2.0))
        self.assertEqual(_layer_list(value)[0], 1)
        self.assertEqual(_layer_list(value)[16], 2)
        self.assertEqual(_layer_list(value)[48], 3)
        self.assertEqual(_layer_list(value)[80], 4)
        self.assertEqual(_layer_list(value)[112], 1)

    def test_3d_field_is_unaffected_and_keeps_csig20(self):
        with tempdir() as root:
            fields = {"u": np.arange(20 * 64 * 128, dtype=float)
                      .reshape(20, 64, 128) * 0.25}
            spec = {"file": "U.grd", "tintv": 12, "tavrg": 0,
                    "tunit": "HOUR", "diur": 6}
            _sample(root, spec, fields, field="u", policy=POLICY())
            headers, values = _read_file(root / "U.grd")
        self.assertEqual(headers[0][34], "CSIG20")
        self.assertEqual(headers[0][36], "20")
        self.assertEqual(values[0].shape, (20, 64, 128))
        np.testing.assert_array_equal(values[0], fields["u"])

    def test_default_and_explicit_zero_are_byte_identical(self):
        fields = {"p": np.arange(64 * 128, dtype=float).reshape(1, 64, 128)}
        headers_by_case = []
        payloads = []
        for explicit in (False, True):
            with tempdir() as root:
                spec = {"file": "P.grd", "tintv": 12, "tavrg": 0,
                        "tunit": "HOUR"}
                if explicit:
                    spec["diur"] = 0
                _sample(root, spec, fields, policy=POLICY())
                path = root / "P.grd"
                headers_by_case.append(_read_file(path)[0])
                payloads.append(path.read_bytes())
        self.assertEqual(payloads[0], payloads[1])
        self.assertEqual(headers_by_case[0][0][34], "SFC1")

    def test_psmlt_square_fact_run_before_diur_and_keep_rmiss(self):
        with tempdir() as root:
            fields = {"p": np.full((1, 64, 128), 2.0)}
            spec = {"file": "P.grd", "tintv": 12, "tavrg": 0,
                    "tunit": "HOUR", "diur": 6, "psmlt": True,
                    "square": True, "fact": 2.0}
            _sample(root, spec, fields, policy=POLICY())
            headers, values = _read_file(root / "P.grd")
        self.assertEqual(headers[0][34], "DIUR04")
        valid = values[0][values[0] != RMISS]
        self.assertTrue(valid.size)
        np.testing.assert_array_equal(valid, np.full(valid.size, 32.0))
        self.assertFalse(np.any(values[0] == RMISS * 2.0))

    def test_average_accumulates_per_bin_without_missing_contamination(self):
        with tempdir() as root:
            origin = date([2000, 1, 1, 0, 0, 0], POLICY())
            history = History(root, origin, {"p": {
                "file": "P.grd", "tintv": 6, "tavrg": 6,
                "tunit": "HOUR", "diur": 6}})
            lon = np.arange(128, dtype=float)
            fields1 = {"p": np.broadcast_to(
                (10.0 + lon)[None, None, :], (1, 64, 128)).copy()}
            fields2 = {"p": np.broadcast_to(
                (100.0 + lon)[None, None, :], (1, 64, 128)).copy()}
            history.sample(fields1, 3600, 0, 7200, None, final=False)
            history.sample(fields2, 7200, 3600, 10800, None, final=True)
            headers, values = _read_file(root / "P.grd")
        self.assertEqual(headers[0][34], "DIUR04")
        self.assertEqual(len(values), 1)
        value = values[0]
        # The two samples at 01:00 and 02:00 UTC have the same local hour
        # phase one hour apart; each bin's mean is over samples landing in it.
        def layer(hour, i):
            local_hours = (hour + 24.0 * i / 128.0) % 24.0
            # local_hours is exact enough for these interior points; use the
            # test-time formula with the same NINT tie convention.
            ihr = int(math.floor(local_hours + 0.5))
            k = int(math.floor(ihr / 6.0 + 0.5)) + 1
            if k > 4:
                k -= 4
            return k
        for i in (0, 16, 48, 80, 112):
            first, second = layer(1, i), layer(2, i)
            for k in range(1, 5):
                got = value[k - 1, 0, i]
                parts = []
                if first == k:
                    parts.append(10.0 + i)
                if second == k:
                    parts.append(100.0 + i)
                if parts:
                    self.assertAlmostEqual(float(got), sum(parts) / len(parts))
                else:
                    self.assertEqual(got, RMISS)

    def test_gtool_record_exposes_optional_z_axis(self):
        when = date([2000, 1, 1, 0, 0, 0])
        raw = record("PS", "hPa", np.zeros((4, 64, 128)), when, when,
                     z_axis="DIUR04")
        self.assertEqual(raw[0][34 * 16:35 * 16].decode("ascii").strip(),
                         "DIUR04")
        default = record("PS", "hPa", np.zeros((4, 64, 128)), when, when)
        self.assertEqual(default[0][34 * 16:35 * 16].decode("ascii").strip(),
                         "SFC1")


if __name__ == "__main__":
    unittest.main()
