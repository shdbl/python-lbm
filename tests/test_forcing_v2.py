"""Independent analytic pressure-to-SIG20 acceptance tests."""
import unittest
from pathlib import Path

import numpy as np
import xarray as xr

from python_lbm import forcing_v1 as v1, forcing_v2 as v2
from python_lbm._regrid import TARGET_LAT, TARGET_LON
from python_lbm.make_basic import SIG20
from support import tempdir


LEVELS = np.array([1100., 1000., 850., 500., 200., 100., 50., 10., 1.])
META = {"sample_period": "1981-2010", "regression_method": "synthetic OLS",
        "sign": "positive_heating"}
PS = np.broadcast_to(980. + 30. * np.cos(np.deg2rad(TARGET_LAT))[:, None],
                     (64, 128)).copy()
HEAT = np.broadcast_to(2.5 * np.log(LEVELS)[:, None, None] - 12,
                       (len(LEVELS), 64, 128)).copy()
TERRAIN = np.zeros_like(PS)


def options(**changes):
    result = dict(surface_pressure=PS, terrain=TERRAIN, ps_source="synthetic pressure",
                  metadata=META, units="K s-1", ps_units="hPa", terrain_units="m",
                  pressure_levels=LEVELS, pressure_units="hPa", assume_target=True)
    result.update(changes)
    return result


def dataarray():
    return xr.DataArray(HEAT, dims=("pressure", "lat", "lon"),
                        coords={"pressure": ("pressure", LEVELS, {"units":"hPa"}),
                                "lat": ("lat", TARGET_LAT, {"units":"degrees_north"}),
                                "lon": ("lon", TARGET_LON, {"units":"degrees_east"})},
                        attrs={"units":"K s-1"}, name="Q")


