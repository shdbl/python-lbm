import json
import unittest

import numpy as np
import xarray as xr

from support import tempdir
from python_lbm.era5 import (HEATING_UNITS, prepare_era5_basic, prepare_heating,
                        write_pattern, write_provenance)
from python_lbm.io import ROOT, basic, pattern
from python_lbm.make_basic import save as save_basic
from python_lbm.make_forcing import generate
from python_lbm.regrid import (GRID_MATCH_TOLERANCE, TARGET_LAT, TARGET_LON,
                          GridError, regrid)

REF = ROOT / "reference_inputs"
AZMANNUAL = [0., 0., .1, .3, .5, .8, 1., .6, .3, .1] + [0.] * 10
LAT_WIDE = np.arange(90.0, -90.1, -2.5)
LON_25 = np.arange(0.0, 360.0, 2.5)
LON_5 = np.arange(0.0, 360.0, 5.0)


def surface(values, lat, lon, *, units="K", name=None):
    coords = {
        "lat": ("lat", np.asarray(lat, dtype="f8"), {"units": "degrees_north"}),
        "lon": ("lon", np.asarray(lon, dtype="f8"), {"units": "degrees_east"}),
    }
    attrs = {} if units is None else {"units": units}
    return xr.DataArray(np.asarray(values, dtype="f8"), dims=("lat", "lon"),
                        coords=coords, attrs=attrs, name=name)


