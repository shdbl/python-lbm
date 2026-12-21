"""Gtool3 grid records for CLASSIC basic states, history and restart."""
import math
from .calendar import date, stamp, parse_stamp, seconds, unpack
from .io import BASIC_ORDER, _basic_header, _gtool_header, records, write_records
import struct
import numpy as np

ITEMS = dict(psi="PSI",chi="CHI",u="U",v="V",w="OMGF",t="T",z="Z",p="PS")
UNITS = dict(psi="m**2/s",chi="m**2/s",u="m/s",v="m/s",w="hPa/s",t="K",z="m",p="hPa",q="kg/kg")
KNOWN_ITEM_UNITS = {
    "PSI": "m**2/s", "CHI": "m**2/s", "U": "m/s", "V": "m/s",
    "OMGF": "hPa/s", "T": "K", "Z": "m", "PS": "hPa", "Q": "kg/kg",
    "GAU": "m/s", "GAV": "m/s", "GAT": "K", "GAPS": "hPa", "GAQ": "kg/kg",
    "GBU": "m/s", "GBV": "m/s", "GBT": "K", "GBPS": "hPa", "GBQ": "kg/kg",
}


def _nint(value):
    """Fortran NINT: round to nearest, ties away from zero."""
    negative = value < 0
    magnitude = -value if negative else value
    lower = math.floor(magnitude)
    fraction = magnitude - lower
    if fraction > 0.5:
        rounded = lower + 1
    elif fraction < 0.5:
        rounded = lower
    else:
        rounded = lower + 1
    return -rounded if negative else rounded


def _absolute_model_hours(when):
    """Match GTZZWT HEAD(25): absolute model hours, not relative to origin."""
    policy = getattr(when, "policy", None)
    if policy is not None:
        if hasattr(when, "_seconds"):
            absolute = when._seconds()
        else:
            absolute = policy.seconds_from_date(unpack(when))
    else:
        absolute = seconds(date([0, 1, 1, 0, 0, 0]), when)
    return _nint(absolute / 3600)


def _record_pairs(path):
    """Yield ``(record_number, header, payload)`` pairs with a complete structure."""
    stream = iter(records(path))
    index = 0
    while True:
        try:
            header = next(stream)
        except StopIteration:
            return
        index += 1
        if len(header) != 1024:
            raise ValueError(
                f"invalid Gtool header length in {path} (record {index}): "
                f"expected 1024 bytes, got {len(header)}")
        try:
            header.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ValueError(
                f"invalid Gtool header text in {path} (record {index}): "
                f"{exc}") from exc
        try:
            payload = next(stream)
        except StopIteration:
            raise ValueError(
                f"missing Gtool data record after header {index} in {path}") from None
        yield index, header, payload


