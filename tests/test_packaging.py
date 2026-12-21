"""Packaging metadata and shipped example contracts."""
import hashlib
import re
import unittest
from pathlib import Path
from unittest import mock

import python_lbm
from python_lbm import load_batch, load_experiment
from python_lbm import verify as verify_module
from support import tempdir

PROJECT = Path(__file__).resolve().parents[1]


class PackagingTests(unittest.TestCase):
    def test_version_matches_pyproject(self):
        text = (PROJECT / "pyproject.toml").read_text(encoding="utf8")
        match = re.search(r'(?m)^version\s*=\s*"([^"]+)"\s*$', text)
        self.assertIsNotNone(match)
        self.assertEqual(python_lbm.__version__, match.group(1))
        self.assertIn(f'"python-lbm-data=={python_lbm.__version__}"', text)
        data_pyproject = (PROJECT / "packaging/python-lbm-data/pyproject.toml").read_text(encoding="utf8")
        self.assertIn('name = "python-lbm-data"', data_pyproject)
        self.assertIn(f'version = "{python_lbm.__version__}"', data_pyproject)

    def test_shipped_yaml_examples_load(self):
        experiment = load_experiment(PROJECT / "experiments/case.yaml")
        self.assertEqual(experiment["integrate"]["days"], 1)
        self.assertEqual(Path(experiment["integrate"]["basic_state"]).name,
                         "ncepwin.t42l20")
        self.assertEqual(Path(experiment["integrate"]["steady"]).name, "f.t42.grd")
        batch = load_batch(PROJECT / "experiments/batch.yaml")
        self.assertEqual(batch["stage"], "integrate")
        self.assertEqual([job["name"] for job in batch["jobs"]], ["case", "case-b"])
        self.assertEqual(Path(batch["report"]).name, "case-batch.report.json")

    def test_missing_checksums_error_explains_source_tree_requirement(self):
        with tempdir() as folder, \
                mock.patch.object(verify_module, "ROOT", Path(folder)):
            with self.assertRaisesRegex(RuntimeError,
                                        r"source tree.*CHECKSUMS\.md5.*wheels"):
                verify_module.verify()
            with self.assertRaises(SystemExit) as caught:
                verify_module.main([])
            self.assertIsInstance(caught.exception.code, str)
            self.assertNotIn("\n", caught.exception.code)
            self.assertRegex(caught.exception.code,
                             r"source tree.*CHECKSUMS\.md5.*wheels")

    def test_checksum_parser_skips_blank_and_comment_lines(self):
        with tempdir() as folder, \
                mock.patch.object(verify_module, "ROOT", Path(folder)):
            root = Path(folder)
            (root / "input").mkdir()
            payload = b"checksum fixture\n"
            (root / "input" / "data.bin").write_bytes(payload)
            digest = hashlib.md5(payload).hexdigest()
            manifest = root / "CHECKSUMS.md5"
            manifest.write_text(
                "\n   \n# comment\n  # indented comment\n"
                + f"{digest}  input/data.bin\n\n", encoding="utf8")
            # Blank/comment lines are skipped; verification then reaches the
            # missing output/SYSOUT in this minimal fixture.
            with self.assertRaises(FileNotFoundError):
                verify_module.verify()
            manifest.write_text(
                "# comment\nnot-a-valid-checksum-line\n", encoding="utf8")
            with self.assertRaisesRegex(
                    ValueError, r"CHECKSUMS\.md5 line 2.*md5-hex"):
                verify_module.verify()
            manifest.write_text(
                "# comment\n" + "z" * 32 + "  input/data.bin\n",
                encoding="utf8")
            with self.assertRaisesRegex(ValueError, r"CHECKSUMS\.md5 line 2"):
                verify_module.verify()