class RealInputTests(unittest.TestCase):
    def test_bilinear_known_bilinear_field(self):
        lat, lon = LAT_WIDE, LON_25
        field = (1.0 + 2.0 * lat[:, None] + 3.0 * lon[None, :]
                 + 0.1 * lat[:, None] * lon[None, :])
        out, prov = regrid(surface(field, lat, lon), name="analytic")
        self.assertEqual(out.shape, (64, 128))
        self.assertEqual(out.dtype, np.dtype("f8"))
        self.assertEqual(prov["method"], "bilinear")
        self.assertEqual(prov["operation"], "bilinear_interpolation")
        self.assertTrue(prov["interpolated"])
        self.assertFalse(prov["conservative"])
        self.assertEqual(prov["target"]["grid"], "T42 Gaussian")
        self.assertEqual(prov["target"]["shape"], [64, 128])
        self.assertEqual(prov["source"]["lat"]["direction"], "north_to_south")
        self.assertEqual(prov["source"]["lon"]["convention"], "0..360")
        self.assertEqual(prov["units"]["source"], "K")
        self.assertEqual(prov["units"]["conversion"], "none")
        expected = (1.0 + 2.0 * TARGET_LAT[:, None] + 3.0 * TARGET_LON[None, :]
                    + 0.1 * TARGET_LAT[:, None] * TARGET_LON[None, :])
        np.testing.assert_allclose(out, expected, rtol=0.0, atol=1e-9)

    def test_coordinate_directions_and_longitude_conventions(self):
        lat, lon = LAT_WIDE, LON_25
        field = (np.cos(np.deg2rad(2.0 * lon))[None, :]
                 + 0.01 * lat[:, None] + 0.0 * lon[None, :])
        base, base_prov = regrid(surface(field, lat, lon), name="base")
        self.assertTrue(base_prov["source"]["lon"]["periodic"])

        ascending = regrid(surface(field[::-1], lat[::-1], lon), name="lat_asc")
        np.testing.assert_allclose(ascending[0], base, rtol=0.0, atol=1e-12)
        self.assertEqual(ascending[1]["source"]["lat"]["order"], "ascending")
        self.assertEqual(ascending[1]["source"]["lat"]["direction"], "south_to_north")
        self.assertTrue(any("latitude order ascending" in x
                            for x in ascending[1]["normalization"]))

        descending_lon = regrid(surface(field[:, ::-1], lat, lon[::-1]), name="lon_desc")
        np.testing.assert_allclose(descending_lon[0], base, rtol=0.0, atol=1e-12)
        self.assertEqual(descending_lon[1]["source"]["lon"]["order"], "descending")
        self.assertEqual(descending_lon[1]["source"]["lon"]["direction"], "east_to_west")

        lon_neg = np.arange(-180.0, 180.0, 2.5)
        field_neg = (np.cos(np.deg2rad(2.0 * lon_neg))[None, :]
                     + 0.01 * lat[:, None] + 0.0 * lon_neg[None, :])
        neg = regrid(surface(field_neg, lat, lon_neg), name="lon_neg")
        np.testing.assert_allclose(neg[0], base, rtol=0.0, atol=1e-12)
        self.assertEqual(neg[1]["source"]["lon"]["convention"], "-180..180")
        self.assertEqual(neg[1]["source"]["lon"]["units"], "degrees_east")
        self.assertTrue(any("-180..180 -> 0..360" in x
                            for x in neg[1]["normalization"]))
        np.testing.assert_array_equal(np.asarray(neg[1]["source"]["lon"]["values"]), lon_neg)

    def test_grid_match_no_interpolation(self):
        data = 7.0 + TARGET_LAT[:, None] + 2.0 * TARGET_LON[None, :]
        out, prov = regrid(surface(data, TARGET_LAT, TARGET_LON), name="target")
        self.assertEqual(prov["operation"], "grid_match_no_interpolation")
        self.assertFalse(prov["interpolated"])
        self.assertTrue(prov["grid_match"])
        np.testing.assert_array_equal(out, data)

        # Same grid with ascending latitude and -180..180 longitude must still
        # be recognised as a grid match after documented reordering.
        lat_asc = TARGET_LAT[::-1]
        lon_neg = ((TARGET_LON + 180.0) % 360.0) - 180.0
        order = np.argsort(lon_neg)
        data_neg = data[::-1][:, order]
        out2, prov2 = regrid(surface(data_neg, lat_asc, lon_neg[order]), name="target_neg")
        np.testing.assert_array_equal(out2, data)
        self.assertEqual(prov2["operation"], "grid_match_no_interpolation")
        self.assertFalse(prov2["interpolated"])
        self.assertEqual(prov2["source"]["lat"]["order"], "ascending")
        self.assertEqual(prov2["source"]["lon"]["convention"], "-180..180")

        path = REF / "forcing/frc.nc"
        if path.is_file():
            # Optional archived T42 NetCDF sample: rounded latitude labels
            # within the documented tolerance still match the target grid.
            with xr.open_dataset(path, decode_times=False) as ds:
                da = ds["t"].isel(time=0, lev=5)
                out3, prov3 = regrid(da, name="archived_frc_t")
                values = np.asarray(da.values)
            np.testing.assert_array_equal(out3, values.astype("f8"))
            self.assertEqual(prov3["operation"], "grid_match_no_interpolation")
            self.assertFalse(prov3["interpolated"])
            self.assertTrue(prov3["source"]["lon"]["periodic"])
            self.assertLessEqual(prov3["coordinate_max_abs_difference"]["lat"],
                                 GRID_MATCH_TOLERANCE)
            self.assertIsNone(prov3["source"]["units"])
            self.assertTrue(any("geometric" in x for x in prov3.get("notes", [])))

    def test_periodic_seam_and_domain_checks(self):
        lat, lon = LAT_WIDE, LON_5
        source = np.cos(np.deg2rad(4.0 * lon))[None, :] + 0.0 * lat[:, None]
        out, prov = regrid(surface(source, lat, lon), name="seam")
        self.assertTrue(prov["source"]["lon"]["periodic"])
        self.assertAlmostEqual(prov["source"]["lon"]["coverage_degrees"], 360.0, places=9)
        extended_lon = np.concatenate([lon, [360.0]])
        extended_values = np.concatenate([np.cos(np.deg2rad(4.0 * lon)), [1.0]])
        expected = np.interp(TARGET_LON, extended_lon, extended_values)
        np.testing.assert_allclose(out, np.broadcast_to(expected, out.shape),
                                   rtol=0.0, atol=1e-12)
        # The last target longitude is in the [355, 360] seam cell.
        self.assertGreater(TARGET_LON[-1], lon[-1])
        self.assertAlmostEqual(out[0, -1], expected[-1], places=12)

        regional_lon = np.arange(100.0, 201.0, 5.0)
        with self.assertRaisesRegex(GridError, "no extrapolation"):
            regrid(surface(np.zeros((lat.size, regional_lon.size)), lat, regional_lon),
                   name="regional_lon")
        regional_lat = np.arange(40.0, -40.1, -5.0)
        with self.assertRaisesRegex(GridError, "no extrapolation"):
            regrid(surface(np.zeros((regional_lat.size, lon.size)), regional_lat, lon),
                   name="regional_lat")
        path = REF / "real_pattern/PNA_pre.nc"
        if path.is_file():
            # Optional sample with missing (NaN) values; missing values are
            # rejected rather than filled or guessed.
            with xr.open_dataset(path, decode_times=False) as ds:
                with self.assertRaisesRegex(GridError, "NaN or infinite"):
                    regrid(ds["kpre"], name="PNA_kpre")

    def test_numpy_compatibility(self):
        lat, lon = LAT_WIDE, LON_25
        field = 2.0 + 0.05 * lat[:, None] + 0.02 * lon[None, :]
        da = surface(field, lat, lon, units="K")
        expected, _ = regrid(da, name="from_da")
        out, prov = regrid(field, name="from_numpy", lat=lat, lon=lon,
                           lat_units="degrees_north", lon_units="degrees_east",
                           units="K")
        np.testing.assert_array_equal(out, expected)
        self.assertEqual(prov["source"]["kind"], "numpy.ndarray")
        self.assertEqual(prov["source"]["dims"], ["lat", "lon"])
        self.assertEqual(prov["units"]["source"], "K")
        self.assertTrue(prov["source"]["physical_units_declared"])

        volume = np.stack([field, 2.0 * field, -field])
        out3, prov3 = regrid(volume, name="volume", lat=lat, lon=lon,
                             lat_units="degrees_north", lon_units="degrees_east",
                             units="K")
        self.assertEqual(out3.shape, (3, 64, 128))
        self.assertEqual(prov3["output"]["dims"], ["dim0", "lat", "lon"])
        np.testing.assert_allclose(out3[1], 2.0 * expected, rtol=0.0, atol=1e-12)
        np.testing.assert_allclose(out3[2], -expected, rtol=0.0, atol=1e-12)

        with self.assertRaisesRegex(GridError, "lat_units and lon_units"):
            regrid(field, lat=lat, lon=lon, units="K")
        with self.assertRaisesRegex(GridError, "assume_target=True"):
            regrid(np.zeros((64, 128)))

        target = np.arange(64 * 128, dtype="f8").reshape(64, 128)
        direct, direct_prov = regrid(target, name="assumed", assume_target=True)
        np.testing.assert_array_equal(direct, target)
        self.assertEqual(direct_prov["operation"], "assumed_target_no_interpolation")
        self.assertFalse(direct_prov["interpolated"])
        self.assertTrue(direct_prov["assumed_target_grid"])
        self.assertFalse(direct_prov["coordinates_provided"])
        self.assertTrue(direct_prov["source"]["lat"]["assumed"])
        self.assertIsNone(direct_prov["source"]["units"])
        self.assertTrue(any("geometric" in x for x in direct_prov["notes"]))

        with self.assertRaisesRegex(GridError, "last two axes"):
            regrid(np.zeros((32, 64)), assume_target=True)
        with self.assertRaisesRegex(GridError, "cannot be combined"):
            regrid(target, assume_target=True, lat=TARGET_LAT, lon=TARGET_LON)

    def test_cf_dimension_names_and_explicit_units(self):
        lat, lon = LAT_WIDE, LON_25
        field = 2.0 + 0.05 * lat[:, None] + 0.02 * lon[None, :]
        da = xr.DataArray(
            field, dims=("latitude", "longitude"),
            coords={"latitude": ("latitude", lat, {"units": "degrees_north"}),
                    "longitude": ("longitude", lon, {"units": "degrees_east"})},
            attrs={"units": "K"})
        out, prov = regrid(da, name="cf_names")
        self.assertEqual(out.shape, (64, 128))
        self.assertEqual(prov["source"]["dims"], ["latitude", "longitude"])
        self.assertEqual(prov["output"]["dims"], ["lat", "lon"])
        da2 = xr.DataArray(
            field, dims=("y", "x"),
            coords={"y": ("y", lat, {"units": "degrees_north",
                                     "standard_name": "latitude", "axis": "Y"}),
                    "x": ("x", lon, {"units": "degrees_east",
                                     "standard_name": "longitude", "axis": "X"})},
            attrs={"units": "K"})
        out2, prov2 = regrid(da2, name="cf_attrs")
        np.testing.assert_array_equal(out2, out)
        self.assertEqual(prov2["source"]["dims"], ["y", "x"])
        no_data_units = surface(field, lat, lon, units=None)
        out3, prov3 = regrid(no_data_units, name="declared", units="K/day")
        np.testing.assert_array_equal(out3, out)
        self.assertEqual(prov3["units"]["source"], "K/day")
        self.assertEqual(prov3["source"]["units_source"], "declared")
        prepared, heat_prov = prepare_heating(no_data_units, name="declared_heat",
                                              units="K/day")
        np.testing.assert_array_equal(prepared, out)
        self.assertEqual(heat_prov["units"]["source"], "K/day")

    def test_invalid_coordinates_units_and_missing_values(self):
        lat, lon = np.arange(90.0, -90.1, -2.5), LON_25
        good = surface(np.zeros((lat.size, lon.size)), lat, lon)
        self.assertEqual(regrid(good)[0].shape, (64, 128))

        duplicate_lat = np.array([90.0, 80.0, 80.0, 70.0])
        with self.assertRaisesRegex(GridError, "duplicate latitude"):
            regrid(surface(np.zeros((4, 4)), duplicate_lat, np.arange(4.0)))
        nonmono_lat = np.array([90.0, 70.0, 80.0, 60.0])
        with self.assertRaisesRegex(GridError, "monotonic"):
            regrid(surface(np.zeros((4, 4)), nonmono_lat, np.arange(4.0)))
        nonmono_lon = np.array([0.0, 10.0, 5.0, 20.0])
        with self.assertRaisesRegex(GridError, "monotonic"):
            regrid(surface(np.zeros((4, 4)), np.array([90.0, 80.0, 70.0, 60.0]), nonmono_lon))
        seam_duplicate = np.array([0.0, 120.0, 240.0, 360.0])
        with self.assertRaisesRegex(GridError, "duplicate longitude"):
            regrid(surface(np.zeros((4, 4)), np.array([90.0, 80.0, 70.0, 60.0]),
                           seam_duplicate))
        with self.assertRaisesRegex(GridError, r"\[-180, 360\]"):
            regrid(surface(np.zeros((4, 4)), np.array([90.0, 80.0, 70.0, 60.0]),
                           np.array([0.0, 10.0, 20.0, 400.0])))
        with self.assertRaisesRegex(GridError, "mix"):
            regrid(surface(np.zeros((4, 4)), np.array([90.0, 80.0, 70.0, 60.0]),
                           np.array([-10.0, 0.0, 10.0, 350.0])))
        with self.assertRaisesRegex(GridError, r"\[-90, 90\]"):
            regrid(surface(np.zeros((4, 4)), np.array([91.0, 80.0, 70.0, 60.0]),
                           np.arange(4.0)))

        for bad in (np.nan, np.inf, -np.inf):
            data = np.zeros((lat.size, lon.size))
            data[3, 4] = bad
            with self.assertRaisesRegex(GridError, "NaN or infinite"):
                regrid(surface(data, lat, lon))
        masked = np.ma.array(np.zeros((lat.size, lon.size)),
                             mask=np.zeros((lat.size, lon.size), dtype=bool))
        masked.mask[0, 0] = True
        with self.assertRaisesRegex(GridError, "masked"):
            regrid(masked, lat=lat, lon=lon, lat_units="degrees_north",
                   lon_units="degrees_east", units="K")

        no_units = surface(np.zeros((lat.size, lon.size)), lat, lon, units=None)
        with self.assertRaisesRegex(GridError, "no unit is assumed|units must be declared"):
            prepare_heating(no_units)
        bad_units = surface(np.zeros((lat.size, lon.size)), lat, lon, units="K/s")
        with self.assertRaisesRegex(GridError, "expected 'K/day'|do not match expected"):
            prepare_heating(bad_units)
        unknown_units = surface(np.zeros((lat.size, lon.size)), lat, lon, units="degC")
        with self.assertRaisesRegex(GridError, "unsupported data units"):
            regrid(unknown_units)

        no_coord_units = xr.DataArray(
            np.zeros((lat.size, lon.size)), dims=("lat", "lon"),
            coords={"lat": lat, "lon": lon}, attrs={"units": "K"})
        with self.assertRaisesRegex(GridError, "coordinate units must be declared"):
            regrid(no_coord_units)
        wrong_coord_units = xr.DataArray(
            np.zeros((lat.size, lon.size)), dims=("lat", "lon"),
            coords={"lat": ("lat", lat, {"units": "m"}),
                    "lon": ("lon", lon, {"units": "degrees_east"})},
            attrs={"units": "K"})
        with self.assertRaisesRegex(GridError, "degrees_north"):
            regrid(wrong_coord_units)
        unnamed = xr.DataArray(np.zeros((lat.size, lon.size)), dims=("x", "y"),
                               coords={"x": lat, "y": lon}, attrs={"units": "K"})
        with self.assertRaisesRegex(GridError, "cannot identify unique"):
            regrid(unnamed)
        explicit = regrid(unnamed, lat_dim="x", lon_dim="y", lat_units="degrees_north",
                          lon_units="degrees_east")
        self.assertEqual(explicit[0].shape, (64, 128))

        time_extra = xr.DataArray(
            np.zeros((1, lat.size, lon.size)), dims=("time", "lat", "lon"),
            coords={"time": [0], "lat": ("lat", lat, {"units": "degrees_north"}),
                    "lon": ("lon", lon, {"units": "degrees_east"})},
            attrs={"units": "K/day"})
        with self.assertRaisesRegex(GridError, "single 2D horizontal pattern"):
            prepare_heating(time_extra)

    @unittest.skipUnless((REF / "real_pattern/fss.grd").is_file(),
                         "reference real-pattern fixtures not available")
    def test_real_heating_fss_rf_atp_and_pattern_io(self):
        fss = pattern(REF / "real_pattern/fss.grd")
        prepared, prov = prepare_heating(fss, name="fss", units=HEATING_UNITS,
                                         assume_target=True)
        np.testing.assert_array_equal(prepared, fss)
        self.assertEqual(prov["method"], "bilinear")
        self.assertEqual(prov["operation"], "assumed_target_no_interpolation")
        self.assertFalse(prov["interpolated"])
        self.assertEqual(prov["units"]["source"], "K/day")
        self.assertEqual(prov["purpose"], "real_heat_pattern")
        self.assertEqual(prov["heating"]["horizontal_units"], "K/day")
        self.assertFalse(prov["heating"]["conservative"])
        a = generate(khpr=5, kvpr=5, azmannual=AZMANNUAL, real_heat=prepared, s2d=1.)
        b = generate(khpr=5, kvpr=5, azmannual=AZMANNUAL, real_heat=fss, s2d=1.)
        for key in a:
            np.testing.assert_array_equal(a[key], b[key])

        with tempdir() as tmp:
            path = tmp / "fss_prepared.grd"
            sidecar = write_pattern(path, prepared, prov)
            self.assertTrue(path.exists())
            self.assertEqual(sidecar.name, "fss_prepared.grd.provenance.json")
            np.testing.assert_array_equal(pattern(path), fss)
            record = json.loads(sidecar.read_text(encoding="utf8"))
            self.assertEqual(record["method"], "bilinear")
            self.assertEqual(record["units"]["source"], "K/day")
            self.assertEqual(record["target"]["grid"], "T42 Gaussian")
            c = generate(khpr=5, kvpr=5, azmannual=AZMANNUAL,
                         real_heat=str(path), s2d=1.)
            for key in a:
                np.testing.assert_array_equal(a[key], c[key])
            with self.assertRaises(FileExistsError):
                write_pattern(path, prepared, prov)
            with self.assertRaisesRegex(GridError, "shape"):
                write_pattern(tmp / "bad.grd", prepared[:32], prov)

        rf = pattern(REF / "real_pattern/rf_ATP.t42.grd")
        geometry, rf_prov = regrid(rf, name="rf_ATP", assume_target=True)
        np.testing.assert_array_equal(geometry, rf)
        self.assertIsNone(rf_prov["units"]["source"])
        self.assertFalse(rf_prov["source"]["physical_units_declared"])
        self.assertTrue(any("geometric" in x for x in rf_prov["notes"]))
        with self.assertRaisesRegex(GridError, "units must be declared"):
            prepare_heating(rf, name="rf_ATP", assume_target=True)
        self.assertFalse(np.array_equal(fss, rf))


