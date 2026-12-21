"""Strict Gtool input metadata checks for basic states, history and terrain."""
import unittest
from pathlib import Path

import numpy as np

from support import sample_file, tempdir

from python_lbm import LBM, workflow
from python_lbm.calendar import date
from python_lbm.calendar_policy import CalendarPolicy
from python_lbm.external import export
from python_lbm.gtool import (_basic_time_key, iter_basic, read, read_terrain,
                         record, write_checkpoint)
from python_lbm.history import History
from python_lbm.io import ROOT, basic, records, write_records
from python_lbm.make_basic import save

ORDER = ("GAU", "GAV", "GAT", "GAPS", "GAQ")
UNITS = {"GAU": "m/s", "GAV": "m/s", "GAT": "K", "GAPS": "hPa", "GAQ": "kg/kg"}


def _rewrite(path, chunks):
    path = Path(path)
    path.unlink(missing_ok=True)
    write_records(path, chunks)


def _mutate(chunks, header_index, field_index, value, payload=None):
    out = list(chunks)
    header = bytearray(out[header_index])
    encoded = str(value).encode("ascii")[:16].ljust(16)
    header[field_index * 16:(field_index + 1) * 16] = encoded
    out[header_index] = bytes(header)
    if payload is not None:
        out[header_index + 1] = payload
    return out


def _header_meta(header):
    return [header[i:i + 16].decode("ascii").strip()
            for i in range(0, 1024, 16)]


def _basic_block(fields, when, origin):
    chunks = []
    for name in ORDER:
        grid = np.asarray(fields[name], dtype=np.float32).copy()
        chunks.extend(record(name, UNITS[name], grid, when, origin))
    return chunks


