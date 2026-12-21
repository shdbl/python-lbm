"""Tests for bundled sample data discovery, verification, CLI, and NCEP defaults."""
from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

import python_lbm
from python_lbm import LBM, data_dir, data_file, data_provenance, verify_data
from support import tempdir

PROJECT = Path(__file__).resolve().parents[1]
SOURCE_DATA = PROJECT / "packaging" / "data"
_REAL_IMPORT_MODULE = importlib.import_module


class BundledDataTests(unittest.TestCase):
    def test_source_data_discovery_and_hash_verification(self):
        with mock.patch.dict(os.environ, {"PYTHON_LBM_DATA_DIR": ""}, clear=False):
            found = data_dir()
            self.assertEqual(found.resolve(), SOURCE_DATA.resolve())
            verified = verify_data()
            self.assertEqual(
                set(verified),
                {"ncep.clim.y58-97.t42.grd", "ncep.clim.y58-97.ps.t42.grd", "grz.t42"},
            )
            for name, path in verified.items():
                self.assertEqual(data_file(name, verify_hash=True), path)
            from python_lbm.gtool import read_terrain
            terrain_path = verified["grz.t42"]
            header = terrain_path.read_bytes()[:52]
            self.assertEqual(header[20:36], b"python-lbm".rjust(16))
            self.assertEqual(header[36:52], b"GRZ".rjust(16))
            self.assertEqual(read_terrain(terrain_path).shape, (64, 128))
            prov = data_provenance()
            self.assertEqual(prov["period"], "1958-01 through 1997-12 inclusive")

    def test_search_order_env_package_and_cwd_fallback(self):
        with tempdir() as root:
            root = Path(root)
            fake_env = root / "env_data"
            fake_env.mkdir()
            for name in python_lbm.data.DATA_FILES:
                (fake_env / name).write_bytes(b"x")
            with mock.patch.dict(os.environ, {"PYTHON_LBM_DATA_DIR": str(fake_env)}):
                self.assertEqual(data_dir(), fake_env.resolve())

            bad_env = root / "empty_env"
            bad_env.mkdir()
            with mock.patch.dict(os.environ, {"PYTHON_LBM_DATA_DIR": str(bad_env)}):
                with self.assertRaisesRegex(FileNotFoundError, "PYTHON_LBM_DATA_DIR"):
                    data_dir()

            cwd_root = root / "cwd_bundle"
            cwd_data = cwd_root / "data"
            cwd_data.mkdir(parents=True)
            for name in python_lbm.data.DATA_FILES:
                (cwd_data / name).write_bytes(b"y")
            fake_pkg = mock.Mock()
            fake_pkg.data_dir.return_value = str(root / "pkg_data")
            (root / "pkg_data").mkdir()
            for name in python_lbm.data.DATA_FILES:
                (root / "pkg_data" / name).write_bytes(b"z")

            with mock.patch.dict(os.environ, {"PYTHON_LBM_DATA_DIR": ""}), \
                    mock.patch("python_lbm.data.importlib.import_module", return_value=fake_pkg):
                self.assertEqual(data_dir(), root / "pkg_data")

            def missing_companion(name, *args, **kwargs):
                if name == "python_lbm_data":
                    raise ImportError(name)
                return _REAL_IMPORT_MODULE(name, *args, **kwargs)

            with mock.patch.dict(os.environ, {"PYTHON_LBM_DATA_DIR": ""}), \
                    mock.patch("python_lbm.data.importlib.import_module", side_effect=missing_companion), \
                    mock.patch("python_lbm.data.Path.cwd", return_value=cwd_root):
                self.assertEqual(data_dir(), cwd_data.resolve())

            with self.assertRaisesRegex(ValueError, "must not include directories"):
                data_file("sub/grz.t42")

    def test_tampered_file_fails_verification(self):
        with tempdir() as root:
            root = Path(root)
            for name in (*python_lbm.data.DATA_FILES, "provenance.json"):
                (root / name).write_bytes((SOURCE_DATA / name).read_bytes())
            (root / "grz.t42").write_bytes(b"tampered")
            with mock.patch.dict(os.environ, {"PYTHON_LBM_DATA_DIR": str(root)}):
                with self.assertRaisesRegex(ValueError, "size mismatch|sha256 mismatch"):
                    verify_data()

    def test_basic_state_ncep_auto_resolves_bundled_paths(self):
        with tempdir() as root:
            root = Path(root)
            m_usez = LBM(workdir=root / "usez").basic_state(source="NCEP", months=(12, 1, 2))
            cfg_usez = m_usez.to_config()["basic"]
            self.assertEqual(Path(cfg_usez["cncep"]).resolve(), data_file("ncep.clim.y58-97.t42.grd").resolve())
            self.assertEqual(Path(cfg_usez["calt"]).resolve(), data_file("grz.t42").resolve())
            self.assertNotIn("cncep2", cfg_usez)

            m_ps = LBM(workdir=root / "ps").basic_state(source="NCEP", months=(12, 1, 2), ousez=False)
            cfg_ps = m_ps.to_config()["basic"]
            self.assertEqual(Path(cfg_ps["cncep"]).resolve(), data_file("ncep.clim.y58-97.t42.grd").resolve())
            self.assertEqual(Path(cfg_ps["cncep2"]).resolve(), data_file("ncep.clim.y58-97.ps.t42.grd").resolve())
            self.assertNotIn("calt", cfg_ps)

            with self.assertRaisesRegex(ValueError, "cecm"):
                LBM(workdir=root / "era").basic_state(source="ERA40", months=(12, 1, 2))

    def test_data_cli_subcommands(self):
        res_verify = subprocess.run(
            [sys.executable, "-m", "python_lbm", "data", "verify", "--json"],
            cwd=PROJECT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_verify.returncode, 0, res_verify.stderr)
        payload = json.loads(res_verify.stdout)
        self.assertTrue(payload["valid"])
        self.assertEqual(Path(payload["data_dir"]).resolve(), SOURCE_DATA.resolve())

        res_path = subprocess.run(
            [sys.executable, "-m", "python_lbm", "data", "path", "grz.t42", "--verify"],
            cwd=PROJECT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_path.returncode, 0, res_path.stderr)
        self.assertEqual(Path(res_path.stdout.strip()).resolve(), (SOURCE_DATA / "grz.t42").resolve())

        res_info = subprocess.run(
            [sys.executable, "-m", "python_lbm", "data", "info", "--json"],
            cwd=PROJECT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_info.returncode, 0, res_info.stderr)
        info = json.loads(res_info.stdout)
        self.assertEqual(len(info["outputs"]), 3)


if __name__ == "__main__":
    unittest.main()