class PressureHeatingTests(unittest.TestCase):
    def test_analytic_variable_ps(self):
        out = v2.pressure_heating(HEAT, **options())
        expected = 2.5 * np.log(SIG20[:, None, None] * PS) - 12
        np.testing.assert_array_equal(out.fields["t"], expected.astype("f4"))
        np.testing.assert_array_equal(out.coordinates.sigma, SIG20)
        for key in "vdp":
            self.assertFalse(np.any(out.fields[key]))
        provenance = out.provenance["user_metadata"]["pressure_heating"]
        self.assertEqual(provenance["vertical_method"], "log-linear")
        self.assertFalse(provenance["conservative"])
        self.assertFalse(provenance["data_modified_by_diagnostics"])

    def test_sign_and_explicit_unit_conversion(self):
        out = v2.pressure_heating(HEAT * 86400, **options(
            units="K/day", pressure_units="Pa", pressure_levels=LEVELS*100.,
            ps_units="Pa", surface_pressure=PS*100., unit_policy="convert",
            metadata=dict(META, sign="positive_cooling")))
        expected = -(2.5 * np.log(SIG20[:, None, None] * PS) - 12)
        np.testing.assert_array_equal(out.fields["t"], expected.astype("f4"))
        with self.assertRaisesRegex(v1.ForcingError, "E_UNITS_INCOMPATIBLE"):
            v2.pressure_heating(HEAT, **options(ps_units="Pa"))

    def test_outside_vertical_range_and_invalid_ps(self):
        for bad, error in [
            (dict(surface_pressure=PS*2), "E_VERTICAL_OUT_OF_RANGE"),
            (dict(surface_pressure=PS*0.001), "E_VERTICAL_OUT_OF_RANGE"),
            (dict(surface_pressure=PS*0), "E_VERTICAL_UNSUPPORTED"),
            (dict(surface_pressure=np.full_like(PS, np.nan)), "E_NONFINITE"),
            (dict(surface_pressure=PS[:32]), "E_SHAPE"),
            (dict(terrain_units="km"), "E_UNITS_INCOMPATIBLE"),
        ]:
            with self.subTest(error=error), self.assertRaisesRegex(v1.ForcingError, error):
                v2.pressure_heating(HEAT, **options(**bad))

    def test_time_height_and_pressure_order_rejected(self):
        source = dataarray()
        base = options(assume_target=False, pressure_levels=None, pressure_units=None, units=None)
        for data, error in [
            (source.expand_dims(time=[0]), "E_TIME_UNSUPPORTED"),
            (source.expand_dims(time=[0]).drop_vars("time", errors="ignore"),
             "E_TIME_UNSUPPORTED"),
            (source.assign_coords(valid_time=np.datetime64("2000-01-01")), "E_TIME_UNSUPPORTED"),
            (source.rename(pressure="height").assign_coords(height=("height",LEVELS,{"units":"m"})), "E_VERTICAL_UNSUPPORTED"),
            (source.isel(pressure=slice(None,None,-1)), "E_VERTICAL_UNSUPPORTED"),
        ]:
            with self.subTest(error=error), self.assertRaisesRegex(v1.ForcingError, error):
                v2.pressure_heating(data, **base)

    def test_coordinate_scale_and_fill_rejected(self):
        base = options(assume_target=False, pressure_levels=None, pressure_units=None, units=None)
        for coord, attr, value in (
                ("lat", "scale_factor", 2.0), ("lat", "add_offset", 1.0),
                ("lon", "scale_factor", 2.0), ("pressure", "add_offset", 1.0)):
            source = dataarray().copy()
            source.coords[coord].attrs[attr] = value
            with self.subTest(coord=coord, attr=attr):
                with self.assertRaisesRegex(v1.ForcingError, "E_SCALE_UNSUPPORTED"):
                    v2.pressure_heating(source, **base)
        source = dataarray().copy()
        source.coords["lat"].attrs["_FillValue"] = float(TARGET_LAT[5])
        with self.assertRaisesRegex(v1.ForcingError, "E_MASK"):
            v2.pressure_heating(source, **base)

    def test_metadata_and_no_vertical_rescaling(self):
        for key in META:
            partial = dict(META); del partial[key]
            v2.pressure_heating(HEAT, **options(metadata=partial, terrain=None))
        with self.assertRaisesRegex(v1.ForcingError, "E_METADATA_MISSING"):
            v2.pressure_heating(HEAT, **options(metadata={"sign": "invalid"}))
        simple = v2.pressure_heating(HEAT, **options(metadata=None, terrain=None, ps_source=None))
        np.testing.assert_array_equal(simple.fields["t"], v2.pressure_heating(HEAT, **options()).fields["t"])
        self.assertNotIn("terrain", simple.provenance["user_metadata"]["pressure_heating"]["source"])
        out = v2.pressure_heating(np.full_like(HEAT, 3.), **options())
        np.testing.assert_array_equal(out.fields["t"], np.full((20,64,128), 3., dtype="f4"))
        diag = out.provenance["user_metadata"]["pressure_heating"]["vertical_integrals"]
        self.assertAlmostEqual(diag["source"], 3. * (LEVELS[0]-LEVELS[-1]), places=8)
        self.assertNotEqual(diag["source"], diag["target"])

    def test_netcdf_labeled_input_and_sigma_boundary(self):
        with tempdir() as tmp:
            root = Path(tmp)
            src = root / "Q.nc"
            dataarray().to_netcdf(src)
            dest = root / "forcing.grd"
            report = v2.convert_pressure_heating(src, dest, **options(
                variable="Q", assume_target=False, units=None,
                pressure_levels=None, pressure_units=None))
            restored = v1.read_forcing_grd(dest)
            expected = 2.5 * np.log(SIG20[:,None,None] * PS) - 12
            np.testing.assert_array_equal(restored.fields["t"], expected.astype("f4"))
            self.assertEqual(restored.sigma_convention, "classic_sig20")
            self.assertIn("file", report["sidecar"]["user_metadata"]["pressure_heating"]["source"]["heating"])
            auto_dest = root / "auto.grd"
            opts = options(assume_target=False, units=None, pressure_levels=None,
                           pressure_units=None)
            auto = v2.convert_pressure_heating(src, auto_dest, **opts)
            self.assertEqual(dest.read_bytes(), auto_dest.read_bytes())
            self.assertEqual(auto["sidecar"]["user_metadata"]["pressure_heating"]
                             ["source"]["heating"]["file"]["variable"], "Q")
            multi = root / "multiple.nc"
            dataarray().to_dataset().assign(other=dataarray()).to_netcdf(multi)
            with self.assertRaisesRegex(v1.ForcingError, "specify variable="):
                v2.pressure_heating(multi, **opts)
            with self.assertRaisesRegex(v1.ForcingError, "available variables"):
                v2.pressure_heating(multi, variable="unknown", **opts)
            with self.assertRaisesRegex(v1.ForcingError, "E_SIGMA_CONVENTION_MISMATCH"):
                v1.normalize_forcing(dest)
            accepted = v1.normalize_forcing(dest, sigma_convention="classic_sig20")
            np.testing.assert_array_equal(accepted.fields["t"], restored.fields["t"])

    def test_explicit_horizontal_regrid(self):
        source = dataarray().isel(lon=slice(None,None,2))
        opts = options(assume_target=False, units=None, pressure_levels=None,
                       pressure_units=None, surface_pressure=PS[:,::2], terrain=TERRAIN[:,::2])
        with self.assertRaisesRegex(v1.ForcingError, "E_SHAPE"):
            v2.pressure_heating(source, **opts)
        actual = v2.pressure_heating(source, **dict(opts, regrid=True))
        expected = 2.5 * np.log(SIG20[:, None, None] * PS) - 12
        np.testing.assert_array_equal(actual.fields["t"], expected.astype("f4"))