class InputMetadataTests(unittest.TestCase):
    def test_canonical_and_generated_basic_roundtrip(self):
        source = ROOT / "input/ncepwin.t42l20"
        canonical = basic(source)
        rows = list(iter_basic(source))
        self.assertEqual([row[0] for row in rows], list(ORDER))
        self.assertEqual(len(list(read(source))), 5)
        for (item, _when, value), name in zip(rows, ORDER):
            self.assertEqual(item, name)
            self.assertEqual(value.shape, canonical[name].shape)
            np.testing.assert_array_equal(value, canonical[name])
        with tempdir() as folder:
            path = Path(folder) / "cbs0.gt3"
            fields = {name: np.arange(np.prod((1 if name == "GAPS" else 20, 64, 128)),
                                      dtype="f4").reshape(
                                          (1 if name == "GAPS" else 20, 64, 128))
                      for name in ORDER}
            save(fields, cbs0=path)
            loaded = basic(path)
            for name in ORDER:
                np.testing.assert_array_equal(loaded[name], fields[name])
            self.assertEqual([row[0] for row in read(path)], list(ORDER))

    def test_gtool_read_accepts_history_external_reduced_diur_and_checkpoints(self):
        origin = date([2000, 1, 1, 0, 0, 0])
        with tempdir() as folder:
            root = Path(folder)
            history = History(root, origin, {"u": {"file": "U", "tintv": 1,
                                                   "tavrg": 1, "tunit": "DAY"}})
            history.sample({"u": np.arange(20 * 64 * 128, dtype="f8").reshape(20, 64, 128)},
                           86400, 0, 86400, None, final=True)
            (item, _when, value), = read(root / "U")
            self.assertEqual(item, "U")
            self.assertEqual(value.shape, (20, 64, 128))
            count = export(root, {"u": root / "U"}, opl=False)
            self.assertEqual(count, 1)

            reduced = root / "reduced.grd"
            _rewrite(reduced, record("U", "m/s", np.zeros((1, 1, 1)),
                                     origin, origin, origin, origin, 0,
                                     axes=[("", "=AV", 1), ("", "=1.437", 1),
                                           ("", "=0.8999", 1)]))
            self.assertEqual(next(read(reduced))[2].shape, (1, 1, 1))

            diur = root / "diur.grd"
            _rewrite(diur, record("PS", "hPa", np.zeros((4, 64, 128)),
                                  origin, origin, z_axis="DIUR04"))
            self.assertEqual(next(read(diur))[2].shape, (4, 64, 128))

            state = tuple(np.zeros((1 if i == 3 else 20, 64, 128)) for i in range(5))
            checkpoint = root / "Restart.amat"
            write_checkpoint(checkpoint, state, state, origin, origin)
            rows = list(read(checkpoint))
            self.assertEqual(len(rows), 10)
            self.assertEqual([row[0] for row in rows],
                             ["GAU", "GAV", "GAT", "GAPS", "GAQ",
                              "GBU", "GBV", "GBT", "GBPS", "GBQ"])
            self.assertEqual(rows[3][2].shape, (1, 64, 128))

            terrain = root / "terrain.gt3"
            _rewrite(terrain, record("GRZ", "m", np.zeros((64, 128), "f4"),
                                     origin, origin))
            np.testing.assert_array_equal(read_terrain(terrain), np.zeros((64, 128)))
            self.assertEqual(read_terrain(sample_file("grz.t42")).shape, (64, 128))

    def test_basic_rejects_metadata_and_payload_mutations(self):
        source = ROOT / "input/ncepwin.t42l20"
        canonical = list(records(source))
        with tempdir() as folder:
            root = Path(folder)
            cases = [
                ("GAT unit degC", _mutate(canonical, 4, 15, "degC"), "GAT.*unit|unit.*GAT"),
                ("GAU unit K", _mutate(canonical, 0, 15, "K"), "GAU.*unit|unit.*GAU"),
                ("unknown item", _mutate(canonical, 0, 2, "BOGUS"), "item"),
                ("wrong x name", _mutate(canonical, 0, 28, "GLON64"), "x axis"),
                ("wrong x dim", _mutate(canonical, 0, 30, "127"), "x axis"),
                ("wrong y dim", _mutate(canonical, 0, 33, "63"), "y axis"),
                ("wrong z name", _mutate(canonical, 6, 34, "CSIG20"), "z axis"),
                ("wrong z levels", _mutate(canonical, 0, 36, "19"), "z axis"),
                ("UR8 precision", _mutate(canonical, 4, 37, "UR8"), "precision"),
                ("UR2 precision", _mutate(canonical, 4, 37, "UR2"), "precision"),
                ("short payload", _mutate(canonical, 4, 15, "K", canonical[5][:-4]), "payload"),
                ("long payload", _mutate(canonical, 4, 15, "K", canonical[5] + b"\0\0\0\0"), "payload"),
                ("short header", [canonical[0][:1000]] + canonical[1:], "header length"),
                ("missing record", canonical[:-2], "header/data pairs"),
                ("extra record", canonical + canonical[:2], "header/data pairs"),
            ]
            for label, chunks, pattern in cases:
                with self.subTest(case=label), self.assertRaisesRegex(ValueError, pattern):
                    path = root / "bad.gt3"
                    _rewrite(path, chunks)
                    basic(path)
            rows = list(read(source))
            self.assertEqual(rows[2][2].shape, (20, 64, 128))

    def test_gtool_read_rejects_known_item_metadata_mutations(self):
        origin = date([2000, 1, 1, 0, 0, 0])
        canonical = list(record("U", "m/s", np.zeros((1, 64, 128)),
                                origin, origin))
        diur = list(record("PS", "hPa", np.zeros((2, 64, 128)),
                           origin, origin, z_axis="DIUR02"))
        with tempdir() as folder:
            root = Path(folder)
            cases = [
                ("wrong unit", _mutate(canonical, 0, 15, "degC"), "unit"),
                ("unknown item", _mutate(canonical, 0, 2, "UNKNOWN"), "item"),
                ("unknown item PSI unit", _mutate(
                    list(record("PSI", "m**2/s", np.zeros((1, 64, 128)), origin, origin)),
                    0, 15, "m/s"), "unit"),
                ("wrong x name", _mutate(canonical, 0, 28, "GLON64"), "x axis"),
                ("wrong x dim", _mutate(canonical, 0, 30, "127"), "x axis"),
                ("wrong y name", _mutate(canonical, 0, 31, "GGLA32"), "y axis"),
                ("wrong z dim", _mutate(canonical, 0, 36, "2"), "z axis"),
                ("wrong DIUR dim", _mutate(diur, 0, 36, "3"), "z axis"),
                ("unknown precision", _mutate(canonical, 0, 37, "UR2"), "precision"),
                ("UR8 wrong payload", _mutate(canonical, 0, 37, "UR8"), "payload size"),
                ("short payload", _mutate(canonical, 0, 15, "m/s", canonical[1][:-4]), "payload size"),
                ("long payload", _mutate(canonical, 0, 15, "m/s", canonical[1] + b"\0"), "payload size"),
                ("short header", [canonical[0][:1000], canonical[1]], "header length"),
                ("missing payload", [canonical[0]], "missing Gtool data record"),
            ]
            for label, chunks, pattern in cases:
                with self.subTest(case=label), self.assertRaisesRegex(ValueError, pattern):
                    path = root / "bad.gt3"
                    _rewrite(path, chunks)
                    list(read(path))

    def test_terrain_validation_and_workflow_rejection(self):
        origin = date([2000, 1, 1, 0, 0, 0])
        terrain = list(record("GRZ", "m", np.zeros((64, 128), "f4"), origin, origin))
        with tempdir() as folder:
            root = Path(folder)
            good = root / "terrain.gt3"
            _rewrite(good, terrain)
            self.assertEqual(read_terrain(good).shape, (64, 128))
            cases = [
                ("wrong unit", _mutate(terrain, 0, 15, "m/s"), "unit"),
                ("wrong item", _mutate(terrain, 0, 2, "GRZ2"), "item"),
                ("wrong x axis", _mutate(terrain, 0, 28, "GLON64"), "x axis"),
                ("wrong z axis", _mutate(terrain, 0, 36, "20"), "z axis"),
                ("UR8 precision", _mutate(terrain, 0, 37, "UR8"), "precision"),
                ("short payload", _mutate(terrain, 0, 15, "m", terrain[1][:-4]), "payload"),
                ("long payload", _mutate(terrain, 0, 15, "m", terrain[1] + b"\0\0\0\0"), "payload"),
                ("missing record", terrain[:-1], "header/data pair"),
                ("extra record", terrain + terrain[:1], "header/data pair"),
            ]
            for label, chunks, pattern in cases:
                with self.subTest(case=label):
                    bad = root / "bad_terrain.gt3"
                    _rewrite(bad, chunks)
                    with self.assertRaisesRegex(ValueError, pattern):
                        read_terrain(bad)
                    with self.assertRaisesRegex(ValueError, pattern):
                        workflow.integrate(
                            out=root / "terrain_out", days=1, fast=True,
                            backend="python", steady_enabled=False,
                            time_step={"delt": 240, "intcal": 0},
                            history=("u",), terrain=bad)

    def test_basic_metadata_rejected_before_integration_in_all_entrypoints(self):
        source = ROOT / "input/ncepwin.t42l20"
        bad = _mutate(list(records(source)), 4, 15, "degC")
        with tempdir() as folder:
            root = Path(folder)
            path = root / "bad_basic.gt3"
            _rewrite(path, bad)
            with self.assertRaisesRegex(ValueError, "GAT.*unit|unit.*GAT"):
                list(read(path))
            common = dict(out=root / "workflow_out", days=1, fast=True,
                          backend="python", steady_enabled=False,
                          time_step={"delt": 240, "intcal": 0}, history=("u",))
            with self.assertRaisesRegex(ValueError, "GAT.*unit|unit.*GAT"):
                workflow.integrate(basic_state=path, **common)
            with self.assertRaisesRegex(ValueError, "GAT.*unit|unit.*GAT"):
                workflow.integrate(
                    out=root / "window_out", days=1, fast=True,
                    backend="python", steady_enabled=False,
                    time_step={"delt": 240, "intcal": 0}, history=("u",),
                    basic_state=path,
                    init_window={"tunit": "DAY", "tinit": [0, 1, 1, 0, 0, 0],
                                 "dtbfr": 0, "dtaftr": 0})
            model = LBM(workdir=root / "model")
            model.basic_state(file=path)
            model.configure(days=1, time_step={"delt": 240, "intcal": 0})
            with self.assertRaisesRegex(ValueError, "GAT.*unit|unit.*GAT"):
                model.run()
            self.assertFalse((root / "workflow_out" / "day01.npz").exists())
            self.assertFalse((root / "window_out" / "day01.npz").exists())
            self.assertFalse((root / "model" / "day01.npz").exists())

    def test_iter_basic_rejects_block_structure_mutations(self):
        source = ROOT / "input/ncepwin.t42l20"
        canonical = list(records(source))
        fields = basic(source)
        calendar = {"oauto": False, "ogrego": False, "oideal": True,
                    "idaymo": 30, "imonyr": 12}
        policy = CalendarPolicy.from_config({"calendar": calendar})
        origin = date([0, 1, 1, 0, 0, 0], policy)
        second = date([0, 1, 2, 0, 0, 0], policy)
        first = _basic_block(fields, origin, origin)
        next_block = _basic_block(fields, second, origin)
        extra_item = list(record("GBU", "m/s", fields["GAU"], origin, origin))
        with tempdir() as folder:
            root = Path(folder)
            cases = [
                ("canonical duplicate item", canonical[:8] + canonical[:2],
                 "expected item 'GAQ'.*got 'GAU'"),
                ("canonical extra pair", canonical + canonical[:2],
                 "incomplete Gtool basic time block"),
                ("canonical reordered", canonical[2:4] + canonical[0:2]
                 + canonical[4:], "expected item 'GAU'.*got 'GAV'"),
             ("canonical extra GBU", canonical + list(record(
                 "GBU", "m/s", fields["GAU"], date([0, 1, 1, 0, 0, 0]),
                 date([0, 1, 1, 0, 0, 0]))),
              "expected basic item.*got 'GBU'"),
             ("duplicate time block", first + first,
              "duplicate Gtool basic time"),
             ("extra item block", first + extra_item,
              "expected basic item.*got 'GBU'"),
                ("cross-time mixed item", first[:6] + next_block[:4],
                 "expected item 'GAPS'.*got 'GAU'"),
                ("cross-time time mismatch", first[:8] + next_block[8:10],
                 "inconsistent Gtool basic time block"),
                ("workflow duplicate item", first[:8] + first[:2],
                 "expected item 'GAQ'.*got 'GAU'"),
                ("workflow reordered", first[2:4] + first[0:2] + first[4:],
                 "expected item 'GAU'.*got 'GAV'"),
                ("workflow missing GAQ", first[:-2],
                 "incomplete Gtool basic time block.*missing GAQ"),
            ]
            for missing_name in ORDER:
                index = ORDER.index(missing_name)
                cases.append((
                    f"canonical missing {missing_name}",
                    canonical[:2 * index] + canonical[2 * index + 2:],
                    "expected item|incomplete Gtool basic time block"))
            for number, (label, chunks, pattern) in enumerate(cases):
                with self.subTest(case=label):
                    path = root / f"bad_{number}.gt3"
                    _rewrite(path, chunks)
                    with self.assertRaisesRegex(ValueError, pattern) as caught:
                        list(iter_basic(
                            path, None if number < 4 or number >= 11 else policy))
                    message = str(caught.exception)
                    self.assertIn(str(path), message)
                    self.assertIn("record", message)
                    self.assertIn("time", message)
                    with self.assertRaises(ValueError):
                        basic(path)
            workflow_cases = list(cases[4:11])
            for missing_name in ORDER:
                if missing_name == "GAQ":
                    continue
                index = ORDER.index(missing_name)
                workflow_cases.append((
                    f"missing {missing_name} in selected block",
                    first[:2 * index] + first[2 * index + 2:],
                    "expected item|incomplete Gtool basic time block"))
            for number, (label, chunks, pattern) in enumerate(workflow_cases):
                with self.subTest(case=f"workflow {label}"):
                    path = root / f"bad_window_{number}.gt3"
                    _rewrite(path, chunks)
                    with self.assertRaisesRegex(ValueError, pattern):
                        list(iter_basic(path, policy))
                    out = root / f"bad_window_out_{number}"
                    with self.assertRaisesRegex(ValueError, pattern) as caught:
                        workflow.integrate(
                            out=out, days=1, fast=True, backend="python",
                            steady_enabled=False,
                            time_step={"delt": 240, "intcal": 0},
                            calendar=calendar, history=("u",),
                            start_date=[0, 1, 1, 0, 0, 0],
                            basic_state=path,
                            init_window={"tunit": "DAY", "tinit": [0, 1, 1, 0, 0, 0],
                                         "dtbfr": 0, "dtaftr": 0})
                    self.assertIn(str(path), str(caught.exception))
                    self.assertFalse((out / "day01.npz").exists())

    def test_iter_basic_and_workflow_accept_valid_multitime_basic(self):
        source = ROOT / "input/ncepwin.t42l20"
        fields = basic(source)
        calendar = {"oauto": False, "ogrego": False, "oideal": True,
                    "idaymo": 30, "imonyr": 12}
        policy = CalendarPolicy.from_config({"calendar": calendar})
        origin = date([0, 1, 1, 0, 0, 0], policy)
        second = date([0, 1, 2, 0, 0, 0], policy)
        chunks = _basic_block(fields, origin, origin)
        chunks.extend(_basic_block(fields, second, origin))
        with tempdir() as folder:
            root = Path(folder)
            path = root / "basic-two-times.gt3"
            _rewrite(path, chunks)
            rows = list(iter_basic(path, policy))
            self.assertEqual([row[0] for row in rows], list(ORDER) * 2)
            self.assertEqual([row[1] for row in rows], [origin] * 5 + [second] * 5)
            with self.assertRaises(ValueError):
                basic(path)
            out = root / "valid_window"
            workflow.integrate(
                out=out, days=1, fast=True, backend="python",
                steady_enabled=False,
                time_step={"delt": 240, "intcal": 0},
                calendar=calendar, history=("u",),
                start_date=[0, 1, 1, 0, 0, 0],
                basic_state=path,
                init_window={"tunit": "DAY", "tinit": [0, 1, 2, 0, 0, 0],
                             "dtbfr": 0, "dtaftr": 0})
            self.assertTrue((out / "day01.npz").is_file())

    def test_basic_time_key_distinguishes_calendars_and_rejects_duplicates(self):
        calendar_a = {"oauto": False, "ogrego": False, "oideal": True,
                      "idaymo": 30, "imonyr": 12}
        calendar_b = {"oauto": False, "ogrego": False, "oideal": True,
                      "idaymo": 20, "imonyr": 12}
        policy_a = CalendarPolicy.from_config({"calendar": calendar_a})
        policy_b = CalendarPolicy.from_config({"calendar": calendar_b})
        values = [0, 1, 1, 0, 0, 0]
        when_a = date(values, policy_a)
        when_a2 = date(values, policy_a)
        when_b = date(values, policy_b)
        default_when = date(values)
        self.assertEqual(_basic_time_key(when_a), _basic_time_key(when_a2))
        self.assertEqual(_basic_time_key(default_when),
                         _basic_time_key(date(values)))
        self.assertNotEqual(_basic_time_key(when_a), _basic_time_key(when_b))
        self.assertNotEqual(_basic_time_key(when_a), _basic_time_key(default_when))

        source = ROOT / "input/ncepwin.t42l20"
        fields = basic(source)
        origin = date([0, 1, 1, 0, 0, 0], policy_a)
        first = _basic_block(fields, origin, origin)
        with tempdir() as folder:
            path = Path(folder) / "duplicate-time.gt3"
            _rewrite(path, first + first)
            with self.assertRaisesRegex(
                    ValueError, "duplicate Gtool basic time") as caught:
                list(iter_basic(path, policy_a))
            message = str(caught.exception)
            self.assertIn(str(path), message)
            self.assertIn("record", message)
            self.assertIn("time", message)

    def test_record_pairs_distinguishes_header_errors(self):
        source = ROOT / "input/ncepwin.t42l20"
        canonical = list(records(source))
        header, payload = canonical[0], canonical[1]
        with tempdir() as folder:
            root = Path(folder)
            payload_only = root / "payload_only.gt3"
            _rewrite(payload_only, [payload])
            for reader in (read, iter_basic):
                with self.assertRaisesRegex(
                        ValueError, r"invalid Gtool header length.*got 655360") as caught:
                    list(reader(payload_only))
                self.assertNotIn("missing Gtool data record", str(caught.exception))
                self.assertIn(str(payload_only), str(caught.exception))
            with self.assertRaisesRegex(
                    ValueError, r"invalid Gtool header length.*got 655360"):
                workflow.integrate(
                    out=root / "payload_only_out", days=1, fast=True,
                    backend="python", steady_enabled=False,
                    time_step={"delt": 240, "intcal": 0}, history=("u",),
                    basic_state=payload_only,
                    init_window={"tunit": "DAY", "tinit": [0, 1, 1, 0, 0, 0],
                                 "dtbfr": 0, "dtaftr": 0})
            self.assertFalse((root / "payload_only_out" / "day01.npz").exists())

            empty = root / "empty.gt3"
            _rewrite(empty, [])
            self.assertEqual(list(read(empty)), [])
            with self.assertRaisesRegex(ValueError, "empty Gtool basic file"):
                list(iter_basic(empty))
            with self.assertRaises(ValueError):
                basic(empty)

            only_header = root / "only_header.gt3"
            _rewrite(only_header, [header])
            for reader in (read, iter_basic):
                with self.assertRaisesRegex(
                        ValueError, r"missing Gtool data record after header 1"):
                    list(reader(only_header))

            short_header = root / "short_header.gt3"
            _rewrite(short_header, [header[:1000], payload])
            for reader in (read, iter_basic):
                with self.assertRaisesRegex(
                        ValueError, r"invalid Gtool header length.*got 1000") as caught:
                    list(reader(short_header))
                self.assertNotIn("missing Gtool data record", str(caught.exception))

            payload_then_header = root / "payload_then_header.gt3"
            _rewrite(payload_then_header, [payload, header])
            for reader in (read, iter_basic):
                with self.assertRaisesRegex(
                        ValueError, r"invalid Gtool header length.*got 655360"):
                    list(reader(payload_then_header))

            bad_text = bytearray(header)
            bad_text[10] = 0xFF
            nonascii = root / "nonascii_header.gt3"
            _rewrite(nonascii, [bytes(bad_text), payload])
            for reader in (read, iter_basic):
                with self.assertRaisesRegex(ValueError, "invalid Gtool header text"):
                    list(reader(nonascii))

    def test_netcdf_basic_state_selection_and_init_window_rejection(self):
        from python_lbm import basic_io
        from python_lbm.basic_selection import read_basic_fields
        from python_lbm.basic_io import BasicStateError
        with tempdir() as folder:
            path = Path(folder) / "basic.nc"
            basic_io.write_basic_netcdf(ROOT / "input/ncepwin.t42l20", path)
            reference = read_basic_fields(ROOT / "input/ncepwin.t42l20")
            fields = read_basic_fields(path)
            self.assertEqual(set(fields), set(reference))
            for name in reference:
                self.assertEqual(fields[name].shape, reference[name].shape)
                np.testing.assert_array_equal(fields[name], reference[name])
            with self.assertRaises(BasicStateError) as ctx:
                read_basic_fields(path, init_window={"tinit": [0, 1, 1, 0, 0, 0]})
            self.assertEqual(ctx.exception.code, "E_INIT_WINDOW_UNSUPPORTED")


if __name__ == "__main__":
    unittest.main()