class Era5BasicTests(unittest.TestCase):
    LEVELS = np.array([1000.0, 850.0, 500.0, 300.0, 200.0, 100.0])

    def _fields(self, with_slp=True, with_ps=True, with_time=False):
        lat, lon = LAT_WIDE, LON_25
        p = self.LEVELS[:, None, None]
        lat3 = lat[None, :, None]
        lon3 = lon[None, None, :]
        common = {}
        common["u"] = (10.0 * np.cos(np.deg2rad(lat3)) + 0.5 * p / 1000.0
                       + 0.0 * lon3)
        common["v"] = (4.0 * np.sin(np.deg2rad(2.0 * lon3))
                       + 0.001 * p + 0.0 * lat3)
        common["t"] = (220.0 + 25.0 * (p / 1000.0)
                       + 8.0 * np.cos(np.deg2rad(lat3)) + 0.0 * lon3)
        common["z"] = (287.04 * 260.0 * np.log(1000.0 / p)
                       + 50.0 * np.cos(np.deg2rad(lat3)) + 0.0 * lon3)
        common["q"] = (0.01 * (p / 1000.0) * np.exp(-(1000.0 - p) / 400.0)
                       * (0.5 + 0.5 * np.cos(np.deg2rad(lat3))) + 0.0 * lon3)
        units = {"u": "m s-1", "v": "m s-1", "t": "K", "z": "m2 s-2",
                 "q": "kg kg-1"}
        fields = {}
        for key, values in common.items():
            dims = ("level", "lat", "lon")
            coords = {
                "level": ("level", self.LEVELS, {"units": "hPa"}),
                "lat": ("lat", lat, {"units": "degrees_north"}),
                "lon": ("lon", lon, {"units": "degrees_east"}),
            }
            arr = values
            if with_time and key == "t":
                dims = ("time",) + dims
                arr = values[None]
                coords = {"time": [0]} | coords
            fields[key] = xr.DataArray(arr, dims=dims, coords=coords,
                                       attrs={"units": units[key]})
        surface_lat = 101325.0 + 300.0 * np.cos(np.deg2rad(lat))[:, None] + 0.0 * lon[None, :]
        ps_lat = 100000.0 + 200.0 * np.cos(np.deg2rad(lat))[:, None] + 0.0 * lon[None, :]
        if with_slp:
            fields["slp"] = surface(surface_lat, lat, lon, units="Pa")
        if with_ps:
            fields["ps"] = surface(ps_lat, lat, lon, units="Pa")
        terrain = 100.0 + 50.0 * np.cos(np.deg2rad(lat))[:, None] + 0.0 * lon[None, :]
        terrain_da = surface(terrain, lat, lon, units="m")
        return fields, terrain_da

    def test_synthetic_end_to_end_and_save(self):
        fields, terrain = self._fields(with_slp=True, with_ps=False)
        metadata = {"product": "synthetic test only", "time_window": "none",
                    "calendar": "none"}
        result, prov = prepare_era5_basic(
            {k: v for k, v in fields.items() if k != "slp"},
            levels=self.LEVELS, terrain=terrain, ps_source="z2ps",
            metadata=metadata)
        self.assertEqual(set(result), {"GAU", "GAV", "GAT", "GAPS", "GAQ"})
        for key in ("GAU", "GAV", "GAT", "GAQ"):
            self.assertEqual(result[key].shape, (20, 64, 128))
            self.assertEqual(result[key].dtype, np.float32)
            self.assertTrue(np.isfinite(result[key]).all())
        self.assertEqual(result["GAPS"].shape, (1, 64, 128))
        self.assertTrue(np.isfinite(result["GAPS"]).all())
        # GAPS is hPa (not Pa); z is converted from geopotential to height.
        self.assertGreater(result["GAPS"].min(), 900.0)
        self.assertLess(result["GAPS"].max(), 1100.0)
        self.assertEqual(prov["gravity_m_s2"], 9.80665)
        self.assertEqual(prov["units"]["outputs"]["GAPS"], "hPa")
        self.assertIn("geopotential", prov["units"]["conversion"])
        self.assertEqual(prov["generator"], "python_lbm.era5.prepare_era5_basic")
        self.assertEqual(prov["target_grid"]["grid"], "T42 Gaussian")
        self.assertEqual(prov["levels_hpa"], self.LEVELS.tolist())
        self.assertEqual(prov["ps_source"], "z2ps")
        self.assertEqual(prov["user_metadata"], metadata)
        self.assertEqual(prov["inputs"]["t"]["method"], "bilinear")
        self.assertTrue(prov["inputs"]["t"]["interpolated"])
        self.assertEqual(prov["inputs"]["t"]["units"]["source"], "K")
        self.assertEqual(prov["level_coordinates"]["z"]["units_hpa"], "hPa")
        self.assertEqual(prov["terrain"]["units"]["source"], "m")
        self.assertEqual(set(prov["level_coordinates"]), {"u", "v", "t", "z", "q"})

        with tempdir() as tmp:
            basic_path = tmp / "era5_basic.grd"
            save_basic(result, cbs0=basic_path)
            loaded = basic(basic_path)
            for key in ("GAU", "GAV", "GAT", "GAPS", "GAQ"):
                np.testing.assert_array_equal(loaded[key], result[key])
            prov_path = tmp / "era5_basic.provenance.json"
            write_provenance(prov_path, prov)
            record = json.loads(prov_path.read_text(encoding="utf8"))
            self.assertEqual(record["ps_source"], "z2ps")
            self.assertEqual(record["target_grid"]["grid"], "T42 Gaussian")
            with self.assertRaises(FileExistsError):
                write_provenance(prov_path, prov)

    def test_slp_and_direct_ps_chains(self):
        fields, terrain = self._fields(with_slp=True, with_ps=True)
        slp_result, slp_prov = prepare_era5_basic(
            fields, levels=self.LEVELS, terrain=terrain, ps_source="slp",
            smooth_degree=None, metadata={"chain": "slp"})
        self.assertEqual(slp_prov["ps_source"], "slp")
        self.assertIsNone(slp_prov["smooth_degree"])
        for key in ("GAU", "GAV", "GAT", "GAPS", "GAQ"):
            self.assertTrue(np.isfinite(slp_result[key]).all())
            self.assertEqual(slp_result[key].shape,
                             (1, 64, 128) if key == "GAPS" else (20, 64, 128))
        self.assertGreater(slp_result["GAPS"].min(), 500.0)
        self.assertLess(slp_result["GAPS"].max(), 1100.0)
        direct_fields = {k: v for k, v in fields.items() if k != "z"}
        direct_result, direct_prov = prepare_era5_basic(
            direct_fields, levels=self.LEVELS, terrain=terrain, ps_source="direct",
            smooth_degree=42, metadata={"chain": "direct"})
        self.assertEqual(direct_prov["ps_source"], "direct")
        self.assertTrue(np.isfinite(direct_result["GAPS"]).all())
        self.assertGreater(direct_result["GAPS"].min(), 500.0)
        self.assertLess(direct_result["GAPS"].max(), 1100.0)
        # Synthetic ps is 100000..100200 Pa -> 1000..1002 hPa in WK units.
        self.assertLess(abs(float(direct_result["GAPS"].mean()) - 1000.5), 2.0)
        self.assertFalse(np.array_equal(direct_result["GAPS"], slp_result["GAPS"]))
        self.assertNotIn("z", direct_prov["inputs"])
        # NumPy terrain without coordinates must declare target grid/units.
        target_terrain = np.full((64, 128), 100.0)
        with self.assertRaisesRegex(GridError, "units must be declared"):
            prepare_era5_basic(direct_fields, levels=self.LEVELS,
                               terrain=target_terrain, ps_source="direct",
                               smooth_degree=None)
        num, num_prov = prepare_era5_basic(
            direct_fields, levels=self.LEVELS, terrain=target_terrain,
            terrain_units="m", ps_source="direct", smooth_degree=None)
        self.assertTrue(num_prov["terrain"]["assumed_target_grid"])
        self.assertTrue(np.isfinite(num["GAPS"]).all())

    def test_basic_state_validation(self):
        fields, terrain = self._fields(with_slp=False, with_ps=False)
        with self.assertRaisesRegex(GridError, "missing"):
            prepare_era5_basic(fields, levels=self.LEVELS, terrain=terrain,
                               ps_source="slp")
        with self.assertRaisesRegex(GridError, "unknown basic-state"):
            prepare_era5_basic(fields | {"w": fields["u"]}, levels=self.LEVELS,
                               terrain=terrain, ps_source="z2ps")
        bad_units = dict(fields)
        bad_units["t"] = fields["t"].assign_attrs(units="degC")
        with self.assertRaisesRegex(GridError, "unsupported data units"):
            prepare_era5_basic(bad_units, levels=self.LEVELS, terrain=terrain,
                               ps_source="z2ps")
        with self.assertRaisesRegex(GridError, "descending"):
            prepare_era5_basic(fields, levels=self.LEVELS[::-1], terrain=terrain,
                               ps_source="z2ps")
        wrong_levels = np.array([1000.0, 900.0, 500.0, 300.0, 200.0, 100.0])
        with self.assertRaisesRegex(GridError, "do not match declared levels"):
            prepare_era5_basic(fields, levels=wrong_levels, terrain=terrain,
                               ps_source="z2ps")
        time_fields, _ = self._fields(with_slp=False, with_ps=False, with_time=True)
        with self.assertRaisesRegex(GridError, "exactly one pressure-level dimension"):
            prepare_era5_basic(time_fields, levels=self.LEVELS, terrain=terrain,
                               ps_source="z2ps", smooth_degree=None)
        u = fields["u"]
        no_level_units = dict(fields)
        no_level_units["u"] = xr.DataArray(
            u.values, dims=u.dims,
            coords={"level": u.level.values, "lat": u.lat, "lon": u.lon},
            attrs=u.attrs)
        with self.assertRaisesRegex(GridError, "level coordinate units must be declared"):
            prepare_era5_basic(no_level_units, levels=self.LEVELS, terrain=terrain,
                               ps_source="z2ps", smooth_degree=None)
        with self.assertRaisesRegex(GridError, "ps_source"):
            prepare_era5_basic(fields, levels=self.LEVELS, terrain=terrain,
                               ps_source="unknown")
        with self.assertRaisesRegex(GridError, "smooth_degree"):
            prepare_era5_basic(fields, levels=self.LEVELS, terrain=terrain,
                               ps_source="z2ps", smooth_degree=0)
        with self.assertRaisesRegex(GridError, "gravity"):
            prepare_era5_basic(fields, levels=self.LEVELS, terrain=terrain,
                               ps_source="z2ps", gravity=0)


if __name__ == "__main__":
    unittest.main()
