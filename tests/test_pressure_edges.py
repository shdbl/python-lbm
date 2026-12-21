import json
import unittest
from pathlib import Path

import numpy as np
from netCDF4 import Dataset

from support import tempdir
from python_lbm import external, netcdf, pressure
from python_lbm.calendar import add, date
from python_lbm.config import ConfigError, validate_config
from python_lbm.gtool import record
from python_lbm.io import result as read_result, write_records
from python_lbm.planning import _postprocess_outputs
from python_lbm.pressure import LEVELS, Pressure
from python_lbm.vertical import SIG
from python_lbm.workflow import run_stage


def b_reference(ps, levels):
    ps = np.asarray(ps, dtype=np.float64).reshape(-1)
    levels = np.asarray(levels, dtype=np.float64)
    x = np.log(SIG.astype(np.float64)[:, None] * ps)
    target = np.log(levels)[:, None]
    upper = np.clip(np.sum(x[:, None, :] >= target, axis=0), 1, 19)
    lower = upper - 1
    columns = np.arange(ps.size)
    h = x[upper, columns] - x[lower, columns]
    return (target - x[lower, columns]) / h


def config(postprocess):
    return {"integrate": {"out": "out", "days": 1}, "postprocess": postprocess}


def seed_run(folder):
    folder.mkdir(parents=True)
    (folder/"run.json").write_text(
        json.dumps({"history": ["u", "p"], "days": 1}), encoding="utf8")
    np.save(folder/"basic_pressure.npy",
            np.full((1, 64, 128), 1000., dtype=np.float32))
    u = np.random.default_rng(20261219).normal(size=(20, 64, 128)).astype(np.float32)
    p = np.zeros((64, 128), dtype=np.float32)
    np.savez(folder/"day01.npz", u=u, p=p)
    return u, p


