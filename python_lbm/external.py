"""gt2gr-style conversion of independently supplied Gtool history streams."""
import json
import os
import time
from pathlib import Path
import numpy as np
from .calendar import seconds,unpack
from .gtool import ITEMS, read
from .io import FIELDS, load_basic_pressure, write_records
from .pressure import (LEVELS, Pressure, _pressure_bcrit, _pressure_boundary,
                       normalize_coordinate_name)
from .manifest import write_text_exclusive


def export(folder, sources, *, opl=True, fact=None, filename="result.grd", basic_state=None,
           pressure_levels_hpa=None, pressure_interpolation=None,
           pressure_boundary=None, pressure_bcrit=None,
           pressure_coordinate_name=None, calendar=None, perpet=None,
           prefer_snapshot=False):
    """将外部 Gtool 历史流文件导出为经典 GRD 结果文件。

    Parameters
    ----------
    folder : str or pathlib.Path
        输出目录。
    sources : sequence of str or pathlib.Path
        外部 Gtool 历史流文件路径列表。
    opl : bool, default=True
        ``True`` 插值到气压层；``False`` 保留原生 σ 层。
    filename : str, default="result.grd"
        输出 GRD 文件名。
    basic_state : str or pathlib.Path, optional
        气压层插值所需的基本态文件路径。
    """
    from .calendar_policy import policy_from_integration
    policy = policy_from_integration({"calendar": calendar, "perpet": perpet})
    if pressure_interpolation is not None and pressure_interpolation not in ("linear", "spline"):
        raise ValueError("pressure interpolation must be 'linear' or 'spline'")
    boundary = _pressure_boundary(
        pressure_boundary if pressure_boundary is not None else "gt2gr")
    bcrit = _pressure_bcrit(
        pressure_bcrit if pressure_bcrit is not None else -1.0)
    if boundary != "spintp" and bcrit != -1.0:
        raise ValueError("pressure_bcrit requires pressure_boundary='spintp'")
    coordinate_name = (normalize_coordinate_name(pressure_coordinate_name)
                       if pressure_coordinate_name is not None else None)
    if not opl and (pressure_levels_hpa is not None or pressure_interpolation is not None
                    or pressure_boundary is not None or pressure_bcrit is not None
                    or coordinate_name is not None):
        raise ValueError("pressure options require opl=True")
    if pressure_interpolation is None:
        pressure_interpolation = "spline"
    if not sources or set(sources)-set(ITEMS):
        raise ValueError("sources must map output variable names to Gtool paths")
    if Path(filename).name!=filename:
        raise ValueError("filename must be local to the output directory")
    metadata_path = folder/(filename+".json")
    metadata_existed = metadata_path.exists()
    if metadata_existed:
        raise FileExistsError(f"output metadata already exists: {metadata_path}")
    destination = folder/filename
    if destination.exists():
        raise FileExistsError(f"output already exists: {destination}")
    layout = {k:FIELDS[k] for k in FIELDS if k in sources}
    scale = fact or {}
    levels = None
    output_counts = dict(layout)
    if set(scale)-set(FIELDS):
        raise ValueError("unknown output multiplier")
    if opl:
        levels = LEVELS if pressure_levels_hpa is None else pressure_levels_hpa
        ps = load_basic_pressure(folder, explicit_basic=basic_state,
                                 prefer_snapshot=prefer_snapshot)
        converter = Pressure(ps, levels, pressure_interpolation,
                             boundary, bcrit)
        output_counts = {name: len(converter.levels) if name != "p" else 1
                         for name in layout}
    streams = {k:iter(read(sources[k], policy)) for k in layout}
    dates = []
    sentinel = object()
    def chunks():
        while True:
            frames = {k:next(s,sentinel) for k,s in streams.items()}
            if all(v is sentinel for v in frames.values()):
                break
            if any(v is sentinel for v in frames.values()):
                raise ValueError("history streams have different record counts")
            when = next(iter(frames.values()))[1]
            if dates and when<=dates[-1]:
                raise ValueError("history time labels must strictly increase")
            dates.append(when)
            for k,(item,t,value) in frames.items():
                if item!=ITEMS[k] or t!=when or len(value)!=layout[k]:
                    raise ValueError(f"Gtool item, time or levels differ for {k} at {when}")
                if opl and k!="p":
                    value = converter.convert(value)
                if scale.get(k,1)!=1:
                    value = np.where(value==-999,-999,value*scale[k])
                for plane in value:
                    yield plane.astype(">f4").tobytes()
        if not dates:
            raise ValueError("history files are empty")
    folder.mkdir(parents=True,exist_ok=True)
    temporary = folder / f".{filename}.{os.getpid()}.{time.time_ns()}"
    try:
        write_records(temporary,chunks())
        metadata = dict(layout=output_counts,origin=unpack(dates[0]),
                        relative_days=[seconds(dates[0],x)/86400 for x in dates])
        if levels is not None:
            metadata["pressure_levels_hpa"] = [float(value) for value in converter.levels]
            metadata["pressure_interpolation"] = pressure_interpolation
            if converter.boundary != "gt2gr":
                metadata["pressure_boundary"] = converter.boundary
                metadata["pressure_bcrit"] = converter.bcrit
            if coordinate_name is not None:
                metadata["pressure_coordinate_name"] = coordinate_name
        # Validate/publish the sidecar before the GRD and roll back a failed
        # attempt, so a metadata error cannot leave an orphan GRD that blocks
        # a direct retry with FileExistsError.
        write_text_exclusive(metadata_path, json.dumps(metadata))
        os.link(temporary,destination)
    except BaseException:
        if not metadata_existed and metadata_path.exists():
            metadata_path.unlink(missing_ok=True)
        raise
    finally:
        temporary.unlink(missing_ok=True)
    return len(dates)
