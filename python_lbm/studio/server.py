"""Loopback-only Studio server. Only IDs, never client-supplied paths, cross the API."""
from __future__ import annotations

import json
import os
import stat
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import psutil

from .. import TARGET_LAT
from .._native import HAS_NATIVE, resolve_backend
from .engine import DEFAULTS, FIELDS, LEVELS, LIMITS, build, frame, read_json, save, validate
from . import preview

ASSETS = Path(__file__).with_name("static")
STATIC = {"": ("index.html", "text/html"), "style.css": ("style.css", "text/css"),
          "app.js": ("app.js", "text/javascript"), "globe.js": ("globe.js", "text/javascript"),
          "earth.grid": ("earth.grid.gz", "application/octet-stream"),
          "scenery.js": ("scenery.js", "text/javascript"),
          "views.js": ("views.js", "text/javascript"), "layout.css": ("layout.css", "text/css")}
DAY_LINE = re.compile(r"Day\s+(\d+)/\d+\s+\|\s+steps=\s*(\d+).*?max\|u\|=\s*([\d.eE+-]+)")
RUN_ID = re.compile(r"EXAMPLE|[0-9]{8}-[0-9]{6}-[0-9a-f]{6}")


def tail(path, size=65536):
    if not path.is_file():
        return ""
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - size))
        return f.read().decode("utf8", errors="replace")


def alive(path):
    worker = read_json(path / "worker.json")
    try:
        return psutil.Process(worker["pid"]).create_time() == worker["born"]
    except (KeyError, psutil.Error):
        return False


