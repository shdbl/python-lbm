"""Contracts for the optional loopback viewer, without requiring a browser."""
import gzip
import io
import json
import subprocess
import sys
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

import numpy as np

from python_lbm.dynamics import State
from python_lbm.pressure import Pressure
from python_lbm.run import step_observer
from python_lbm.studio import preview
from python_lbm.studio.__main__ import existing_url
from python_lbm.studio.engine import DEFAULTS, build, execute, frame, save, validate
from python_lbm.studio.server import ASSETS, Runs, create_server
from support import tempdir


class StudioTests(unittest.TestCase):
    def test_settings_round_trip(self):
        with tempdir() as tmp:
            root = Path(tmp) / "new"
            cfg = build(root, dict(lon=-30, lat=-12, amplitude=-2, days=9,
                                   dt=30, adaptive=False, netcdf=False)).to_config()
            self.assertEqual(cfg["basic"]["kmo"], 12)
            self.assertEqual(cfg["forcing"]["xcnt"], 330)
            self.assertEqual(cfg["forcing"]["ycnt"], -12)
            self.assertEqual(cfg["forcing"]["vamp"], -2)
            self.assertEqual(cfg["integrate"]["days"], 9)
            self.assertEqual(cfg["integrate"]["time_step"]["intcal"], 0)
            self.assertFalse(cfg["postprocess"]["netcdf"])
            self.assertFalse(root.exists())

    def test_reject_invalid_or_path_controlling_input(self):
        for values in [dict(out="../other"), dict(backend="invalid"), dict(lat=91),
                       dict(threads=-1), dict(days=True), dict(days=1, end=2),
                       dict(name="\n"), dict(dt=7), dict(sigma=float("nan")),
                       dict(lon=float("inf")), dict(checks=1), dict(interval=False),
                       dict(interval=5), dict(display=True), dict(display=2), dict(replay=True), dict(replay=213),
                       dict(profile=4), dict(forcing="invalid"), []]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                validate(values)
        self.assertEqual(validate({}), DEFAULTS)

    def test_forcing_components(self):
        with tempdir() as tmp:
            for kind, flag in [("heat", "otmp"), ("band", "otmp"),
                               ("vorticity", "ovor"), ("divergence", "odiv")]:
                conf = build(Path(tmp) / kind, dict(forcing=kind, amplitude=-2, profile=3)).to_config()
                f = conf["forcing"]
                self.assertEqual(f["khpr"], 2 if kind == "band" else 1)
                self.assertEqual(f["kvpr"], 3)
                self.assertEqual(f["vamp"], -2 if flag == "otmp" else -2e-5)
                self.assertEqual([k for k in ("otmp", "ovor", "odiv") if f[k]], [flag])
            self.assertNotIn("forcing", build(Path(tmp) / "off", {"forcing": "none"}).to_config())

    def test_preview_cadence_and_publication(self):
        u = np.full((20, 64, 128), 3.)
        state = State(u, u + 1, u - 5, u[0], u * 0)
        for interval, expected in [(0, [2400, 4800, 7200]), (1, [4800, 7200]), (3, [])]:
            with self.subTest(interval=interval), tempdir() as tmp:
                path = Path(tmp)
                (path / "integration").mkdir()
                np.save(path / "integration/basic_pressure.npy", np.full((64, 128), 1000.))
                cfg = validate(dict(days=1, interval=interval, replay=0))
                with preview.Preview(path, cfg) as writer:
                    for i in range(1, 4):
                        writer(i+2, i*2400, state)
                    self.assertEqual(preview.count(path), len(expected))
                    records = list(preview.INDEX.iter_unpack(preview.times(path, 0)))
                    self.assertEqual(records, [(s//2400+2, s, 3.) for s in expected])
                    self.assertEqual(preview.times(path, len(expected)), b"")
                    if expected:
                        buf = preview.snapshot(path, 0, 200, "speed")
                        planes = np.frombuffer(buf, "<f4").reshape(3, 64, 128)
                        np.testing.assert_allclose(planes[:, 32, 0], [3, 4, 5])
                # A killed worker may leave an incomplete final index record.
                with (path / "preview.idx").open("ab") as f:
                    f.write(b"partial")
                self.assertEqual(preview.count(path), len(expected))
                with self.assertRaises(ValueError):
                    preview.snapshot(path, len(expected), 200, "u")
                with self.assertRaises(ValueError):
                    preview.times(path, -1)

    def test_live_and_archive_have_separate_clocks(self):
        self.assertEqual((DEFAULTS["display"], DEFAULTS["interval"]), (0, 24))
        u = np.ones((20, 64, 128))
        state = State(u, u, u, u[0], u)
        for display, archive, shown, saved in [
                (0, 24, [3, 4, 5], []), (0, 1, [3, 4, 5], [4, 5]),
                (1, 0, [4, 5], [3, 4, 5]), (24, 0, [], [3, 4, 5])]:
            with self.subTest(display=display, archive=archive), tempdir() as tmp:
                path = Path(tmp)
                pipe = io.BytesIO()
                cfg = validate(dict(interval=archive, display=display, replay=0))
                with preview.Preview(path, cfg, pipe) as publish:
                    for i in range(1, 4):
                        publish(i+2, i*2400, state)
                if archive == 24:
                    self.assertFalse(list(path.glob("preview.*")))
                records = list(preview.INDEX.iter_unpack(preview.times(path, 0)))
                self.assertEqual([r[0] for r in records], saved)
                self.assertEqual(pipe.tell(), len(shown)*(preview.BLOCK+preview.INDEX.size))
                live = preview.LiveBuffer("EXAMPLE", capacity=2)
                pipe.write(preview.INDEX.pack(99, 12345, 1.0) + b"partial")
                pipe.seek(0)
                live._drain(pipe)
                self.assertEqual([s["step"] for s in live.stamps()], shown[-2:])
                self.assertIsNone(live.read(99))
                if shown:
                    self.assertEqual(len(live.read(shown[-1])), preview.BLOCK)
                self.assertEqual(preview.estimate(cfg), preview.estimate(dict(cfg, display=6)))
                live.clear()

    def test_delete_only_inactive_local_archive(self):
        with tempdir() as tmp:
            root = Path(tmp)
            path = root / "EXAMPLE"
            path.mkdir()
            save(path / "settings.json", {"name": "旧版"})
            external = root / "external"
            external.mkdir()
            runs = Runs(root, external)
            self.assertEqual(runs.status("EXAMPLE")["config"]["interval"], 24)
            info = runs.inspect_local("EXAMPLE")
            self.assertGreater(info["size"], 0)
            self.assertEqual(sum(info["parts"].values()), info["size"])
            self.assertEqual(next(r["size"] for r in runs.archive(sizes=True) if r["id"] == "EXAMPLE"), info["size"])
            for key, confirmation in [("WATCH", "WATCH"), ("../external", "../external"),
                                      ("EXAMPLE", ""), ("EXAMPLE", "other")]:
                with self.assertRaises(ValueError):
                    runs.delete(key, confirmation)
            with self.assertRaises(ValueError):
                Runs(root, path/"integration").delete("EXAMPLE", "EXAMPLE")
            import psutil
            worker = psutil.Process()
            save(path / "worker.json", dict(pid=worker.pid, born=worker.create_time()))
            with self.assertRaises(ValueError):
                runs.delete("EXAMPLE", "EXAMPLE")
            save(path / "worker.json", {})
            self.assertTrue(path.exists())
            runs.delete("EXAMPLE", "EXAMPLE")
            self.assertFalse(path.exists())
            self.assertTrue(external.is_dir())

    def test_storage_persistence_and_directory_boundaries(self):
        with tempdir() as tmp:
            first = Path(tmp).resolve() / "first"
            second = first.parent / "第二次 试验"
            runs = Runs(first)
            path = first / "EXAMPLE"
            path.mkdir()
            save(path / "settings.json", {"name": "旧版"})
            with self.assertRaises(ValueError):
                runs.relocate("../relative")
            with self.assertRaises(ValueError):
                runs.relocate(str(path / "nested"))
            with self.assertRaises(ValueError):
                runs.delete("EXAMPLE", "EXAMPLE", str(second / "EXAMPLE"))
            self.assertEqual(runs.relocate(str(second))["root"], str(second))
            self.assertFalse(runs.ids())
            self.assertTrue(path.exists())
            restored = Runs(first)
            self.assertEqual(restored.root, second)
            self.assertIn(str(first), restored.storage()["recent"])
            restored.relocate(str(first))
            self.assertEqual(restored.ids(), ["EXAMPLE"])
            self.assertEqual(restored.status("EXAMPLE")["winds"], 0)

    def test_worker_records_post_step_solution(self):
        with tempdir() as tmp:
            path = Path(tmp) / "EXAMPLE"
            path.mkdir()
            cfg = validate(dict(days=1, interval=3, backend="python", netcdf=False,
                                dt=40, adaptive=False))
            save(path / "settings.json", cfg)
            before = step_observer.get()
            execute(path)
            self.assertIs(step_observer.get(), before)
            status = Runs(tmp).status("EXAMPLE", full=True)
            self.assertEqual(status["samples"], 8)
            self.assertEqual(status["winds"], 36)
            self.assertEqual((path / "replay.i16").stat().st_size, 36*preview.WIND_BLOCK)
            for key in ("z", "speed", "u", "v"):
                exact = np.frombuffer(preview.snapshot(path, 7, 200, key), "<f4")
                replay = np.frombuffer(preview.wind_frame(path, 35, key), "<f4")
                np.testing.assert_allclose(replay, exact, atol=0.002)
            with self.assertRaises(ValueError):
                preview.wind_frame(path, 35, "t")
            self.assertEqual(preview.wind_level(validate({"interval": 0})), 0)
            self.assertEqual(status["days"], [1])
            self.assertEqual(status["latest"], {"step": 38, "seconds": 86400})
            records = list(preview.INDEX.iter_unpack(preview.times(path, 0)))
            self.assertEqual(records[0][:2], (7, 12000))
            # Compare the last rendered plane with the independent restart.
            folder = path / "integration"
            convert = Pressure(np.load(folder / "basic_pressure.npy"), [200]).convert
            with np.load(folder / "restart.npz") as restart:
                expected = convert(restart["GAU"])[0]
            planes = np.frombuffer(preview.snapshot(path, 7, 200, "u"), "<f4")
            np.testing.assert_allclose(planes.reshape(3, 64, 128)[2], expected, rtol=1e-6, atol=1e-6)

    def test_worker_exports_netcdf_below_unicode_root(self):
        from netCDF4 import Dataset

        with tempdir() as tmp:
            path = Path(tmp).resolve() / "第二 试验库" / "EXAMPLE"
            path.mkdir(parents=True)
            cfg = validate(dict(days=1, dt=40, adaptive=False, backend="python"))
            save(path / "settings.json", cfg)
            subprocess.run([sys.executable, "-X", "utf8", "-m", "python_lbm.studio.engine", str(path)],
                           check=True, timeout=120)
            folder = path / "integration"
            with Dataset("result", memory=(folder / "prediction.nc").read_bytes()) as ds:
                self.assertEqual(ds["z"].shape, (1, 20, 64, 128))
            self.assertEqual(preview.count(path), 0)
            self.assertEqual(preview.count(path, wind=True), 36)

    def test_frame_and_read_only_watch(self):
        with tempdir() as tmp:
            folder = Path(tmp) / "external"
            folder.mkdir()
            (folder / "run.json").write_text(json.dumps(dict(days=2, history=["u", "v", "p"])))
            (folder / "stdout.log").write_text(
                "Day   1/2 | steps=   38 | t=  86400s | max|u|=  4.24 m/s |  1.28s\n")
            ps = np.full((64, 128), 1000.)
            ps[0, 0] = 750
            np.save(folder / "basic_pressure.npy", ps)
            u = np.full((20, 64, 128), 3.)
            np.savez(folder / "day01.npz", u=u, v=u+1, p=ps-950)
            (folder / ".day02.npz.tmp.npz").touch()
            runs = Runs(Path(tmp) / "archive", folder)
            status = runs.status("WATCH")
            self.assertEqual(status["days"], [1])
            self.assertEqual(status["series"], [dict(day=1, steps=38, peak=4.24)])
            with self.assertRaises(ValueError):
                runs.stop("WATCH")
            with self.assertRaises(ValueError):
                runs.paths("../external")
            wind = np.frombuffer(frame(folder, 1, 850, "speed"), "<f4").reshape(3, 64, 128)
            self.assertTrue(np.isnan(wind[:, 0, 0]).all())
            np.testing.assert_allclose(wind[:, 1, 0], [3, 4, 5], rtol=1e-6)
            p = np.frombuffer(frame(folder, 1, 850, "p"), "<f4").reshape(3, 64, 128)
            np.testing.assert_array_equal(p[2], ps-950)
            for key in ("z", "path", "../foo"):
                with self.assertRaises(ValueError):
                    frame(folder, 1, 850, key)

    def test_grid_layout_and_landmarks(self):
        raw = gzip.decompress((ASSETS / "earth.grid.gz").read_bytes())
        grid = np.frombuffer(raw, dtype="u1").reshape(1536, 3072)
        for lon, lat, land in [(110, 36, True), (-140, 21, False), (134, -25, True)]:
            self.assertEqual(grid[int((90-lat)/180*1536), int((lon+180)/360*3072)] >> 7, land)

    def test_loopback_and_request_boundaries(self):
        with tempdir() as root, create_server(Runs(root), 0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = server.server_port
                self.assertEqual(existing_url(server.runs, port), f"http://127.0.0.1:{port}/")
                def request(method, route, headers):
                    c = HTTPConnection("127.0.0.1", port, timeout=4)
                    try:
                        c.request(method, route, body=b"{}", headers=headers)
                        response = c.getresponse()
                        response.read()
                        return response.status
                    finally:
                        c.close()
                self.assertEqual(request("GET", "/", {}), 200)
                self.assertEqual(request("GET", "/api/init", {"Host": "unrelated.test"}), 403)
                self.assertEqual(request("GET", "/../run.py", {}), 404)
                self.assertEqual(request("GET", "/api/status?id=..", {}), 400)
                self.assertEqual(request("POST", "/api/start", {
                    "Origin": "http://unrelated.test", "Content-Type": "application/json"}), 403)
                self.assertFalse(server.runs.ids())
            finally:
                server.shutdown()
                thread.join()
