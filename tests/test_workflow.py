import json
from pathlib import Path
import subprocess
import sys
import unittest
import numpy as np

from support import sample_file, tempdir

from python_lbm import workflow
from python_lbm.config import ConfigError
from python_lbm.io import ROOT, write_records
from python_lbm.manifest import sha256_file
from python_lbm.workflow import run_stage

PROJECT = Path(__file__).resolve().parents[1]
NCEP = sample_file("ncep.clim.y58-97.t42.grd")
TERRAIN = sample_file("grz.t42")
BASIC = ROOT / "input/ncepwin.t42l20"
STEADY = ROOT / "input/f.t42.grd"


def stage_config(out="run", *, with_basic=False, with_forcing=False):
    config = {"integrate": {"out": out, "days": 1, "fast": True,
                            "history": ["p"], "restart": None,
                            "time_step": {"delt": 21600, "tunit": "SEC",
                                          "intcal": 0, "inistp": 2}}}
    if with_basic:
        config["basic"] = {"cncep": str(NCEP), "calt": str(TERRAIN),
                           "cbs0": "basic/cbs0.grd", "cbs": "basic/cbs.grd"}
    if with_forcing:
        config["forcing"] = {"out": "forcing/f.grd", "khpr": 1}
    if with_basic or with_forcing:
        config["postprocess"] = {"opl": False}
    return config