def _record_layout(meta, path, label):
    """Validate the grid/precision declaration and return (shape, dtype, itemsize)."""
    precision = meta[37]
    if precision not in ("UR4", "UR8"):
        raise ValueError(
            f"unsupported Gtool precision {precision!r} in {path} ({label})")
    xname, xdim = meta[28], meta[30]
    yname, ydim = meta[31], meta[33]
    zname, zdim = meta[34], meta[36]
    if xname == "":
        if xdim != "1" or not meta[3].startswith("LON="):
            raise ValueError(
                f"unsupported Gtool x axis {xname!r}/{xdim!r} in {path} ({label})")
        xsize = 1
    elif xname == "GLON128" and xdim == "128":
        xsize = 128
    else:
        raise ValueError(
            f"unsupported Gtool x axis {xname!r}/{xdim!r} in {path} ({label})")
    if yname == "":
        if ydim != "1" or not meta[4].startswith("LAT="):
            raise ValueError(
                f"unsupported Gtool y axis {yname!r}/{ydim!r} in {path} ({label})")
        ysize = 1
    elif yname == "GGLA64" and ydim == "64":
        ysize = 64
    else:
        raise ValueError(
            f"unsupported Gtool y axis {yname!r}/{ydim!r} in {path} ({label})")
    if zname == "":
        if zdim != "1" or not meta[5].startswith("LEV="):
            raise ValueError(
                f"unsupported Gtool z axis {zname!r}/{zdim!r} in {path} ({label})")
        zsize = 1
    elif zname == "CSIG20":
        if zdim != "20":
            raise ValueError(
                f"unsupported Gtool z axis {zname!r}/{zdim!r} in {path} ({label})")
        zsize = 20
    elif zname == "SFC1":
        if zdim != "1":
            raise ValueError(
                f"unsupported Gtool z axis {zname!r}/{zdim!r} in {path} ({label})")
        zsize = 1
    elif len(zname) == 6 and zname.startswith("DIUR") and zname[4:].isdigit():
        zsize = int(zname[4:])
        if zsize <= 0 or zdim != str(zsize):
            raise ValueError(
                f"unsupported Gtool z axis {zname!r}/{zdim!r} in {path} ({label})")
    else:
        raise ValueError(
            f"unsupported Gtool z axis {zname!r}/{zdim!r} in {path} ({label})")
    shape = (zsize, ysize, xsize)
    dtype = ">f8" if precision == "UR8" else ">f4"
    return shape, dtype, np.dtype(dtype).itemsize


def read(path, policy=None):
    """Read Gtool3 records, validating known items, units, axes and payload sizes."""
    for index, header, raw in _record_pairs(path):
        label = f"record {index}"
        meta = _gtool_header(header, path)
        item, unit = meta[2], meta[15]
        if item not in KNOWN_ITEM_UNITS:
            raise ValueError(
                f"unsupported Gtool item {item!r} in {path} ({label})")
        expected_unit = KNOWN_ITEM_UNITS[item]
        if unit != expected_unit:
            raise ValueError(
                f"unexpected Gtool unit {unit!r} for item {item!r} in {path} "
                f"({label}); expected {expected_unit!r}")
        shape, dtype, itemsize = _record_layout(meta, path, label)
        expected = shape[0] * shape[1] * shape[2] * itemsize
        if len(raw) != expected:
            raise ValueError(
                f"invalid Gtool payload size for item {item!r} in {path} ({label}): "
                f"expected {expected} bytes, got {len(raw)}")
        value = np.frombuffer(raw, dtype).reshape(shape)
        yield item, parse_stamp(meta[26], policy), value


def _basic_time_key(when):
    """Return a hashable canonical identity for a parsed basic timestamp.

    Calendar-policy dates are identified by their policy object (a frozen
    dataclass with value equality) plus the six integer fields; other calendar
    objects use their concrete type/calendar name plus the six fields instead
    of relying on ``repr``.
    """
    values = tuple(unpack(when))
    policy = getattr(when, "policy", None)
    if policy is not None:
        return ("calendar", policy, values)
    return ("gregorian", type(when).__name__,
            getattr(when, "calendar", None), values)


