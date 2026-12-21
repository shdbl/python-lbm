"""Big-endian Fortran sequential files. Preserve native record and latitude order."""
from pathlib import Path
import json
import os
import struct
import time
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
FIELDS = dict.fromkeys("psi chi u v w t z".split(), 20)
FIELDS["p"] = 1
BASIC_LAYOUT = {
    "GAU": ("m/s", 20, "CSIG20"),
    "GAV": ("m/s", 20, "CSIG20"),
    "GAT": ("K", 20, "CSIG20"),
    "GAPS": ("hPa", 1, "SFC1"),
    "GAQ": ("kg/kg", 20, "CSIG20"),
}
BASIC_ORDER = tuple(BASIC_LAYOUT)


def _gtool_header(header, path):
    """Decode one 1024-byte Gtool header into its 64 fixed-width fields."""
    if len(header) != 1024:
        raise ValueError(
            f"invalid Gtool header length in {path}: expected 1024 bytes, got {len(header)}")
    try:
        return [header[offset:offset + 16].decode("ascii").strip()
                for offset in range(0, 1024, 16)]
    except UnicodeDecodeError as exc:
        raise ValueError(f"invalid Gtool header text in {path}: {exc}") from exc


def _basic_header(header, path, label=""):
    """Validate one strict basic-state Gtool header and return its layout."""
    where = f"{label} in {path}" if label else str(path)
    meta = _gtool_header(header, path)
    item = meta[2]
    if item not in BASIC_LAYOUT:
        raise ValueError(
            f"bad Gtool header for {where}: expected basic item "
            f"{'/'.join(BASIC_ORDER)}, got {item!r}; time {meta[26]!r}")
    unit, levels, zname = BASIC_LAYOUT[item]
    if meta[15] != unit:
        raise ValueError(
            f"bad Gtool header for {item} ({where}): expected unit {unit!r}, "
            f"got {meta[15]!r}")
    if (meta[28], meta[29], meta[30]) != ("GLON128", "1", "128"):
        raise ValueError(
            f"bad Gtool header for {item} ({where}): expected x axis "
            f"GLON128/128, got {meta[28]!r}/{meta[30]!r}")
    if (meta[31], meta[32], meta[33]) != ("GGLA64", "1", "64"):
        raise ValueError(
            f"bad Gtool header for {item} ({where}): expected y axis "
            f"GGLA64/64, got {meta[31]!r}/{meta[33]!r}")
    if (meta[34], meta[35], meta[36]) != (zname, "1", str(levels)):
        raise ValueError(
            f"bad Gtool header for {item} ({where}): expected z axis "
            f"{zname}/{levels}, got {meta[34]!r}/{meta[36]!r}")
    if meta[37] != "UR4":
        raise ValueError(
            f"bad Gtool header for {item} ({where}): expected precision UR4, "
            f"got {meta[37]!r}")
    return meta, item, (levels, 64, 128), ">f4"


def records(path):
    with Path(path).open("rb") as stream:
        while marker := stream.read(4):
            if len(marker) != 4:
                raise ValueError("short record marker")
            size = struct.unpack(">I", marker)[0]
            if not 0 < size <= 2**24:
                raise ValueError(f"unexpected size {size}, check byte order")
            payload = stream.read(size)
            if len(payload) != size or stream.read(4) != marker:
                raise ValueError("truncated or mismatched record")
            yield payload


def write_records(path, chunks):
    path = Path(path)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    try:
        with temporary.open("xb") as stream:
            for chunk in chunks:
                marker = struct.pack(">I", len(chunk))
                stream.write(marker)
                stream.write(chunk)
                stream.write(marker)
            stream.flush()
            os.fsync(stream.fileno())
        # Exclusive publish prevents a shortened/replaced output from overwriting.
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def pressure_source(folder, *, explicit_basic=None, prefer_snapshot=False):
    """Select the pressure input shared by planning and postprocessing."""
    saved = Path(folder) / "basic_pressure.npy"
    if explicit_basic is not None and not (prefer_snapshot and saved.exists()):
        return "basic_state", Path(explicit_basic)
    if saved.exists():
        return "basic_pressure", saved
    return "basic_state_default", ROOT / "input/ncepwin.t42l20"


def load_basic_pressure(folder, *, explicit_basic=None, prefer_snapshot=False):
    role, path = pressure_source(folder, explicit_basic=explicit_basic,
                                 prefer_snapshot=prefer_snapshot)
    if role == "basic_pressure":
        return np.load(path, allow_pickle=False)
    from .basic_selection import read_basic_fields
    return read_basic_fields(path)["GAPS"]


def basic(path=ROOT / "input/ncepwin.t42l20"):
    chunks = list(records(path))
    if len(chunks) != 10:
        raise ValueError(
            f"expected five header/data pairs in {path}, got {len(chunks)} records")
    fields = {}
    stamp = None
    for i, name in enumerate(BASIC_ORDER):
        header, data = chunks[2*i:2*i+2]
        meta, item, shape, dtype = _basic_header(header, path, f"record {2*i + 1}")
        if item != name:
            raise ValueError(
                f"bad Gtool header in {path}: expected item {name!r}, got {item!r}")
        if stamp is None:
            stamp = meta[26]
        elif meta[26] != stamp:
            raise ValueError(
                f"inconsistent Gtool basic time in {path}: item {name!r} "
                f"(record {2*i + 1}) has time {meta[26]!r}, expected {stamp!r} "
                f"from record 1")
        expected = shape[0] * shape[1] * shape[2] * 4
        if len(data) != expected:
            raise ValueError(
                f"bad Gtool payload for {name} in {path}: expected {expected} bytes, "
                f"got {len(data)}")
        fields[name] = np.frombuffer(data, dtype).reshape(shape)
    return fields