class ManifestTests(unittest.TestCase):
    def test_manifest_contract_and_paths(self):
        with tempdir() as folder:
            root = Path(folder)
            config = stage_config()
            manifest = run_stage("integrate", config, root)
            self.assertEqual(manifest["schema_version"], 1)
            self.assertEqual(manifest["stage"], "integrate")
            self.assertEqual(manifest["status"], "succeeded")
            self.assertTrue(manifest["run_id"])
            self.assertTrue(manifest["started_at"])
            self.assertTrue(manifest["finished_at"])
            self.assertIsNone(manifest["error"])
            self.assertGreater(manifest["timing"]["wall_seconds"], 0)
            self.assertEqual(manifest["config"]["declared"]["integrate"]["out"], "run")
            self.assertEqual(manifest["config"]["normalized"]["integrate"]["out"],
                             str(root/"run"))
            self.assertEqual(len(manifest["config"]["sha256"]), 64)
            self.assertEqual(set(manifest["code"]), {"git_commit", "git_dirty", "package_version"})
            self.assertIn("python_version", manifest["runtime"])
            self.assertIn("numpy", manifest["dependencies"])
            self.assertIn("OPENBLAS_NUM_THREADS", manifest["environment"])
            self.assertEqual({item["role"] for item in manifest["inputs"]},
                             {"basic_state", "steady"})
            for item in manifest["inputs"]:
                self.assertEqual(item["sha256"], sha256_file(item["path"]))
                self.assertEqual(item["size"], Path(item["path"]).stat().st_size)
            self.assertTrue(Path(manifest["logs"]["stdout"]).is_file())
            self.assertTrue(Path(manifest["logs"]["stderr"]).is_file())
            names = {x["path"] for x in manifest["outputs"]}
            self.assertIn(str((root/"run/day01.npz").resolve()), names)
            self.assertIn(str((root/"run/stdout.log").resolve()), names)
            self.assertNotIn(str((root/"run/manifest.json").resolve()), names)
            saved = json.loads((root/"run/manifest.json").read_text(encoding="utf8"))
            self.assertEqual(saved["status"], "succeeded")
            self.assertEqual(saved["run_id"], manifest["run_id"])

    def test_no_overwrite_keeps_existing_artifacts(self):
        with tempdir() as folder:
            root = Path(folder)
            config = {"forcing": {"out": "f.grd", "khpr": 1}}
            manifest = run_stage("forcing", config, root)
            self.assertEqual(manifest["stage"], "forcing")
            self.assertEqual({x["kind"] for x in manifest["outputs"]},
                             {"forcing_grd", "log"})
            self.assertTrue((root/"f.grd.manifest.json").is_file())
            before = {p.name: sha256_file(p) for p in root.iterdir() if p.is_file()}
            with self.assertRaises(FileExistsError):
                run_stage("forcing", config, root)
            after = {p.name: sha256_file(p) for p in root.iterdir() if p.is_file()}
            self.assertEqual(before, after)

    def test_atomic_records_do_not_leave_partial_output(self):
        with tempdir() as folder:
            root = Path(folder)
            destination = root/"partial.grd"
            def chunks():
                yield b"first"
                raise RuntimeError("interrupted")
            with self.assertRaises(RuntimeError):
                write_records(destination, chunks())
            self.assertFalse(destination.exists())
            self.assertEqual(list(root.glob(".*.tmp")), [])
            write_records(destination, [b"first"])
            digest = sha256_file(destination)
            with self.assertRaises(FileExistsError):
                write_records(destination, [b"second"])
            self.assertEqual(sha256_file(destination), digest)

    def test_failed_manifest_and_repeat_isolation(self):
        with tempdir() as folder:
            root = Path(folder)
            config = {"integrate": {"out": "out", "days": 1, "fast": True,
                                     "basic_state": "missing.grd",
                                     "steady": str(STEADY)}}
            with self.assertRaises(FileNotFoundError):
                run_stage("integrate", config, root)
            path = root/"out/manifest.json"
            manifest = json.loads(path.read_text(encoding="utf8"))
            self.assertEqual(manifest["status"], "failed")
            self.assertIsNotNone(manifest["error"])
            self.assertEqual(manifest["error"]["type"], "FileNotFoundError")
            self.assertEqual(manifest["error"]["exit_code"], 1)
            self.assertTrue(Path(manifest["error"]["traceback_file"]).is_file())
            self.assertIn("FileNotFoundError", Path(manifest["error"]["traceback_file"]).read_text(encoding="utf8"))
            self.assertIn("error", manifest["inputs"][0])
            self.assertTrue(any(x["kind"] == "log" for x in manifest["outputs"]))
            before = sha256_file(path)
            with self.assertRaises(FileExistsError):
                run_stage("integrate", config, root)
            self.assertEqual(sha256_file(path), before)

    def test_failed_run_lists_partial_artifacts(self):
        with tempdir() as folder:
            root = Path(folder)
            (root/"bad.grd").write_bytes(b"not a pattern")
            config = stage_config(with_basic=True, with_forcing=True)
            config["forcing"].update({"khpr": 5, "real_heat": "bad.grd"})
            with self.assertRaises(ValueError):
                run_stage("run", config, root)
            manifest = json.loads((root/"run/manifest.json").read_text(encoding="utf8"))
            self.assertEqual(manifest["status"], "failed")
            names = {Path(x["path"]).name for x in manifest["outputs"]}
            self.assertIn("cbs0.grd", names)
            self.assertIn("cbs.grd", names)
            self.assertIn("stdout.log", names)
            self.assertNotIn("result.grd", names)

    def test_integrate_and_postprocess_are_independent(self):
        with tempdir() as folder:
            root = Path(folder)
            config = {"integrate": {"out": "out", "days": 1, "fast": True,
                                     "history": ["p"], "restart": None,
                                     "time_step": {"delt": 21600, "tunit": "SEC",
                                                   "intcal": 0, "inistp": 2}},
                      "postprocess": {"opl": False}}
            first = run_stage("integrate", config, root)
            second = run_stage("postprocess", config, root)
            self.assertEqual(first["status"], "succeeded")
            self.assertEqual(second["status"], "succeeded")
            self.assertTrue((root/"out/result.grd").is_file())
            self.assertTrue((root/"out/prediction.nc").is_file())
            self.assertTrue((root/"out/postprocess.manifest.json").is_file())
            self.assertEqual(second["config"]["normalized"]["integrate"]["out"],
                             str(root/"out"))
            inputs = {item["role"]: item for item in second["inputs"]}
            self.assertEqual(inputs["run_metadata"]["sha256"],
                             sha256_file(root/"out/run.json"))
            self.assertEqual(inputs["daily_state:day01"]["sha256"],
                             sha256_file(root/"out/day01.npz"))

    def test_postprocess_resume_checks_actual_pressure_snapshot(self):
        with tempdir() as folder:
            root = Path(folder)
            config = stage_config()
            config["integrate"]["basic_state"] = str(BASIC)
            config["postprocess"] = {"opl": True}
            run_stage("integrate", config, root)
            result = run_stage("postprocess", config, root)
            snapshot = root / "run/basic_pressure.npy"
            inputs = {item["role"]: item for item in result["inputs"]}
            self.assertEqual(inputs["basic_pressure"]["sha256"], sha256_file(snapshot))
            self.assertNotIn("basic_state", inputs)
            self.assertTrue(run_stage("postprocess", config, root, resume=True)["resumed"])
            np.save(snapshot, np.load(snapshot) * 0.95)
            with self.assertRaisesRegex(ValueError, "input mismatch on resume for basic_pressure"):
                run_stage("postprocess", config, root, resume=True)

    def test_generated_history_run_and_staged_pressure_provenance(self):
        with tempdir() as folder:
            root = Path(folder)
            config = stage_config("direct")
            config["integrate"].update(basic_state=str(BASIC), history_files={"t": {}})
            config["postprocess"] = {"opl": True}
            direct = run_stage("run", config, root)
            self.assertEqual(direct["status"], "succeeded")
            self.assertNotIn("postprocess_source:t", {r["role"] for r in direct["inputs"]})
            config["integrate"]["out"] = "staged"
            run_stage("integrate", config, root)
            staged = run_stage("postprocess", config, root)
            inputs = {r["role"]:r for r in staged["inputs"]}
            self.assertIn("postprocess_source:t", inputs)
            self.assertIn("basic_pressure", inputs)
            self.assertEqual((root/"direct/result.grd").read_bytes(),
                             (root/"staged/result.grd").read_bytes())
            pressure = root/"staged/basic_pressure.npy"
            np.save(pressure, np.load(pressure)*0.95)
            with self.assertRaisesRegex(ValueError, "input mismatch on resume for basic_pressure"):
                run_stage("postprocess", config, root, resume=True)

    def test_postprocess_inputs_read_days_from_run_json(self):
        with tempdir() as folder:
            root = Path(folder)
            out = root/"out"
            out.mkdir()
            (out/"run.json").write_text(json.dumps({"days": 2}), encoding="utf8")
            integration = {"out": str(out), "days": 5}
            config = {"integrate": integration, "postprocess": {"opl": False}}
            entries = workflow._postprocess_inputs(config, integration, True)
            paths = {role: path for role, path in entries}
            self.assertEqual(paths["run_metadata"], out/"run.json")
            self.assertEqual(paths["daily_state:day01"], out/"day01.npz")
            self.assertEqual(paths["daily_state:day02"], out/"day02.npz")
            self.assertNotIn("daily_state:day03", paths)

    def test_history_defaults_file_is_used_by_postprocess(self):
        with tempdir() as folder:
            root = Path(folder)
            config = {"integrate": {
                "out": "out", "days": 1, "fast": True, "history": ["p"],
                "history_files": {"p": {}}, "history_defaults": {"file": "hist.grd"},
                "restart": None,
                "time_step": {"delt": 21600, "tunit": "SEC", "intcal": 0, "inistp": 2}},
                "postprocess": {"opl": False}}
            first = run_stage("integrate", config, root)
            self.assertEqual(first["status"], "succeeded")
            self.assertTrue((root/"out/hist.grd").is_file())
            self.assertFalse((root/"out/p").exists())
            second = run_stage("postprocess", config, root)
            self.assertEqual(second["status"], "succeeded")
            self.assertTrue((root/"out/result.grd").is_file())
            self.assertTrue((root/"out/prediction.nc").is_file())

    def test_run_output_collision_rejected_before_creation(self):
        with tempdir() as folder:
            root = Path(folder)
            config = stage_config()
            config["postprocess"] = {"opl": False, "filename": "steps.csv"}
            with self.assertRaises(ValueError):
                run_stage("run", config, root)
            self.assertFalse((root/"run").exists())


