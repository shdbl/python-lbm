import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

import numpy as np

from support import tempdir
from support import sample_file

from python_lbm import run as model_run
from python_lbm.experiment import run_experiment
from python_lbm.io import ROOT
from python_lbm.manifest import sha256_file
from python_lbm.workflow import run_stage

PROJECT = Path(__file__).resolve().parents[1]
NCEP = sample_file("ncep.clim.y58-97.t42.grd")
TERRAIN = sample_file("grz.t42")
BASIC = ROOT / "input/ncepwin.t42l20"
STEADY = ROOT / "input/f.t42.grd"


def _integrate_config(out="out", days=5):
    return {
        "integrate": {
            "out": out,
            "days": days,
            "fast": True,
            "basic_state": str(BASIC),
            "steady": str(STEADY),
            "history": ["u", "v", "t", "p", "w", "z", "psi", "chi"],
            "restart": "restart.npz",
            "time_step": {
                "delt": 40,
                "tunit": "MIN",
                "inistp": 2,
                "intcal": 120,
                "dtmin": 1,
                "dtlcm": 60,
                "safer": 0.8,
            },
        }
    }


def _full_run_config(out="run", days=4):
    return {
        "basic": {
            "cncep": str(NCEP),
            "calt": str(TERRAIN),
            "cbs0": "basic/cbs0.grd",
            "cbs": "basic/cbs.grd",
        },
        "forcing": {
            "out": "forcing/f.grd",
            "khpr": 1,
        },
        "integrate": {
            "out": out,
            "days": days,
            "fast": True,
            "history": ["u", "v", "t", "p", "w", "z", "psi", "chi"],
            "restart": "restart.npz",
            "time_step": {
                "delt": 1200,
                "tunit": "SEC",
                "intcal": 0,
                "inistp": 2,
            },
        },
        "postprocess": {"opl": False},
    }


