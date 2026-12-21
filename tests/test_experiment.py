import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

import yaml

from support import tempdir
from support import sample_file

from python_lbm import Experiment, load_experiment, run_experiment
from python_lbm.config import ConfigError, validate_config
from python_lbm.experiment import read_config
from python_lbm.io import ROOT

PROJECT = Path(__file__).resolve().parents[1]
NCEP = sample_file("ncep.clim.y58-97.t42.grd")
TERRAIN = sample_file("grz.t42")
BASIC = ROOT / "input/ncepwin.t42l20"
STEADY = ROOT / "input/f.t42.grd"


def base_config(out="run"):
    return {
        "basic": {"cncep": str(NCEP), "calt": str(TERRAIN),
                  "cbs0": "basic/cbs0.grd", "cbs": "basic/cbs.grd"},
        "forcing": {"out": "forcing/f.grd", "khpr": 1},
        "integrate": {"out": out, "days": 1, "fast": True, "history": ["p"],
                      "restart": None,
                      "time_step": {"delt": 21600, "tunit": "SEC",
                                    "intcal": 0, "inistp": 2}},
        "postprocess": {"opl": False},
    }


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class LoadingTests(unittest.TestCase):
    def test_json_yaml_equal_and_metadata(self):
        with tempdir() as folder:
            root = Path(folder)
            raw = base_config()
            (root/"case.json").write_text(json.dumps(raw), encoding="utf8")
            (root/"case.yaml").write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf8")
            json_exp = load_experiment(root/"case.json")
            yaml_exp = load_experiment(root/"case.yaml")
            self.assertIsInstance(json_exp, Experiment)
            self.assertEqual(dict(json_exp), dict(yaml_exp))
            self.assertEqual(json_exp["integrate"]["out"], str(root/"run"))
            self.assertEqual(json_exp.declared, raw)
            self.assertEqual(yaml_exp.declared, raw)
            self.assertEqual(json_exp.format, "json")
            self.assertEqual(yaml_exp.format, "yaml")
            self.assertEqual(json_exp.source_path, (root/"case.json").resolve())
            self.assertEqual(yaml_exp.base_dir, root.resolve())

    def test_mapping_base_dir_and_api_run(self):
        with tempdir() as folder:
            root = Path(folder)
            config = {"forcing": {"out": "f.grd", "khpr": 1}}
            loaded = load_experiment(config, base_dir=root)
            self.assertEqual(loaded["forcing"]["out"], str(root/"f.grd"))
            self.assertIsNone(loaded.source_path)
            self.assertEqual(loaded.format, "mapping")
            original = {"forcing": {"out": "f2.grd", "khpr": 1}}
            manifest = run_experiment(original, "forcing", base_dir=root)
            self.assertEqual(manifest["status"], "succeeded")
            self.assertEqual(manifest["config"]["format"], "mapping")
            self.assertIsNone(manifest["config"]["path"])
            self.assertEqual(manifest["config"]["declared"]["forcing"]["out"], "f2.grd")
            self.assertEqual(manifest["config"]["normalized"]["forcing"]["out"],
                             str(root/"f2.grd"))
            self.assertTrue((root/"f2.grd.manifest.json").is_file())

    def test_schema_version_and_unknown_section(self):
        with tempdir() as folder:
            root = Path(folder)
            raw = base_config()
            raw["schema_version"] = 1
            (root/"one.json").write_text(json.dumps(raw), encoding="utf8")
            self.assertEqual(load_experiment(root/"one.json")["schema_version"], 1)
            for version, expected in ((2, "schema_version"), (True, "schema_version"),
                                      (1.0, "schema_version")):
                bad = dict(raw, schema_version=version)
                with self.assertRaises(ConfigError) as caught:
                    validate_config(bad)
                self.assertEqual(caught.exception.path, expected)

    def test_error_pointer_source_expected_actual(self):
        with tempdir() as folder:
            root = Path(folder)
            raw = base_config()
            raw["integrate"]["time_step"]["delt"] = "40"
            path = root/"bad.json"
            path.write_text(json.dumps(raw), encoding="utf8")
            with self.assertRaises(ConfigError) as caught:
                load_experiment(path)
            exc = caught.exception
            self.assertEqual(exc.path, "integrate.time_step.delt")
            self.assertEqual(exc.pointer, "/integrate/time_step/delt")
            self.assertEqual(exc.source, str(path.resolve()))
            self.assertEqual(exc.actual, "40")
            self.assertIn("integrate.time_step.delt", str(exc))
            self.assertIn(str(path.resolve()), str(exc))
            raw["integrate"]["time_step"]["delt"] = 0
            path.write_text(json.dumps(raw), encoding="utf8")
            with self.assertRaises(ConfigError) as caught:
                run_experiment(path, "integrate")
            self.assertEqual(caught.exception.pointer, "/integrate/time_step/delt")
            self.assertEqual(caught.exception.actual, 0)
            self.assertIsNotNone(caught.exception.expected)

    def test_duplicate_keys_tags_and_dates(self):
        with tempdir() as folder:
            root = Path(folder)
            (root/"dup.json").write_text('{"a": 1, "a": 2}', encoding="utf8")
            with self.assertRaises(ConfigError) as caught:
                read_config(root/"dup.json")
            self.assertIn("duplicate JSON key", str(caught.exception))
            (root/"dup.yaml").write_text("integrate:\n  out: a\n  out: b\n", encoding="utf8")
            with self.assertRaises(ConfigError) as caught:
                read_config(root/"dup.yaml")
            self.assertEqual(caught.exception.source, str((root/"dup.yaml").resolve()))
            self.assertIn("duplicate YAML key", str(caught.exception))
            (root/"tag.yaml").write_text("a: !custom 1\n", encoding="utf8")
            with self.assertRaises(ConfigError) as caught:
                read_config(root/"tag.yaml")
            self.assertIn("invalid YAML", str(caught.exception))
            (root/"key.yaml").write_text("1: value\n", encoding="utf8")
            with self.assertRaises(ConfigError) as caught:
                read_config(root/"key.yaml")
            self.assertIn("must be strings", str(caught.exception))
            (root/"date.yaml").write_text("start_date: 2020-01-01\n", encoding="utf8")
            parsed = read_config(root/"date.yaml")
            self.assertEqual(parsed["start_date"], "2020-01-01")