class Runs:
    def __init__(self, root, watch=None):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.default_root = self.root
        self.location_file = self.root / ".strata-locations.json"
        locations = read_json(self.location_file)
        self.recent = [p for p in locations.get("recent", []) if isinstance(p, str)][:6]
        chosen = Path(locations.get("root") or self.root)
        if chosen.is_absolute() and chosen.is_dir():
            self.root = chosen.resolve()
        self.watch = watch
        self.lock = threading.RLock()
        self.child = None
        self.owned = None
        self.live = None

    def storage(self):
        with self.lock:
            usage = shutil.disk_usage(self.root)
            return dict(root=str(self.root), default=str(self.default_root), recent=self.recent,
                        free=usage.free, total=usage.total)

    def relocate(self, target):
        """Select an archive without moving, merging or deleting existing runs."""
        if not isinstance(target, str) or not target.strip():
            raise ValueError("请指定本地目录")
        path = Path(target.strip())
        if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
            raise ValueError("请填写本机磁盘的绝对路径")
        with self.lock:
            if any(r["active"] for r in self.archive()):
                raise ValueError("请等待当前积分结束后再切换存储目录")
            path = path.resolve()
            if path == self.root:
                return self.storage()
            if path == path.parent or (path.exists() and not path.is_dir()):
                raise ValueError("请选择专用文件夹，不可使用文件或磁盘根目录")
            if any(RUN_ID.fullmatch(parent.name) and (parent / "settings.json").is_file()
                   for parent in [path, *path.parents]):
                raise ValueError("请选择试验的上级目录，不能在试验内部保存")
            path.mkdir(parents=True, exist_ok=True)
            # The model publishes simulation output using hard links.
            try:
                with tempfile.TemporaryDirectory(dir=path, prefix=".strata-check-") as tmp:
                    test = Path(tmp) / "origin"
                    test.touch()
                    os.link(test, Path(tmp) / "linked")
            except OSError as exc:
                raise ValueError("目标目录需可写且支持硬链接") from exc
            recent = list(dict.fromkeys([str(self.root), *self.recent]))
            recent = [p for p in recent if p != str(path)][:6]
            save(self.location_file, dict(root=str(path), recent=recent))
            self.root, self.recent = path, recent
            self.owned = None
            if self.live:
                self.live.clear()
                self.live = None
            return self.storage()

    def ids(self):
        names = [p.name for p in self.root.iterdir()
                 if RUN_ID.fullmatch(p.name) and p.is_dir() and p.resolve() == p
                 and (p / "settings.json").is_file()]
        names.sort(key=lambda name: (name != "EXAMPLE", name), reverse=True)
        return (["WATCH"] if self.watch else []) + names

    def paths(self, key):
        if key == "WATCH" and self.watch:
            return self.watch.parent, self.watch
        if not RUN_ID.fullmatch(key):
            raise ValueError("无效的记录")
        path = (self.root / key).resolve()
        if path != self.root / key or path.parent != self.root or not (path / "settings.json").is_file():
            raise ValueError("没有找到该试验")
        return path, path / "integration"

    def status(self, key, detail=True, full=False):
        path, folder = self.paths(key)
        watch = key == "WATCH"
        info = read_json(folder / "run.json")
        done = read_json(path / "finished.json") if not watch else {}
        settings = {} if watch else read_json(path / "settings.json")
        cfg = ({"name": info.get("name", "外部积分"), "days": info.get("days", 0), "display": 24, "interval": 24}
               if watch else {**DEFAULTS, "replay": 0, "display": settings.get("interval", 24), "interval": 24, **settings})
        days = sorted(int(p.stem[3:]) for p in folder.glob("day*.npz")
                      if re.fullmatch(r"day[0-9]{2,}", p.stem))
        day = days[-1] if days else 0
        owned = key == self.owned and self.child is not None and self.child.poll() is None
        active = not watch and not done and (owned or alive(path))
        if watch:
            state = "watch"
        elif active:
            state = "preparing" if not info else "writing" if day == cfg["days"] else "running"
        else:
            state = done.get("state", "interrupted")
        result = dict(id=key, config=cfg, day=day, state=state, active=active, owned=owned,
                      samples=0 if watch else preview.count(path),
                      winds=0 if watch else preview.count(path, wind=True),
                      started=(folder if watch else path / "settings.json").stat().st_ctime
                      if not watch or folder.exists() else None, finished=done.get("time"),
                      backend=info.get("backend"), threads=info.get("threads"),
                      nc=not watch and state == "done" and (folder / "prediction.nc").is_file(),
                      error=done.get("error"), fields=info.get("history", FIELDS))
        if detail:
            live = self.live
            if live is not None and live.run_id == key:
                result["live"] = live.stamps()
                result["streaming"] = not live.closed
            log = ("" if watch else tail(path / "console.log")) or tail(folder / "stdout.log")
            rows = DAY_LINE.findall(log)
            if full and result["samples"]:
                step, seconds, _ = preview.INDEX.unpack_from(preview.times(path, result["samples"]-1))
                result["latest"] = dict(step=step, seconds=seconds)
            if full and result.get("live"):
                result["latest"] = result["live"][-1]
            result.update(days=days, log=log if full else log[-4500:], folder=str(folder),
                          series=[dict(day=int(d), steps=int(s), peak=float(v)) for d, s, v in rows])
        return result

    def archive(self, sizes=False):
        with self.lock:
            records = [self.status(key, False) for key in self.ids()]
            if sizes:
                for r in records:
                    if r["id"] == "WATCH":
                        continue
                    try:
                        r.update(self.usage(self.root / r["id"]))
                    except (OSError, ValueError):
                        r["size"] = None
            return records

    def launch(self, values, *, example=False):
        with self.lock:
            if any(r["active"] for r in self.archive()):
                raise ValueError("已有积分任务运行中，请待其结束后再启动")
            cfg = validate(values)
            resolve_backend(cfg["backend"])
            key = "EXAMPLE" if example else datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
            path = self.root / key
            build(path, cfg).validate()
            if shutil.disk_usage(self.root).free < preview.estimate(cfg):
                raise ValueError("空间不足，请降低记录频率或减少积分天数")
            path.mkdir()
            save(path / "settings.json", cfg)
            args = [sys.executable, "-X", "utf8", "-u", "-m", "python_lbm.studio.engine", str(path)]
            live = preview.LiveBuffer(key) if cfg["display"] != 24 else None
            if live:
                args.append("--live")
            with (path / "console.log").open("wb") as log:
                self.child = subprocess.Popen(args, stdout=subprocess.PIPE if live else log,
                                              stderr=log, stdin=subprocess.DEVNULL)
            if self.live:
                self.live.clear()
            self.live = live
            if live:
                live.start(self.child.stdout)
            self.owned = key
            return self.status(key)

    def inspect_local(self, key):
        if key == "WATCH":
            raise ValueError("无法删除外部监视目录")
        path, _ = self.paths(key)
        if self.watch and (self.watch == path or path in self.watch.parents):
            raise ValueError("此试验仍在外部监视中")
        if (self.status(key, False)["active"] or alive(path) or
                (key == self.owned and self.child is not None and self.child.poll() is None)):
            raise ValueError("任务尚未退出，请稍后再试")
        return dict(id=key, folder=str(path), **self.usage(path))

    @staticmethod
    def usage(path):
        # Do not traverse local aliases, symlinks, mounts or Windows junctions.
        parts = dict(model=0, netcdf=0, replay=0, other=0)
        stack = [path]
        while stack:
            node = stack.pop()
            info = node.lstat()
            if (stat.S_ISLNK(info.st_mode) or
                    getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("目录含链接，无法自动删除")
            if stat.S_ISDIR(info.st_mode):
                if os.path.ismount(node):
                    raise ValueError("无法删除挂载目录")
                stack.extend(node.iterdir())
            else:
                if node.suffix == ".nc":
                    kind = "netcdf"
                elif node.stem in ("replay", "preview"):
                    kind = "replay"
                elif node.name == "result.grd" or re.fullmatch(r"day\d+\.npz", node.name):
                    kind = "model"
                else:
                    kind = "other"
                parts[kind] += info.st_size
        return dict(size=sum(parts.values()), parts=parts)

    def delete(self, key, confirmation, folder=None):
        with self.lock:
            if not confirmation or confirmation != key:
                raise ValueError("请确认要删除的试验编号")
            info = self.inspect_local(key)
            if folder is not None and folder != info["folder"]:
                raise ValueError("目录已更改，请刷新后重新确认")
            path = self.root / key
            if path.resolve() != path or path.parent != self.root:
                raise ValueError("无效的档案目录")
            shutil.rmtree(path)
            if self.live and self.live.run_id == key:
                self.live.clear()
                self.live = None
            return info

    def stop(self, key):
        with self.lock:
            if not isinstance(key, str) or key != self.owned or not self.status(key)["active"]:
                raise ValueError("只能停止当前服务启动的活动任务")
            path, _ = self.paths(key)
            self.child.terminate()
            self.child.wait(timeout=10)
            if not (path / "finished.json").exists():
                save(path / "finished.json", {"state": "stopped", "time": time.time()})
            return self.status(key)


class Handler(BaseHTTPRequestHandler):
    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            # A scrub/level change cancels the browser's in-flight request.
            self.close_connection = True

    def log_message(self, *args):
        pass

    def send_data(self, data, mime="application/json", code=200, **headers):
        if mime == "application/json":
            data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        is_file = isinstance(data, Path)
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(data.stat().st_size if is_file else len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; "
                         "style-src 'self' 'unsafe-inline'; "
                         "object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if is_file:
            with data.open("rb") as stream:
                shutil.copyfileobj(stream, self.wfile)
        else:
            self.wfile.write(data)

    def dispatch(self):
        host = self.headers.get("Host")
        port = self.server.server_port
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self.send_data({"error": "Local access only"}, code=403)
        runs = self.server.runs
        url = urlsplit(self.path)
        route = url.path.lstrip("/")
        query = parse_qs(url.query)
        key = query.get("id", [""])[0]
        if self.command == "POST":
            if (self.headers.get("Origin") != f"http://{host}" or
                    self.headers.get_content_type() != "application/json"):
                return self.send_data({"error": "Invalid origin or media type"}, code=403)
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8192:
                raise ValueError("无效的请求大小")
            params = json.loads(self.rfile.read(size))
            if route == "api/storage" and isinstance(params, dict):
                return self.send_data(runs.relocate(params.get("root")))
            if route == "api/folder":
                picker = subprocess.run(
                    [sys.executable, "-X", "utf8", "-m", "python_lbm.studio.choose_folder", str(runs.root)],
                    capture_output=True, timeout=180, encoding="utf8")
                if picker.returncode:
                    raise ValueError("无法打开目录选择器，请直接填写路径")
                return self.send_data(dict(folder=picker.stdout.strip()))
            if route == "api/start":
                return self.send_data(runs.launch(params))
            if route == "api/delete" and isinstance(params, dict):
                return self.send_data(runs.delete(key, params.get("confirm"), params.get("folder", "")))
            if route == "api/stop":
                return self.send_data(runs.stop(key))
        elif route in STATIC:
            name, mime = STATIC[route]
            extra = {"Content-Encoding": "gzip"} if name.endswith(".gz") else {}
            return self.send_data(ASSETS / name, mime, **extra)
        elif route == "api/instance":
            return self.send_data(dict(app="python-lbm.studio", root=str(runs.root),
                                       watch=str(runs.watch) if runs.watch else None))
        elif route == "api/init":
            return self.send_data(dict(defaults=DEFAULTS, limits=LIMITS, levels=LEVELS.astype(int).tolist(),
                                       lat=TARGET_LAT.tolist(), native=HAS_NATIVE, runs=runs.archive()))
        elif route == "api/runs":
            return self.send_data(runs.archive(sizes=query.get("sizes") == ["1"]))
        elif route == "api/storage":
            return self.send_data(runs.storage())
        elif route == "api/inspect":
            return self.send_data(runs.inspect_local(key))
        elif route == "api/status":
            return self.send_data(runs.status(key, full=query.get("full") == ["1"]))
        elif route == "api/times" and key != "WATCH":
            path, _ = runs.paths(key)
            data = preview.times(path, int(query.get("from", ["0"])[0]), wind=query.get("wind") == ["1"])
            return self.send_data(data, "application/octet-stream")
        elif route == "api/frame":
            path, folder = runs.paths(key)
            level, field = int(query["level"][0]), query["field"][0]
            if "live" in query and key != "WATCH":
                stream = runs.live
                block = stream.read(int(query["live"][0])) if stream and stream.run_id == key else None
                if block is None:
                    return self.send_data({"error": "此帧已移出实时缓存"}, code=410)
                data = preview.render(path, block, level, field)
            elif "wind" in query and key != "WATCH":
                if level != read_json(path / "settings.json").get("replay"):
                    raise ValueError("回放气压层不匹配")
                data = preview.wind_frame(path, int(query["wind"][0]), field)
            elif "sample" in query and key != "WATCH":
                data = preview.snapshot(path, int(query["sample"][0]), level, field)
            else:
                data = frame(folder, int(query["day"][0]), level, field)
            return self.send_data(data, "application/octet-stream")
        elif route == "api/netcdf" and runs.status(key, False)["nc"]:
            _, folder = runs.paths(key)
            return self.send_data(folder / "prediction.nc", "application/x-netcdf",
                                  **{"Content-Disposition": f'attachment; filename="lbm-{key}.nc"'})
        self.send_data({"error": "Not found"}, code=404)

    def do_GET(self):
        try:
            self.dispatch()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except (ValueError, KeyError, OSError, RuntimeError) as exc:
            self.send_data({"error": str(exc)}, code=400)
        except Exception as exc:
            self.send_data({"error": str(exc)}, code=500)

    do_POST = do_GET


def create_server(runs, port=8765):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.runs = runs
    return server
