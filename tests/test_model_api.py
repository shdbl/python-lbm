"""End-to-end tests for the high-level research API."""
import unittest
import subprocess
import sys
from pathlib import Path
import copy

import numpy as np
from netCDF4 import Dataset

from python_lbm import LBM, Result
from python_lbm.io import ROOT
from python_lbm.manifest import sha256_file
from support import sample_file, tempdir


class ModelAPITests(unittest.TestCase):
    def _model(self, root):
        model = LBM(workdir=root)
        model.basic_state(file=ROOT / "input/ncepwin.t42l20")
        model.heating(lon=200, lat=10, radius=(30, 15), amplitude=8,
                      sigma_peak=.5, vdil=17)
        model.configure(days=1, time_step={"delt": 240, "intcal": 0})
        return model

    def test_read_only_preflight_and_reopen_result(self):
        with tempdir() as root:
            root = Path(root)
            model = self._model(root / "inspect")
            report = model.validate()
            self.assertEqual(report["integration"]["days"], 1)
            self.assertEqual(report["integration"]["nominal_step_seconds"], 14400)
            self.assertFalse(report["integration"]["adaptive"])
            self.assertFalse(model.workdir.exists())
            self.assertTrue(all(item["exists"] for item in report["inputs"]))
            self.assertFalse(model.inspect("forcing")["manifest_exists"])
            config_path = model.save_config(root / "case.json")
            process = subprocess.run([sys.executable, "-m", "python_lbm", "validate", str(config_path)],
                                     capture_output=True, text=True)
            self.assertEqual(process.returncode, 0, process.stderr)
            import json
            self.assertEqual(json.loads(process.stdout), json.loads(json.dumps(report)))
            self.assertFalse(model.workdir.exists())
            result = model.run()
            self.assertTrue(model.inspect()["manifest_exists"])
            with self.assertRaises(FileExistsError):
                model.validate()
            reopened = Result.open(model.workdir)
            self.assertEqual(reopened.config, result.config)
            self.assertEqual(reopened.to_netcdf(), result.to_netcdf())
            self.assertEqual(Result.open(model.workdir / "integration").config, result.config)
            with reopened.to_netcdf().open("ab") as stream:
                stream.write(b"tampered")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                reopened.to_netcdf()
            missing = LBM(workdir=root / "missing").basic_state(file=root / "bad.gt3")
            self.assertFalse(missing.inspect()["inputs"][0]["exists"])
            with self.assertRaisesRegex(FileNotFoundError, "bad.gt3"):
                missing.validate()
            self.assertFalse(missing.workdir.exists())

    def test_simple_radius_existing_files_status_and_lazy_result(self):
        with tempdir() as root:
            root = Path(root)
            model = self._model(root / "status")
            model.heating(lon=200, lat=10, radius=20, amplitude=2)
            self.assertEqual(model.to_config()["forcing"]["xdil"], 20)
            self.assertEqual(model.to_config()["forcing"]["ydil"], 20)
            self.assertEqual(model.status()["basic"]["status"], "available")
            self.assertEqual(model.status()["integration"]["status"], "not_started")
            self.assertFalse(model.workdir.exists())
            model.prepare_forcing()
            self.assertEqual(model.status()["forcing"]["status"], "succeeded")
            model.integrate()
            status = model.status()
            self.assertEqual(status["integration"]["status"], "succeeded")
            self.assertEqual(status["progress"]["completed_days"], 1)
            self.assertGreater(status["progress"]["last_step"], 0)
            self.assertEqual(status["postprocess"]["status"], "not_started")
            result = model.postprocess()
            self.assertEqual(model.status()["postprocess"]["status"], "succeeded")
            config_path = model.save_config(root / "status.json")
            process = subprocess.run([sys.executable, "-m", "python_lbm", "status", str(config_path)],
                                     capture_output=True, text=True)
            self.assertEqual(process.returncode, 0, process.stderr)
            import json
            self.assertEqual(json.loads(process.stdout), model.status())
            with result.open_xarray() as ds:
                self.assertEqual(ds.sizes["day"], 1)
                np.testing.assert_array_equal(ds.u.values, result.to_xarray().u.values)
            default = LBM(workdir=root / "default")
            self.assertEqual(default.prepare_forcing(), ROOT / "input/f.t42.grd")
            self.assertEqual(default.validate("forcing")["primary"], str(ROOT / "input/f.t42.grd"))
            self.assertEqual(default.validate("basic")["outputs"], [])
            self.assertIsNone(default.forcing(enabled=False).prepare_forcing())
            self.assertEqual(default.validate("forcing")["inputs"], [])
            default.basic_state(file=root / "missing.gt3")
            with self.assertRaisesRegex(FileNotFoundError, "background file"):
                default.prepare_basic()
            default.forcing(file=root / "missing.grd")
            with self.assertRaisesRegex(FileNotFoundError, "forcing file"):
                default.prepare_forcing()
            self.assertFalse(default.workdir.exists())

    def test_high_level_and_staged_and_config_roundtrip(self):
        with tempdir() as root:
            root = Path(root)
            direct = self._model(root / "direct")
            a = direct.run()
            self.assertIsInstance(a, Result)
            self.assertEqual(a.manifest["status"], "succeeded")
            self.assertEqual(a.to_netcdf().name, "prediction.nc")
            self.assertTrue(a.to_netcdf(root / "analysis.nc").is_file())
            with self.assertRaises(FileExistsError):
                a.to_netcdf(root / "analysis.nc")
            self.assertEqual(a.to_xarray().sizes["day"], 1)
            report = a.heating_report()
            self.assertGreater(report["peak"], 0)
            self.assertLess(report["peak"], 8)
            self.assertNotEqual(report["sigma"], .5)
            self.assertTrue(direct.run(resume=True).manifest["resumed"])

            state = root / "direct/integration/day01.npz"
            original_state = (sha256_file(state), state.stat().st_mtime_ns)
            direct.output(filename="sigma.grd", nc_name="sigma.nc", opl=False)
            alternate = direct.postprocess()
            self.assertEqual(alternate.to_netcdf().name, "sigma.nc")
            self.assertEqual((sha256_file(state), state.stat().st_mtime_ns),
                             original_state)

            staged = self._model(root / "staged")
            staged.prepare_basic()
            staged.prepare_forcing()
            staged.integrate()
            b = staged.postprocess()
            self.assertEqual(b.manifest["status"], "succeeded")
            for filename in ("steps.csv", "result.grd", "day01.npz"):
                left = root / "direct/integration" / filename
                right = root / "staged/integration" / filename
                self.assertEqual(sha256_file(left), sha256_file(right))

            for suffix in (".json", ".yaml"):
                config = self._model(root / suffix[1:])
                path = config.save_config(root / ("experiment" + suffix))
                loaded = LBM.from_config(path)
                self.assertEqual(config.to_config(), loaded.to_config())
                result = loaded.run()
                self.assertEqual(result.manifest["status"], "succeeded")
                self.assertEqual(sha256_file(result.paths("result_grd")[0]),
                                 sha256_file(a.paths("result_grd")[0]))
                for filename in ("steps.csv", "result.grd", "day01.npz"):
                    self.assertEqual(sha256_file(root / suffix[1:] / "integration" / filename),
                                     sha256_file(root / "direct/integration" / filename))

            cli = self._model(root / "cli")
            path = cli.save_config(root / "cli.json")
            process = subprocess.run([sys.executable, "-W", "error", "-m", "python_lbm",
                                      "run", str(path)], capture_output=True, text=True)
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(sha256_file(root / "cli/integration/result.grd"),
                             sha256_file(a.paths("result_grd")[0]))
            for filename in ("steps.csv", "result.grd", "day01.npz"):
                self.assertEqual(sha256_file(root / "cli/integration" / filename),
                                 sha256_file(root / "direct/integration" / filename))
            staged_cli = self._model(root / "cli-staged")
            staged_cli_path = staged_cli.save_config(root / "cli-staged.json")
            for stage in ("forcing", "integrate", "postprocess"):
                process = subprocess.run(
                    [sys.executable, "-W", "error", "-m", "python_lbm",
                     stage, str(staged_cli_path)],
                    capture_output=True, text=True)
                self.assertEqual(process.returncode, 0, process.stderr)
            for filename in ("steps.csv", "result.grd", "day01.npz"):
                self.assertEqual(sha256_file(root / "cli-staged/integration" / filename),
                                 sha256_file(root / "direct/integration" / filename))
            timed = LBM(workdir=root / "timed")
            timed.basic_state(file=ROOT / "input/ncepwin.t42l20")
            timed.heating(lon=200, lat=10, radius=(30, 15), amplitude=8,
                          sigma_peak=.5, vdil=17)
            timed.configure(days=1, time_step={"delt": 40, "tunit": "MIN",
                                               "intcal": 120, "inistp": 3})
            timed_result = timed.run(dt_minutes=240)
            self.assertEqual(timed_result.manifest["status"], "succeeded")
            self.assertEqual(
                timed_result.manifest["config"]["normalized"]["integrate"]["time_step"],
                {"delt": 240, "tunit": "MIN", "intcal": 0})
            for filename in ("steps.csv", "result.grd", "day01.npz"):
                self.assertEqual(sha256_file(root / "timed/integration" / filename),
                                 sha256_file(root / "direct/integration" / filename))
            with Dataset(a.to_netcdf()) as dataset:
                dataset.set_auto_mask(False)
                for name in ("psi", "chi", "u", "v", "w", "t", "z", "p"):
                    self.assertIn(name, dataset.variables)
                self.assertEqual(dataset["u"].units, "m s-1")
                self.assertEqual(dataset["t"].units, "K")
                self.assertEqual(dataset["lev"].units, "hPa")
                self.assertEqual(dataset["lev"].positive, "down")
                self.assertEqual(dataset["p"].dimensions, ("day", "lat", "lon"))
                self.assertEqual(dataset["u"].dimensions, ("day", "lev", "lat", "lon"))
                self.assertEqual(dataset["u"].shape[1], 20)
                self.assertTrue(np.any(dataset["u"][:] == -999.))

    def test_output_on_imported_config_without_postprocess(self):
        with tempdir() as root:
            model = LBM.from_config({"integrate": {"out": str(root / "integration"),
                                                   "days": 1}})
            model.output(opl=False)
            self.assertEqual(model.to_config()["postprocess"], {"opl": False})

    def test_prepared_forcing_reused_by_run(self):
        with tempdir() as root:
            model = self._model(root)
            forcing = model.prepare_forcing()
            original = (sha256_file(forcing), forcing.stat().st_mtime_ns)
            self.assertEqual(model.prepare_forcing(resume=True), forcing)
            result = model.run(resume=True)
            self.assertIn("forcing", result.manifest["skipped_stages"])
            self.assertEqual((sha256_file(forcing), forcing.stat().st_mtime_ns), original)

    def test_generated_basic_reused_with_new_forcing(self):
        with tempdir() as root:
            root = Path(root)
            model = LBM(workdir=root / "case")
            model.basic_state(
                source="NCEP",
                cncep=str(sample_file("ncep.clim.y58-97.t42.grd")),
                calt=str(sample_file("grz.t42")))
            model.forcing(khpr=1)
            model.configure(days=1, fast=True,
                            time_step={"delt": 240, "intcal": 0})
            first = model.run()
            self.assertEqual(first.manifest["status"], "succeeded")
            basic = root / "case/basic.gt3"
            original = (sha256_file(basic), basic.stat().st_mtime_ns)
            model.forcing(out=str(root / "case/forcing2.grd"),
                          khpr=1, vamp=2)
            model.configure(out=str(root / "case/integration2"))
            second = model.run(resume=True)
            self.assertEqual(second.manifest["status"], "succeeded")
            self.assertEqual(second.manifest["skipped_stages"], ["basic"])
            self.assertEqual((sha256_file(basic), basic.stat().st_mtime_ns), original)
            self.assertTrue((root / "case/forcing2.grd").is_file())
            self.assertTrue((root / "case/integration2/day01.npz").is_file())

    def test_real_heating_array_roundtrip_and_file_equivalence(self):
        from python_lbm import Result
        from python_lbm.config import ConfigError, validate_config
        from python_lbm.era5 import prepare_heating, write_pattern
        from python_lbm.workflow import run_stage

        with tempdir() as root:
            pattern = np.zeros((64, 128))
            pattern[30, 10] = -3
            model = self._model(root / "array")
            from unittest.mock import patch
            with patch("python_lbm.era5.prepare_heating", side_effect=AssertionError("eager input")):
                model.real_heating(pattern, units="K/day", assume_target=True,
                                   kvpr=3, vamp=1)
            before = model.to_config()
            pattern[:] = 99
            from python_lbm.forcing_conversion import _load_input
            reference = before["forcing"]["real_heat_input"]["source"]
            self.assertEqual(reference["kind"], "netcdf_snapshot")
            self.assertTrue(Path(reference["path"]).is_file())
            self.assertEqual(_load_input(reference)[30][10], -3)
            self.assertFalse((root / "array/forcing.grd").exists())
            self.assertFalse((root / "array/integration").exists())
            for extension in ("json", "yaml"):
                path = model.save_config(root / ("array." + extension))
                self.assertEqual(LBM.from_config(path).to_config(), before)
            model.prepare_forcing()
            model.prepare_forcing(resume=True)
            result = model.run(resume=True)
            report = result.heating_report()
            self.assertAlmostEqual(report["peak"], -3, places=6)
            self.assertEqual(report["index"][1:], [30, 10])
            import json
            sidecar = result.paths("forcing_real_heat_provenance")[0]
            self.assertEqual(json.loads(sidecar.read_text(encoding="utf8"))["pattern"]
                             ["source"]["kind"], "numpy.ndarray")

            source = _load_input(reference)
            values, provenance = prepare_heating(source, units="K/day", assume_target=True)
            raw_path = root / "pattern.gt"
            write_pattern(raw_path, values, provenance)
            file_config = copy.deepcopy(before)
            file_config["forcing"].pop("real_heat_input")
            file_config["forcing"]["real_heat"] = str(raw_path)
            file_config["forcing"]["out"] = str(root / "file.grd")
            expected = run_stage("forcing", {"forcing": file_config["forcing"]}, root)
            self.assertEqual(sha256_file(root / "file.grd"),
                             sha256_file(result.paths("forcing_grd")[0]))
            self.assertEqual(Result(expected).heating_report()["peak"], report["peak"])

            invalid = copy.deepcopy(before)
            invalid["forcing"]["real_heat_input"]["source"] = {
                "kind":"array", "dtype":"float64", "values":[[float("nan")]]}
            with self.assertRaises(ConfigError):
                validate_config(invalid)
            invalid = copy.deepcopy(file_config)
            invalid["forcing"]["real_heat"] = [[0]]
            with self.assertRaises(ConfigError):
                validate_config(invalid)
            with result.paths("forcing_grd")[0].open("ab") as stream:
                stream.write(b"changed")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                result.heating_report()

    def test_basic_months_and_conflicts(self):
        with tempdir() as root:
            root = Path(root)
            model = LBM(workdir=root)
            model.basic_state(source="NCEP", months=[12, 1, 2],
                              cncep="month.grd", calt="terrain.gt3")
            config = model.to_config()
            self.assertEqual(config["basic"]["kmo"], 12)
            self.assertEqual(config["basic"]["navg"], 3)
            self.assertTrue(Path(config["basic"]["cncep"]).is_absolute())
            with self.assertRaises(ValueError):
                model.basic_state(source="NCEP", months=[12, 2], cncep="month.grd")
            with self.assertRaises(ValueError):
                model.heating(lon=0, lat=91, radius=(10, 10), amplitude=1)
            with self.assertRaisesRegex(ValueError, r"integrate\.basic_state.*source="):
                model.basic_state(file=ROOT / "input/ncepwin.t42l20",
                                  source="NCEP", cncep="month.grd")
            with self.assertRaisesRegex(ValueError,
                                        r"basic_state\(months=\.\.\.\) conflicts with basic\.kmo"):
                model.basic_state(source="NCEP", months=[12, 1], kmo=12,
                                  cncep="month.grd")
            with self.assertRaisesRegex(ValueError,
                                        r"basic_state\(zonal_mean=\.\.\.\) conflicts with basic\.ozm"):
                model.basic_state(source="NCEP", cncep="month.grd", zonal_mean=True,
                                  ozm=True)
            with self.assertRaisesRegex(ValueError,
                                        r"months= \(basic\.kmo/basic\.navg\)"):
                model.basic_state(file=ROOT / "input/ncepwin.t42l20", months=[12, 1])
            with self.assertRaisesRegex(ValueError, r"zonal_mean= \(basic\.ozm\)"):
                model.basic_state(file=ROOT / "input/ncepwin.t42l20",
                                  zonal_mean=True)
            with self.assertRaisesRegex(ValueError, r"forcing\.hamp"):
                model.heating(lon=0, lat=0, radius=(10, 10), amplitude=1,
                              hamp=2)
            with self.assertRaisesRegex(ValueError, r"real_heating\(\) arguments conflict.*forcing\.real_heat"):
                model.real_heating("unused", real_heat=[1])

    def test_duration_and_end_date_without_explicit_days(self):
        from python_lbm.planning import _integration_days
        for settings in ({"duration": 2},
                         {"end_date": [0, 1, 3, 0, 0, 0]}):
            model = LBM().configure(**settings)
            integration = model.to_config()["integrate"]
            self.assertEqual(_integration_days(integration), 2)
            with self.assertRaisesRegex(ValueError, "integrate.days"):
                model.configure(days=1).to_config()
        self.assertEqual(_integration_days(LBM().to_config()["integrate"]), 30)

    def test_conflict_sources_and_relocated_config(self):
        with tempdir() as root:
            root = Path(root)
            model = self._model(root / "case")
            with self.assertRaisesRegex(ValueError,
                                        r"integrate\.steady.*forcing\.khpr"):
                model.forcing(file=ROOT / "input/f.t42.grd", khpr=1)
            config = self._model(root / "relocated-source")
            saved = config.save_config(root / "case.yaml")
            moved = root / "elsewhere/case.yaml"
            moved.parent.mkdir(parents=True)
            moved.write_bytes(saved.read_bytes())
            self.assertEqual(LBM.from_config(moved).to_config(), config.to_config())
            dated = LBM.from_config({
                "integrate": {
                    "out": str(root / "dated/integration"),
                    "start_date": [0, 1, 1, 0, 0, 0],
                    "end_date": [0, 1, 2, 0, 0, 0],
                }})
            with self.assertRaisesRegex(ValueError,
                                        r"integrate\.days.*integrate\.end_date"):
                dated.run(days=1)