class EquivalentRunTests(unittest.TestCase):
    def test_json_yaml_artifacts_equal_and_loaded_api_manifest(self):
        with tempdir() as folder:
            root = Path(folder)
            manifests = {}
            for kind, suffix in (("json", ".json"), ("yaml", ".yaml")):
                case = root/kind
                case.mkdir()
                raw = base_config()
                path = case/("case"+suffix)
                if kind == "json":
                    path.write_text(json.dumps(raw), encoding="utf8")
                else:
                    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf8")
                manifests[kind] = run_experiment(path, "run")
            for name in ("basic_pressure.npy", "day01.npz", "run.json", "steps.csv",
                         "result.grd", "prediction.nc"):
                self.assertEqual(digest(root/"json/run"/name), digest(root/"yaml/run"/name), name)
            for name in ("basic/cbs0.grd", "basic/cbs.grd", "forcing/f.grd"):
                self.assertEqual(digest(root/"json"/name), digest(root/"yaml"/name), name)
            left, right = manifests["json"], manifests["yaml"]
            self.assertEqual(left["status"], right["status"])
            self.assertEqual(left["config"]["declared"], right["config"]["declared"])
            self.assertEqual(left["config"]["declared_sha256"], right["config"]["declared_sha256"])
            self.assertEqual(left["config"]["format"], "json")
            self.assertEqual(right["config"]["format"], "yaml")
            self.assertEqual(sorted(x["kind"] for x in left["outputs"]),
                             sorted(x["kind"] for x in right["outputs"]))

    def test_loaded_experiment_runs_its_source(self):
        with tempdir() as folder:
            root = Path(folder)
            raw = {"integrate": {"out": "out", "days": 1, "fast": True,
                                 "basic_state": str(BASIC), "steady": str(STEADY),
                                 "history": ["p"], "restart": None,
                                 "time_step": {"delt": 21600, "tunit": "SEC",
                                               "intcal": 0, "inistp": 2}}}
            path = root/"case.json"
            path.write_text(json.dumps(raw), encoding="utf8")
            loaded = load_experiment(path, stage="integrate")
            manifest = run_experiment(loaded, "integrate")
            self.assertEqual(manifest["status"], "succeeded")
            self.assertEqual(manifest["config"]["path"], str(path.resolve()))
            self.assertEqual(manifest["config"]["format"], "json")
            self.assertEqual(manifest["config"]["declared"]["integrate"]["out"], "out")
            self.assertEqual(manifest["config"]["normalized"]["integrate"]["out"],
                             str(root/"out"))
            self.assertTrue((root/"out/day01.npz").is_file())

    def test_api_cli_same_integrate_artifacts(self):
        with tempdir() as folder:
            root = Path(folder)
            configs = {}
            for kind in ("api", "cli"):
                case = root/kind
                case.mkdir()
                raw = {"integrate": {"out": "out", "days": 1, "fast": True,
                                     "basic_state": str(BASIC), "steady": str(STEADY),
                                     "history": ["p"], "restart": None,
                                     "time_step": {"delt": 21600, "tunit": "SEC",
                                                   "intcal": 0, "inistp": 2}}}
                path = case/"case.json"
                path.write_text(json.dumps(raw), encoding="utf8")
                configs[kind] = path
            api_manifest = run_experiment(configs["api"], "integrate")
            result = subprocess.run([sys.executable, "-m", "python_lbm", "integrate",
                                     str(configs["cli"])],
                                    cwd=PROJECT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            cli_manifest = json.loads((root/"cli/out/manifest.json").read_text(encoding="utf8"))
            self.assertEqual(api_manifest["status"], cli_manifest["status"])
            self.assertEqual(api_manifest["config"]["declared"],
                             cli_manifest["config"]["declared"])
            self.assertEqual(api_manifest["config"]["declared_sha256"],
                             cli_manifest["config"]["declared_sha256"])
            for name in ("day01.npz", "run.json", "steps.csv"):
                self.assertEqual(digest(root/"api/out"/name), digest(root/"cli/out"/name), name)


class CommandLineTests(unittest.TestCase):
    def test_cli_yaml_uses_config_directory(self):
        with tempdir() as folder:
            root = Path(folder)
            raw = {"integrate": {"out": "out", "days": 1, "fast": True,
                                 "basic_state": str(BASIC), "steady": str(STEADY),
                                 "history": ["p"], "restart": None,
                                 "time_step": {"delt": 21600, "tunit": "SEC",
                                               "intcal": 0, "inistp": 2}},
                   "postprocess": {"opl": False}}
            path = root/"config.yaml"
            path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf8")
            result = subprocess.run([sys.executable, "-m", "python_lbm", "integrate", str(path)],
                                    cwd=PROJECT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads((root/"out/manifest.json").read_text(encoding="utf8"))
            self.assertEqual(manifest["status"], "succeeded")
            self.assertEqual(manifest["config"]["format"], "yaml")
            self.assertEqual(manifest["config"]["path"], str(path.resolve()))
            self.assertEqual(manifest["config"]["declared"]["integrate"]["out"], "out")
            self.assertEqual(manifest["config"]["normalized"]["integrate"]["out"],
                             str(root/"out"))
            self.assertEqual(manifest["config"]["sha256"], digest(path))
            self.assertTrue((root/"out/day01.npz").is_file())
            self.assertFalse((PROJECT/"out/day01.npz").exists())

    def test_cli_bad_yaml_reports_source(self):
        with tempdir() as folder:
            root = Path(folder)
            path = root/"bad.yaml"
            path.write_text("integrate:\n  out: a\n  out: b\n", encoding="utf8")
            result = subprocess.run([sys.executable, "-m", "python_lbm", "integrate", str(path)],
                                    cwd=PROJECT, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("duplicate YAML key", result.stderr)
            self.assertIn(str(path.resolve()), result.stderr)


class SchemaTests(unittest.TestCase):
    def test_schema_and_examples(self):
        schema_path = PROJECT/"python_lbm/experiment.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf8"))
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertFalse(schema["additionalProperties"])
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema is optional")
        jsonschema.Draft202012Validator.check_schema(schema)
        validator = jsonschema.Draft202012Validator(schema)
        paths = [PROJECT/"experiment.example.json",
                 PROJECT/"experiment.scheduled.example.json"]
        paths += sorted((PROJECT/"experiments").glob("*.json"))
        for path in paths:
            raw = read_config(path)
            errors = list(validator.iter_errors(raw))
            self.assertEqual(errors, [], f"{path.name}: {errors[:1]}")
            validate_config(raw)
        errors = list(validator.iter_errors({"bogus": {}}))
        self.assertTrue(errors)
        errors = list(validator.iter_errors({"integrate": {"out": "x", "time_step": {"delt": 0}}}))
        self.assertTrue(errors)
        for bad in ({"forcing": {"out": "x", "khpr": 5}},
                    {"forcing": {"out": "x", "khpr": 1, "real_heat": "p.grd"}},
                    {"forcing": {"out": "x", "kvpr": 5}},
                    {"basic": {"cncep": "n"}},
                    {"basic": {"cncep": "n", "cecm": "e"}}):
            self.assertTrue(list(validator.iter_errors(bad)), bad)

    def test_dependencies_declare_pyyaml(self):
        text = (PROJECT/"requirements.txt").read_text(encoding="utf8")
        self.assertIn("PyYAML", text)
        self.assertIn("numpy", text)


if __name__ == "__main__":
    unittest.main()
