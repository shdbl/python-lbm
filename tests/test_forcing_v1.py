"""Regression tests for the new forcing conversion public boundaries."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import numpy as np
import xarray as xr

from python_lbm import forcing_v1 as f
from python_lbm._regrid import TARGET_LAT, TARGET_LON
from python_lbm.io import ROOT
from python_lbm.make_basic import SIG20
from python_lbm.vertical import SIG
from support import tempdir


def dataset(sigma=SIG):
    fields = {}
    for index, key in enumerate("vdtp"):
        dims = ("lat", "lon") if key == "p" else ("sigma", "lat", "lon")
        shape = (64, 128) if key == "p" else (20, 64, 128)
        arr = np.broadcast_to(np.arange(128, dtype="f4") + index, shape).copy()
        fields[key] = (dims, arr, {"units": f.CANONICAL_UNITS[key]})
    coords = {
        "sigma": ("sigma", sigma, {"units": "1"}),
        "lat": ("lat", TARGET_LAT, {"units": "degrees_north"}),
        "lon": ("lon", TARGET_LON, {"units": "degrees_east"}),
    }
    return xr.Dataset(fields, coords=coords)


class ForcingV1Tests(unittest.TestCase):
    def test_identity_and_coordinate_order(self):
        source = dataset()
        canonical = f.normalize_forcing(source)
        for key in "vdtp":
            np.testing.assert_array_equal(canonical.fields[key], source[key])
        report = f.inspect_forcing(source)
        self.assertTrue(report["grid_match"])
        self.assertFalse(report["regridded"])
        self.assertEqual(report["units_status"], "declared")
        flipped = source.isel(lat=slice(None, None, -1), lon=slice(None, None, -1))
        other = f.normalize_forcing(flipped)
        for key in "vdtp":
            np.testing.assert_array_equal(other.fields[key], canonical.fields[key])

    def test_sigma_conventions(self):
        f.normalize_forcing(dataset(SIG20), sigma_convention="classic_sig20")
        with self.assertRaises(f.ForcingError):
            f.normalize_forcing(dataset(SIG20))

    def test_full_roundtrip_and_exclusive_publication(self):
        with tempdir() as tmp:
            root = Path(tmp)
            original = dataset()
            target = root / "forcing.grd"
            dry = f.convert_forcing(original, target, dry_run=True)
            self.assertEqual(dry["size"], 1999336)
            self.assertFalse(target.exists())
            written = f.convert_forcing(original, target)
            self.assertEqual(written["sha256"], dry["sha256"])
            restored = f.read_forcing_grd(target)
            for key in "vdtp":
                np.testing.assert_array_equal(restored.fields[key], original[key])
            with self.assertRaisesRegex(f.ForcingError, "E_OUTPUT_EXISTS"):
                f.convert_forcing(original, target)
            copy = root / "copy.grd"
            f.convert_forcing(target, copy)
            self.assertEqual(target.read_bytes(), copy.read_bytes())
            nc = root / "out.nc"
            f.convert_forcing(target, nc, output_format="nc")
            back = root / "back.grd"
            f.convert_forcing(nc, back)
            self.assertEqual(target.read_bytes(), back.read_bytes())

    def test_legacy_without_sidecar(self):
        path = ROOT / "input/f.t42.grd"
        self.assertEqual(f.read_forcing_grd(path).units_status, "unknown")
        self.assertEqual(f.inspect_forcing(path)["units_status"], "unknown")
        self.assertFalse(f.validate_forcing(path, raise_errors=False)["valid"])
        with tempdir() as tmp:
            target = Path(tmp) / "identity.grd"
            f.convert_forcing(path, target, units=f.CANONICAL_UNITS)
            self.assertEqual(path.read_bytes(), target.read_bytes())

    def test_validation_and_direct_constructor(self):
        source = dataset()
        mismatched = source.copy(deep=True)
        mismatched["t"].attrs["units"] = "bananas"
        with self.assertRaises(f.ForcingError):
            f.normalize_forcing(mismatched)
        missing = source.copy(deep=True)
        del missing["t"].attrs["units"]
        with self.assertRaisesRegex(f.ForcingError, "E_UNITS_MISSING"):
            f.normalize_forcing(missing)
        self.assertTrue(f.inspect_forcing(missing)["geometry_only"])
        fields = {k: np.array(source[k]) for k in "vdtp"}
        coords = f.ForcingCoordinates(TARGET_LAT, TARGET_LON, SIG,
                                      sigma_convention="model_formula")
        fields["t"][0, 0, 0] = np.nan
        with self.assertRaisesRegex(f.ForcingError, "E_NONFINITE"):
            f.ForcingDataset(fields, f.CANONICAL_UNITS, coords)
        fields["t"][0, 0, 0] = 0
        with self.assertRaisesRegex(f.ForcingError, "E_UNITS_INCOMPATIBLE"):
            f.ForcingDataset(fields, dict(f.CANONICAL_UNITS, t="bananas"), coords)
        bad = f.ForcingCoordinates(TARGET_LAT[::-1], TARGET_LON, SIG,
                                   sigma_convention="model_formula")
        with self.assertRaisesRegex(f.ForcingError, "E_COORD_ORDER"):
            f.ForcingDataset(fields, f.CANONICAL_UNITS, bad)

    def test_q_layout_and_broadcast(self):
        source = dataset()
        source["q"] = (("lat", "lon"), np.ones((64, 128), dtype="f4"),
                       {"units": f.CANONICAL_UNITS["q"]})
        with self.assertRaisesRegex(f.ForcingError, "E_Q_BROADCAST_REQUIRED"):
            f.normalize_forcing(source)
        a = f.normalize_forcing(source, broadcast_2d={"q": "constant"})
        np.testing.assert_array_equal(a.fields["q"], np.ones((20, 64, 128), dtype="f4"))
        with tempdir() as tmp:
            target = Path(tmp) / "q.grd"
            with self.assertRaisesRegex(f.ForcingError, "E_Q_GRD_REQUIRES_LAYOUT"):
                f.write_forcing_grd(a, target)
            report = f.write_forcing_grd(a, target, layout="classic_q")
            self.assertEqual(report["size"], 2654856)
            restored = f.read_forcing_grd(target, layout="classic_q")
            np.testing.assert_array_equal(restored.fields["q"], a.fields["q"])

    def test_units_conversion(self):
        source = dataset()
        source["t"].attrs["units"] = "K/day"
        with self.assertRaises(f.ForcingError):
            f.normalize_forcing(source)
        a = f.normalize_forcing(source, unit_policy="convert")
        np.testing.assert_array_equal(a.fields["t"], (source["t"].values.astype("f8") / 86400).astype("f4"))

    def test_grd_structure_and_sidecar_hash(self):
        with tempdir() as tmp:
            root = Path(tmp)
            target = root / "forcing.grd"
            f.convert_forcing(dataset(), target)
            bad = root / "bad.grd"
            bad.write_bytes(target.read_bytes()[:-1])
            with self.assertRaisesRegex(f.ForcingError, "E_GRD_STRUCTURE"):
                f.read_forcing_grd(bad)
            payload = bytearray(target.read_bytes())
            payload[4] ^= 1
            target.write_bytes(payload)
            with self.assertRaisesRegex(f.ForcingError, "E_SIDECAR_MISMATCH"):
                f.read_forcing_grd(target)
            sc = root / "forcing.grd.provenance.json"
            sc.write_text("{broken", encoding="utf8")
            with self.assertRaisesRegex(f.ForcingError, "E_SIDECAR_INVALID"):
                f.read_forcing_grd(target)

    def test_invalid_coordinate_time_and_data(self):
        for source, expected in [
            (dataset().isel(sigma=slice(1, None)), "E_LEVEL_COUNT"),
            (dataset().expand_dims(time=[0]), "E_TIME_UNSUPPORTED"),
            (dataset().assign_coords(valid_time=np.datetime64("2000-01-01")), "E_TIME_UNSUPPORTED"),
            (dataset().expand_dims(time=np.arange(12)), "E_TIME_UNSUPPORTED"),
            (dataset().assign_coords(lon=("lon", np.zeros(128), {"units": "degrees_east"})), "E_COORD_DUPLICATE"),
        ]:
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(f.ForcingError, expected):
                    f.normalize_forcing(source)
        source = dataset()
        source["t"].values[0, 0, 0] = np.inf
        with self.assertRaisesRegex(f.ForcingError, "E_NONFINITE"):
            f.normalize_forcing(source)
        with self.assertRaisesRegex(f.ForcingError, "E_METHOD_UNSUPPORTED"):
            f.normalize_forcing(dataset(), method="nearest")

    def test_regional_input_rejected_and_global_regrid(self):
        source = dataset().isel(lon=slice(0, 64))
        with self.assertRaisesRegex(f.ForcingError, "E_DOMAIN"):
            f.normalize_forcing(source, regrid=True)
        coarse = dataset().isel(lon=slice(None, None, 2))
        report = f.inspect_forcing(coarse, regrid=True)
        self.assertTrue(report["regridded"])
        self.assertFalse(report["grid_match"])

    def test_multicase_select_and_rewrite_single_case(self):
        with tempdir() as tmp:
            root = Path(tmp)
            first = dataset()
            second = dataset()
            second["t"].values[:] = -5
            p1, p2 = root / "one.grd", root / "two.grd"
            f.convert_forcing(first, p1)
            f.convert_forcing(second, p2)
            multi = root / "multi.grd"
            multi.write_bytes(p1.read_bytes() + p2.read_bytes())
            selected = f.read_forcing_grd(multi, case=2)
            self.assertEqual(selected.case_count, 2)
            np.testing.assert_array_equal(selected.fields["t"], second["t"])
            out = root / "selected.grd"
            report = f.convert_forcing(multi, out, case=2, units=f.CANONICAL_UNITS)
            self.assertEqual(out.read_bytes(), p2.read_bytes())
            self.assertEqual(report["sidecar"]["source"]["metadata"]["selected_case"], 2)
            self.assertEqual(f.read_forcing_grd(out).case_count, 1)

    def test_p_singleton_and_numpy_optional_xarray(self):
        source = dataset()
        pressure = source["p"].values.copy()
        source["p"] = (("surface", "lat", "lon"), pressure[None, ...], {"units": "s-1"})
        a = f.normalize_forcing(source, p_level_dim="surface")
        np.testing.assert_array_equal(a.fields["p"], pressure)
        arrays = {key: np.array(dataset()[key]) for key in "vdtp"}
        with patch("python_lbm._forcing.common._regrid_get_xarray", return_value=None):
            b = f.normalize_forcing(arrays, units=f.CANONICAL_UNITS,
                                    lat=TARGET_LAT, lon=TARGET_LON, sigma=SIG,
                                    lat_units="degrees_north", lon_units="degrees_east", sigma_units="1")
        for key in "vdtp":
            np.testing.assert_array_equal(a.fields[key], b.fields[key])

    def test_pint_optional_and_diagnostics(self):
        source = dataset()
        source["t"].attrs["units"] = "K/day"
        expected = f.normalize_forcing(source, unit_policy="convert")
        with patch("python_lbm._forcing.units._get_pint", return_value=None):
            fallback = f.normalize_forcing(source, unit_policy="convert")
        np.testing.assert_array_equal(expected.fields["t"], fallback.fields["t"])
        source = dataset()
        source["t"].values[:] = -2
        report = f.inspect_forcing(source)
        diag = report["diagnostics"]["t"]
        self.assertAlmostEqual(diag["source_integral"], -8 * np.pi)
        self.assertAlmostEqual(diag["target_integral"], -8 * np.pi)
        self.assertAlmostEqual(diag["negative_fraction"], 1)
        self.assertFalse(diag["data_modified_by_diagnostics"])

    def test_mask_scale_and_metadata_validation(self):
        source = dataset()
        source["t"].attrs["missing_value"] = -999.
        source["t"].values[0, 0, 0] = -999.
        with self.assertRaisesRegex(f.ForcingError, "E_MASK"):
            f.normalize_forcing(source)
        source = dataset()
        source["t"].attrs["scale_factor"] = 2.
        with self.assertRaisesRegex(f.ForcingError, "E_SCALE_UNSUPPORTED"):
            f.normalize_forcing(source)
        with self.assertRaisesRegex(f.ForcingError, "E_PROVENANCE_INVALID"):
            f.normalize_forcing(dataset(), metadata={"unexpected": float("nan")})

    def test_coordinate_scale_fill_and_identity(self):
        for coord, attr, value in (
                ("lat", "scale_factor", 2.0), ("lat", "add_offset", 1.0),
                ("lon", "scale_factor", 2.0), ("sigma", "add_offset", 1.0)):
            source = dataset().copy()
            source.coords[coord].attrs[attr] = value
            with self.subTest(coord=coord, attr=attr):
                with self.assertRaisesRegex(f.ForcingError, "E_SCALE_UNSUPPORTED"):
                    f.normalize_forcing(source)
                with self.assertRaisesRegex(f.ForcingError, "E_SCALE_UNSUPPORTED"):
                    f.inspect_forcing(source)
        identity = dataset().copy()
        for coord in ("lat", "lon", "sigma"):
            identity.coords[coord].attrs["scale_factor"] = 1.0
            identity.coords[coord].attrs["add_offset"] = 0.0
        f.normalize_forcing(identity)
        filled = dataset().copy()
        filled.coords["lat"].attrs["_FillValue"] = float(TARGET_LAT[5])
        with self.assertRaisesRegex(f.ForcingError, "E_MASK"):
            f.normalize_forcing(filled)
        arrays = {key: np.array(dataset()[key]) for key in "vdtp"}
        opts = dict(units=f.CANONICAL_UNITS, lat=TARGET_LAT, lon=TARGET_LON, sigma=SIG,
                    lat_units="degrees_north", lon_units="degrees_east", sigma_units="1")
        masked = np.ma.masked_array(TARGET_LAT.copy(), mask=np.ones(64, dtype=bool))
        masked.mask[0] = False
        with self.assertRaisesRegex(f.ForcingError, "E_MASK"):
            f.normalize_forcing(arrays, **dict(opts, lat=masked))
        import netCDF4

        def write_netcdf(path, *, lat_attrs=None, lat_fill=None):
            with netCDF4.Dataset(path, "w") as nc:
                nc.createDimension("lat", 64)
                nc.createDimension("lon", 128)
                nc.createDimension("sigma", 20)
                for key, dims, shape in (
                        ("v", ("sigma", "lat", "lon"), (20, 64, 128)),
                        ("d", ("sigma", "lat", "lon"), (20, 64, 128)),
                        ("t", ("sigma", "lat", "lon"), (20, 64, 128)),
                        ("p", ("lat", "lon"), (64, 128))):
                    var = nc.createVariable(key, "f4", dims)
                    var.set_auto_maskandscale(False)
                    var.units = f.CANONICAL_UNITS[key]
                    var[:] = np.zeros(shape, dtype="f4")
                kwargs = {"fill_value": lat_fill} if lat_fill is not None else {}
                lat_var = nc.createVariable("lat", "f8", ("lat",), **kwargs)
                lat_var.set_auto_maskandscale(False)
                lat_var[:] = TARGET_LAT
                lat_var.units = "degrees_north"
                for key, value in (lat_attrs or {}).items():
                    lat_var.setncattr(key, value)
                for name, values, unit in (("lon", TARGET_LON, "degrees_east"),
                                           ("sigma", SIG, "1")):
                    var = nc.createVariable(name, "f8", (name,))
                    var.set_auto_maskandscale(False)
                    var[:] = values
                    var.units = unit

        with tempdir() as tmp:
            root = Path(tmp)
            for label, attrs, fill_value, expected in (
                    ("scale", {"scale_factor": 2.0}, None, "E_SCALE_UNSUPPORTED"),
                    ("offset", {"add_offset": 1.0}, None, "E_SCALE_UNSUPPORTED"),
                    ("fill", None, float(TARGET_LAT[5]), "E_MASK")):
                path = root / f"lat_{label}.nc"
                write_netcdf(path, lat_attrs=attrs, lat_fill=fill_value)
                with self.subTest(netcdf=label):
                    with self.assertRaisesRegex(f.ForcingError, expected):
                        f.normalize_forcing(path)
            identity_path = root / "lat_identity.nc"
            write_netcdf(identity_path, lat_attrs={"scale_factor": 1.0, "add_offset": 0.0})
            f.normalize_forcing(identity_path)

    def test_atomic_sidecar_publication_failure(self):
        from python_lbm._forcing import writer
        with tempdir() as tmp:
            root = Path(tmp)
            target = root / "forcing.grd"
            original = writer.os.link

            def fail_second(source, destination):
                if str(destination).endswith(".provenance.json"):
                    raise OSError("simulated sidecar error")
                original(source, destination)

            with patch.object(writer.os, "link", side_effect=fail_second):
                with self.assertRaisesRegex(f.ForcingError, "E_IO"):
                    f.convert_forcing(dataset(), target)
            self.assertEqual(list(root.iterdir()), [])
            f.convert_forcing(dataset(), target)
            self.assertTrue(target.exists())

    def test_normalized_hash_and_output_path(self):
        with tempdir() as tmp:
            root = Path(tmp)
            target = root / "forcing.grd"
            report = f.convert_forcing(dataset(), target)
            sidecar = root / "forcing.grd.provenance.json"
            data = json.loads(sidecar.read_text(encoding="utf8"))
            data["output"]["normalized_sha256"] = "0" * 64
            sidecar.write_text(json.dumps(data), encoding="utf8")
            with self.assertRaisesRegex(f.ForcingError, "E_SIDECAR_MISMATCH"):
                f.read_forcing_grd(target)
            with self.assertRaisesRegex(f.ForcingError, "E_IO"):
                f.convert_forcing(dataset(), root / "missing/file.grd", dry_run=True)
            self.assertFalse((root / "missing").exists())

    def test_regrid_across_periodic_seam_and_shifted_longitudes(self):
        source = dataset().isel(lon=slice(0, None, 2))
        lon = source.lon.values
        values = np.cos(np.deg2rad(lon)).astype("f4")
        source["t"].values[:] = values
        actual = f.normalize_forcing(source, regrid=True).fields["t"]
        expected = np.interp(TARGET_LON, np.r_[lon, 360.], np.r_[values, values[0]])
        np.testing.assert_allclose(actual[0, 0], expected, rtol=1e-7, atol=1e-7)
        shifted = source.assign_coords(lon=("lon", (lon+180)%360-180, {"units":"degrees_east"})).sortby("lon")
        other = f.normalize_forcing(shifted, regrid=True)
        np.testing.assert_array_equal(other.fields["t"], actual)

    def test_field_and_vertical_errors(self):
        source = dataset()
        for bad, pattern in [
            (source.drop_vars("d"), "E_FIELD_MISSING"),
            (source.assign(other=source["t"]), "E_FIELD_UNKNOWN"),
            (source.rename({"sigma":"pressure"}).assign_coords(pressure=("pressure", np.linspace(1000, 5, 20), {"units":"hPa"})), "E_VERTICAL_UNSUPPORTED"),
            (source.isel(sigma=slice(None, None, -1)), "E_LEVEL_ORDER|E_LEVEL_VALUES"),
            (source.drop_vars("p").assign(p=(("lat",), np.ones(64), {"units":"s-1"})), "E_P_SHAPE|E_DIM_UNKNOWN"),
        ]:
            with self.subTest(pattern=pattern):
                with self.assertRaisesRegex(f.ForcingError, pattern):
                    f.normalize_forcing(bad)
        with patch("python_lbm._forcing.units._get_pint", return_value=None):
            bad = dataset()
            bad["t"].attrs["units"] = "K/fortnight"
            with self.assertRaisesRegex(f.ForcingError, "E_UNITS_CONVERSION_UNAVAILABLE"):
                f.normalize_forcing(bad, unit_policy="convert")

    def test_sidecar_only_collision_and_cli_usage(self):
        with tempdir() as tmp:
            root = Path(tmp)
            sidecar = root / "out.grd.provenance.json"
            sidecar.write_bytes(b"existing data")
            target = root / "out.grd"
            with self.assertRaisesRegex(f.ForcingError, "E_OUTPUT_EXISTS"):
                f.convert_forcing(dataset(), target)
            self.assertFalse(target.exists())
            self.assertEqual(sidecar.read_bytes(), b"existing data")
            result = subprocess.run([sys.executable, "-m", "python_lbm", "forcing-v1",
                                     "validate", "file.nc", "--units", "[1]", "--json"],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stderr)["errors"][0]["code"], "E_USAGE")

    def test_float64_cast_and_metadata_hashes(self):
        source = dataset()
        source["t"] = source["t"].astype("f8") + 1.0/3.0
        source["t"].attrs["units"] = "K s-1"
        with tempdir() as tmp:
            root = Path(tmp)
            one, two = root/"one.grd", root/"two.grd"
            left = f.convert_forcing(source, one, metadata={"experiment":"synthetic"})
            right = f.convert_forcing(source, two, metadata={"experiment":"synthetic"})
            self.assertEqual(left["normalized_sha256"], right["normalized_sha256"])
            self.assertEqual(one.read_bytes(), two.read_bytes())
            np.testing.assert_array_equal(f.read_forcing_grd(one).fields["t"], source["t"].values.astype("f4"))

    def test_numpy_mapping_boundaries_and_dataarray_mapping(self):
        original = dataset()
        arrays = {key: np.array(original[key]) for key in "vdtp"}
        opts = dict(units=f.CANONICAL_UNITS, lat=TARGET_LAT, lon=TARGET_LON,
                    sigma=SIG, lat_units="degrees_north", lon_units="degrees_east",
                    sigma_units="1")
        a = f.normalize_forcing({key: original[key] for key in "vdtp"})
        np.testing.assert_array_equal(a.fields["t"], arrays["t"])
        for bad, code in [
            ({**arrays, "t": np.ma.masked_array(arrays["t"], mask=arrays["t"] == 2)}, "E_MASK"),
            ({**arrays, "t": arrays["t"].astype("i4")}, "E_TYPE"),
            ({**arrays, "unknown": arrays["t"]}, "E_FIELD_UNKNOWN"),
        ]:
            with self.assertRaisesRegex(f.ForcingError, code):
                f.normalize_forcing(bad, **opts)
        with self.assertRaisesRegex(f.ForcingError, "E_DIM_UNKNOWN"):
            f.normalize_forcing(arrays, **opts, lat_dim="wrong")

    def test_grd_header_case_and_sidecar_schema_errors(self):
        with tempdir() as tmp:
            root = Path(tmp)
            path = root / "canonical.grd"
            result = f.convert_forcing(dataset(), path)
            sc = root / "canonical.grd.provenance.json"
            for field, value in (("schema_version", 999), ("kind", "bad"), ("layout", "classic_q")):
                inconsistent = dict(result["sidecar"], **{field:value})
                sc.write_text(json.dumps(inconsistent), encoding="utf8")
                with self.assertRaisesRegex(f.ForcingError, "E_SIDECAR_(INVALID|MISMATCH)"):
                    f.read_forcing_grd(path)
            sc.write_text(json.dumps(result["sidecar"]), encoding="utf8")
            with self.assertRaisesRegex(f.ForcingError, "E_GRD_STRUCTURE"):
                f.read_forcing_grd(path, case=2)
            broken = root / "broken.grd"
            raw = bytearray(path.read_bytes()); raw[0] ^= 1
            broken.write_bytes(raw)
            with self.assertRaisesRegex(f.ForcingError, "E_GRD_STRUCTURE"):
                f.read_forcing_grd(broken)
            with self.assertRaisesRegex(f.ForcingError, "E_OUTPUT_EXISTS"):
                f.convert_forcing(path, path)
            self.assertEqual(path.stat().st_size, result["size"])

    def test_sidecar_case_types_and_cli_json_errors(self):
        with tempdir() as tmp:
            root = Path(tmp)
            path = root / "case.grd"
            report = f.convert_forcing(dataset(), path)
            sc = root / "case.grd.provenance.json"
            base = json.loads(json.dumps(report["sidecar"]))
            for key, value in (
                    ("case", "bad"), ("case", {}), ("case", 1.9), ("case", True),
                    ("case", 0), ("case_count", "bad"), ("case_count", True),
                    ("case_count", 0)):
                bad = json.loads(json.dumps(base))
                bad[key] = value
                sc.write_text(json.dumps(bad), encoding="utf8")
                with self.subTest(key=key, value=repr(value)):
                    with self.assertRaisesRegex(f.ForcingError, "E_SIDECAR_INVALID"):
                        f.read_forcing_grd(path)
            for value in ("bad", ["bad"] * 20, True, [1.0] * 19 + [True], {"a": 1}):
                bad = json.loads(json.dumps(base))
                bad["vertical"]["sigma_values"] = value
                sc.write_text(json.dumps(bad), encoding="utf8")
                with self.subTest(sigma_values=repr(value)):
                    with self.assertRaisesRegex(f.ForcingError, "E_SIDECAR_INVALID"):
                        f.read_forcing_grd(path)
            for mutate in (
                    lambda data: data["fields"]["t"].__setitem__("shape", "bad"),
                    lambda data: data["fields"]["t"].__setitem__("units_status", "bad"),
                    lambda data: data["vertical"].pop("source"),
                    lambda data: data["horizontal"].__setitem__("regridded", "false")):
                bad = json.loads(json.dumps(base))
                mutate(bad)
                sc.write_text(json.dumps(bad), encoding="utf8")
                with self.assertRaisesRegex(f.ForcingError, "E_SIDECAR_INVALID"):
                    f.read_forcing_grd(path)
            missing_case = json.loads(json.dumps(base))
            missing_case.pop("case", None)
            sc.write_text(json.dumps(missing_case), encoding="utf8")
            self.assertEqual(f.read_forcing_grd(path).case, 1)
            bad = json.loads(json.dumps(base))
            bad["case"] = "bad"
            sc.write_text(json.dumps(bad), encoding="utf8")
            proc = subprocess.run(
                [sys.executable, "-m", "python_lbm", "forcing-v1", "validate", str(path), "--json"],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 3)
            self.assertNotIn("Traceback", proc.stderr)
            payload = json.loads(proc.stderr)
            self.assertFalse(payload["valid"])
            self.assertEqual(payload["errors"][0]["code"], "E_SIDECAR_INVALID")

    def test_finite_float32_and_geometry_only_write_rejected(self):
        source = dataset()
        source["t"] = source["t"].astype("f8") * 1e50
        source["t"].attrs["units"] = "K s-1"
        with self.assertRaisesRegex(f.ForcingError, "E_NONFINITE"):
            f.normalize_forcing(source)
        no_units = dataset()
        del no_units["t"].attrs["units"]
        with tempdir() as tmp:
            target = Path(tmp) / "out.grd"
            with self.assertRaisesRegex(f.ForcingError, "E_UNITS_MISSING"):
                f.convert_forcing(no_units, target, allow_geometry_only=True)
            self.assertFalse(target.exists())

    def test_stable_schema_and_cli_validate_inspect(self):
        with tempdir() as tmp:
            root = Path(tmp)
            source = root / "source.nc"
            dataset().to_netcdf(source)
            for operation in ("validate", "inspect"):
                result = subprocess.run([sys.executable, "-m", "python_lbm", "forcing-v1",
                                         operation, str(source), "--json"],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(json.loads(result.stdout)["valid"])
            try:
                import jsonschema
            except ImportError:
                return
            schema = json.loads((Path(__file__).resolve().parent /
                                 "forcing-provenance-v1.schema.json").read_text(encoding="utf8"))
            for fmt in ("grd", "nc"):
                report = f.convert_forcing(source, root / ("result." + fmt), output_format=fmt)
                jsonschema.Draft202012Validator(schema).validate(report["sidecar"])

    def test_generated_forcing_classic_sig20_identity(self):
        from python_lbm import make_forcing
        from python_lbm.io import forcing as old_read
        with tempdir() as tmp:
            root = Path(tmp)
            old = root / "generated.grd"
            new = root / "converted.grd"
            make_forcing.save(old, make_forcing.generate())
            f.convert_forcing(old, new, units=f.CANONICAL_UNITS,
                              sigma_convention="classic_sig20")
            self.assertEqual(old.read_bytes(), new.read_bytes())
            converted = f.read_forcing_grd(new)
            np.testing.assert_array_equal(converted.coordinates.sigma, SIG20)
            for key in "vdt":
                np.testing.assert_array_equal(converted.fields[key], old_read(old)[key])
            np.testing.assert_array_equal(converted.fields["p"], old_read(old)["p"][0])

    def test_coordinate_negative_variants(self):
        variants = [
            (TARGET_LAT[[0,2,1,*range(3,64)]], TARGET_LON, "E_COORD_ORDER"),
            (np.linspace(95,-85,64), TARGET_LON, "E_LAT_RANGE"),
            (TARGET_LAT, np.linspace(0,361,128), "E_LON_RANGE"),
            (TARGET_LAT, np.linspace(-30,330,128), "E_LON_CONVENTION"),
            (TARGET_LAT, np.linspace(0,360,128), "E_COORD_DUPLICATE"),
        ]
        for lat, lon, error in variants:
            with self.subTest(error=error):
                source = dataset().assign_coords(
                    lat=("lat",lat,{"units":"degrees_north"}),
                    lon=("lon",lon,{"units":"degrees_east"}))
                with self.assertRaisesRegex(f.ForcingError, error):
                    f.normalize_forcing(source)

    def test_cli(self):
        with tempdir() as tmp:
            root = Path(tmp)
            source = root / "input.nc"
            dataset().to_netcdf(source)
            target = root / "output.grd"
            command = [sys.executable, "-m", "python_lbm", "forcing-v1", "convert",
                       str(source), str(target), "--json"]
            dry = subprocess.run(command + ["--dry-run"], capture_output=True, text=True)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertTrue(json.loads(dry.stdout)["dry_run"])
            self.assertFalse(target.exists())
            first = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stderr)
            again = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(again.returncode, 4, again.stderr)
            self.assertEqual(json.loads(again.stderr)["errors"][0]["code"], "E_OUTPUT_EXISTS")
