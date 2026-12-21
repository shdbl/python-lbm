import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

import yaml

from support import tempdir

from python_lbm import workflow
from python_lbm.batch import load_batch, run_batch
from python_lbm.config import ConfigError
from python_lbm.manifest import file_record, sha256_file

PROJECT = Path(__file__).resolve().parents[1]
MIB = 1 << 20


def tiny_integrate(out, **extra):
    section = {"out": out, "days": 1, "fast": True, "history": ["p"],
               "restart": None,
               "time_step": {"delt": 21600, "tunit": "SEC", "intcal": 0,
                             "inistp": 2}}
    section.update(extra)
    return {"integrate": section}


def write_config(root, name, payload):
    path = root / f"{name}.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf8")
    return path


def write_spec(root, names, **extra):
    spec = {"stage": "integrate",
            "jobs": [{"name": name, "config": f"{name}.json"} for name in names],
            "report": "report.json", "memory_per_job_bytes": 256 * MIB,
            "memory_limit_bytes": 1024 * MIB}
    spec.update(extra)
    path = root / "batch.json"
    path.write_text(json.dumps(spec, indent=2), encoding="utf8")
    return path


class BatchTests(unittest.TestCase):
    def test_spec_validation_and_yaml(self):
        with tempdir() as folder:
            root = Path(folder)
            write_config(root, "a", tiny_integrate("outputs/a"))
            path = write_spec(root, ["a"])
            batch = load_batch(path)
            self.assertEqual(batch["stage"], "integrate")
            self.assertEqual(batch["jobs"][0]["config"], str((root / "a.json").resolve()))
            self.assertEqual(batch["report"], str((root / "report.json").resolve()))
            with path.open("r", encoding="utf8") as stream:
                payload = yaml.safe_load(stream)
            payload.pop("report")
            yaml_path = root / "batch.yaml"
            yaml_path.write_text(yaml.safe_dump(payload), encoding="utf8")
            self.assertEqual(load_batch(yaml_path)["report"],
                             str((root / "batch.report.json").resolve()))
            bad = json.loads(path.read_text(encoding="utf8"))
            bad["unknown"] = 1
            (root / "bad.json").write_text(json.dumps(bad), encoding="utf8")
            with self.assertRaises(ConfigError):
                load_batch(root / "bad.json")
            duplicate = json.loads(path.read_text(encoding="utf8"))
            duplicate["jobs"].append({"name": "a", "config": "a.json"})
            (root / "dup.json").write_text(json.dumps(duplicate), encoding="utf8")
            with self.assertRaises(ConfigError):
                load_batch(root / "dup.json")
            heavy = json.loads(path.read_text(encoding="utf8"))
            heavy["memory_limit_bytes"] = 100 * MIB
            (root / "heavy.json").write_text(json.dumps(heavy), encoding="utf8")
            with self.assertRaises(ConfigError):
                load_batch(root / "heavy.json")

    def test_output_collision_is_rejected_before_launch(self):
        with tempdir() as folder:
            root = Path(folder)
            write_config(root, "a", tiny_integrate("outputs/same"))
            write_config(root, "b", tiny_integrate("outputs/same"))
            path = write_spec(root, ["a", "b"])
            with self.assertRaises(ConfigError):
                run_batch(path)
            self.assertFalse((root / "report.json").exists())
            self.assertFalse((root / "report.logs").exists())

    def test_nested_job_and_report_paths_are_rejected(self):
        with tempdir() as folder:
            root = Path(folder)
            write_config(root, "a", tiny_integrate("outputs"))
            write_config(root, "b", tiny_integrate("outputs/b"))
            with self.assertRaises(ConfigError):
                run_batch(write_spec(root, ["a", "b"]))
            self.assertFalse((root / "report.json").exists())
            self.assertFalse((root / "report.logs").exists())
            write_config(root, "single", tiny_integrate("results"))
            with self.assertRaises(ConfigError):
                run_batch(write_spec(root, ["single"], report="results/batch.json"))
            self.assertFalse((root / "results").exists())

    def test_preflight_failure_is_saved(self):
        with tempdir() as folder:
            root = Path(folder)
            write_config(root, "good", tiny_integrate("outputs/good"))
            write_config(root, "bad", {"integrate": {"out": "outputs/bad",
                                                     "days": 0}})
            (root / "outputs").mkdir()
            (root / "outputs/existing").mkdir()
            write_config(root, "existing", tiny_integrate("outputs/existing"))
            path = write_spec(root, ["bad", "existing", "good"], max_workers=2)
            report = run_batch(path)
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["summary"]["succeeded"], 1)
            self.assertEqual(report["summary"]["failed"], 2)
            self.assertEqual(report["summary"]["max_concurrent_jobs"], 1)
            statuses = {job["name"]: job for job in report["jobs"]}
            self.assertEqual(statuses["good"]["status"], "succeeded")
            self.assertEqual(statuses["bad"]["error"]["stage"], "preflight")
            self.assertEqual(statuses["existing"]["error"]["type"], "FileExistsError")
            saved = json.loads((root / "report.json").read_text(encoding="utf8"))
            self.assertEqual(saved["status"], "failed")
            self.assertTrue((root / "outputs/good/day01.npz").is_file())
            self.assertTrue((root / "report.logs/good.stdout.log").is_file())
            self.assertEqual(statuses["good"]["steps"], 6)
            self.assertGreater(statuses["good"]["memory_peak_bytes"], 0)
            self.assertGreater(statuses["good"]["cpu_user_seconds"], 0)

    def test_serial_and_parallel_results_are_identical(self):
        reports = {}
        for mode, workers in (("serial", 1), ("parallel", 2)):
            with tempdir() as folder:
                root = Path(folder)
                outputs = {}
                for name in ("a", "b"):
                    outputs[name] = root / "outputs" / name
                    write_config(root, name,
                                 tiny_integrate(f"outputs/{name}"))
                path = write_spec(root, ["a", "b"], max_workers=workers)
                report = run_batch(path)
                self.assertEqual(report["status"], "succeeded")
                summary = report["summary"]
                self.assertEqual(summary["succeeded"], 2)
                self.assertEqual(summary["max_concurrent_jobs"], workers)
                self.assertGreater(summary["peak_working_set_bytes"], 0)
                self.assertGreater(summary["cpu_seconds_total"], 0)
                self.assertGreater(summary["cpu_utilization_cores"], 0)
                self.assertGreater(summary["jobs_per_minute"], 0)
                self.assertGreater(summary["steps_per_second"], 0)
                self.assertEqual(summary["model_steps"], 12)
                saved = json.loads((root / "report.json").read_text(encoding="utf8"))
                self.assertEqual(saved["status"], "succeeded")
                self.assertEqual(saved["summary"], summary)
                self.assertIn("code", report["environment"])
                self.assertGreaterEqual(report["environment"]["shared_input_hashes"], 2)
                self.assertTrue(Path(report["settings"]["context"]).is_file())
                hashes = {}
                for job in report["jobs"]:
                    self.assertEqual(job["status"], "succeeded")
                    self.assertEqual(job["memory_estimate_bytes"], 256 * MIB)
                    self.assertTrue(Path(job["manifest"]).is_file())
                    self.assertTrue(Path(job["logs"]["stdout"]).is_file())
                    child = json.loads(Path(job["manifest"]).read_text(encoding="utf8"))
                    self.assertEqual(child["code"], report["environment"]["code"])
                    self.assertEqual(child["runtime"], report["environment"]["runtime"])
                    self.assertEqual(child["dependencies"],
                                     report["environment"]["dependencies"])
                    self.assertGreater(job["wall_seconds"], 0)
                    self.assertEqual(job["steps"], 6)
                    out = Path(job["output"])
                    hashes[job["name"]] = {
                        name: sha256_file(out / name)
                        for name in ("day01.npz", "basic_pressure.npy",
                                     "steps.csv", "run.json")}
                reports[mode] = (report["wall_seconds"], hashes)
        self.assertEqual(reports["serial"][1], reports["parallel"][1])
        self.assertLess(reports["parallel"][0], reports["serial"][0])

    def test_memory_budget_serializes_and_runtime_failure_is_saved(self):
        with tempdir() as folder:
            root = Path(folder)
            write_config(root, "first", tiny_integrate("outputs/first"))
            write_config(root, "broken",
                         tiny_integrate("outputs/broken", initial="missing.npz"))
            write_config(root, "last", tiny_integrate("outputs/last"))
            spec = {"stage": "integrate",
                    "jobs": [{"name": name, "config": f"{name}.json",
                              "memory_bytes": 200 * MIB}
                             for name in ("first", "broken", "last")],
                    "report": "report.json", "max_workers": 2,
                    "memory_per_job_bytes": 200 * MIB,
                    "memory_limit_bytes": 300 * MIB}
            path = root / "batch.json"
            path.write_text(json.dumps(spec, indent=2), encoding="utf8")
            report = run_batch(path)
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["summary"]["max_concurrent_jobs"], 1)
            self.assertEqual(report["summary"]["succeeded"], 2)
            self.assertEqual(report["summary"]["failed"], 1)
            statuses = {job["name"]: job for job in report["jobs"]}
            self.assertEqual(statuses["broken"]["status"], "failed")
            self.assertIsNotNone(statuses["broken"]["error"])
            self.assertTrue(statuses["broken"]["error"]["type"])
            self.assertEqual(statuses["first"]["status"], "succeeded")
            self.assertEqual(statuses["last"]["status"], "succeeded")
            self.assertTrue((root / "outputs/last/day01.npz").is_file())

    def test_memory_backfilling_starts_smaller_jobs(self):
        with tempdir() as folder:
            root = Path(folder)
            for name in ("large1", "large2", "small"):
                write_config(root, name, tiny_integrate(f"outputs/{name}"))
            spec = {"stage": "integrate",
                    "jobs": [{"name": "large1", "config": "large1.json",
                              "memory_bytes": 200 * MIB},
                             {"name": "large2", "config": "large2.json",
                              "memory_bytes": 200 * MIB},
                             {"name": "small", "config": "small.json",
                              "memory_bytes": 50 * MIB}],
                    "report": "report.json", "max_workers": 2,
                    "memory_per_job_bytes": 200 * MIB,
                    "memory_limit_bytes": 300 * MIB}
            path = root/"batch.json"
            path.write_text(json.dumps(spec, indent=2), encoding="utf8")
            report = run_batch(path)
            self.assertEqual(report["status"], "succeeded")
            self.assertEqual(report["summary"]["max_concurrent_jobs"], 2)
            jobs = {job["name"]: job for job in report["jobs"]}
            self.assertLess(jobs["small"]["started_at"], jobs["large2"]["started_at"])
            self.assertGreaterEqual(jobs["large2"]["started_at"],
                                    jobs["large1"]["finished_at"])

    def test_shared_input_hash_cache_skips_file_record(self):
        with tempdir() as folder:
            path = Path(folder) / "input.grd"
            path.write_bytes(b"cached input")
            record = file_record(path)
            result = []
            with mock.patch.object(workflow, "file_record",
                                   side_effect=AssertionError("must reuse cache")):
                workflow._hash_inputs([("steady", path)], result,
                                      {str(path.resolve()): record})
            self.assertEqual(result[0]["sha256"], record["sha256"])
            self.assertEqual(result[0]["role"], "steady")

    def test_cli_missing_spec_exits_two(self):
        result = subprocess.run(
            [sys.executable, "-m", "python_lbm.batch", "missing-batch.json"],
            cwd=PROJECT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