def iter_basic(path, policy=None):
    """Yield strict basic-state records in complete canonical time blocks.

    Each time block must contain exactly one GAU/GAV/GAT/GAPS/GAQ in that
    canonical order, with one timestamp and distinct timestamps between blocks.
    Blocks may appear in any temporal order, but records from different times
    may not be interleaved.
    """
    block = []
    block_start = 1
    seen = {}
    any_record = False
    for index, header, raw in _record_pairs(path):
        any_record = True
        if not block:
            block_start = index
        position = len(block)
        expected_item = BASIC_ORDER[position]
        label = f"record {index}"
        meta, item, shape, dtype = _basic_header(header, path, label)
        when = parse_stamp(meta[26], policy)
        if item != expected_item:
            raise ValueError(
                f"invalid Gtool basic record order in {path} (record {index}, "
                f"time {when!r}, block starting at record {block_start}): "
                f"expected item {expected_item!r}, got {item!r}; required order "
                f"{'/'.join(BASIC_ORDER)}")
        if block and when != block[0][1]:
            raise ValueError(
                f"inconsistent Gtool basic time block in {path} (record {index}, "
                f"time {when!r}, block starting at record {block_start}): "
                f"expected time {block[0][1]!r} for item {item!r}")
        expected = shape[0] * shape[1] * shape[2] * 4
        if len(raw) != expected:
            raise ValueError(
                f"invalid Gtool payload size for item {item!r} in {path} ({label}): "
                f"expected {expected} bytes, got {len(raw)}")
        block.append((item, when, np.frombuffer(raw, dtype).reshape(shape), index))
        if len(block) == len(BASIC_ORDER):
            first_when = block[0][1]
            key = _basic_time_key(first_when)
            if key in seen:
                raise ValueError(
                    f"duplicate Gtool basic time {first_when!r} in {path}: "
                    f"block starting at record {block_start} repeats block "
                    f"starting at record {seen[key]}; expected exactly one "
                    f"block of {'/'.join(BASIC_ORDER)} per time, got an extra "
                    f"duplicate block")
            seen[key] = block_start
            for item, when, value, _index in block:
                yield item, when, value
            block = []
    if block:
        missing = "/".join(BASIC_ORDER[len(block):])
        items = ",".join(entry[0] for entry in block)
        last_record = block[-1][3]
        raise ValueError(
            f"incomplete Gtool basic time block in {path}: block starting at "
            f"record {block_start} through record {last_record} (time "
            f"{block[0][1]!r}) has items {items} and is missing {missing}; "
            f"expected {'/'.join(BASIC_ORDER)}")
    if not any_record:
        raise ValueError(
            f"empty Gtool basic file {path}: expected complete five-item "
            f"basic blocks ({'/'.join(BASIC_ORDER)})")


def read_terrain(path):
    """Read one strict T42 64x128 UR4 GRZ terrain record (metres)."""
    chunks = list(records(path))
    if len(chunks) != 2:
        raise ValueError(
            f"expected one Gtool terrain header/data pair in {path}, "
            f"got {len(chunks)} records")
    header, data = chunks
    meta = _gtool_header(header, path)
    item, unit = meta[2], meta[15]
    if item != "GRZ":
        raise ValueError(
            f"unexpected Gtool terrain item {item!r} in {path}; expected 'GRZ'")
    if unit != "m":
        raise ValueError(
            f"unexpected Gtool terrain unit {unit!r} in {path}; expected 'm'")
    if (meta[28], meta[29], meta[30]) != ("GLON128", "1", "128"):
        raise ValueError(
            f"bad Gtool terrain x axis in {path}: "
            f"expected GLON128/128, got {meta[28]!r}/{meta[30]!r}")
    if (meta[31], meta[32], meta[33]) != ("GGLA64", "1", "64"):
        raise ValueError(
            f"bad Gtool terrain y axis in {path}: "
            f"expected GGLA64/64, got {meta[31]!r}/{meta[33]!r}")
    if (meta[34], meta[35], meta[36]) != ("SFC1", "1", "1"):
        raise ValueError(
            f"bad Gtool terrain z axis in {path}: "
            f"expected SFC1/1, got {meta[34]!r}/{meta[36]!r}")
    if meta[37] != "UR4":
        raise ValueError(
            f"bad Gtool terrain precision in {path}: expected UR4, got {meta[37]!r}")
    expected = 64 * 128 * 4
    if len(data) != expected:
        raise ValueError(
            f"bad Gtool terrain payload size in {path}: "
            f"expected {expected} bytes, got {len(data)}")
    return np.frombuffer(data, ">f4").reshape(64, 128)


