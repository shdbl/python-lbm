import json
import unittest
from pathlib import Path

import numpy as np
from netCDF4 import Dataset

from support import tempdir
from python_lbm import external, netcdf, pressure
from python_lbm.calendar import add, date
from python_lbm.gtool import record
from python_lbm.io import result as read_result, write_records
from python_lbm.planning import _postprocess_outputs
from python_lbm.pressure import LEVELS, Pressure
from python_lbm.vertical import SIG
from python_lbm.workflow import run_stage


LEVELS3 = [850., 500., 100.]


def seed_run(folder):
    """Write a minimal one-day integration folder used by postprocess tests."""
    folder.mkdir(parents=True)
    (folder/"run.json").write_text(
        json.dumps({"history": ["u", "p"], "days": 1}), encoding="utf8")
    np.save(folder/"basic_pressure.npy",
            np.full((1, 64, 128), 1000., dtype=np.float32))
    u = np.random.default_rng(20261219).normal(size=(20, 64, 128)).astype(np.float32)
    p = np.zeros((64, 128), dtype=np.float32)
    np.savez(folder/"day01.npz", u=u, p=p)
    return u, p


def seed_external_source(folder, seed=20261219):
    """Write a one-record external Gtool stream and its surface pressure."""
    folder.mkdir(parents=True, exist_ok=True)
    np.save(folder/"basic_pressure.npy",
            np.full((1, 64, 128), 1000., dtype=np.float32))
    origin = date([0, 1, 1, 0, 0, 0])
    when = add(origin, 86400)
    u = np.random.default_rng(seed).normal(size=(20, 64, 128)).astype(np.float32)
    source = folder/"u.gt3"
    write_records(source, record("U", "m/s", u, when, origin))
    return source, u


