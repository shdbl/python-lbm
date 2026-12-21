"""CLASS/DFMT audit: fixed defaults are intentional and not silently exposed.

Original evidence: io/istrt.F (OPNINI / OPNRST) reads CLASS/DFMT from NMINIT
and NMRSTR and echoes them; t44 P02 SYSOUT shows NMINIT CLASS=ALL, DFMT=UR and
NMRSTR CLASS=ALL, DFMT=UR8.  Python currently fixes these values: NMRSTR
writes two-slot checkpoints with precision 8 and NMINIT reads GTOOL precision
from the file header.  The fields remain audited_missing rather than being
silently mapped; this module verifies that attempts to configure them are
rejected and that the fixed checkpoint format is still UR8.
"""
import csv
import json
import unittest
from pathlib import Path

import numpy as np

from support import tempdir
from python_lbm.calendar import date
from python_lbm.config import (ConfigError, INIT_WINDOW_FIELDS, INTEGRATE_FIELDS,
                          RESTART_SCHEDULE_FIELDS, validate_config)
from python_lbm.gtool import write_checkpoint
from python_lbm.io import records


def config(**fields):
    return {"integrate": {"out": "out"} | fields}


class ClassDfmtAudit(unittest.TestCase):
    def test_nmrstr_class_and_dfmt_are_not_configurable(self):
        schema = json.loads(
            (Path(__file__).resolve().parents[1] / "python_lbm/experiment.schema.json")
            .read_text(encoding="utf8"))
        properties = schema["$defs"]["restartSchedule"]["properties"]
        self.assertEqual(set(properties), {"file", "tintv", "tunit", "overwt", "start"})
        self.assertTrue({"class", "dfmt"}.isdisjoint(RESTART_SCHEDULE_FIELDS))
        for key in ("class", "dfmt"):
            with self.subTest(key=key):
                with self.assertRaises(ConfigError):
                    validate_config(config(restart_schedule={
                        "file": "Restart.amat", key: "ALL" if key == "class" else "UR8",
                    }), "run")

    def test_nminit_class_and_dfmt_are_not_configurable(self):
        schema = json.loads(
            (Path(__file__).resolve().parents[1] / "python_lbm/experiment.schema.json")
            .read_text(encoding="utf8"))
        self.assertEqual(
            set(schema["$defs"]["initWindow"]["properties"]), set(INIT_WINDOW_FIELDS))
        self.assertTrue({"class", "dfmt"}.isdisjoint(INIT_WINDOW_FIELDS))
        self.assertTrue({"initial_class", "initial_dfmt"}.isdisjoint(INTEGRATE_FIELDS))
        for fields in (
            {"init_window": {"class": "ALL"}},
            {"init_window": {"dfmt": "UR"}},
            {"initial_class": "ALL"},
            {"initial_dfmt": "UR"},
        ):
            with self.subTest(fields=fields):
                with self.assertRaises(ConfigError):
                    validate_config(config(**fields), "run")

    def test_fixed_restart_format_is_ur8(self):
        state = (
            np.zeros((20, 64, 128)), np.zeros((20, 64, 128)),
            np.zeros((20, 64, 128)), np.zeros((64, 128)),
            np.zeros((20, 64, 128)),
        )
        when = date([2000, 1, 1, 0, 0, 0])
        expected = (
            ("GAU", "20"), ("GAV", "20"), ("GAT", "20"),
            ("GAPS", "1"), ("GAQ", "20"),
            ("GBU", "20"), ("GBV", "20"), ("GBT", "20"),
            ("GBPS", "1"), ("GBQ", "20"),
        )
        with tempdir() as folder:
            path = folder / "Restart.amat"
            write_checkpoint(path, state, state, when, when)
            chunks = list(records(path))
        self.assertEqual(len(chunks), 2 * len(expected))
        for index, (name, levels) in enumerate(expected):
            header = chunks[2 * index]
            self.assertEqual(len(header), 1024)
            meta = [header[offset:offset + 16].decode("ascii").strip()
                    for offset in range(0, 1024, 16)]
            self.assertEqual(meta[2], name)
            self.assertEqual(meta[37], "UR8")
            self.assertEqual(meta[36], levels)

if __name__ == "__main__":
    unittest.main()
