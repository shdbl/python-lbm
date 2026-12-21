"""Large input persistence and staged reproducibility tests."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
import xarray as xr
from netCDF4 import Dataset

from python_lbm import LBM
from python_lbm._regrid import TARGET_LAT, TARGET_LON
from python_lbm.forcing_conversion import serialize_input, _load_input
from python_lbm.forcing_v1 import CANONICAL_UNITS, read_forcing_grd
from python_lbm.input_storage import SNAPSHOT_THRESHOLD_BYTES, store_snapshot, load_snapshot
from python_lbm.io import ROOT
from python_lbm.manifest import sha256_file
from python_lbm.vertical import SIG
from support import tempdir


class InputStorageTests(unittest.TestCase):
    def test_raw_snapshot_dtype_hash_reuse_and_legacy_small_arrays(self):
        with tempdir() as folder:
            root = Path(folder)
            raw = np.arange(64*128, dtype=">f4").reshape(64,128)
            self.assertGreaterEqual(raw.nbytes, SNAPSHOT_THRESHOLD_BYTES)
            one = serialize_input(raw, storage_dir=root)
            self.assertEqual(one["kind"], "netcdf_snapshot")
            self.assertEqual(serialize_input(raw, storage_dir=root), one)
            self.assertEqual(len(list(root.glob("*.nc"))), 1)
            np.testing.assert_array_equal(_load_input(one), raw)
            self.assertEqual(_load_input(one).dtype, raw.dtype)
            with Dataset(one["path"]) as nc:
                self.assertEqual(tuple(nc["data"].shape), raw.shape)
            small = serialize_input(np.array([[1.,2.]]), storage_dir=root)
            self.assertEqual(small["kind"], "array")
            np.testing.assert_array_equal(_load_input(small), [[1.,2.]])
            with patch("python_lbm._regrid._get_xarray", return_value=None):
                np.testing.assert_array_equal(_load_input(one), raw)
            raw[0,0] = -1
            self.assertNotEqual(serialize_input(raw, storage_dir=root), one)
            self.assertEqual(len(list(root.glob("*.nc"))), 2)

    def test_dataarray_snapshot_preserves_values_coordinates_and_attributes(self):
        with tempdir() as folder:
            source = xr.DataArray(np.ones((64,128), dtype="f4"), dims=("lat","lon"),
                      coords={"lat":("lat", TARGET_LAT, {"units":"degrees_north"}),
                              "lon":("lon", TARGET_LON, {"units":"degrees_east"}),
                              "scalar": 7, "label": "test"},
                      attrs={"units":"K/day", "description":"raw pattern"}, name="Q")
            ref = store_snapshot(source, folder)
            result = load_snapshot(ref)
            xr.testing.assert_identical(source, result)
            with Dataset(ref["path"]) as nc:
                self.assertEqual(nc["Q"].units, "K/day")
                np.testing.assert_array_equal(nc["lat"][:], TARGET_LAT)
                np.testing.assert_array_equal(nc["lon"][:], TARGET_LON)

    def test_pressure_config_small_and_source_tamper(self):
        from test_forcing_v2 import dataarray, META, PS, TERRAIN
        with tempdir() as folder:
            root = Path(folder)
            q = dataarray()*1e-6; q.attrs["units"]="K s-1"
            model = LBM(workdir=root/"case").basic_state(file=ROOT/"input/ncepwin.t42l20")
            model.heating(data=q, vertical="pressure", surface_pressure=PS, terrain=TERRAIN,
                          ps_units="hPa", terrain_units="m", ps_source="synthetic", metadata=META)
            model.configure(days=1, time_step={"delt":240,"intcal":0})
            config = model.to_config()
            try:
                import jsonschema
            except ImportError:
                pass
            else:
                schema_path = Path(__file__).resolve().parents[1] / "python_lbm/experiment.schema.json"
                jsonschema.Draft202012Validator(json.loads(schema_path.read_text(encoding="utf8"))).validate(config)
            conversion = config["forcing"]["conversion"]
            for role in ("source","surface_pressure","terrain"):
                self.assertEqual(conversion[role]["kind"], "netcdf_snapshot")
                self.assertEqual(sha256_file(conversion[role]["path"]), conversion[role]["sha256"])
            cfg = model.save_config(root/"experiment.json")
            self.assertLess(cfg.stat().st_size, 12000)
            restored = LBM.from_config(cfg)
            self.assertEqual(restored.to_config(), config)
            q.values[:] = 999
            f = restored.prepare_forcing()
            restored.prepare_forcing(resume=True)
            result = restored.run(resume=True)
            self.assertEqual(result.manifest["status"], "succeeded")
            self.assertLess(float(np.max(np.abs(read_forcing_grd(f).fields["t"]))), .01)
            source = Path(conversion["source"]["path"])
            with source.open("ab") as stream:
                stream.write(b"tamper")
            with self.assertRaisesRegex(ValueError, "input mismatch"):
                restored.prepare_forcing(resume=True)
            # A fresh destination using the same recorded snapshot must also reject changes.
            config["forcing"]["out"] = str(root/"other.grd")
            with self.assertRaisesRegex(ValueError, "snapshot SHA256 mismatch"):
                LBM.from_config(config).prepare_forcing()

    def test_sigma_dataset_config_and_relative_snapshot_paths(self):
        with tempdir() as folder:
            root = Path(folder)
            model = LBM(workdir=root/"case").basic_state(file=ROOT/"input/ncepwin.t42l20")
            dims = ("sigma","lat","lon")
            fields = {k:(dims, np.zeros((20,64,128),dtype="f4"),{"units":CANONICAL_UNITS[k]})
                      for k in ("v","d","t")}
            fields["p"] = (("lat","lon"), np.zeros((64,128),dtype="f4"),{"units":CANONICAL_UNITS["p"]})
            ds = xr.Dataset(fields, coords={"sigma":("sigma",SIG,{"units":"1"}),
                       "lat":("lat",TARGET_LAT,{"units":"degrees_north"}),
                       "lon":("lon",TARGET_LON,{"units":"degrees_east"})})
            ds["t"].values[:] = np.float32(1e-6)
            model.forcing(source=ds)
            config = model.to_config()
            sources = config["forcing"]["conversion"]["source"]["fields"]
            for item in sources.values():
                self.assertEqual(item["kind"], "netcdf_snapshot")
                item["path"] = str(Path(item["path"]).relative_to(root))
            cfg = root/"relative.json"
            cfg.write_text(json.dumps(config),encoding="utf8")
            other = LBM.from_config(cfg)
            path = other.prepare_forcing()
            np.testing.assert_array_equal(read_forcing_grd(path).fields["t"],ds["t"].values)
