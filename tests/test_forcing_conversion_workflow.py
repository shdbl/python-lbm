"""Phase 3 configurable conversion, staged provenance and research API."""
import json
from pathlib import Path
import unittest

import numpy as np
import xarray as xr

from python_lbm import LBM
from python_lbm.config import ConfigError, validate_config
from python_lbm.forcing_v1 import CANONICAL_UNITS, convert_forcing
from python_lbm.io import ROOT
from python_lbm.workflow import run_stage
from python_lbm.manifest import sha256_file
from support import tempdir
from test_forcing_v2 import dataarray, META, PS, TERRAIN


def small_heating():
    result = dataarray() * 1e-6
    result.attrs["units"] = "K s-1"
    return result


def experiment(root):
    return LBM(workdir=root).basic_state(file=ROOT / "input/ncepwin.t42l20").configure(
        days=1, time_step={"delt": 240, "intcal": 0})


class ForcingConversionWorkflowTests(unittest.TestCase):
    def test_sigma_source_runs_and_resumes_with_sidecar(self):
        with tempdir() as folder:
            root = Path(folder)
            model = experiment(root).forcing(source=ROOT/"input/f.t42.grd",
                                             units=CANONICAL_UNITS)
            dest = root/"forcing.grd"
            self.assertFalse(dest.exists())
            model.prepare_forcing()
            sidecar = root/"forcing.grd.provenance.json"
            self.assertTrue(sidecar.exists())
            self.assertEqual(dest.read_bytes(), (ROOT/"input/f.t42.grd").read_bytes())
            model.prepare_forcing(resume=True)
            result = model.run(resume=True)
            self.assertEqual(result.manifest["status"], "succeeded")
            self.assertEqual(result.paths("forcing_provenance"), (sidecar,))
            self.assertEqual(result.to_xarray().sizes["day"], 1)
            out = {x["kind"]: x for x in result.manifest["outputs"]}
            self.assertEqual(out["forcing_provenance"]["sha256"], sha256_file(sidecar))
            sidecar.write_text("{}", encoding="utf8")
            with self.assertRaises(ValueError):
                model.prepare_forcing(resume=True)

    def test_source_sidecar_deletion_rejected(self):
        with tempdir() as folder:
            root = Path(folder)
            src = root/"source.grd"
            convert_forcing(ROOT/"input/f.t42.grd", src, units=CANONICAL_UNITS)
            model = experiment(root/"experiment").forcing(source=src)
            model.prepare_forcing()
            Path(str(src)+".provenance.json").unlink()
            with self.assertRaisesRegex(ValueError, "input mismatch on resume"):
                model.prepare_forcing(resume=True)

    def test_pressure_dataarray_config_and_staged_execution(self):
        with tempdir() as folder:
            root = Path(folder)
            model = experiment(root).heating(
                data=small_heating(), vertical="pressure", surface_pressure=PS,
                terrain=TERRAIN, ps_source="synthetic", metadata=META,
                ps_units="hPa", terrain_units="m")
            self.assertFalse((root/"forcing.grd").exists())
            cfg = model.save_config(root/"case.json")
            restored = LBM.from_config(cfg)
            self.assertEqual(restored.to_config(), model.to_config())
            forcing = restored.prepare_forcing()
            integration = restored.integrate()
            inputs = {x["role"]: x for x in integration.manifest["inputs"]}
            sc = Path(str(forcing)+".provenance.json")
            self.assertEqual(inputs["steady_provenance"]["sha256"], sha256_file(sc))
            result = restored.postprocess()
            self.assertEqual(result.to_xarray().sizes["day"], 1)
            # An absent provenance file is a changed dependency, even if GRD is intact.
            sc.unlink()
            with self.assertRaises(FileNotFoundError):
                restored.integrate(resume=True)

    def test_pressure_files_relative_config_and_input_hashes(self):
        with tempdir() as folder:
            root = Path(folder)
            source = root/"heat.nc"
            aux = root/"aux.nc"
            small_heating().to_netcdf(source)
            coords = {"lat": small_heating().lat, "lon": small_heating().lon}
            xr.Dataset({"ps": (("lat","lon"), PS, {"units":"hPa"}),
                        "terrain": (("lat","lon"), TERRAIN, {"units":"m"})},
                       coords=coords).to_netcdf(aux)
            config = {"forcing": {"out": "forcing.grd", "conversion": {
                "mode":"pressure", "source":"heat.nc",
                "surface_pressure":{"kind":"file","path":"aux.nc","variable":"ps"},
                "terrain":{"kind":"file","path":"aux.nc","variable":"terrain"},
                "options":{"variable":"Q", "ps_source":"synthetic", "metadata":META}}}}
            result = run_stage("forcing", config, root)
            self.assertEqual(result["status"], "succeeded")
            inputs = {x["role"]: x["sha256"] for x in result["inputs"]}
            self.assertEqual(inputs["forcing_conversion:source"], sha256_file(source))
            self.assertEqual(inputs["forcing_conversion:surface_pressure"], sha256_file(aux))
            self.assertEqual(inputs["forcing_conversion:terrain"], sha256_file(aux))
            self.assertTrue(run_stage("forcing", config, root, resume=True)["resumed"])
            with aux.open("ab") as f:
                f.write(b"changed")
            with self.assertRaisesRegex(ValueError, "input mismatch on resume"):
                run_stage("forcing", config, root, resume=True)

    def test_automatic_pressure_matches_manual_and_survives_staging(self):
        from python_lbm.io import basic
        from python_lbm.forcing_v1 import read_forcing_grd
        from test_forcing_v2 import LEVELS
        with tempdir() as folder:
            root = Path(folder)
            source = small_heating()
            path = ROOT/"input/ncepwin.t42l20"
            # Cover pressure above the highest source pressure at every column.
            extended = source.assign_coords(pressure=("pressure", LEVELS * 1.2, {"units":"hPa"}))
            model = experiment(root/"auto").heating(data=extended, vertical="pressure")
            manual = experiment(root/"manual").heating(data=extended, vertical="pressure",
                                                       surface_pressure=basic(path)["GAPS"][0],
                                                       ps_units="hPa")
            a = model.prepare_forcing()
            b = manual.prepare_forcing()
            self.assertEqual(a.read_bytes(), b.read_bytes())
            manifest = json.loads(Path(str(a)+".manifest.json").read_text(encoding="utf8"))
            inputs = {r["role"]:r for r in manifest["inputs"]}
            self.assertEqual(inputs["forcing_conversion:background"]["sha256"], sha256_file(path))
            model.prepare_forcing(resume=True)
            self.assertEqual(model.run(resume=True).manifest["status"], "succeeded")

    def test_auto_background_generated_by_basic_stage(self):
        from test_workflow import NCEP, TERRAIN as OROGRAPHY
        from test_forcing_v2 import LEVELS
        with tempdir() as folder:
            root = Path(folder)
            source = small_heating().assign_coords(
                pressure=("pressure", LEVELS*1.2, {"units":"hPa"}))
            model = LBM(workdir=root).basic_state(source="NCEP", cncep=NCEP, calt=OROGRAPHY)
            model.heating(data=source, vertical="pressure").configure(
                days=1, time_step={"delt":240,"intcal":0})
            self.assertEqual(model.run().manifest["status"], "succeeded")
            sidecar = json.loads((root/"forcing.grd.provenance.json").read_text(encoding="utf8"))
            self.assertEqual(Path(sidecar["user_metadata"]["pressure_heating"]["source"]
                                  ["surface_pressure"]["background"]["path"]), root/"basic.gt3")
            staged = LBM(workdir=root/"staged").basic_state(source="NCEP", cncep=NCEP, calt=OROGRAPHY)
            staged.heating(data=source, vertical="pressure").configure(
                days=1, time_step={"delt":240,"intcal":0})
            with self.assertRaisesRegex(FileNotFoundError, "prepare_basic"):
                staged.prepare_forcing()
            staged.prepare_basic()
            staged.prepare_forcing()
            self.assertEqual(staged.run(resume=True).manifest["status"], "succeeded")
            self.assertEqual((root/"forcing.grd").read_bytes(), (root/"staged/forcing.grd").read_bytes())

    def test_selected_background_window_and_changed_selection(self):
        from python_lbm.io import basic, write_records
        from python_lbm.calendar import date
        from test_input_metadata import _basic_block
        from test_forcing_v2 import LEVELS
        with tempdir() as folder:
            root = Path(folder)
            path = root/"two-times.gt3"
            first = basic(ROOT/"input/ncepwin.t42l20")
            second = dict(first, GAPS=first["GAPS"]*np.float32(.95))
            origin, later = date([0,1,1,0,0,0]), date([0,1,2,0,0,0])
            write_records(path, _basic_block(first, origin, origin)
                          + _basic_block(second, later, origin))
            source = small_heating().assign_coords(
                pressure=("pressure", LEVELS*1.2, {"units":"hPa"}))
            model = experiment(root/"auto").basic_state(file=path)
            model.heating(data=source, vertical="pressure").configure(
                init_window={"tinit":[0,1,2,0,0,0]})
            manual = experiment(root/"manual").heating(data=source, vertical="pressure",
                surface_pressure=second["GAPS"][0], ps_units="hPa")
            self.assertEqual(model.prepare_forcing().read_bytes(), manual.prepare_forcing().read_bytes())
            model.configure(init_window={"tinit":[0,1,1,0,0,0]})
            with self.assertRaisesRegex(ValueError,"configuration mismatch"):
                model.prepare_forcing(resume=True)
            with self.assertRaisesRegex(ValueError,"forcing background pressure differs"):
                model.integrate()

    def test_real_heat_netcdf_deferred_and_provenance(self):
        from python_lbm._regrid import TARGET_LAT, TARGET_LON
        from python_lbm.real_heating_input import provenance_path
        with tempdir() as folder:
            root = Path(folder)
            pattern = xr.DataArray(np.ones((64,128)), dims=("lat","lon"),
                coords={"lat":("lat",TARGET_LAT,{"units":"degrees_north"}),
                        "lon":("lon",TARGET_LON,{"units":"degrees_east"})},
                attrs={"units":"K/day"}, name="Q")
            path = root/"heat.nc"
            # The configuration can be assembled before the source file exists.
            model = experiment(root/"case").real_heating(path, variable="Q", kvpr=3, vamp=1)
            self.assertFalse(path.exists())
            pattern.to_netcdf(path)
            forcing = model.prepare_forcing()
            sidecar = provenance_path(forcing)
            manifest = json.loads(Path(str(forcing)+".manifest.json").read_text(encoding="utf8"))
            self.assertEqual({r["role"]:r["sha256"] for r in manifest["inputs"]}["real_heat_source"],
                             sha256_file(path))
            model.prepare_forcing(resume=True)
            result = model.integrate()
            self.assertIn("steady_real_heat_provenance", {r["role"] for r in result.manifest["inputs"]})
            self.assertEqual(model.postprocess().to_xarray().sizes["day"], 1)
            sidecar.unlink()
            with self.assertRaises(FileNotFoundError):
                model.integrate(resume=True)

    def test_real_heat_bad_units_fail_only_during_preparation(self):
        with tempdir() as folder:
            model = experiment(Path(folder)).real_heating(np.ones((64,128)),
                        units="W/m2", assume_target=True)
            model.to_config()
            with self.assertRaises(ValueError):
                model.prepare_forcing()
            self.assertFalse((Path(folder)/"forcing.grd").exists())

    def test_schema_and_mixed_modes(self):
        base = {"forcing":{"out":"f.grd","conversion":{"mode":"sigma","source":"f.nc"}}}
        validate_config(base, "forcing")
        for section in (
            dict(base["forcing"], khpr=1),
            dict(base["forcing"], conversion={"mode":"sigma","source":"f.nc","options":{"unknown":1}}),
            dict(base["forcing"], conversion={"mode":"sigma","source":"f.nc","options":{"layout":"classic_q"}}),
        ):
            with self.assertRaises(ConfigError):
                validate_config({"forcing":section}, "forcing")
        try:
            import jsonschema
        except ImportError:
            return
        schema = json.loads((Path(__file__).resolve().parents[1]/"python_lbm/experiment.schema.json").read_text(encoding="utf8"))
        jsonschema.Draft202012Validator(schema).validate(base)
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.Draft202012Validator(schema).validate(
                {"forcing":dict(base["forcing"], khpr=1)})

    def test_pressure_heating_auto_background_netcdf_basic_state(self):
        from python_lbm import basic_io
        from python_lbm.io import basic as read_gtool_basic
        from test_forcing_v2 import LEVELS
        with tempdir() as folder:
            root = Path(folder)
            path = root / "basic.nc"
            basic_io.write_basic_netcdf(ROOT / "input/ncepwin.t42l20", path)
            source = small_heating().assign_coords(
                pressure=("pressure", LEVELS * 1.2, {"units": "hPa"}))
            auto = LBM(workdir=root / "auto").basic_state(file=path).configure(
                days=1, time_step={"delt": 240, "intcal": 0}).heating(
                data=source, vertical="pressure")
            manual = LBM(workdir=root / "manual").basic_state(
                file=ROOT / "input/ncepwin.t42l20").configure(
                days=1, time_step={"delt": 240, "intcal": 0}).heating(
                data=source, vertical="pressure",
                surface_pressure=read_gtool_basic(ROOT / "input/ncepwin.t42l20")["GAPS"][0],
                ps_units="hPa")
            a = auto.prepare_forcing()
            b = manual.prepare_forcing()
            self.assertEqual(a.read_bytes(), b.read_bytes())
            sidecar = json.loads(Path(str(a) + ".provenance.json").read_text(encoding="utf8"))
            background = sidecar["user_metadata"]["pressure_heating"]["source"][
                "surface_pressure"]["background"]
            self.assertEqual(Path(background["path"]), path)
            self.assertEqual(background["sha256"], sha256_file(path))