def record(item,unit,grid,when,origin,begin=None,end=None,duration=0.,precision=4,
           axes=None, z_axis=None):
    """Write one unformatted Gtool3 record.

    ``axes`` is an optional sequence of three ``(name, label, size)`` tuples
    (X, Y, Z) used for selected/averaged history fields (HISIZE/GTZZWT).
    ``name`` is the axis code for an unselected axis and ``label`` is the
    HISIZE ``=AV`` / ``=<coordinate>`` label for a reduced axis.  Omitting
    ``axes`` keeps the original fixed 128x64 grid and byte layout unchanged.
    ``z_axis`` overrides only the vertical axis name on the full-axis path
    (used for DIURNN labels); selected fields pass the replacement in
    ``axes`` instead.
    """
    header = [""]*64
    if axes is None:
        grid = np.asarray(grid).reshape(-1,64,128)
        levels = len(grid)
        header[0:3] = ["9010","python-lbm",item]
        header[12:16] = ["1",item,"",unit]
        # igtio.F:343-369 GTZZWT: HEAD(25) is absolute model hours (NINT),
        # HEAD(26) is HOUR, HEAD(28) is accumulated duration in whole hours.
        header[24:28] = [_absolute_model_hours(when), "HOUR", stamp(when),
                         _nint(duration / 3600)]
        z_label = z_axis if z_axis is not None else (
            "CSIG20" if levels==20 else "SFC1")
        header[28:39] = ["GLON128",1,128,"GGLA64",1,64,
                         z_label,1,levels,f"UR{precision}",-999]
        header[47:49] = [stamp(begin or when),stamp(end or when)]
        header[63] = grid.size
        return [b"".join(f"{v!s:>16}".encode("ascii") for v in header),
                grid.astype(f">f{precision}").tobytes()]
    if len(axes) != 3:
        raise ValueError("axes must be three (name, label, size) tuples")
    xname, xlabel, xsize = axes[0]
    yname, ylabel, ysize = axes[1]
    zname, zlabel, zsize = axes[2]
    xsize, ysize, zsize = int(xsize), int(ysize), int(zsize)
    grid = np.asarray(grid)
    if grid.size != xsize*ysize*zsize:
        raise ValueError("axes sizes do not match the grid size")
    grid = grid.reshape(zsize, ysize, xsize)
    header[0:3] = ["9010","python-lbm",item]
    header[12:16] = ["1",item,"",unit]
    header[24:28] = [_absolute_model_hours(when), "HOUR", stamp(when),
                     _nint(duration / 3600)]
    header[28:39] = [xname or "",1,xsize,yname or "",1,ysize,
                     zname or "",1,zsize,f"UR{precision}",-999]
    # GTZZWT puts reduced-axis labels in HEAD(4..6)/HEAD(17..19), padded
    # left-justified as Fortran character*16 values.
    if xlabel:
        header[3] = ("LON"+xlabel)[:16].ljust(16)
        header[16] = header[3]
    if ylabel:
        header[4] = ("LAT"+ylabel)[:16].ljust(16)
        header[17] = header[4]
    if zlabel:
        header[5] = ("LEV"+zlabel)[:16].ljust(16)
        header[18] = header[5]
    header[47:49] = [stamp(begin or when),stamp(end or when)]
    header[63] = grid.size
    return [b"".join(f"{v!s:>16}".encode("ascii") for v in header),
            grid.astype(f">f{precision}").tobytes()]


def write_checkpoint(path, a, b, when, origin, *, overwrite=False):
    payload = []
    for slot,state in (("A",a),("B",b)):
        for key,value in zip(("U","V","T","PS","Q"),state):
            payload.extend(record("G"+slot+key,UNITS["p" if key=="PS" else key.lower()],
                                  value,when,origin,precision=8))
    if overwrite and path.exists():
        temporary = path.with_name(path.name+".next")
        write_records(temporary,payload)
        temporary.replace(path)
    elif not overwrite and path.exists():
        with path.open("ab") as stream:
            for chunk in payload:
                marker = struct.pack(">I",len(chunk))
                stream.write(marker+chunk+marker)
    else:
        write_records(path,payload)
