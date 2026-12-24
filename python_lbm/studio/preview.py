"""High-frequency observation of the live solution, separate from daily history.

Full frames retain all 20 sigma levels. Compact replay stores only U, V and
height on one pressure level. Append timestamps after their blocks are readable.
"""
from __future__ import annotations

from collections import deque
from contextlib import ExitStack
from functools import lru_cache
import shutil
import struct
from threading import Lock, Thread, Timer

import numpy as np

from ..basic_selection import read_basic_fields
from ..dynamics import Dynamics, State
from ..pressure import LEVELS, Pressure

INDEX = struct.Struct("<IId")  # integration step, elapsed model seconds, max abs(u)
BLOCK = 81 * 64 * 128 * 4
MIB = 1024 ** 2
WIND_SCALE = struct.Struct("<fff")
WIND_BLOCK = WIND_SCALE.size + 3 * 64 * 128 * 2


def wind_level(cfg):
    # Full step archives already contain all wind levels.
    return cfg.get("replay", 0) if cfg["interval"] != 0 else 0


def estimate(cfg):
    """Reserve the nominal schedule. An adaptive run may have many more steps."""
    interval = cfg["interval"]
    frames = 0 if interval == 24 else cfg["days"] * (24 // interval if interval else 1440 // cfg["dt"])
    steps = cfg["days"] * (1440 // cfg["dt"]) if wind_level(cfg) else 0
    return science_budget(cfg) + frames * (BLOCK + INDEX.size) + steps * (WIND_BLOCK + INDEX.size)


def science_budget(cfg):
    return (cfg["days"] * 20 + 80) * MIB


class LiveBuffer:
    """One bounded, process-local stream. Only complete frames become visible."""
    def __init__(self, run_id, capacity=24):
        self.run_id = run_id
        self.frames = deque(maxlen=capacity)
        self.lock = Lock()
        self.closed = False

    def start(self, stream):
        Thread(target=self._drain, args=(stream,), daemon=True).start()

    def _drain(self, stream):
        try:
            with stream:
                while True:
                    header = stream.read(INDEX.size)
                    if len(header) != INDEX.size:
                        break
                    block = stream.read(BLOCK)
                    if len(block) != BLOCK:
                        break
                    step, seconds, peak = INDEX.unpack(header)
                    with self.lock:
                        self.frames.append((dict(step=step, seconds=seconds, peak=peak), block))
        finally:
            self.closed = True
            # Allow an open client to finish playing the tail of a fast run.
            expiry = Timer(12, self.clear)
            expiry.daemon = True
            expiry.start()

    def clear(self):
        with self.lock:
            self.frames.clear()

    def stamps(self):
        with self.lock:
            return [stamp for stamp, _ in self.frames]

    def read(self, step):
        with self.lock:
            return next((block for stamp, block in self.frames if stamp["step"] == step), None)


class Cadence:
    """Sample the first advanced step crossing each scheduled model time."""
    def __init__(self, hours):
        self.period = hours * 3600
        self.next = self.period

    def due(self, seconds, end):
        if self.period == 86400 or (seconds < self.next and seconds < end):
            return False
        if self.period:
            self.next = (seconds // self.period + 1) * self.period
        return True


class Preview(ExitStack):
    def __init__(self, path, cfg, stream=None):
        super().__init__()
        self.path = path
        self.archive = Cadence(cfg["interval"])
        self.display = Cadence(cfg["display"])
        self.stream = stream
        self.end = cfg["days"] * 86400
        self.reserve = science_budget(cfg)
        self.count = 0
        self.disabled = cfg["interval"] == 24
        self.level = wind_level(cfg)
        self.wind_count = 0

    def __enter__(self):
        try:
            if not self.disabled:
                self.data = self.enter_context((self.path / "preview.f32").open("xb"))
                self.index = self.enter_context((self.path / "preview.idx").open("xb"))
            if self.level:
                self.wind = self.enter_context((self.path / "replay.i16").open("xb"))
                self.wind_index = self.enter_context((self.path / "replay.idx").open("xb"))
        except BaseException:
            self.close()
            raise
        return self

    def _wind_frame(self, header, state):
        """One pressure level for visual playback only. Never modify the solver."""
        if self.wind_count % 32 == 0 and shutil.disk_usage(self.path).free < self.reserve + 32 * WIND_BLOCK:
            raise OSError("剩余磁盘空间已预留给日平均文件")
        convert = _pressure(self.path, self.level).convert
        # Scale height and each wind component independently. Their magnitudes
        # differ by orders of magnitude. -32768 is reserved for missing cells.
        height = _derived(self.path, state, "z")
        planes = np.stack([convert(x)[0] for x in (state.u, state.v, height)]).astype("f8")
        missing = (planes == -999) | ~np.isfinite(planes)
        planes[missing] = 0
        scales = np.max(np.abs(planes), axis=(1, 2)) / 32767
        scales[scales == 0] = 1.
        packed = np.rint(planes / scales[:, None, None]).astype("<i2")
        packed[missing] = -32768
        self.wind.write(WIND_SCALE.pack(*scales))
        self.wind.write(packed.data)
        self.wind.flush()
        self.wind_index.write(header)
        self.wind_index.flush()
        self.wind_count += 1

    def __call__(self, step, seconds, state):
        save = not self.disabled and self.archive.due(seconds, self.end)
        show = self.stream is not None and self.display.due(seconds, self.end)
        if not (save or show or self.level):
            return
        peak = float(np.max(np.abs(state.u)))
        if not np.isfinite(peak):
            return
        header = INDEX.pack(step, seconds, peak)
        if self.level:
            try:
                self._wind_frame(header, state)
            except (OSError, ValueError, OverflowError, FloatingPointError) as exc:
                self.level = 0
                print(f"停止轻量回放记录，继续积分 · {exc}", flush=True)
        if not (save or show):
            return
        planes = [np.ascontiguousarray(x, dtype="<f4") for x in state]
        if show:
            try:
                self.stream.write(header)
                for part in planes:
                    self.stream.write(part.data)
                self.stream.flush()
            except OSError:
                # The local monitor may have closed. Keep the computation alive.
                self.stream = None
        if not save:
            return
        try:
            if self.count % 16 == 0 and shutil.disk_usage(self.path).free < self.reserve + BLOCK * 16:
                raise OSError("剩余磁盘空间已预留给日平均文件")
            for part in planes:
                self.data.write(part.data)
            self.data.flush()
            if self.data.tell() != BLOCK * (self.count + 1):
                raise OSError("预览场维度不符")
            self.index.write(header)
            self.index.flush()
            self.count += 1
        except OSError as exc:
            self.disabled = True
            print(f"停止高频记录，继续逐日积分 · {exc}", flush=True)


def count(path, *, wind=False):
    try:
        return (path / ("replay.idx" if wind else "preview.idx")).stat().st_size // INDEX.size
    except FileNotFoundError:
        return 0


def times(path, start, *, wind=False):
    end = count(path, wind=wind)
    if start < 0 or start > end:
        raise ValueError("无效的预览索引")
    if end == start:
        return b""
    with (path / ("replay.idx" if wind else "preview.idx")).open("rb") as f:
        f.seek(start * INDEX.size)
        return f.read((end - start) * INDEX.size)


def wind_frame(path, index, key):
    if key not in ("speed", "u", "v", "z") or not 0 <= index < count(path, wind=True):
        raise ValueError("无效的轻量回放请求")
    with (path / "replay.i16").open("rb") as f:
        f.seek(index * WIND_BLOCK)
        data = f.read(WIND_BLOCK)
    if len(data) != WIND_BLOCK:
        raise ValueError("回放文件不完整")
    scales = np.array(WIND_SCALE.unpack_from(data), dtype="f4")[:, None, None]
    values = np.frombuffer(data, "<i2", offset=WIND_SCALE.size).reshape(3, 64, 128)
    u, v, z = np.where(values == -32768, np.nan, values.astype("f4") * scales)
    plane = np.hypot(u, v) if key == "speed" else {"u": u, "v": v, "z": z}[key]
    return np.stack([u, v, plane]).astype("<f4").tobytes()


@lru_cache(maxsize=4)
def _pressure(path, level):
    return Pressure(np.load(path / "integration/basic_pressure.npy", allow_pickle=False), [level])


@lru_cache(maxsize=1)
def _dynamics(path):
    return Dynamics(State.from_gtool(read_basic_fields(path / "basic.gt3")))


def _derived(path, state, key):
    dyn = _dynamics(path)
    if key == "z":
        basic = dyn.basic
        return dyn.profile.height(dyn.profile.virtual(basic.t, basic.q, state.t, state.q))
    if key == "w":
        # Omega from step() belongs to the pre-step state. Recompute it here
        # at the published post-step instant, only if this field is requested.
        return dyn.tendency(state)[1]
    vor, div = dyn.op.analyze_wind(state.u, state.v)
    return dyn.op.synthesis(dyn.op.laplacian(vor if key == "psi" else div, True))


def snapshot(path, index, level, key):
    if not 0 <= index < count(path):
        raise ValueError("无效的瞬时场请求")
    with (path / "preview.f32").open("rb") as f:
        f.seek(index * BLOCK)
        return render(path, f.read(BLOCK), level, key)


def render(path, data, level, key):
    if level not in LEVELS or key not in ("u", "v", "speed", "t", "p", "z", "w", "psi", "chi"):
        raise ValueError("无效的瞬时场请求")
    convert = _pressure(path, level).convert
    a = np.frombuffer(data, dtype="<f4").reshape(81, 64, 128)
    state = State(a[:20], a[20:40], a[40:60], a[60], a[61:])

    def plane(x):
        values = convert(x)[0]
        return np.where(values == -999, np.nan, values)

    u, v = plane(state.u), plane(state.v)
    if key == "speed":
        field = np.hypot(u, v)
    elif key in ("u", "v", "p"):
        field = {"u": u, "v": v, "p": state.p}[key]
    elif key == "t":
        field = plane(state.t)
    else:
        field = plane(_derived(path, State(*(x.astype("f8") for x in state)), key))
    return np.stack([u, v, field]).astype("<f4").tobytes()