def pattern(path):
    """One-record 64x128 big-endian float64 horizontal pattern (north to south)."""
    chunks = list(records(path))
    if len(chunks) != 1 or len(chunks[0]) != 64*128*8:
        raise ValueError("expected one 64x128 float64 pattern record")
    return np.frombuffer(chunks[0], ">f8").reshape(64, 128)


def grids(path, layout, days):
    dtype = np.dtype([("start", ">u4"), ("data", ">f4", (64, 128)), ("end", ">u4")])
    count = days * sum(layout.values())
    if Path(path).stat().st_size != count * dtype.itemsize:
        raise ValueError("invalid grid record length or count")
    raw = np.memmap(path, dtype=dtype, mode="r", shape=(days, sum(layout.values())))
    if raw.nbytes != Path(path).stat().st_size or any(
            np.any(raw[k] != 32768) for k in ("start", "end")):
        raise ValueError("invalid grid record length or count")
    offset = 0
    out = {}
    for key, levels in layout.items():
        out[key] = raw["data"][:, offset:offset+levels]
        offset += levels
    return out


def forcing(path=ROOT / "input/f.t42.grd", case=1):
    count, remainder = divmod(Path(path).stat().st_size, 61*(32768+8))
    if remainder or not 1<=case<=count:
        raise ValueError(f"invalid CLASSIC forcing record count or case {case}")
    return {k: v[case-1] for k, v in grids(path, dict(v=20, d=20, t=20, p=1), count).items()}


def _validated_layout(layout, source):
    """Validate an output layout mapping without trusting sidecar metadata."""
    if not isinstance(layout, dict) or not layout:
        raise ValueError(f"invalid output metadata layout: {source}")
    clean = {}
    for name, count in layout.items():
        if (not isinstance(name, str) or name not in FIELDS
                or isinstance(count, bool) or not isinstance(count, int)
                or count <= 0):
            raise ValueError(f"invalid output metadata layout: {source}")
        clean[name] = count
    return clean


def read_metadata(path):
    """Read and structurally validate a GRD sidecar; reject corrupt metadata."""
    path = Path(path)
    try:
        metadata = json.loads(path.read_text(encoding="utf8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid output metadata: {path}: {exc}") from exc
    if not isinstance(metadata, dict):
        raise ValueError(f"invalid output metadata: {path}: expected a JSON object")
    layout = _validated_layout(metadata.get("layout"), path)
    if "relative_days" in metadata:
        relative = metadata["relative_days"]
        if (not isinstance(relative, list) or not relative
                or any(isinstance(value, bool)
                       or not isinstance(value, (int, float))
                       or not np.isfinite(value) for value in relative)):
            raise ValueError(f"invalid output metadata relative_days: {path}")
    if "days" in metadata:
        recorded_days = metadata["days"]
        if (isinstance(recorded_days, bool) or not isinstance(recorded_days, int)
                or recorded_days <= 0):
            raise ValueError(f"invalid output metadata days: {path}")
    if ("relative_days" in metadata and "days" in metadata
            and len(metadata["relative_days"]) != metadata["days"]):
        raise ValueError(f"output metadata days do not match relative_days: {path}")
    if "origin" in metadata:
        origin = metadata["origin"]
        if (not isinstance(origin, list) or len(origin) != 6
                or any(isinstance(value, bool) or not isinstance(value, int)
                       for value in origin)):
            raise ValueError(f"invalid output metadata origin: {path}")
    metadata = dict(metadata)
    metadata["layout"] = layout
    return metadata


def result(path=ROOT / "output/result.grd", days=None, layout=None):
    """Read a GRD; an explicit layout bypasses a missing/stale sidecar safely."""
    path = Path(path)
    metadata_path = path.with_name(path.name + ".json")
    metadata = None
    if layout is not None:
        layout = _validated_layout(layout, "explicit result layout")
        if days is None:
            record_size = 8 + 64*128*4
            planes = sum(layout.values())
            size = path.stat().st_size
            if size <= 0 or size % (record_size*planes):
                raise ValueError("invalid grid record length or count")
            days = size // (record_size*planes)
    elif metadata_path.exists():
        metadata = read_metadata(metadata_path)
        layout = metadata["layout"]
        if days is None:
            if "relative_days" in metadata:
                days = len(metadata["relative_days"])
            elif "days" in metadata:
                days = metadata["days"]
            else:
                days = 30
        else:
            if ("relative_days" in metadata
                    and len(metadata["relative_days"]) != days):
                raise ValueError(
                    f"output metadata relative_days count differs from requested days: "
                    f"{metadata_path}")
            if "days" in metadata and metadata["days"] != days:
                raise ValueError(
                    f"output metadata days differ from requested days: {metadata_path}")
    else:
        layout = dict(FIELDS)
        if days is None:
            days = 30
    if isinstance(days, bool) or not isinstance(days, int) or days <= 0:
        raise ValueError("days must be a positive integer")
    try:
        return grids(path, layout, days)
    except ValueError as exc:
        if metadata is not None:
            raise ValueError(
                f"output metadata layout does not match GRD file {path}: {exc}") from exc
        raise


def write_grids(path, fields, layout, days):
    for key, levels in layout.items():
        if fields[key].shape != (days, levels, 64, 128):
            raise ValueError(key)
    write_records(path, (plane.astype(">f4", copy=False).tobytes()
                         for day in range(days) for key in layout
                         for plane in fields[key][day]))