class ResumeCheckpointTests(unittest.TestCase):
    def test_hard_interruption_before_integration_reuses_substage_records(self):
        from python_lbm import make_basic, make_forcing, workflow

        with tempdir() as root:
            config = _full_run_config(days=1)
            config["integrate"]["time_step"] = {"delt": 240, "intcal": 0}
            with mock.patch.object(workflow, "integrate", side_effect=InterruptedError("before integrate")):
                with self.assertRaisesRegex(InterruptedError, "before integrate"):
                    run_stage("run", config, root)
            for name in ("basic/cbs0.grd.manifest.json", "forcing/f.grd.manifest.json"):
                record = json.loads((root / name).read_text(encoding="utf8"))
                self.assertEqual(record["status"], "succeeded")

            # A killed parent can leave its initial record without any outputs.
            parent_path = root / "run/manifest.json"
            parent = json.loads(parent_path.read_text(encoding="utf8"))
            parent["status"] = "running"
            parent["outputs"] = []
            parent_path.write_text(json.dumps(parent), encoding="utf8")
            original = {name: (sha256_file(root / name), (root / name).stat().st_mtime_ns)
                        for name in ("basic/cbs0.grd", "forcing/f.grd")}
            with mock.patch.object(make_basic, "prepare", side_effect=AssertionError("repeated basic")), \
                    mock.patch.object(make_forcing, "generate", side_effect=AssertionError("repeated forcing")):
                result = run_stage("run", config, root, resume=True)
            self.assertEqual(result["status"], "succeeded")
            self.assertEqual(result["skipped_stages"], ["basic", "forcing"])
            for name, expected in original.items():
                self.assertEqual((sha256_file(root / name), (root / name).stat().st_mtime_ns), expected)

    def test_substage_records_allow_reusing_basic_with_new_forcing(self):
        from python_lbm import make_basic

        with tempdir() as root:
            config = _full_run_config(days=1)
            config["integrate"]["time_step"] = {"delt": 240, "intcal": 0}
            first = run_stage("run", config, root)
            basic_before = (sha256_file(root / "basic/cbs0.grd"),
                            (root / "basic/cbs0.grd").stat().st_mtime_ns)
            config["forcing"].update(out="forcing/second.grd", vamp=4)
            config["integrate"]["out"] = "second"
            with mock.patch.object(make_basic, "prepare", side_effect=AssertionError("repeated basic")):
                second = run_stage("run", config, root, resume=True)
            self.assertEqual(first["status"], "succeeded")
            self.assertEqual(second["status"], "succeeded")
            self.assertEqual(second["skipped_stages"], ["basic"])
            self.assertEqual((sha256_file(root / "basic/cbs0.grd"),
                              (root / "basic/cbs0.grd").stat().st_mtime_ns), basic_before)

    def test_run_checks_recorded_substage_manifest_and_path_collisions(self):
        with tempdir() as root:
            config = _full_run_config(days=1)
            config["integrate"]["time_step"] = {"delt": 240, "intcal": 0}
            config["forcing"]["out"] = "basic/cbs0.grd.manifest.json"
            with self.assertRaisesRegex(ValueError, "duplicate output path"):
                run_stage("run", config, root)
            self.assertFalse((root / "basic").exists())
            config["forcing"]["out"] = "forcing/f.grd"
            run_stage("run", config, root)
            record = root / "basic/cbs0.grd.manifest.json"
            with record.open("ab") as stream:
                stream.write(b" ")
            with self.assertRaisesRegex(ValueError, "output hash mismatch"):
                run_stage("run", config, root, resume=True)

    def test_modified_daily_output_rejected(self):
        with tempdir() as root:
            cfg = _integrate_config(days=2)
            cfg["integrate"]["time_step"] = {"delt": 240, "intcal": 0}
            cfg["integrate"]["steady_enabled"] = False
            save = model_run._save_npz_atomic

            def interrupt(path, **arrays):
                save(path, **arrays)
                if path.name == "resume_state.npz":
                    raise InterruptedError("test interruption")

            with mock.patch.object(model_run, "_save_npz_atomic", interrupt):
                with self.assertRaises(InterruptedError):
                    run_stage("integrate", cfg, root)
            path = root / "out/day01.npz"
            with np.load(path) as data:
                fields = dict(data)
            fields["u"] += 42
            np.savez(path, **fields)
            with self.assertRaisesRegex(ValueError, "daily output hash mismatch"):
                run_stage("integrate", cfg, root, resume=True)

    def test_missing_netcdf_recreated_without_replacing_grd(self):
        with tempdir() as root:
            cfg = _integrate_config(days=1)
            cfg["integrate"]["time_step"] = {"delt": 240, "intcal": 0}
            cfg["integrate"]["steady_enabled"] = False
            run_stage("run", cfg, root)
            grd = root / "out/result.grd"
            original = (sha256_file(grd), grd.stat().st_mtime_ns)
            (root / "out/prediction.nc").unlink()
            manifest = run_stage("run", cfg, root, resume=True)
            self.assertIn("integrate", manifest["skipped_stages"])
            self.assertEqual(original, (sha256_file(grd), grd.stat().st_mtime_ns))
            self.assertTrue((root / "out/prediction.nc").exists())

    def test_standalone_postprocess_resume(self):
        with tempdir() as root:
            cfg = _integrate_config(days=1)
            cfg["integrate"]["time_step"] = {"delt": 240, "intcal": 0}
            cfg["integrate"]["steady_enabled"] = False
            run_stage("integrate", cfg, root)
            run_stage("postprocess", cfg, root)
            grd = root / "out/result.grd"
            original = (sha256_file(grd), grd.stat().st_mtime_ns)
            (root / "out/prediction.nc").unlink()
            self.assertEqual(run_stage("postprocess", cfg, root, resume=True)["status"],
                             "succeeded")
            self.assertEqual(original, (sha256_file(grd), grd.stat().st_mtime_ns))
            self.assertTrue((root / "out/prediction.nc").exists())

    def test_modified_step_prefix_rejected(self):
        with tempdir() as root:
            cfg = _integrate_config(days=2)
            cfg["integrate"]["time_step"] = {"delt": 240, "intcal": 0}
            cfg["integrate"]["steady_enabled"] = False
            save = model_run._save_npz_atomic

            def interrupt(path, **arrays):
                save(path, **arrays)
                if path.name == "resume_state.npz":
                    raise InterruptedError("test interruption")

            with mock.patch.object(model_run, "_save_npz_atomic", interrupt):
                with self.assertRaises(InterruptedError):
                    run_stage("integrate", cfg, root)
            log = root / "out/steps.csv"
            lines = log.read_text().splitlines()
            cols = lines[1].split(",")
            cols[-1] = "42"
            lines[1] = ",".join(cols)
            log.write_text("\n".join(lines) + "\n")
            with self.assertRaisesRegex(ValueError, "step log hash mismatch"):
                run_stage("integrate", cfg, root, resume=True)

    def test_5day_adaptive_resume_bit_exact_with_continuous(self):
        with tempdir() as folder:
            root = Path(folder)
            cfg_cont = _integrate_config(out="cont", days=5)
            m_cont = run_stage("integrate", cfg_cont, root)
            self.assertEqual(m_cont["status"], "succeeded")

            cfg_res = _integrate_config(out="resumed", days=5)
            real_savez = model_run._save_npz_atomic

            def interrupt_after_day2(path, **arrays):
                real_savez(path, **arrays)
                if Path(path).name == "resume_state.npz" and int(arrays["day"]) == 2:
                    raise RuntimeError("simulated crash after day 2")

            with mock.patch.object(model_run, "_save_npz_atomic", side_effect=interrupt_after_day2):
                with self.assertRaisesRegex(RuntimeError, "simulated crash after day 2"):
                    run_stage("integrate", cfg_res, root)

            failed_manifest = json.loads((root / "resumed/manifest.json").read_text(encoding="utf8"))
            self.assertEqual(failed_manifest["status"], "failed")
            self.assertTrue((root / "resumed/day01.npz").is_file())
            self.assertTrue((root / "resumed/day02.npz").is_file())
            self.assertFalse((root / "resumed/day03.npz").exists())
            self.assertTrue((root / "resumed/resume_state.npz").is_file())

            m_res = run_stage("integrate", cfg_res, root, resume=True)
            self.assertEqual(m_res["status"], "succeeded")
            self.assertTrue(m_res.get("resumed"))

            # Bit-exact check on day01..day05.npz
            for day in range(1, 6):
                name = f"day{day:02d}.npz"
                with np.load(root / "cont" / name) as a, np.load(root / "resumed" / name) as b:
                    self.assertEqual(set(a.files), set(b.files), name)
                    for key in a.files:
                        np.testing.assert_array_equal(a[key], b[key], err_msg=f"{name}:{key}")

            # Bit-exact check on all 10 restart.npz arrays
            with np.load(root / "cont/restart.npz") as a, np.load(root / "resumed/restart.npz") as b:
                self.assertEqual(set(a.files), set(b.files))
                self.assertEqual(len(a.files), 10)
                for key in a.files:
                    np.testing.assert_array_equal(a[key], b[key], err_msg=f"restart:{key}")

            # Exact steps.csv match
            self.assertEqual(
                (root / "cont/steps.csv").read_text(encoding="ascii"),
                (root / "resumed/steps.csv").read_text(encoding="ascii"),
            )

    def test_run_stage_skips_completed_basic_and_forcing_on_resume(self):
        with tempdir() as folder:
            root = Path(folder)
            ref_root = root / "ref"
            ref_root.mkdir()
            ref_cfg = _full_run_config(days=4)
            ref_manifest = run_stage("run", ref_cfg, ref_root)
            self.assertEqual(ref_manifest["status"], "succeeded")

            res_root = root / "res"
            res_root.mkdir()
            res_cfg = _full_run_config(days=4)
            # Pre-run basic and forcing as independent stages
            b_m = run_stage("basic", res_cfg, res_root)
            f_m = run_stage("forcing", res_cfg, res_root)
            self.assertEqual(b_m["status"], "succeeded")
            self.assertEqual(f_m["status"], "succeeded")

            real_savez = model_run._save_npz_atomic

            def interrupt_after_day2(path, **arrays):
                real_savez(path, **arrays)
                if Path(path).name == "resume_state.npz" and int(arrays["day"]) == 2:
                    raise RuntimeError("simulated crash during run")

            with mock.patch.object(model_run, "_save_npz_atomic", side_effect=interrupt_after_day2):
                with self.assertRaisesRegex(RuntimeError, "simulated crash during run"):
                    run_stage("run", res_cfg, res_root, resume=True)

            # Now resume: basic and forcing must be skipped, integrate finishes days 3..4, postprocess runs
            from python_lbm import make_basic, make_forcing
            with mock.patch.object(make_basic, "prepare", side_effect=AssertionError("basic should be skipped")):
                with mock.patch.object(make_forcing, "generate", side_effect=AssertionError("forcing should be skipped")):
                    final_m = run_stage("run", res_cfg, res_root, resume=True)

            self.assertEqual(final_m["status"], "succeeded")
            self.assertTrue(final_m.get("resumed"))
            self.assertEqual(final_m.get("skipped_stages"), ["basic", "forcing"])

            for day in range(1, 5):
                name = f"day{day:02d}.npz"
                with np.load(ref_root / "run" / name) as a, np.load(res_root / "run" / name) as b:
                    for key in a.files:
                        np.testing.assert_array_equal(a[key], b[key], err_msg=f"{name}:{key}")
            for name in ("restart.npz",):
                with np.load(ref_root / "run" / name) as a, np.load(res_root / "run" / name) as b:
                    for key in a.files:
                        np.testing.assert_array_equal(a[key], b[key], err_msg=f"{name}:{key}")
            for name in ("steps.csv", "result.grd", "prediction.nc"):
                self.assertEqual(
                    sha256_file(ref_root / "run" / name),
                    sha256_file(res_root / "run" / name),
                    name,
                )

    def test_tampered_config_or_input_rejected_on_resume(self):
        with tempdir() as folder:
            root = Path(folder)
            steady_copy = root / "steady.grd"
            steady_copy.write_bytes(STEADY.read_bytes())

            cfg = _integrate_config(out="out", days=3)
            cfg["integrate"]["steady"] = str(steady_copy)

            real_savez = model_run._save_npz_atomic

            def interrupt_after_day1(path, **arrays):
                real_savez(path, **arrays)
                if Path(path).name == "resume_state.npz" and int(arrays["day"]) == 1:
                    raise RuntimeError("crash day 1")

            with mock.patch.object(model_run, "_save_npz_atomic", side_effect=interrupt_after_day1):
                with self.assertRaises(RuntimeError):
                    run_stage("integrate", cfg, root)

            # 1. Tamper config -> ValueError
            bad_cfg = _integrate_config(out="out", days=3)
            bad_cfg["integrate"]["steady"] = str(steady_copy)
            bad_cfg["integrate"]["scale"] = 2.0
            with self.assertRaises(ValueError):
                run_stage("integrate", bad_cfg, root, resume=True)

            # 2. Tamper input file -> ValueError
            data = bytearray(steady_copy.read_bytes())
            data[-1] ^= 0xFF
            steady_copy.write_bytes(bytes(data))
            with self.assertRaises(ValueError):
                run_stage("integrate", cfg, root, resume=True)

    def test_resume_idempotent_on_succeeded_stages(self):
        with tempdir() as folder:
            root = Path(folder)
            cfg = _full_run_config(days=2)
            b1 = run_stage("basic", cfg, root)
            b2 = run_stage("basic", cfg, root, resume=True)
            self.assertEqual(b1["run_id"], b2["run_id"])
            self.assertTrue(b2.get("resumed"))
            self.assertEqual(b2.get("skipped_stages"), ["basic"])

            f1 = run_stage("forcing", cfg, root)
            f2 = run_stage("forcing", cfg, root, resume=True)
            self.assertEqual(f1["run_id"], f2["run_id"])
            self.assertTrue(f2.get("resumed"))
            self.assertEqual(f2.get("skipped_stages"), ["forcing"])

            # Mutated config must fail even on succeeded stage
            bad_cfg = _full_run_config(days=2)
            bad_cfg["forcing"]["hamp"] = 2.0
            with self.assertRaises(ValueError):
                run_stage("forcing", bad_cfg, root, resume=True)

            # Full run in a fresh subdirectory succeeds and then --resume is idempotent
            full_root = root / "full"
            full_root.mkdir()
            r1 = run_experiment(cfg, "run", base_dir=full_root)
            r2 = run_experiment(cfg, "run", base_dir=full_root, resume=True)
            self.assertEqual(r1["run_id"], r2["run_id"])
            self.assertTrue(r2.get("resumed"))
            self.assertEqual(r2.get("skipped_stages"), ["basic", "forcing", "integrate", "postprocess"])

    def test_cli_run_resume_end_to_end(self):
        with tempdir() as folder:
            root = Path(folder)
            cfg = _full_run_config(days=2)
            cfg_path = root / "case.json"
            cfg_path.write_text(json.dumps(cfg), encoding="utf8")

            # Run first without --resume -> succeeds
            res1 = subprocess.run(
                [sys.executable, "-m", "python_lbm", "run", str(cfg_path)],
                cwd=PROJECT, capture_output=True, text=True,
            )
            self.assertEqual(res1.returncode, 0, res1.stderr)
            before_sha = sha256_file(root / "run/prediction.nc")

            # Without --resume, repeating fails with FileExistsError
            res_dup = subprocess.run(
                [sys.executable, "-m", "python_lbm", "run", str(cfg_path)],
                cwd=PROJECT, capture_output=True, text=True,
            )
            self.assertNotEqual(res_dup.returncode, 0)

            # With --resume, succeeds idempotently and preserves artifacts
            res2 = subprocess.run(
                [sys.executable, "-m", "python_lbm", "run", str(cfg_path), "--resume"],
                cwd=PROJECT, capture_output=True, text=True,
            )
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertEqual(sha256_file(root / "run/prediction.nc"), before_sha)


if __name__ == "__main__":
    unittest.main()