class PressureEdgeTests(unittest.TestCase):
    def test_defaults_and_interior_values_match_gt2gr(self):
        ps = np.array([1000., 850., 650., 950.], dtype=np.float32)
        data = np.random.default_rng(7).normal(size=(20, 4)).astype(np.float32)
        levels = [500, 300, 200, 100, 50, 20]
        gt = Pressure(ps, levels, "linear")
        sp = Pressure(ps, levels, "linear", "spintp", -1.0)
        self.assertEqual((gt.boundary, gt.bcrit), ("gt2gr", -1.0))
        np.testing.assert_allclose(sp.convert(data), gt.convert(data),
                                   rtol=2e-5, atol=2e-6)
        self.assertFalse(np.any(sp.convert(data) == -999))

    def test_bottom_thin_layer_extrapolates_while_deep_below_masks(self):
        ps = np.array([1000., 505.5], dtype=np.float32)
        levels = [1000.]
        data = (np.arange(20, dtype=np.float32)[:, None] + 10.) * np.ones((1, 2))
        ref = b_reference(ps, levels)
        converter = Pressure(ps, levels, "linear", "spintp", -1.0)
        result = converter.convert(data)
        # For p=1000 at ps=1000 the SPINTP weight is in (-1,0), so even though
        # p > ps it remains finite; for ps=505.5 the target is far below the
        # 1000 hPa level and is masked.
        self.assertTrue(-1.0 < ref[0, 0] < 0.0)
        self.assertGreater(result[0, 0], 0.0)
        self.assertNotEqual(result[0, 0], -999.0)
        self.assertLess(ref[0, 1], -1.0)
        self.assertEqual(result[0, 1], -999.0)
        np.testing.assert_array_equal(result == -999, ref < -1.0)

    def test_bcrit_threshold_semantics_and_strict_less_than(self):
        ps = np.array([1000., 800., 600., 950.], dtype=np.float32)
        levels = [1000, 900, 700, 500, 5, 1, 0.1]
        data = np.random.default_rng(8).normal(size=(20, 4)).astype(np.float32)
        ref = b_reference(ps, levels)
        for bcrit in (-2.0, -1.0, -0.5, 0.0, 1.0, 2.0):
            with self.subTest(bcrit=bcrit):
                out = Pressure(ps, levels, "linear", "spintp", bcrit).convert(data)
                np.testing.assert_array_equal(out == -999, ref < bcrit)
        base = Pressure(ps, levels, "linear", "spintp", -1.0)
        equality = float(base._bcrit_b[3, 0])
        exact = Pressure(ps, levels, "linear", "spintp", equality).convert(data)
        self.assertNotEqual(exact[3, 0], -999.0)
        top = Pressure(ps, levels, "linear", "spintp", -1.0).convert(data)
        self.assertTrue(np.all(top[4:] != -999))

    def test_top_extrapolation_differs_from_clamp_and_spline_keeps_mask(self):
        ps = np.array([1000., 800.], dtype=np.float32)
        data = np.random.default_rng(9).normal(size=(20, 2)).astype(np.float32)
        levels = [5, 1, 0.1]
        clamped = Pressure(ps, levels, "linear", "gt2gr", -1.0).convert(data)
        linear = Pressure(ps, levels, "linear", "spintp", -1.0).convert(data)
        spline = Pressure(ps, levels, "spline", "spintp", -1.0).convert(data)
        self.assertGreater(np.max(np.abs(linear - clamped)), 1e-4)
        self.assertTrue(np.all(linear != -999))
        self.assertTrue(np.all(spline != -999))
        self.assertFalse(np.allclose(linear, spline, rtol=0, atol=1e-7))
        self.assertGreater(np.max(np.abs(spline - linear)), 1e-5)

    def test_spintp_spline_top_boundary_uses_float64_arithmetic(self):
        # V5 regression fixture: chi column 3976 of t16's 20-level run,
        # ps=960 hPa, target 0.1 hPa.  is2po.F:SPINTP evaluates in REAL*8;
        # the old float32 spline boundary arithmetic gave -0.0035734177
        # (error 1.345e-5), outside the required rtol=2e-5/atol=2e-6.
        data = np.array([
            2.0142147541046143, 2.0051450729370117, 1.9867560863494873,
            1.9553719758987427, 1.9097840785980225, 1.8516359329223633,
            1.7825316190719604, 1.7045438289642334, 1.6248966455459595,
            1.5487031936645508, 1.4780175685882568, 1.4157658815383911,
            1.366014003753662, 1.3314036130905151, 1.3282891511917114,
            1.35860013961792, 1.4070504903793335, 1.4674631357192993,
            1.5746415853500366, 2.1269993782043457,
        ], dtype=np.float32)[:, None]
        result = Pressure(np.array([960.0], dtype=np.float32), [0.1],
                          "spline", "spintp", -1.0).convert(data)
        self.assertFalse(np.any(result == -999.0))
        np.testing.assert_allclose(result[0, 0],
                                   -0.0035599654684137505,
                                   rtol=2e-5, atol=2e-6)

    def test_invalid_options_are_rejected(self):
        ps = np.array([1000.], dtype=np.float32)
        for kwargs in (
                {"boundary": "bad"},
                {"bcrit": float("nan")},
                {"bcrit": float("inf")},
                {"bcrit": True},
                {"bcrit": 0.5}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Pressure(ps, [850.], "linear", **kwargs)
        with self.assertRaises(ValueError):
            pressure.normalize_coordinate_name(" ")
        with self.assertRaises(ValueError):
            pressure.normalize_coordinate_name("X"*17)
        with self.assertRaises(ValueError):
            pressure.normalize_coordinate_name("A\x01")


class PressureOptionIntegrationTests(unittest.TestCase):
    def test_config_validation_and_group_inheritance(self):
        validate_config(config({}), "run")
        validate_config(config({"pressure_boundary": "spintp",
                                "pressure_bcrit": -0.5,
                                "pressure_coordinate_name": "MYLV"}), "run")
        validate_config(config({"groups": [
            {"pressure_boundary": "spintp", "pressure_bcrit": 0.5}]}), "run")
        bad = [
            ({"pressure_boundary": "bad"}, "pressure_boundary"),
            ({"pressure_bcrit": float("nan")}, "pressure_bcrit"),
            ({"pressure_bcrit": True}, "pressure_bcrit"),
            ({"pressure_bcrit": 0.5}, "pressure_bcrit"),
            ({"pressure_boundary": "gt2gr", "pressure_bcrit": -1.0}, "pressure_bcrit"),
            ({"opl": False, "pressure_boundary": "gt2gr"}, "require opl=true"),
            ({"opl": False, "pressure_coordinate_name": "MYLV"}, "require opl=true"),
            ({"opl": False, "pressure_levels_hpa": None}, "require opl=true"),
            ({"pressure_coordinate_name": ""}, "pressure_coordinate_name"),
            ({"pressure_coordinate_name": "X"*17}, "pressure_coordinate_name"),
            ({"pressure_coordinate_name": "A\x01"}, "pressure_coordinate_name"),
            ({"groups": [{"pressure_bcrit": 0.5}]}, "pressure_bcrit"),
        ]
        for post, message in bad:
            with self.subTest(post=post), self.assertRaises(ConfigError) as caught:
                validate_config(config(post), "run")
            self.assertIn(message, str(caught.exception))

    def test_metadata_is_planned_for_new_options_only(self):
        integration = {"out": "run", "days": 1}
        for post in ({"pressure_coordinate_name": "MYLV"},
                     {"pressure_boundary": "spintp"},
                     {"pressure_levels_hpa": [850., 500.]}):
            with self.subTest(post=post):
                outputs = _postprocess_outputs(
                    {"integrate": integration, "postprocess": post}, integration)
                self.assertIn((Path("run/result.grd.json"), "metadata"), outputs)
        outputs = _postprocess_outputs(
            {"integrate": integration,
             "postprocess": {"pressure_interpolation": "linear"}}, integration)
        self.assertIn((Path("run/result.grd.json"), "metadata"), outputs)
        outputs = _postprocess_outputs(
            {"integrate": integration,
             "postprocess": {"pressure_interpolation": "spline"}}, integration)
        self.assertNotIn((Path("run/result.grd.json"), "metadata"), outputs)

    def test_custom_gt2gr_metadata_keeps_old_fields(self):
        with tempdir() as root:
            folder = Path(root)/"run"
            seed_run(folder)
            pressure.export(folder, days=1, pressure_levels_hpa=[850., 500.],
                            pressure_interpolation="linear")
            metadata = json.loads((folder/"result.grd.json").read_text(encoding="utf8"))
            self.assertEqual(set(metadata),
                             {"layout", "days", "pressure_levels_hpa",
                              "pressure_interpolation"})

    def test_spintp_workflow_metadata_netcdf_and_resume(self):
        with tempdir() as root:
            root = Path(root)
            folder = root/"run"
            u, _ = seed_run(folder)
            config = {"integrate": {"out": str(folder), "days": 1},
                      "postprocess": {"pressure_boundary": "spintp",
                                      "pressure_bcrit": 0.0,
                                      "pressure_coordinate_name": "MYLV"}}
            manifest = run_stage("postprocess", config, root)
            self.assertEqual(manifest["status"], "succeeded")
            meta = folder/"result.grd.json"
            metadata = json.loads(meta.read_text(encoding="utf8"))
            self.assertEqual(metadata["pressure_boundary"], "spintp")
            self.assertEqual(metadata["pressure_bcrit"], 0.0)
            self.assertEqual(metadata["pressure_coordinate_name"], "MYLV")
            self.assertEqual(metadata["pressure_levels_hpa"], LEVELS.tolist())
            fields = {name: value.copy() for name, value in
                      read_result(folder/"result.grd", days=1).items()}
            self.assertEqual(fields["u"].shape, (1, 20, 64, 128))
            expected = Pressure(
                np.full((1, 64, 128), 1000., dtype=np.float32),
                LEVELS, "spline", "spintp", 0.0).convert(u)
            actual = fields["u"][0]
            np.testing.assert_array_equal(actual == -999, expected == -999)
            np.testing.assert_allclose(actual, expected, rtol=0, atol=0)
            self.assertTrue(np.any(actual == -999))
            with Dataset(folder/"prediction.nc") as dataset:
                self.assertEqual(np.asarray(dataset["lev"][:]).shape, LEVELS.shape)
                self.assertEqual(str(dataset.pressure_coordinate_name), "MYLV")
                self.assertEqual(dataset["u"].shape, (1, 20, 64, 128))
            meta.unlink()
            run_stage("postprocess", config, root, resume=True)
            self.assertTrue(meta.is_file())
            self.assertEqual(json.loads(meta.read_text(encoding="utf8"))["pressure_boundary"],
                             "spintp")

    def test_external_export_and_netcdf_coordinate_name(self):
        with tempdir() as root:
            folder = Path(root)/"run"
            folder.mkdir()
            np.save(folder/"basic_pressure.npy",
                    np.full((1, 64, 128), 1000., dtype=np.float32))
            origin = date([0, 1, 1, 0, 0, 0])
            when = add(origin, 86400)
            u = np.random.default_rng(20261219).normal(size=(20, 64, 128)).astype(np.float32)
            source = folder/"u.gt3"
            write_records(source, record("U", "m/s", u, when, origin))
            external.export(folder, {"u": source}, filename="ext.grd",
                            pressure_levels_hpa=[850., 500.], pressure_interpolation="linear",
                            pressure_boundary="spintp", pressure_bcrit=0.5,
                            pressure_coordinate_name="  MYLV  ")
            metadata = json.loads((folder/"ext.grd.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["pressure_boundary"], "spintp")
            self.assertEqual(metadata["pressure_bcrit"], 0.5)
            self.assertEqual(metadata["pressure_coordinate_name"], "MYLV")
            fields = {name: value.copy() for name, value in
                      read_result(folder/"ext.grd").items()}
            expected = Pressure(np.full(64*128, 1000., dtype=np.float32),
                                [850., 500.], "linear", "spintp", 0.5).convert(
                                    u)
            np.testing.assert_allclose(fields["u"][0], expected, atol=2e-6, rtol=0)
            netcdf.export(folder, days=1, filename="ext.grd", nc_name="ext.nc")
            with Dataset(folder/"ext.nc") as dataset:
                self.assertEqual(str(dataset.pressure_coordinate_name), "MYLV")
                self.assertEqual(dataset["lev"].shape, (2,))
            with self.assertRaisesRegex(ValueError, r"coordinate name differs"):
                netcdf.export(folder, days=1, filename="ext.grd", nc_name="bad.nc",
                              pressure_coordinate_name="OTHER")
            self.assertFalse((folder/"bad.nc").exists())

    def test_direct_export_validation_and_stale_metadata(self):
        with tempdir() as root:
            folder = Path(root)/"run"
            seed_run(folder)
            for kwargs in ({"opl": False, "pressure_boundary": "spintp"},
                           {"opl": False, "pressure_interpolation": "spline"},
                           {"opl": False, "pressure_boundary": "gt2gr"},
                           {"opl": False, "pressure_bcrit": -1.0},
                           {"pressure_boundary": "gt2gr", "pressure_bcrit": 0.5},
                           {"pressure_coordinate_name": "X"*17}):
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    pressure.export(folder, days=1, **kwargs)
            for export in (external.export, netcdf.export):
                for kwargs in ({"opl": False, "pressure_interpolation": "spline"},
                               {"opl": False, "pressure_boundary": "gt2gr"},
                               {"opl": False, "pressure_bcrit": -1.0}):
                    with self.subTest(api=export.__module__, kwargs=kwargs), \
                            self.assertRaises(ValueError):
                        if export is external.export:
                            export(folder, {"u": folder/"missing.gt3"},
                                   **kwargs)
                        else:
                            export(folder, days=1, **kwargs)
            self.assertFalse((folder/"result.grd").exists())
            metadata = folder/"result.grd.json"
            pressure.write_metadata(folder, "result.grd", 1, [850., 500.], "linear")
            with self.assertRaisesRegex(
                    ValueError, "metadata exists for default-level output"):
                pressure.export(folder, days=1)
            self.assertFalse((folder/"result.grd").exists())
            with self.assertRaisesRegex(ValueError, "metadata differs"):
                pressure.export(folder, days=1, pressure_levels_hpa=[700., 300.],
                                pressure_interpolation="linear")
            self.assertFalse((folder/"result.grd").exists())
            metadata.unlink()

    def test_netcdf_explicit_defaults_conflict_with_recorded_metadata(self):
        with tempdir() as root:
            folder = Path(root)/"run"
            from test_pressure_output import seed_run
            seed_run(folder)
            pressure.export(folder, days=1, pressure_levels_hpa=[850., 500.],
                            pressure_interpolation="linear",
                            pressure_boundary="spintp", pressure_bcrit=-0.5)
            with self.assertRaisesRegex(ValueError, "pressure boundary differs"):
                netcdf.export(folder, days=1, pressure_boundary="gt2gr")
            with self.assertRaisesRegex(ValueError, "pressure_bcrit differs"):
                netcdf.export(folder, days=1, pressure_bcrit=-1.0)
            self.assertFalse((folder/"prediction.nc").exists())
            netcdf.export(folder, days=1, pressure_levels_hpa=[850., 500.])
            self.assertTrue((folder/"prediction.nc").is_file())

    def test_schema_and_config_coordinate_name_table(self):
        schema = json.loads(
            (Path(__file__).resolve().parents[1]
             / "python_lbm/experiment.schema.json").read_text(encoding="utf8"))
        for definition in ("postGroup", "postprocess"):
            with self.subTest(definition=definition):
                prop = (schema["$defs"][definition]["properties"]
                        ["pressure_coordinate_name"])
                self.assertEqual(prop["type"], "string")
                self.assertEqual(prop["minLength"], 1)
                self.assertEqual(prop["maxLength"], 16)
                self.assertEqual(prop["pattern"], "^[ -~]*[!-~][ -~]*$")
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema is optional")
        validator = jsonschema.Draft202012Validator(schema)
        valid = ("X", "X"*16, "A B", " MYLV ")
        invalid = ("", "X"*17, "A\x01", "   ")

        def postprocess_for(where, value):
            if where == "top":
                return {"pressure_coordinate_name": value}
            return {"groups": [{"pressure_coordinate_name": value}]}

        for where in ("top", "group"):
            for value in valid:
                with self.subTest(where=where, value=value):
                    post = postprocess_for(where, value)
                    self.assertEqual(
                        list(validator.iter_errors(config(post))), [])
                    validate_config(config(post), "run")
            for value in invalid:
                with self.subTest(where=where, value=value):
                    post = postprocess_for(where, value)
                    self.assertTrue(list(validator.iter_errors(config(post))))
                    with self.assertRaises(ConfigError):
                        validate_config(config(post), "run")

    def test_parent_child_pressure_inheritance_matrix(self):
        valid = [
            {"pressure_boundary": "spintp",
             "groups": [{"pressure_bcrit": -0.5}]},
            {"pressure_bcrit": -0.5,
             "groups": [{"pressure_boundary": "spintp"}]},
            {"groups": [{"pressure_boundary": "spintp",
                         "pressure_bcrit": -0.5}]},
            {"groups": [{"pressure_boundary": "spintp"}]},
        ]
        for post in valid:
            with self.subTest(valid=post):
                validate_config(config(post), "run")
        invalid = [
            {"pressure_boundary": "spintp", "pressure_bcrit": -0.5,
             "groups": [{"pressure_boundary": "gt2gr"}]},
            {"pressure_bcrit": -0.5,
             "groups": [{"pressure_boundary": "gt2gr"}]},
            {"groups": [{"pressure_bcrit": 0.5}]},
        ]
        for post in invalid:
            with self.subTest(invalid=post), self.assertRaises(ConfigError) as caught:
                validate_config(config(post), "run")
            self.assertIn("pressure_bcrit", str(caught.exception))

    def test_direct_api_none_semantics_and_error_matrix(self):
        with tempdir() as root:
            root = Path(root)
            levels = [850., 500.]
            # None means "not specified" for all three direct APIs.
            none_root = root/"none"/"run"
            from test_pressure_output import seed_external_source, seed_run
            seed_run(none_root)
            pressure.export(none_root, days=1, opl=False,
                            pressure_levels_hpa=None,
                            pressure_interpolation=None,
                            pressure_boundary=None,
                            pressure_bcrit=None,
                            pressure_coordinate_name=None)
            self.assertTrue((none_root/"result.grd").is_file())
            source, _ = seed_external_source(none_root)
            external.export(none_root, {"u": source}, filename="none-ext.grd",
                            opl=False, pressure_levels_hpa=None,
                            pressure_interpolation=None,
                            pressure_boundary=None,
                            pressure_bcrit=None,
                            pressure_coordinate_name=None)
            self.assertTrue((none_root/"none-ext.grd").is_file())
            netcdf.export(none_root, days=1, nc_name="none.nc", opl=False,
                          pressure_levels_hpa=None,
                          pressure_interpolation=None,
                          pressure_boundary=None,
                          pressure_bcrit=None,
                          pressure_coordinate_name=None)
            self.assertTrue((none_root/"none.nc").is_file())
            with self.assertRaisesRegex(
                    ConfigError, "pressure-level options require opl=true"):
                validate_config(config({"opl": False,
                                        "pressure_levels_hpa": None}), "run")

            # A non-None option is rejected at opl=False by every direct API.
            matrix = root/"matrix"/"run"
            seed_run(matrix)
            source, _ = seed_external_source(matrix)
            options = (
                {"pressure_levels_hpa": levels},
                {"pressure_interpolation": "spline"},
                {"pressure_interpolation": "linear"},
                {"pressure_boundary": "gt2gr"},
                {"pressure_boundary": "spintp"},
                {"pressure_bcrit": -1.0},
                {"pressure_coordinate_name": "MYLV"},
            )
            for option in options:
                kwargs = {"opl": False, **option}
                for api in ("pressure", "external", "netcdf"):
                    with self.subTest(api=api, kwargs=kwargs), \
                            self.assertRaisesRegex(
                                ValueError, "pressure options require opl=True"):
                        if api == "pressure":
                            pressure.export(matrix, days=1, **kwargs)
                        elif api == "external":
                            external.export(matrix, {"u": source}, **kwargs)
                        else:
                            netcdf.export(matrix, days=1, **kwargs)
            self.assertFalse((matrix/"result.grd").exists())

            # Invalid boundary/bcrit values are diagnosed before the generic
            # opl=False error, consistently across the three direct APIs.
            invalid = (
                ({"opl": False, "pressure_boundary": "bogus"},
                 "pressure boundary must be"),
                ({"opl": False, "pressure_bcrit": float("nan")},
                 "pressure_bcrit must be a finite number"),
                ({"opl": False, "pressure_bcrit": float("inf")},
                 "pressure_bcrit must be a finite number"),
                ({"opl": False, "pressure_bcrit": True},
                 "pressure_bcrit must be a finite number"),
                ({"opl": False, "pressure_bcrit": -0.5},
                 "pressure_bcrit requires pressure_boundary='spintp'"),
            )
            for kwargs, message in invalid:
                for api in ("pressure", "external", "netcdf"):
                    with self.subTest(api=api, kwargs=kwargs), \
                            self.assertRaisesRegex(ValueError, message):
                        if api == "pressure":
                            pressure.export(matrix, days=1, **kwargs)
                        elif api == "external":
                            external.export(matrix, {"u": source}, **kwargs)
                        else:
                            netcdf.export(matrix, days=1, **kwargs)

    def test_spintp_metadata_compatibility_matrix(self):
        with tempdir() as root:
            root = Path(root)
            from test_pressure_output import seed_external_source, seed_run
            levels = [850., 500.]
            folder = root/"run"
            seed_run(folder)
            pressure.export(folder, days=1, pressure_levels_hpa=levels,
                            pressure_interpolation="linear",
                            pressure_boundary="spintp", pressure_bcrit=-0.5)
            matching = (
                {"pressure_levels_hpa": levels,
                 "pressure_boundary": "spintp", "pressure_bcrit": -0.5},
                {"pressure_levels_hpa": levels, "pressure_boundary": "spintp"},
                {"pressure_levels_hpa": levels, "pressure_bcrit": -0.5},
                {"pressure_levels_hpa": levels},
            )
            for index, kwargs in enumerate(matching):
                with self.subTest(kwargs=kwargs):
                    nc_name = f"match{index}.nc"
                    netcdf.export(folder, days=1, nc_name=nc_name, **kwargs)
                    self.assertTrue((folder/nc_name).is_file())
            for kwargs, message, nc_name in (
                    ({"pressure_levels_hpa": levels, "pressure_boundary": "spintp",
                      "pressure_bcrit": -1.0}, "pressure_bcrit differs",
                     "bad-bcrit.nc"),
                    ({"pressure_levels_hpa": levels,
                      "pressure_boundary": "gt2gr"}, "pressure boundary differs",
                     "bad-boundary.nc")):
                with self.subTest(kwargs=kwargs), \
                        self.assertRaisesRegex(ValueError, message):
                    netcdf.export(folder, days=1, nc_name=nc_name, **kwargs)
                self.assertFalse((folder/nc_name).exists())

            plain = root/"plain"/"run"
            seed_run(plain)
            pressure.export(plain, days=1)
            self.assertFalse((plain/"result.grd.json").exists())
            netcdf.export(plain, days=1, nc_name="plain.nc",
                          pressure_interpolation="spline",
                          pressure_boundary="gt2gr", pressure_bcrit=-1.0)
            self.assertTrue((plain/"plain.nc").is_file())

            legacy = root/"legacy"/"run"
            source, _ = seed_external_source(legacy)
            external.export(legacy, {"u": source}, filename="legacy.grd")
            metadata = json.loads(
                (legacy/"legacy.grd.json").read_text(encoding="utf8"))
            self.assertNotIn("pressure_boundary", metadata)
            self.assertNotIn("pressure_bcrit", metadata)
            netcdf.export(legacy, days=1, filename="legacy.grd",
                          nc_name="legacy.nc", pressure_interpolation="spline",
                          pressure_boundary="gt2gr", pressure_bcrit=-1.0)
            self.assertTrue((legacy/"legacy.nc").is_file())