class EndToEndEquivalenceTests(unittest.TestCase):
    def test_run_equals_independent_stages(self):
        with tempdir() as folder:
            root = Path(folder)
            combined_config = stage_config(with_basic=True, with_forcing=True)
            combined = root/"combined"
            combined.mkdir()
            whole = run_stage("run", combined_config, combined)
            single = root/"single"
            single.mkdir()
            parts = {name: run_stage(name, stage_config(with_basic=True, with_forcing=True), single)
                     for name in ("basic", "forcing", "integrate", "postprocess")}
            self.assertEqual(whole["status"], "succeeded")
            self.assertTrue(all(m["status"] == "succeeded" for m in parts.values()))
            for name in ("basic_pressure.npy", "day01.npz", "run.json", "steps.csv",
                         "result.grd", "prediction.nc"):
                self.assertEqual(sha256_file(combined/"run"/name),
                                 sha256_file(single/"run"/name), name)
            self.assertEqual(sha256_file(combined/"basic/cbs0.grd"),
                             sha256_file(single/"basic/cbs0.grd"))
            self.assertEqual(sha256_file(combined/"forcing/f.grd"),
                             sha256_file(single/"forcing/f.grd"))
            # The generated basic state and forcing in the composite run are
            # exactly the inputs hashed by the standalone integrate stage.
            generate_inputs = {i["role"]: i["sha256"] for i in parts["integrate"]["inputs"]}
            outputs = {Path(x["path"]).name: x for x in whole["outputs"]}
            self.assertEqual(generate_inputs["basic_state"], outputs["cbs0.grd"]["sha256"])
            self.assertEqual(generate_inputs["steady"], outputs["f.grd"]["sha256"])
            self.assertEqual(whole["config"]["declared"],
                             parts["integrate"]["config"]["declared"])
            self.assertEqual({x["kind"] for x in whole["outputs"]},
                             {"basic_grd", "basic_columns", "forcing_grd", "log", "basic_pressure",
                              "daily_state", "run_metadata", "steps", "result_grd",
                              "netcdf", "checkpoint", "stage_manifest", "stage_log"})
            for stage, filename in (("basic", "basic/cbs0.grd.manifest.json"),
                                    ("forcing", "forcing/f.grd.manifest.json")):
                child = json.loads((combined / filename).read_text(encoding="utf8"))
                self.assertEqual(child["stage"], stage)
                self.assertEqual(child["status"], "succeeded")


class CommandLineTests(unittest.TestCase):
    def test_cli_uses_config_directory_and_records_command(self):
        with tempdir() as folder:
            root = Path(folder)
            config = {"integrate": {"out": "out", "days": 1, "fast": True,
                                     "basic_state": str(BASIC), "steady": str(STEADY),
                                     "history": ["p"], "restart": None,
                                     "time_step": {"delt": 21600, "tunit": "SEC",
                                                   "intcal": 0, "inistp": 2}}}
            path = root/"config.json"
            path.write_text(json.dumps(config), encoding="utf8")
            result = subprocess.run([sys.executable, "-m", "python_lbm", "integrate", str(path)],
                                    cwd=PROJECT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads((root/"out/manifest.json").read_text(encoding="utf8"))
            self.assertEqual(manifest["config"]["path"], str(path))
            self.assertEqual(manifest["config"]["sha256"], sha256_file(path))
            self.assertIn("integrate", manifest["command"])
            self.assertIn(str(path), manifest["command"])
            self.assertTrue((root/"out/day01.npz").is_file())
            self.assertFalse((PROJECT/"out/day01.npz").exists())


if __name__ == "__main__":
    unittest.main()
