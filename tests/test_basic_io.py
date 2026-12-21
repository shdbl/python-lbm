"""Basic-state NetCDF/xarray/Gtool I/O contract tests (v1)."""
import hashlib
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from python_lbm import basic_io as bio
from python_lbm import BasicCoordinates, BasicState, BasicStateError
from python_lbm._regrid import TARGET_LAT, TARGET_LON
from python_lbm.calendar import date
from python_lbm.gtool import record
from python_lbm.io import ROOT, basic as io_basic, records, write_records
from python_lbm.make_basic import SIG20, save as save_basic
from support import tempdir


GTOOL = ROOT / "input/ncepwin.t42l20"
PROJECT = Path(__file__).resolve().parents[1]


def _set_attr(ds, name, attr, value):
    ds[name].attrs[attr] = value
    return ds


def _field_units():
    units = dict(bio.CANONICAL_UNITS)
    units.update({"sigma": "1", "lat": "degrees_north", "lon": "degrees_east"})
    return units


def _numpy_source(state):
    return {k: np.array(state.fields[k], copy=True) for k in bio.FIELD_ORDER}


def _normalized(fields):
    digest = hashlib.sha256()
    digest.update(b"python_lbm.basic_io normalized fields v1\0")
    for key in bio.FIELD_ORDER:
        arr = np.ascontiguousarray(np.asarray(fields[key], dtype="<f4"))
        digest.update(key.encode("ascii") + b"\0")
        digest.update(json.dumps(list(arr.shape)).encode("ascii") + b"\0")
        digest.update(arr.tobytes(order="C"))
    return digest.hexdigest()


class BasicIOTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = bio.read_basic(GTOOL)
        cls.base_fields = {k: np.array(v, copy=True) for k, v in cls.state.fields.items()}

    def test_p01_gtool_read_inspect_validate(self):
        state = self.state
        self.assertEqual(tuple(state.fields), bio.FIELD_ORDER)
        for name in bio.FIELD_ORDER:
            self.assertEqual(state.fields[name].dtype, np.float32)
            self.assertTrue(state.fields[name].flags.c_contiguous)
            self.assertEqual(state.fields[name].shape,
                             (64, 128) if name == "ps" else (20, 64, 128))
            self.assertEqual(state.units[name], bio.CANONICAL_UNITS[name])
            self.assertTrue(np.isfinite(state.fields[name]).all())
        np.testing.assert_array_equal(state.coordinates.sigma, SIG20)
        np.testing.assert_array_equal(state.coordinates.lat, TARGET_LAT)
        np.testing.assert_array_equal(state.coordinates.lon, TARGET_LON)
        self.assertEqual(state.model_time, (0, 1, 1, 0, 0, 0))
        report = bio.validate_basic(GTOOL)
        self.assertTrue(report["valid"])
        self.assertEqual(report["format"], "gtool")
        self.assertEqual(report["field_order"], list(bio.FIELD_ORDER))
        self.assertEqual(report["coordinates"]["sigma"], SIG20.tolist())
        self.assertTrue(report["grid_match"])
        self.assertEqual(report["time_status"], "single")
        self.assertEqual(report["model_time"], [0, 1, 1, 0, 0, 0])
        self.assertEqual(report["inputs"][0]["sha256"],
                         hashlib.sha256(GTOOL.read_bytes()).hexdigest())
        inspected = bio.inspect_basic(GTOOL)
        self.assertTrue(inspected["valid"])
        self.assertFalse(inspected["geometry_only"])

    def test_p02_gtoool_to_netcdf_roundtrip_and_sidecar(self):
        with tempdir() as temp:
            out = Path(temp) / "basic.nc"
            result = bio.write_basic_netcdf(GTOOL, out)
            self.assertTrue(out.is_file())
            sidecar_path = Path(str(out) + ".provenance.json")
            self.assertTrue(sidecar_path.is_file())
            sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
            self.assertEqual(sidecar["schema_version"], 1)
            self.assertEqual(sidecar["kind"], "basic_state")
            self.assertEqual(sidecar["output"]["sha256"],
                             hashlib.sha256(out.read_bytes()).hexdigest())
            self.assertEqual(sidecar["output"]["size"], out.stat().st_size)
            self.assertEqual(sidecar["inputs"][0]["sha256"],
                             hashlib.sha256(GTOOL.read_bytes()).hexdigest())
            self.assertEqual(sidecar["normalized_sha256"],
                             self.state.provenance["normalized_sha256"])
            self.assertEqual(sidecar["output"]["normalized_sha256"],
                             self.state.provenance["normalized_sha256"])
            self.assertIn("cast", sidecar)
            self.assertIn("conversions", sidecar)
            self.assertIn("coordinates", sidecar)
            self.assertEqual(result["sha256"], sidecar["output"]["sha256"])
            read = bio.read_basic(out)
            for name in bio.FIELD_ORDER:
                np.testing.assert_array_equal(read.fields[name],
                                              self.base_fields[name])
                self.assertEqual(read.fields[name].shape,
                                 self.base_fields[name].shape)
            np.testing.assert_array_equal(read.coordinates.sigma, SIG20)
            self.assertEqual(read.model_time, (0, 1, 1, 0, 0, 0))
            import netCDF4
            with netCDF4.Dataset(out, "r") as ds:
                self.assertEqual(ds.Conventions, "CF-1.10")
                self.assertEqual(ds.basic_state_schema_version, "1")
                self.assertEqual(ds.sigma_convention, "classic_sig20")
                self.assertEqual(ds.model_time, "[0,1,1,0,0,0]")
                for name in bio.FIELD_ORDER:
                    self.assertNotIn("_FillValue", ds[name].ncattrs())
                    self.assertEqual(ds[name].units, bio.CANONICAL_UNITS[name])

    def test_p03_netcdf_to_gtool_and_make_basic_save_bytes(self):
        with tempdir() as temp:
            root = Path(temp)
            nc = root / "state.nc"
            bio.write_basic_netcdf(GTOOL, nc)
            state = bio.read_basic(nc)
            out = root / "state.gt3"
            result = bio.write_basic_gtool(state, out)
            self.assertEqual(result["size"], 2_659_408)
            self.assertEqual(out.stat().st_size, 2_659_408)
            reference = root / "reference.gt3"
            save_basic(state.to_gtool_fields(), cbs0=reference)
            self.assertEqual(out.read_bytes(), reference.read_bytes())
            fields = io_basic(out)
            self.assertEqual(tuple(fields), ("GAU", "GAV", "GAT", "GAPS", "GAQ"))
            self.assertEqual(fields["GAPS"].shape, (1, 64, 128))
            for name in bio.FIELD_ORDER:
                key = {"u": "GAU", "v": "GAV", "t": "GAT", "ps": "GAPS", "q": "GAQ"}[name]
                if name == "ps":
                    np.testing.assert_array_equal(fields[key][0], state.fields[name])
                else:
                    np.testing.assert_array_equal(fields[key], state.fields[name])
            roundtrip = root / "roundtrip.gt3"
            bio.write_basic_gtool(bio.read_basic(GTOOL), roundtrip)
            self.assertEqual(out.read_bytes(), roundtrip.read_bytes())
            self.assertEqual(result["normalized_sha256"],
                             state.provenance["normalized_sha256"])
            self.assertFalse(Path(str(out) + ".provenance.json").exists())

    def test_p04_convert_gtool_to_netcdf_through_api(self):
        with tempdir() as temp:
            out = Path(temp) / "converted.nc"
            report = bio.convert_basic(GTOOL, out, output_format="netcdf")
            self.assertEqual(report["format"], "netcdf")
            self.assertTrue(out.is_file())
            self.assertTrue(Path(str(out) + ".provenance.json").is_file())
            self.assertEqual(report["normalized_sha256"],
                             self.state.provenance["normalized_sha256"])

    def test_p05_era5_style_fields_and_provenance_tuple(self):
        provenance = {
            "generator": "python_lbm.era5.prepare_era5_basic",
            "target_grid": "T42",
            "user_metadata": {"window": "2020-01"},
        }
        with tempdir() as temp:
            out = Path(temp) / "era5.nc"
            result = bio.write_basic_netcdf(
                (self.state.to_gtool_fields(), provenance), out,
                metadata={"label": "era5"})
            self.assertTrue(out.is_file())
            sidecar = json.loads(Path(result["provenance_path"]).read_text(encoding="utf-8"))
            self.assertEqual(sidecar["era5_provenance"]["generator"],
                             "python_lbm.era5.prepare_era5_basic")
            self.assertEqual(sidecar["source"]["kind"], "era5")
            self.assertEqual(sidecar["user_metadata"], {"label": "era5"})
            state = bio.read_basic(out)
            for name in bio.FIELD_ORDER:
                np.testing.assert_array_equal(state.fields[name],
                                              self.base_fields[name])
            out2 = Path(temp) / "fields.nc"
            bio.write_basic_netcdf(self.state.to_gtool_fields(), out2)
            self.assertTrue(out2.is_file())

    def test_p06_xarray_dataset_and_dataarray_mapping(self):
        try:
            import xarray as xr
        except ImportError:
            self.skipTest("xarray not installed")
        ds = self.state.to_dataset()
        self.assertIsInstance(ds, xr.Dataset)
        state = bio.read_basic(ds)
        for name in bio.FIELD_ORDER:
            np.testing.assert_array_equal(state.fields[name], self.base_fields[name])
        self.assertEqual(state.provenance["normalized_sha256"],
                         self.state.provenance["normalized_sha256"])
        mapping = {name: ds[name] for name in bio.FIELD_ORDER}
        state2 = bio.read_basic(mapping)
        for name in bio.FIELD_ORDER:
            np.testing.assert_array_equal(state2.fields[name], self.base_fields[name])
        self.assertEqual(state2.provenance["normalized_sha256"],
                         self.state.provenance["normalized_sha256"])
        # xarray without attrs units in DataArray mapping requires explicit units.
        mapping2 = {name: ds[name].copy() for name in bio.FIELD_ORDER}
        for name in bio.FIELD_ORDER:
            mapping2[name].attrs.pop("units", None)
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(mapping2)
        self.assertEqual(ctx.exception.code, "E_UNITS_MISSING")

    def test_p06_numpy_mapping_with_explicit_coordinates(self):
        state = bio.read_basic(_numpy_source(self.state), sigma=SIG20,
                               lat=TARGET_LAT, lon=TARGET_LON,
                               units=_field_units())
        for name in bio.FIELD_ORDER:
            np.testing.assert_array_equal(state.fields[name], self.base_fields[name])
        self.assertEqual(state.provenance["normalized_sha256"],
                         self.state.provenance["normalized_sha256"])
        np.testing.assert_array_equal(state.coordinates.sigma, SIG20)

    def test_p07_integration_uses_netcdf_basic_state(self):
        from python_lbm import LBM
        with tempdir() as temp:
            root = Path(temp)
            nc = root / "basic.nc"
            bio.write_basic_netcdf(GTOOL, nc)

            def run(basic_path, workdir):
                model = LBM(workdir=workdir)
                model.basic_state(file=basic_path)
                model.heating(lon=200, lat=10, radius=(30, 15), amplitude=8,
                              sigma_peak=.5, vdil=17)
                model.configure(days=1, time_step={"delt": 240, "intcal": 0})
                return model.run()

            a = run(GTOOL, root / "gtool")
            b = run(nc, root / "netcdf")
            self.assertEqual(a.manifest["status"], "succeeded")
            self.assertEqual(b.manifest["status"], "succeeded")
            self.assertEqual((root / "gtool/integration/result.grd").read_bytes(),
                             (root / "netcdf/integration/result.grd").read_bytes())
            self.assertEqual((root / "gtool/integration/basic_pressure.npy").read_bytes(),
                             (root / "netcdf/integration/basic_pressure.npy").read_bytes())
            model = LBM(workdir=root / "api")
            model.basic_state(file=nc)
            self.assertEqual(Path(model.prepare_basic()), nc)

    def test_p08_forcing_pressure_heating_auto_background_netcdf(self):
        from test_forcing_v2 import LEVELS
        from test_forcing_conversion_workflow import small_heating
        from python_lbm.io import basic as read_gtool_basic
        from python_lbm import LBM
        with tempdir() as temp:
            root = Path(temp)
            nc = root / "basic.nc"
            bio.write_basic_netcdf(GTOOL, nc)
            source = small_heating().assign_coords(
                pressure=("pressure", LEVELS * 1.2, {"units": "hPa"}))
            auto = LBM(workdir=root / "auto").basic_state(file=nc).configure(
                days=1, time_step={"delt": 240, "intcal": 0}).heating(
                data=source, vertical="pressure")
            manual = LBM(workdir=root / "manual").basic_state(file=GTOOL).configure(
                days=1, time_step={"delt": 240, "intcal": 0}).heating(
                data=source, vertical="pressure",
                surface_pressure=read_gtool_basic(GTOOL)["GAPS"][0],
                ps_units="hPa")
            a = auto.prepare_forcing()
            b = manual.prepare_forcing()
            self.assertEqual(a.read_bytes(), b.read_bytes())
            sidecar = json.loads(Path(str(a) + ".provenance.json").read_text(encoding="utf-8"))
            background = sidecar["user_metadata"]["pressure_heating"]["source"][
                "surface_pressure"]["background"]
            self.assertEqual(Path(background["path"]), nc)
            self.assertEqual(background["sha256"], hashlib.sha256(nc.read_bytes()).hexdigest())

    def test_p09_netcdf_init_window_is_rejected(self):
        from python_lbm.basic_selection import read_basic_fields
        with tempdir() as temp:
            nc = Path(temp) / "basic.nc"
            bio.write_basic_netcdf(GTOOL, nc)
            fields = read_basic_fields(nc)
            ref = read_basic_fields(GTOOL)
            self.assertEqual(set(fields), set(ref))
            for key in fields:
                self.assertEqual(fields[key].shape, ref[key].shape)
                np.testing.assert_array_equal(fields[key], ref[key])
            with self.assertRaises(BasicStateError) as ctx:
                read_basic_fields(nc, init_window={"tinit": [0, 1, 1, 0, 0, 0]})
            self.assertEqual(ctx.exception.code, "E_INIT_WINDOW_UNSUPPORTED")

    def test_p11_unit_convert_and_strict(self):
        try:
            import xarray as xr
        except ImportError:
            self.skipTest("xarray not installed")
        ds = self.state.to_dataset()
        ds["ps"] = ds["ps"].copy(data=ds["ps"].values * 100.0)
        ds["ps"].attrs["units"] = "Pa"
        ds["q"] = ds["q"].copy(data=ds["q"].values * 1000.0)
        ds["q"].attrs["units"] = "g/kg"
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_UNITS_INCOMPATIBLE")
        state = bio.read_basic(ds, unit_policy="convert")
        np.testing.assert_allclose(state.fields["ps"], self.base_fields["ps"],
                                   rtol=1e-6, atol=1e-4)
        np.testing.assert_allclose(state.fields["q"], self.base_fields["q"],
                                   rtol=0, atol=1e-5)
        conversions = state.provenance["conversions"]
        self.assertEqual(conversions["ps"]["factor"], 0.01)
        self.assertEqual(conversions["q"]["factor"], 0.001)
        self.assertEqual(conversions["ps"]["target_unit"], "hPa")
        self.assertFalse(conversions["ps"]["pint_used"])
        with tempdir() as temp:
            out = Path(temp) / "converted.nc"
            bio.write_basic_netcdf(state, out)
            sidecar = json.loads(Path(str(out) + ".provenance.json").read_text(encoding="utf-8"))
            self.assertEqual(sidecar["conversions"]["ps"]["factor"], 0.01)
            self.assertEqual(sidecar["conversions"]["q"]["factor"], 0.001)

    def test_p11_pint_missing_reports_conversion_unavailable(self):
        ds = self.state.to_dataset()
        ds["u"].attrs["units"] = "km/h"
        with mock.patch.dict(sys.modules, {"pint": None}):
            with self.assertRaises(BasicStateError) as ctx:
                bio.read_basic(ds, unit_policy="convert")
        self.assertEqual(ctx.exception.code, "E_UNITS_CONVERSION_UNAVAILABLE")

    def test_p12_output_conflicts_and_dry_run(self):
        with tempdir() as root:
            root = Path(root)
            target = root / "new.nc"
            report = bio.write_basic_netcdf(self.state, target, dry_run=True)
            self.assertTrue(report["dry_run"])
            self.assertFalse(target.exists())
            self.assertFalse(Path(str(target) + ".provenance.json").exists())
            # NetCDF metadata can change the exact byte count when library
            # versions or input paths differ; the dry-run size must match the
            # file that the real write produces.
            self.assertGreater(report["size"], 2_000_000)
            self.assertLess(report["size"], 3_000_000)
            self.assertEqual(len(report["sha256"]), 64)
            result = bio.write_basic_netcdf(self.state, target)
            self.assertTrue(target.exists())
            self.assertEqual(report["size"], target.stat().st_size)
            self.assertTrue(Path(str(target) + ".provenance.json").exists())
            with self.assertRaises(BasicStateError) as ctx:
                bio.write_basic_netcdf(self.state, target)
            self.assertEqual(ctx.exception.code, "E_OUTPUT_EXISTS")
            old = target.read_bytes()
            with self.assertRaises(BasicStateError) as ctx:
                bio.write_basic_netcdf(self.state, target, overwrite=True)
            self.assertEqual(ctx.exception.code, "E_OUTPUT_EXISTS")
            self.assertEqual(target.read_bytes(), old)
            missing_parent = root / "missing" / "state.nc"
            with self.assertRaises(BasicStateError) as ctx:
                bio.write_basic_netcdf(self.state, missing_parent)
            self.assertEqual(ctx.exception.code, "E_IO")
            self.assertFalse(missing_parent.parent.exists())
            sidecar_target = root / "sidecar-only.nc"
            Path(str(sidecar_target) + ".provenance.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(BasicStateError) as ctx:
                bio.write_basic_netcdf(self.state, sidecar_target)
            self.assertEqual(ctx.exception.code, "E_OUTPUT_EXISTS")
            self.assertFalse(sidecar_target.exists())
            same = root / "same.nc"
            bio.write_basic_netcdf(self.state, same, sidecar=False)
            with self.assertRaises(BasicStateError) as ctx:
                bio.convert_basic(same, same)
            self.assertEqual(ctx.exception.code, "E_IO")

    def test_p13_model_time_metadata_hash_and_roundtrip(self):
        with tempdir() as temp:
            out = Path(temp) / "dated.nc"
            result = bio.write_basic_netcdf(
                self.state, out, model_time=[2000, 1, 2, 3, 4, 5],
                calendar="proleptic_gregorian", perpet="none")
            state = bio.read_basic(out)
            self.assertEqual(state.model_time, (2000, 1, 2, 3, 4, 5))
            self.assertEqual(state.provenance["calendar"], "proleptic_gregorian")
            self.assertEqual(state.provenance["perpet"], "none")
            self.assertEqual(_normalized(state.fields),
                             state.provenance["normalized_sha256"])
            self.assertEqual(result["normalized_sha256"],
                             _normalized(self.state.fields))
            sidecar = json.loads(Path(result["provenance_path"]).read_text(encoding="utf-8"))
            self.assertEqual(sidecar["model_time"], [2000, 1, 2, 3, 4, 5])
            self.assertEqual(sidecar["calendar"], "proleptic_gregorian")
            self.assertEqual(sidecar["output"]["sha256"],
                             hashlib.sha256(out.read_bytes()).hexdigest())
            with self.assertRaises(BasicStateError) as ctx:
                bio.write_basic_netcdf(self.state, Path(temp) / "bad.nc",
                                       model_time="[2000,1]")
            self.assertEqual(ctx.exception.code, "E_MODEL_TIME")
            gtool_out = Path(temp) / "dated.gt3"
            bio.write_basic_gtool(self.state, gtool_out,
                                  model_time=[2000, 1, 2, 3, 4, 5])
            dated = bio.read_basic(gtool_out)
            self.assertEqual(dated.model_time, (2000, 1, 2, 3, 4, 5))

    def test_p13_float64_cast_roundoff_recorded(self):
        ds = self.state.to_dataset()
        for name in bio.FIELD_ORDER:
            ds[name] = ds[name].astype("f8")
        state = bio.read_basic(ds)
        for name in bio.FIELD_ORDER:
            self.assertEqual(state.fields[name].dtype, np.float64)
        with tempdir() as temp:
            out = Path(temp) / "f8.nc"
            result = bio.write_basic_netcdf(state, out)
            sidecar = json.loads(Path(result["provenance_path"]).read_text(encoding="utf-8"))
            self.assertIn("cast", sidecar)
            self.assertEqual(sidecar["cast"]["fields"]["u"]["source_dtype"], "float64")
            self.assertGreaterEqual(sidecar["cast"]["roundoff_max_abs"], 0.0)
            read = bio.read_basic(out)
            self.assertEqual(read.fields["u"].dtype, np.float32)

    def test_p14_cli_exit_codes_and_json(self):
        with tempdir() as temp:
            root = Path(temp)
            out = root / "cli.nc"
            def cli(*args):
                return subprocess.run(
                    [sys.executable, "-W", "error", "-m", "python_lbm", "basic-state", *args],
                    cwd=PROJECT, capture_output=True, text=True)

            p = cli("inspect", str(GTOOL), "--json")
            self.assertEqual(p.returncode, 0, p.stderr)
            report = json.loads(p.stdout)
            self.assertTrue(report["valid"])
            self.assertEqual(report["format"], "gtool")
            p = cli("convert", str(GTOOL), str(out), "--to", "netcdf", "--json")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue(out.exists())
            p = cli("validate", str(out), "--json")
            self.assertEqual(p.returncode, 0, p.stderr)
            p = cli("inspect", str(root / "missing.nc"), "--json")
            self.assertEqual(p.returncode, 3)
            self.assertEqual(json.loads(p.stderr)["errors"][0]["code"],
                             "E_INPUT_NOT_FOUND")
            p = cli("convert", str(GTOOL), str(out), "--to", "netcdf", "--json")
            self.assertEqual(p.returncode, 4)
            self.assertEqual(json.loads(p.stderr)["errors"][0]["code"],
                             "E_OUTPUT_EXISTS")
            p = cli("convert", str(GTOOL), str(root / "x.nc"), "--to", "grads", "--json")
            self.assertEqual(p.returncode, 3)
            self.assertEqual(json.loads(p.stderr)["errors"][0]["code"],
                             "E_METHOD_UNSUPPORTED")
            p = cli("convert", str(GTOOL), str(root / "dry.nc"), "--to", "netcdf",
                    "--dry-run", "--json")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertFalse((root / "dry.nc").exists())
            self.assertTrue(json.loads(p.stdout)["dry_run"])
            p = cli("bogus", "--json")
            self.assertEqual(p.returncode, 2)
            self.assertEqual(json.loads(p.stderr)["errors"][0]["code"], "E_USAGE")

    def test_n01_fields_missing_unknown_and_alias(self):
        ds = self.state.to_dataset()
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds.drop_vars("ps"))
        self.assertEqual(ctx.exception.code, "E_FIELD_MISSING")
        ds2 = self.state.to_dataset()
        ds2["terrain"] = (("lat", "lon"), np.zeros((64, 128), dtype="f4"))
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds2)
        self.assertEqual(ctx.exception.code, "E_FIELD_UNKNOWN")
        # allow_extra_fields ignores only the extra field and warns.
        report = bio.validate_basic(ds2, allow_extra_fields=True)
        self.assertTrue(report["valid"])
        self.assertTrue(any("ignored extra field" in w for w in report["warnings"]))
        ds3 = self.state.to_dataset()
        ds3["p"] = (("sigma", "lat", "lon"), np.ones((20, 64, 128), dtype="f4"))
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds3)
        self.assertEqual(ctx.exception.code, "E_FIELD_UNKNOWN")

    def test_n02_shapes_levels_and_ps_rank(self):
        state = self.state
        control = bio.read_basic(_numpy_source(state), sigma=SIG20, lat=TARGET_LAT,
                                 lon=TARGET_LON, units=_field_units())
        np.testing.assert_array_equal(control.fields["u"], self.base_fields["u"])
        ds = state.to_dataset()
        ds2 = ds.drop_vars("ps")
        ds2["ps"] = (("sigma", "lat", "lon"), np.ones((20, 64, 128), dtype="f4"),
                     {"units": "hPa"})
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds2)
        self.assertEqual(ctx.exception.code, "E_SHAPE")
        ds3 = state.to_dataset()
        ds3["u"] = (("lat", "lon"), np.ones((64, 128), dtype="f4"),
                    {"units": "m s-1"})
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds3)
        self.assertEqual(ctx.exception.code, "E_SHAPE")
        bad = BasicState(fields={k: (np.array(v)[:19] if k != "ps" else np.array(v))
                                 for k, v in state.fields.items()},
                         units=state.units, coordinates=state.coordinates)
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(bad)
        self.assertIn(ctx.exception.code, ("E_LEVEL_COUNT", "E_SHAPE"))

    def test_n03_vertical_sigma_order_values_convention(self):
        ds = self.state.to_dataset()
        # pressure-level coordinate instead of sigma
        ds2 = ds.rename({"sigma": "plev"})
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds2)
        self.assertEqual(ctx.exception.code, "E_VERTICAL_UNSUPPORTED")
        bad_order = BasicCoordinates(sigma=SIG20[::-1])
        state = BasicState(fields=self.base_fields, units=self.state.units,
                           coordinates=bad_order)
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(state)
        self.assertEqual(ctx.exception.code, "E_LEVEL_ORDER")
        bad_values = BasicCoordinates(sigma=SIG20 * 0.99)
        state = BasicState(fields=self.base_fields, units=self.state.units,
                           coordinates=bad_values)
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(state)
        self.assertEqual(ctx.exception.code, "E_SIGMA_VALUES")
        ds_conv = self.state.to_dataset()
        ds_conv.attrs["sigma_convention"] = "model_formula"
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds_conv)
        self.assertEqual(ctx.exception.code, "E_SIGMA_CONVENTION_MISMATCH")

    def test_n04_time_and_multitime(self):
        ds = self.state.to_dataset()
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds.expand_dims(time=[0]))
        self.assertEqual(ctx.exception.code, "E_TIME_UNSUPPORTED")
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds.expand_dims(time=[0, 1]))
        self.assertEqual(ctx.exception.code, "E_MULTI_TIME")

    def test_n05_coordinates(self):
        bad_lat = BasicCoordinates(lat=TARGET_LAT[::-1])
        state = BasicState(fields=self.base_fields, units=self.state.units,
                           coordinates=bad_lat)
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(state)
        self.assertEqual(ctx.exception.code, "E_COORD_ORDER")
        lon = TARGET_LON.copy()
        lon[1] = lon[0]
        state = BasicState(fields=self.base_fields, units=self.state.units,
                           coordinates=BasicCoordinates(lon=lon))
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(state)
        self.assertEqual(ctx.exception.code, "E_COORD_DUPLICATE")
        state = BasicState(fields=self.base_fields, units=self.state.units,
                           coordinates=BasicCoordinates(lon=TARGET_LON - 180.0))
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(state)
        self.assertEqual(ctx.exception.code, "E_LON_CONVENTION")
        state = BasicState(fields=self.base_fields, units=self.state.units,
                           coordinates=BasicCoordinates(lat=TARGET_LAT * 0.9))
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(state)
        self.assertEqual(ctx.exception.code, "E_GRID")
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(_numpy_source(self.state), sigma=SIG20, lat=TARGET_LAT,
                           lon=TARGET_LON, units={k: v for k, v in _field_units().items()
                                                   if k not in ("lat", "lon", "sigma")})
        self.assertEqual(ctx.exception.code, "E_COORD_UNITS")
        ds = self.state.to_dataset()
        _set_attr(ds, "lat", "units", "degrees")
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_COORD_UNITS")
        state = BasicState(fields=self.base_fields, units=self.state.units,
                           coordinates=BasicCoordinates(lon=TARGET_LON[:10]))
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(state)
        self.assertEqual(ctx.exception.code, "E_SHAPE")

    def test_n06_units(self):
        ds = self.state.to_dataset()
        _set_attr(ds, "u", "units", "Pa")
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_UNITS_INCOMPATIBLE")
        ds = self.state.to_dataset()
        _set_attr(ds, "t", "units", "degC")
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds, unit_policy="convert")
        self.assertEqual(ctx.exception.code, "E_UNITS_INCOMPATIBLE")
        ds = self.state.to_dataset()
        _set_attr(ds, "t", "units", "K/day")
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds, unit_policy="convert")
        self.assertEqual(ctx.exception.code, "E_UNITS_INCOMPATIBLE")
        ds = self.state.to_dataset()
        _set_attr(ds, "ps", "units", "Pa")
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_UNITS_INCOMPATIBLE")
        ds = self.state.to_dataset()
        _set_attr(ds, "q", "units", "g/kg")
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_UNITS_INCOMPATIBLE")
        ds = self.state.to_dataset()
        _set_attr(ds, "u", "units", "bananas")
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_UNITS_UNKNOWN")
        ds = self.state.to_dataset()
        del ds["u"].attrs["units"]
        report = bio.inspect_basic(ds)
        self.assertTrue(report["valid"])
        self.assertTrue(report["geometry_only"])
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_UNITS_MISSING")

    def test_n07_data_dtype_nonfinite_mask_scale(self):
        ds = self.state.to_dataset()
        for name in bio.FIELD_ORDER:
            ds[name] = ds[name].astype("i4")
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_TYPE")
        ds = self.state.to_dataset()
        ds["u"].values[0, 0, 0] = np.nan
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_NONFINITE")
        ds = self.state.to_dataset()
        ds["u"].values[0, 0, 0] = np.inf
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_NONFINITE")
        ds = self.state.to_dataset()
        _set_attr(ds, "u", "_FillValue", np.float32(-999.0))
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_MASK")
        ds = self.state.to_dataset()
        _set_attr(ds, "u", "scale_factor", 2.0)
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_SCALE_UNSUPPORTED")
        ds = self.state.to_dataset()
        _set_attr(ds, "u", "add_offset", 5.0)
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(ds)
        self.assertEqual(ctx.exception.code, "E_SCALE_UNSUPPORTED")
        fields = _numpy_source(self.state)
        fields["u"] = np.ma.array(fields["u"],
                                  mask=np.zeros(fields["u"].shape, dtype=bool))
        fields["u"].mask[0, 0, 0] = True
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(fields, sigma=SIG20, lat=TARGET_LAT, lon=TARGET_LON,
                           units=_field_units())
        self.assertEqual(ctx.exception.code, "E_MASK")
        fields = _numpy_source(self.state)
        fields["u"] = fields["u"].astype("c8")
        with self.assertRaises(BasicStateError) as ctx:
            bio.read_basic(fields, sigma=SIG20, lat=TARGET_LAT, lon=TARGET_LON,
                           units=_field_units())
        self.assertEqual(ctx.exception.code, "E_TYPE")

    def test_n08_gtool_structure_and_layout_mutations(self):
        with tempdir() as temp:
            root = Path(temp)
            chunks = list(records(GTOOL))

            def mutate(name, op):
                path = root / name
                items = [bytes(c) for c in chunks]
                op(items)
                write_records(path, items)
                return path

            def assert_code(path, expected, *, source_format="gtool"):
                with self.assertRaises(BasicStateError) as ctx:
                    bio.read_basic(path, source_format=source_format)
                self.assertIn(ctx.exception.code, expected)

            def swap_items(items):
                items[0:4] = items[2:4] + items[0:2]
            assert_code(mutate("order.gt3", swap_items),
                        ("E_BASIC_LAYOUT", "E_FIELD_ORDER"))
            def bad_unit(items):
                header = bytearray(items[0])
                header[15 * 16:16 * 16] = b"hPa".ljust(16)
                items[0] = bytes(header)
            assert_code(mutate("unit.gt3", bad_unit), ("E_BASIC_LAYOUT",))
            def bad_precision(items):
                header = bytearray(items[0])
                header[37 * 16:38 * 16] = b"UR8".ljust(16)
                items[0] = bytes(header)
            assert_code(mutate("ur8.gt3", bad_precision), ("E_BASIC_LAYOUT",))
            def bad_time(items):
                header = bytearray(items[4])
                header[26 * 16:27 * 16] = b"20000101 000000".ljust(16)
                items[4] = bytes(header)
            assert_code(mutate("time.gt3", bad_time), ("E_BASIC_LAYOUT",))
            missing = root / "missing.gt3"
            write_records(missing, chunks[:8])
            assert_code(missing, ("E_GRD_STRUCTURE",))
            truncated = root / "trunc.gt3"
            raw = GTOOL.read_bytes()
            truncated.write_bytes(raw[:100])
            assert_code(truncated, ("E_GRD_STRUCTURE",), source_format="auto")
            empty = root / "empty.gt3"
            empty.write_bytes(b"")
            assert_code(empty, ("E_GRD_STRUCTURE",), source_format="gtool")
        with tempdir() as temp:
            path = Path(temp) / "corrupt.nc"
            path.write_bytes(b"not a netcdf")
            with self.assertRaises(BasicStateError) as ctx:
                bio.read_basic(path)
            self.assertEqual(ctx.exception.code, "E_INPUT_FORMAT")

    def test_n09_sidecar_bad_and_mismatch(self):
        with tempdir() as temp:
            root = Path(temp)
            out = root / "state.nc"
            bio.write_basic_netcdf(self.state, out)
            sidecar = Path(str(out) + ".provenance.json")
            original = sidecar.read_text(encoding="utf-8")
            sidecar.write_text("{not json", encoding="utf-8")
            with self.assertRaises(BasicStateError) as ctx:
                bio.read_basic(out)
            self.assertEqual(ctx.exception.code, "E_SIDECAR_INVALID")
            data = json.loads(original)
            data["output"]["sha256"] = "0" * 64
            sidecar.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(BasicStateError) as ctx:
                bio.read_basic(out)
            self.assertEqual(ctx.exception.code, "E_SIDECAR_MISMATCH")
            sidecar.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
            with self.assertRaises(BasicStateError) as ctx:
                bio.read_basic(out)
            self.assertEqual(ctx.exception.code, "E_SIDECAR_INVALID")

    def test_sidecar_types_and_workflow_dependencies(self):
        from python_lbm import LBM
        from python_lbm.io import load_basic_pressure
        from python_lbm.basic_selection import read_basic_fields
        with tempdir() as temp:
            root = Path(temp)
            nc = root / "background.nc"
            bio.write_basic_netcdf(GTOOL, nc)
            sc = Path(str(nc) + ".provenance.json")
            original = sc.read_text(encoding="utf8")
            np.testing.assert_array_equal(load_basic_pressure(root, explicit_basic=nc),
                                          io_basic(GTOOL)["GAPS"])
            for value in (None, True, "bad", 1.5):
                obj = json.loads(original)
                obj["output"]["size"] = value
                sc.write_text(json.dumps(obj), encoding="utf8")
                with self.assertRaisesRegex(BasicStateError, "E_SIDECAR_INVALID"):
                    read_basic_fields(nc)
            sc.write_text(original, encoding="utf8")
            model = LBM(workdir=root/"run").basic_state(file=nc)
            model.heating(lon=200, lat=10, radius=(30,15), amplitude=8)
            model.configure(days=1, time_step={"delt":240,"intcal":0})
            model.prepare_forcing()
            result = model.integrate()
            roles = {record["role"] for record in result.manifest["inputs"]}
            self.assertIn("basic_state:sidecar", roles)
            sc.unlink()
            with self.assertRaisesRegex(ValueError, "input mismatch"):
                model.integrate(resume=True)

    def test_public_basic_views_revalidate_mutable_state(self):
        state = bio.read_basic(GTOOL)
        state.units["ps"] = "Pa"
        with self.assertRaises(BasicStateError):
            state.to_gtool_fields()
        with self.assertRaises(BasicStateError):
            state.to_dataset()

        for field, value, code in (("ps", 0., "E_RANGE"),
                                   ("t", 1e50, "E_NONFINITE")):
            state = bio.read_basic(GTOOL)
            state.fields[field] = state.fields[field].astype("f8")
            state.fields[field].flat[0] = value
            with self.assertRaisesRegex(BasicStateError, code):
                bio.read_basic(state)

    def test_n10_old_gtool_rejection_unchanged(self):
        from python_lbm.gtool import iter_basic
        with tempdir() as temp:
            path = Path(temp) / "bad.gt3"
            path.write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "expected five header/data pairs"):
                io_basic(path)
            with self.assertRaises(ValueError):
                list(iter_basic(path))


if __name__ == "__main__":
    unittest.main()