class PressureOutputTests(unittest.TestCase):
    def test_custom_levels_metadata_is_planned(self):
        integration = {"out": "run", "days": 1}
        config = {"integrate": integration,
                  "postprocess": {"pressure_levels_hpa": [850., 500., 100.]}}
        outputs = _postprocess_outputs(config, integration)
        self.assertIn((Path("run/result.grd.json"), "metadata"), outputs)

    def test_custom_levels_flow_through_grd_netcdf_and_reader(self):
        levels = LEVELS3
        with tempdir() as root:
            folder = Path(root)/"run"
            u, p = seed_run(folder)
            pressure.export(folder, days=1, pressure_levels_hpa=levels,
                            pressure_interpolation="linear")
            metadata = json.loads((folder/"result.grd.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["layout"], {"u": 3, "p": 1})
            self.assertEqual(metadata["pressure_levels_hpa"], levels)

            fields = {name: value.copy() for name, value in
                      read_result(folder/"result.grd", days=1).items()}
            self.assertEqual(fields["u"].shape, (1, 3, 64, 128))
            self.assertEqual(fields["p"].shape, (1, 1, 64, 128))
            ps = np.full((1, 64, 128), 1000., dtype=np.float32)
            expected = Pressure(ps, levels, "linear").convert(u)
            spline = Pressure(ps, levels, "spline").convert(u)
            self.assertGreater(np.max(np.abs(expected - spline)), 1e-4)
            np.testing.assert_allclose(fields["u"][0], expected, atol=2e-6, rtol=0)

            netcdf.export(folder, days=1, nc_name="levels.nc",
                          pressure_levels_hpa=levels,
                          pressure_interpolation="linear")
            with Dataset(folder/"levels.nc") as dataset:
                np.testing.assert_array_equal(dataset["lev"][:], levels)
                self.assertEqual(dataset["u"].shape, (1, 3, 64, 128))
                self.assertEqual(dataset["p"].shape, (1, 64, 128))
                np.testing.assert_allclose(dataset["u"][:], expected[None],
                                           atol=2e-6, rtol=0)

    def test_custom_levels_for_external_gtool_history(self):
        levels = LEVELS3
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

            count = external.export(
                folder, {"u": source}, filename="external.grd",
                pressure_levels_hpa=levels, pressure_interpolation="linear")
            self.assertEqual(count, 1)
            metadata = json.loads(
                (folder/"external.grd.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["layout"], {"u": 3})
            self.assertEqual(metadata["pressure_levels_hpa"], levels)
            fields = {name: value.copy() for name, value in
                      read_result(folder/"external.grd").items()}
            self.assertEqual(fields["u"].shape, (1, 3, 64, 128))
            ps = np.full((1, 64, 128), 1000., dtype=np.float32)
            expected = Pressure(ps, levels, "linear").convert(u)
            np.testing.assert_allclose(fields["u"][0], expected, atol=2e-6, rtol=0)
            spline = Pressure(ps, levels, "spline").convert(u)
            self.assertGreater(np.max(np.abs(expected - spline)), 1e-4)

    def test_workflow_fresh_resume_rebuilds_metadata(self):
        with tempdir() as root:
            root = Path(root)
            folder = root/"run"
            u, _ = seed_run(folder)
            config = {"integrate": {"out": str(folder), "days": 1},
                      "postprocess": {"pressure_levels_hpa": LEVELS3,
                                      "pressure_interpolation": "linear"}}
            manifest = run_stage("postprocess", config, root)
            self.assertEqual(manifest["status"], "succeeded")
            meta = folder/"result.grd.json"
            self.assertTrue(meta.is_file())
            original_meta = meta.read_text(encoding="utf8")
            original_grd = (folder/"result.grd").read_bytes()
            self.assertEqual(json.loads(original_meta)["pressure_interpolation"], "linear")
            expected = Pressure(np.full((1, 64, 128), 1000., dtype=np.float32),
                                LEVELS3, "linear").convert(u)
            fields = {name: value.copy() for name, value in
                      read_result(folder/"result.grd").items()}
            np.testing.assert_allclose(fields["u"][0], expected, atol=2e-6, rtol=0)
            with Dataset(folder/"prediction.nc") as dataset:
                np.testing.assert_array_equal(dataset["lev"][:], LEVELS3)
                np.testing.assert_allclose(dataset["u"][:], expected[None],
                                           atol=2e-6, rtol=0)

            meta.unlink()
            resumed = run_stage("postprocess", config, root, resume=True)
            self.assertEqual(resumed["status"], "succeeded")
            self.assertTrue(meta.is_file())
            self.assertEqual(meta.read_text(encoding="utf8"), original_meta)
            self.assertEqual((folder/"result.grd").read_bytes(), original_grd)

    def test_workflow_grouped_custom_and_sigma_outputs(self):
        with tempdir() as root:
            root = Path(root)
            folder = root/"run"
            u, _ = seed_run(folder)
            config = {
                "integrate": {"out": str(folder), "days": 1},
                "postprocess": {"groups": [
                    {"pressure_levels_hpa": [850., 500.],
                     "pressure_interpolation": "linear",
                     "filename": "a.grd", "nc_name": "a.nc"},
                    {"opl": False, "filename": "b.grd", "nc_name": "b.nc"}]}}
            manifest = run_stage("postprocess", config, root)
            self.assertEqual(manifest["status"], "succeeded")
            self.assertTrue((folder/"a.grd").is_file())
            self.assertTrue((folder/"a.grd.json").is_file())
            self.assertTrue((folder/"b.grd").is_file())
            self.assertFalse((folder/"b.grd.json").exists())
            metadata = json.loads((folder/"a.grd.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["layout"], {"u": 2, "p": 1})
            self.assertEqual(metadata["pressure_levels_hpa"], [850., 500.])
            self.assertEqual(metadata["pressure_interpolation"], "linear")
            expected = Pressure(np.full((1, 64, 128), 1000., dtype=np.float32),
                                [850., 500.], "linear").convert(u)
            with Dataset(folder/"a.nc") as dataset:
                np.testing.assert_array_equal(dataset["lev"][:], [850., 500.])
                self.assertEqual(dataset["u"].shape, (1, 2, 64, 128))
                np.testing.assert_allclose(dataset["u"][:], expected[None],
                                           atol=2e-6, rtol=0)
            with Dataset(folder/"b.nc") as dataset:
                self.assertEqual(len(dataset["lev"][:]), 20)
                self.assertEqual(dataset["lev"].units, "1")
                self.assertEqual(dataset["u"].shape, (1, 20, 64, 128))
                np.testing.assert_array_equal(dataset["u"][:], u[None])

    def test_netcdf_rejects_invalid_or_mismatched_pressure_levels(self):
        with tempdir() as root:
            folder = Path(root)/"run"
            seed_run(folder)
            with self.assertRaises(ValueError):
                netcdf.export(folder, days=1, nc_name="bad.nc",
                              pressure_levels_hpa=[500., 850.])
            self.assertFalse((folder/"bad.nc").exists())
            pressure.export(folder, days=1, pressure_levels_hpa=[850., 500.],
                            pressure_interpolation="linear")
            with self.assertRaisesRegex(ValueError, r"pressure levels differ"):
                netcdf.export(folder, days=1, nc_name="bad.nc",
                              pressure_levels_hpa=[800., 400.],
                              pressure_interpolation="linear")
            self.assertFalse((folder/"bad.nc").exists())

    def test_export_failure_does_not_leave_grd_and_retry_works(self):
        with tempdir() as root:
            folder = Path(root)/"run"
            seed_run(folder)
            with self.assertRaises(ValueError):
                pressure.export(folder, days=1, pressure_levels_hpa=[500., 850.])
            self.assertFalse((folder/"result.grd").exists())
            pressure.write_metadata(folder, "result.grd", 1, [850., 500.], "linear")
            with self.assertRaisesRegex(ValueError, r"metadata differs"):
                pressure.export(folder, days=1, pressure_levels_hpa=[700., 300.],
                                pressure_interpolation="linear")
            self.assertFalse((folder/"result.grd").exists())
            (folder/"result.grd.json").unlink()
            pressure.export(folder, days=1, pressure_levels_hpa=[700., 300.],
                            pressure_interpolation="linear")
            self.assertTrue((folder/"result.grd").is_file())
            metadata = json.loads((folder/"result.grd.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["pressure_levels_hpa"], [700., 300.])

    def test_workflow_rejects_stale_metadata_for_default_output(self):
        with tempdir() as root:
            root = Path(root)
            folder = root/"run"
            seed_run(folder)
            pressure.write_metadata(folder, "result.grd", 1, [850., 500.], "linear")
            config = {"integrate": {"out": str(folder), "days": 1},
                      "postprocess": {"pressure_interpolation": "spline"}}
            with self.assertRaisesRegex(ValueError, r"metadata exists for default-level output"):
                run_stage("postprocess", config, root)
            self.assertFalse((folder/"result.grd").exists())

    def test_pressure_export_failure_rolls_back_new_metadata(self):
        levels = [850., 500.]
        with tempdir() as root:
            folder = Path(root)/"different-days"
            seed_run(folder)
            with self.assertRaises(FileNotFoundError):
                pressure.export(folder, days=2, pressure_levels_hpa=levels,
                                pressure_interpolation="linear")
            self.assertFalse((folder/"result.grd").exists())
            self.assertFalse((folder/"result.grd.json").exists())
            # A different days value must not be blocked by orphan metadata.
            pressure.export(folder, days=1, pressure_levels_hpa=levels,
                            pressure_interpolation="linear")
            self.assertTrue((folder/"result.grd").is_file())
            metadata = json.loads(
                (folder/"result.grd.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["days"], 1)

            folder = Path(root)/"completed-day"
            seed_run(folder)
            with self.assertRaises(FileNotFoundError):
                pressure.export(folder, days=2, pressure_levels_hpa=levels,
                                pressure_interpolation="linear")
            self.assertFalse((folder/"result.grd.json").exists())
            with np.load(folder/"day01.npz") as data:
                np.savez(folder/"day02.npz", u=data["u"], p=data["p"])
            # Supplying the missing day makes the same-parameter retry work.
            pressure.export(folder, days=2, pressure_levels_hpa=levels,
                            pressure_interpolation="linear")
            metadata = json.loads(
                (folder/"result.grd.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["days"], 2)
            fields = {name: value.copy() for name, value in
                      read_result(folder/"result.grd", days=2).items()}
            self.assertEqual(fields["u"].shape, (2, 2, 64, 128))

    def test_external_export_metadata_failure_leaves_no_grd_and_retries(self):
        levels = [850., 500.]
        with tempdir() as root:
            folder = Path(root)/"run"
            source, _ = seed_external_source(folder)
            original = external.write_text_exclusive
            def fail(*args, **kwargs):
                raise RuntimeError("simulated metadata write failure")
            external.write_text_exclusive = fail
            try:
                with self.assertRaisesRegex(RuntimeError, "simulated metadata"):
                    external.export(folder, {"u": source}, filename="ext.grd",
                                    pressure_levels_hpa=levels,
                                    pressure_interpolation="linear")
            finally:
                external.write_text_exclusive = original
            self.assertFalse((folder/"ext.grd").exists())
            self.assertFalse((folder/"ext.grd.json").exists())
            count = external.export(folder, {"u": source}, filename="ext.grd",
                                    pressure_levels_hpa=levels,
                                    pressure_interpolation="linear")
            self.assertEqual(count, 1)
            self.assertTrue((folder/"ext.grd").is_file())
            metadata = json.loads(
                (folder/"ext.grd.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["layout"], {"u": 2})
            self.assertEqual(metadata["pressure_levels_hpa"], levels)

    def test_external_export_existing_destination_is_rejected_and_retryable(self):
        levels = [850., 500.]
        with tempdir() as root:
            folder = Path(root)/"run"
            source, _ = seed_external_source(folder)
            destination = folder/"ext.grd"
            sentinel = b"existing-external-output"
            destination.write_bytes(sentinel)
            with self.assertRaisesRegex(FileExistsError,
                                        r"output already exists"):
                external.export(folder, {"u": source}, filename="ext.grd",
                                pressure_levels_hpa=levels,
                                pressure_interpolation="linear")
            self.assertEqual(destination.read_bytes(), sentinel)
            self.assertFalse((folder/"ext.grd.json").exists())
            self.assertEqual(list(folder.glob(".ext.grd.*")), [])
            destination.unlink()
            count = external.export(folder, {"u": source}, filename="ext.grd",
                                    pressure_levels_hpa=levels,
                                    pressure_interpolation="linear")
            self.assertEqual(count, 1)
            self.assertTrue(destination.is_file())
            self.assertTrue((folder/"ext.grd.json").is_file())

    def test_io_result_rejects_corrupt_or_stale_metadata_and_allows_layout(self):
        with tempdir() as root:
            folder = Path(root)/"run"
            seed_run(folder)
            pressure.export(folder, days=1)
            path = folder/"result.grd"
            metadata_path = folder/"result.grd.json"
            raw = {name: value.copy() for name, value in
                   read_result(path, days=1, layout={"u": 20, "p": 1}).items()}
            self.assertEqual(raw["u"].shape, (1, 20, 64, 128))
            pressure.write_metadata(folder, "result.grd", 1,
                                    [850., 500., 100.], "linear")
            with self.assertRaises(ValueError) as caught:
                read_result(path, days=1)
            self.assertNotIsInstance(caught.exception, json.JSONDecodeError)
            self.assertIn("metadata", str(caught.exception))
            explicit = {name: value.copy() for name, value in
                        read_result(path, layout={"u": 20, "p": 1}).items()}
            self.assertEqual(explicit["u"].shape, (1, 20, 64, 128))
            bad_cases = [
                ("{not valid json", "invalid output metadata"),
                (json.dumps({"days": 1}), "invalid output metadata layout"),
                (json.dumps({"layout": {"u": 2}}), "does not match GRD"),
            ]
            for text, message in bad_cases:
                metadata_path.write_text(text, encoding="utf8")
                with self.subTest(metadata=text), self.assertRaisesRegex(ValueError, message):
                    read_result(path, days=1)
                # An explicit layout remains able to read the valid GRD.
                fields = {name: value.copy() for name, value in
                          read_result(path, days=1, layout={"u": 20, "p": 1}).items()}
                self.assertEqual(fields["p"].shape, (1, 1, 64, 128))

    def test_origin_metadata_requires_six_integers_before_netcdf_export(self):
        with tempdir() as root:
            folder = Path(root)/"run"
            seed_run(folder)
            pressure.export(folder, days=1)
            path = folder/"result.grd"
            metadata_path = folder/"result.grd.json"
            original = {"layout": {"u": 20, "p": 1}, "days": 1}
            metadata_path.write_text(json.dumps(original), encoding="utf8")
            for origin in (
                    [float("nan"), 1, 1, 0, 0, 0],
                    [0.0, 1, 1, 0, 0, 0],
                    [0, 1, 1, 0, 0],
                    [0, 1, 1, 0, 0, True],
                    "0,1,1,0,0,0"):
                metadata_path.write_text(
                    json.dumps(dict(original, origin=origin)), encoding="utf8")
                with self.subTest(origin=origin), self.assertRaisesRegex(
                        ValueError, "invalid output metadata origin"):
                    read_result(path, days=1)
                with self.subTest(origin=origin, api="netcdf"), \
                        self.assertRaisesRegex(
                            ValueError, "invalid output metadata origin"):
                    netcdf.export(folder, days=1, nc_name="bad.nc")
                self.assertFalse((folder/"bad.nc").exists())
            metadata_path.unlink()
            netcdf.export(folder, days=1, nc_name="ok.nc")
            self.assertTrue((folder/"ok.nc").is_file())

    def test_netcdf_rejects_interpolation_and_unconfirmed_custom_metadata(self):
        with tempdir() as root:
            root = Path(root)
            folder = root/"interpolation"/"run"
            seed_run(folder)
            pressure.export(folder, days=1, pressure_levels_hpa=LEVELS3,
                            pressure_interpolation="linear")
            with self.assertRaisesRegex(ValueError, r"interpolation differs"):
                netcdf.export(folder, days=1, nc_name="wrong.nc",
                              pressure_levels_hpa=LEVELS3,
                              pressure_interpolation="spline")
            self.assertFalse((folder/"wrong.nc").exists())
            # Omitting the argument inherits the recorded linear mode instead
            # of silently mislabelling a delivered linear GRD.
            netcdf.export(folder, days=1, nc_name="ok.nc",
                          pressure_levels_hpa=LEVELS3)
            with Dataset(folder/"ok.nc") as dataset:
                np.testing.assert_array_equal(dataset["lev"][:], LEVELS3)

            folder = root/"stale"/"run"
            seed_run(folder)
            pressure.export(folder, days=1)
            custom = [1000. - 10.*i for i in range(20)]
            pressure.write_metadata(folder, "result.grd", 1, custom, "linear")
            with self.assertRaisesRegex(ValueError, r"custom pressure levels"):
                netcdf.export(folder, days=1, nc_name="stale.nc")
            self.assertFalse((folder/"stale.nc").exists())

    def test_workflow_external_gtool_stream_integration(self):
        levels = [850., 500.]
        with tempdir() as root:
            root = Path(root)
            folder = root/"run"
            source, u = seed_external_source(folder)
            config = {"integrate": {"out": str(folder), "days": 1},
                      "postprocess": {"sources": {"u": str(source)},
                                      "filename": "ext.grd", "nc_name": "ext.nc",
                                      "pressure_levels_hpa": levels,
                                      "pressure_interpolation": "linear"}}
            manifest = run_stage("postprocess", config, root)
            self.assertEqual(manifest["status"], "succeeded")
            metadata = json.loads(
                (folder/"ext.grd.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["layout"], {"u": 2})
            self.assertEqual(metadata["pressure_levels_hpa"], levels)
            self.assertEqual(metadata["pressure_interpolation"], "linear")
            fields = {name: value.copy() for name, value in
                      read_result(folder/"ext.grd").items()}
            self.assertEqual(fields["u"].shape, (1, 2, 64, 128))
            expected = Pressure(
                np.full((1, 64, 128), 1000., dtype=np.float32),
                levels, "linear").convert(u)
            np.testing.assert_allclose(fields["u"][0], expected,
                                       atol=2e-6, rtol=0)
            with Dataset(folder/"ext.nc") as dataset:
                np.testing.assert_array_equal(dataset["lev"][:], levels)
                self.assertEqual(dataset["u"].shape, (1, 2, 64, 128))
                np.testing.assert_allclose(dataset["u"][:], expected[None],
                                           atol=2e-6, rtol=0)

    def test_default_layer_linear_sidecar_and_workflow_resume_rebuild(self):
        with tempdir() as root:
            root = Path(root)
            folder = root/"run"
            u, _ = seed_run(folder)
            pressure.export(folder, days=1, pressure_interpolation="linear")
            metadata = json.loads(
                (folder/"result.grd.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["layout"], {"u": 20, "p": 1})
            self.assertEqual(metadata["pressure_levels_hpa"], LEVELS.tolist())
            self.assertEqual(metadata["pressure_interpolation"], "linear")
            self.assertNotIn("pressure_boundary", metadata)
            self.assertNotIn("pressure_bcrit", metadata)
            fields = {name: value.copy() for name, value in
                      read_result(folder/"result.grd", days=1).items()}
            expected = Pressure(
                np.full((1, 64, 128), 1000., dtype=np.float32),
                LEVELS, "linear").convert(u)
            np.testing.assert_allclose(fields["u"][0], expected,
                                       atol=2e-6, rtol=0)

            plain = root/"plain"/"run"
            seed_run(plain)
            pressure.export(plain, days=1)
            self.assertFalse((plain/"result.grd.json").exists())

            wf_root = root/"wf"
            wf = wf_root/"run"
            seed_run(wf)
            config = {"integrate": {"out": str(wf), "days": 1},
                      "postprocess": {"pressure_interpolation": "linear"}}
            manifest = run_stage("postprocess", config, wf_root)
            self.assertEqual(manifest["status"], "succeeded")
            meta = wf/"result.grd.json"
            self.assertTrue(meta.is_file())
            metadata = json.loads(meta.read_text(encoding="utf8"))
            self.assertEqual(metadata["pressure_levels_hpa"], LEVELS.tolist())
            self.assertEqual(metadata["pressure_interpolation"], "linear")
            original_meta = meta.read_text(encoding="utf8")
            original_grd = (wf/"result.grd").read_bytes()
            meta.unlink()
            resumed = run_stage("postprocess", config, wf_root, resume=True)
            self.assertEqual(resumed["status"], "succeeded")
            self.assertTrue(meta.is_file())
            self.assertEqual(meta.read_text(encoding="utf8"), original_meta)
            self.assertEqual((wf/"result.grd").read_bytes(), original_grd)

    def test_workflow_external_failure_is_retryable_without_partial_pair(self):
        levels = [850., 500.]
        with tempdir() as root:
            root = Path(root)
            folder = root/"run"
            source, _ = seed_external_source(folder)
            config = {"integrate": {"out": str(folder), "days": 1},
                      "postprocess": {"sources": {"u": str(source)},
                                      "filename": "ext.grd", "nc_name": "ext.nc",
                                      "pressure_levels_hpa": levels,
                                      "pressure_interpolation": "linear"}}
            original = external.write_text_exclusive
            def fail(*args, **kwargs):
                raise RuntimeError("simulated metadata write failure")
            external.write_text_exclusive = fail
            try:
                with self.assertRaisesRegex(RuntimeError, "simulated metadata"):
                    run_stage("postprocess", config, root)
            finally:
                external.write_text_exclusive = original
            failed = json.loads(
                (folder/"postprocess.manifest.json").read_text(encoding="utf8"))
            self.assertEqual(failed["status"], "failed")
            self.assertFalse((folder/"ext.grd").exists())
            self.assertFalse((folder/"ext.grd.json").exists())
            self.assertFalse((folder/"ext.nc").exists())
            resumed = run_stage("postprocess", config, root, resume=True)
            self.assertEqual(resumed["status"], "succeeded")
            self.assertTrue(resumed.get("resumed"))
            self.assertTrue((folder/"ext.grd").is_file())
            metadata = json.loads(
                (folder/"ext.grd.json").read_text(encoding="utf8"))
            self.assertEqual(metadata["layout"], {"u": 2})
            with Dataset(folder/"ext.nc") as dataset:
                np.testing.assert_array_equal(dataset["lev"][:], levels)


if __name__ == "__main__":
    unittest.main()
