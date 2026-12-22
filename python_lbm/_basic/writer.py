"""Writer helpers for basic-state I/O."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from .. import __version__
from ..calendar import date
from dataclasses import field
import hashlib
import numpy as np
import os
import re
from ..gtool import record
from ..manifest import sha256_file
import struct
import tempfile
from ..manifest import utc_now
from .common import (BasicState, BasicStateError, CANONICAL_UNITS, FIELD_ORDER, GTOOL_ORDER, _DIMS, _GTOOL_TO_FIELD, _LAT_SIZE, _LEVELS, _LON_SIZE, _SIGMA, _as_text, _fail, _input_record, _json_dumps_strict, _json_safe, _model_time_text, _parse_model_time, _user_metadata)
from .provenance import (_normalized_sha256, _sidecar_default_path)
from .read_api import (_READ_OPTIONS, _WRITE_OPTIONS, _check_options, _read_options, _source_from_path_or_memory)


def _destination_checks(destination, sidecar_path=None, *, source_path=None,
                        overwrite=False):
    dest = Path(destination)
    if isinstance(destination, str) and re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://",
                                                   destination):
        _fail("E_IO", "output cannot be a URL; only local files are supported",
              path=str(destination))
    if source_path is not None:
        try:
            src = Path(source_path).resolve()
            dst = dest.resolve()
            if src == dst:
                _fail("E_IO", "input and output paths must differ", path=str(dest))
            if sidecar_path is not None and src == Path(sidecar_path).resolve():
                _fail("E_IO", "input and sidecar paths must differ", path=str(dest))
        except OSError:
            pass
    if dest.exists() or os.path.lexists(dest):
        _fail("E_OUTPUT_EXISTS",
              f"output already exists: {dest}; overwrite/force and automatic "
              "rename are not supported", path=str(dest))
    if overwrite:
        _fail("E_USAGE", "overwrite/force is not supported; destination must "
              "not exist", path=str(dest))
    parent = dest.parent if str(dest.parent) else Path(".")
    if not parent.exists() or not parent.is_dir():
        _fail("E_IO", f"output parent directory does not exist: {parent}; it is "
              "not created automatically", path=str(dest))
    if dest.is_dir():
        _fail("E_IO", f"output path is a directory: {dest}", path=str(dest))
    if sidecar_path is not None:
        sc = Path(sidecar_path)
        if sc.exists() or os.path.lexists(sc):
            _fail("E_OUTPUT_EXISTS",
                  f"sidecar output already exists: {sc}; overwrite/force and "
                  "automatic rename are not supported", path=str(sc))
        if not sc.parent.exists() or not sc.parent.is_dir():
            _fail("E_IO", f"sidecar parent directory does not exist: {sc.parent}",
                  path=str(sc))
        if sc.resolve() == dest.resolve():
            _fail("E_IO", "output and sidecar paths must differ", path=str(dest))
        if sc == dest:
            _fail("E_IO", "output and sidecar paths must differ", path=str(dest))
    return dest


def _fsync_path(path):
    try:
        with open(path, "rb") as stream:
            os.fsync(stream.fileno())
    except OSError:
        pass


def _write_temp_file(parent, prefix, data):
    fd, name = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=str(parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise
    return Path(name)


def _atomic_place_pair(temp_out, dest_out, temp_sidecar, dest_sidecar):
    dest_out = Path(dest_out)
    linked = []
    try:
        try:
            os.link(temp_out, dest_out)
        except FileExistsError:
            _fail("E_OUTPUT_EXISTS", f"output already exists: {dest_out}",
                  path=str(dest_out))
        except OSError as exc:
            _fail("E_IO", f"cannot place output {dest_out}: {exc}",
                  path=str(dest_out))
        linked.append(dest_out)
        if temp_sidecar is not None and dest_sidecar is not None:
            try:
                os.link(temp_sidecar, Path(dest_sidecar))
            except FileExistsError:
                _fail("E_OUTPUT_EXISTS", f"sidecar output already exists: "
                      f"{dest_sidecar}", path=str(dest_sidecar))
            except OSError as exc:
                _fail("E_IO", f"cannot place sidecar {dest_sidecar}: {exc}",
                      path=str(dest_sidecar))
            linked.append(Path(dest_sidecar))
        for path in linked:
            _fsync_path(path)
    except BaseException:
        for path in linked:
            try:
                os.unlink(path)
            except OSError:
                pass
        raise
    finally:
        for temp in (temp_out, temp_sidecar):
            if temp is not None:
                try:
                    os.unlink(temp)
                except OSError:
                    pass


def _cast_fields(state, path):
    cast_fields = {}
    cast_records = {}
    max_roundoff = 0.0
    for name in FIELD_ORDER:
        array = np.asarray(state.fields[name])
        normalized = np.ascontiguousarray(array, dtype="<f4")
        if not np.isfinite(normalized).all():
            _fail("E_NONFINITE", f"{path}: field {name} is not finite after "
                  "float32 normalization", field_name=name)
        roundoff = (float(np.max(np.abs(array.astype(np.float64)
                                      - normalized.astype(np.float64))))
                    if array.dtype == np.float64 else 0.0)
        cast_fields[name] = np.ascontiguousarray(normalized, dtype=np.float32)
        cast_records[name] = {
            "source_dtype": str(array.dtype), "output_dtype": "float32",
            "roundoff_max_abs": roundoff,
        }
        max_roundoff = max(max_roundoff, roundoff)
    return cast_fields, cast_records, max_roundoff


def _source_info(state, source_path):
    provenance = state.provenance if isinstance(state.provenance, Mapping) else {}
    source = provenance.get("source")
    if not isinstance(source, Mapping):
        source = {"kind": "memory", "path": None}
    source = dict(source)
    inputs = [dict(item) for item in (provenance.get("inputs") or [])
              if isinstance(item, Mapping)]
    if source_path is not None:
        kind = source.get("kind") or "file"
        record = _input_record(source_path, kind)
        if not any(item.get("path") == record["path"]
                   and item.get("sha256") == record["sha256"] for item in inputs):
            inputs.append(record)
    return source, inputs


def _write_metadata(state, write_opts, path_label):
    calendar = write_opts.get("calendar")
    perpet = write_opts.get("perpet")
    if calendar is None:
        calendar = (state.provenance or {}).get("calendar")
    if perpet is None:
        perpet = (state.provenance or {}).get("perpet")
    if calendar is not None and not isinstance(calendar, str):
        calendar = _as_text(calendar)
    if perpet is not None and not isinstance(perpet, str):
        perpet = _as_text(perpet)
    if calendar is not None and not isinstance(calendar, str):
        _fail("E_MODEL_TIME", f"{path_label}: calendar metadata must be a string",
              field_name="calendar")
    if perpet is not None and not isinstance(perpet, str):
        _fail("E_MODEL_TIME", f"{path_label}: perpet metadata must be a string",
              field_name="perpet")
    user_metadata = write_opts.get("metadata")
    if user_metadata is None:
        user_metadata = (state.provenance or {}).get("user_metadata", {})
    user_metadata = _user_metadata(user_metadata)
    model_time = write_opts.get("model_time")
    if model_time is None:
        model_time = state.model_time
    if model_time is not None:
        model_time = _parse_model_time(model_time, path_label)
    return calendar, perpet, user_metadata, model_time


def _build_sidecar(state, cast_fields, cast_records, max_roundoff,
                   normalized_sha, destination, output_sha, output_size,
                   output_format, write_opts, model_time, inputs, source,
                   user_metadata, calendar, perpet, warnings):
    fields = {}
    conversions = {}
    for name in FIELD_ORDER:
        info = (state.provenance or {}).get("fields", {}).get(name, {}) \
            if isinstance(state.provenance, Mapping) else {}
        conversion = info.get("conversion") if isinstance(info, Mapping) else None
        if not isinstance(conversion, Mapping):
            conversion = {
                "mode": "none", "source_unit": CANONICAL_UNITS[name],
                "target_unit": CANONICAL_UNITS[name], "factor": 1.0,
                "pint_used": False, "exact": True,
                "basis": "canonical state; no conversion",
            }
        conversions[name] = dict(conversion)
        fields[name] = {
            "shape": [int(x) for x in np.shape(cast_fields[name])],
            "dims": list(_DIMS[name]),
            "dtype": "float32",
            "units": CANONICAL_UNITS[name],
            "source_unit": conversion.get("source_unit"),
            "conversion": dict(conversion),
            "source_dtype": cast_records[name]["source_dtype"],
            "cast_roundoff_max_abs": cast_records[name]["roundoff_max_abs"],
            "finite": True,
        }
    coordinates = {
        "sigma": {"values": np.asarray(state.coordinates.sigma).tolist(),
                  "units": "1", "order": "bottom_to_top", "size": _LEVELS},
        "lat": {"values": np.asarray(state.coordinates.lat).tolist(),
                "units": "degrees_north", "order": "north_to_south",
                "size": _LAT_SIZE},
        "lon": {"values": np.asarray(state.coordinates.lon).tolist(),
                "units": "degrees_east", "order": "0..360", "size": _LON_SIZE},
        "sigma_convention": _SIGMA,
    }
    output = {
        "path": str(destination), "sha256": str(output_sha),
        "size": int(output_size), "format": output_format,
        "dtype": "float32" if output_format == "netcdf" else ">f4",
        "normalized_sha256": str(normalized_sha),
        "field_order": list(FIELD_ORDER),
        "grid": {"lat": _LAT_SIZE, "lon": _LON_SIZE, "levels": _LEVELS},
        "records": 10 if output_format == "gtool" else None,
    }
    sidecar = {
        "schema_version": 1, "kind": "basic_state", "format": output_format,
        "producer": "python_lbm.basic_io", "python_lbm_version": __version__,
        "created_at": utc_now(), "source": dict(source),
        "inputs": inputs, "output": output,
        "fields": fields, "field_order": list(FIELD_ORDER),
        "units": dict(CANONICAL_UNITS), "conversions": conversions,
        "coordinates": coordinates, "sigma_convention": _SIGMA,
        "model_time": list(model_time) if model_time is not None else None,
        "calendar": calendar, "perpet": perpet,
        "normalized_sha256": str(normalized_sha),
        "cast": {"fields": cast_records,
                 "roundoff_max_abs": float(max_roundoff)},
        "cast_roundoff_max_abs": float(max_roundoff),
        "warnings": [str(w) for w in warnings],
        "user_metadata": user_metadata,
    }
    source_provenance = {}
    if isinstance(state.provenance, Mapping):
        for key, value in state.provenance.items():
            if key in ("fields", "inputs", "conversions", "units",
                       "coordinates", "warnings"):
                continue
            source_provenance[key] = value
        if "era5_provenance" in state.provenance:
            try:
                sidecar["era5_provenance"] = _json_safe(
                    state.provenance["era5_provenance"])
            except (TypeError, ValueError):
                pass
        if "caller_provenance" in state.provenance:
            try:
                sidecar["caller_provenance"] = _json_safe(
                    state.provenance["caller_provenance"])
            except (TypeError, ValueError):
                pass
    try:
        sidecar["provenance"] = _json_safe(source_provenance)
    except (TypeError, ValueError):
        sidecar["provenance"] = {}
    command = write_opts.get("command")
    if command is not None:
        sidecar["command"] = [str(x) for x in command]
    return sidecar


def _normalize_input_for_write(basic_or_source, options, source_path=None):
    opts = dict(options)
    read_opts = {k: v for k, v in opts.items() if k in _READ_OPTIONS}
    policy = _read_options(read_opts)
    if isinstance(basic_or_source, BasicState):
        state, report = _source_from_path_or_memory(
            basic_or_source, {k: v for k, v in read_opts.items()
                              if k in ("units", "unit_policy", "metadata")},
            allow_missing_units=False)
    else:
        state, report = _source_from_path_or_memory(basic_or_source, read_opts,
                                                    allow_missing_units=False)
        if source_path is None and isinstance(basic_or_source, (str, os.PathLike)):
            source_path = Path(basic_or_source)
    if opts.get("provenance") is not None and isinstance(opts["provenance"], Mapping):
        state.provenance["caller_provenance"] = dict(opts["provenance"])
    return state, report, source_path


def _prepare_outputs_and_meta(state, destination, sidecar, write_opts, output_format,
                              source_path):
    state, report = state, None
    path = Path(destination)
    if sidecar is None:
        sidecar_path = _sidecar_default_path(path) if output_format == "netcdf" else None
    elif sidecar is False:
        sidecar_path = None
    elif sidecar is True:
        sidecar_path = _sidecar_default_path(path)
    else:
        sidecar_path = Path(sidecar)
    _destination_checks(path, sidecar_path, source_path=source_path,
                        overwrite=write_opts.get("overwrite", False))
    cast_fields, cast_records, max_roundoff = _cast_fields(state, str(path))
    normalized_sha = _normalized_sha256(cast_fields)
    source, inputs = _source_info(state, source_path)
    calendar, perpet, user_metadata, model_time = _write_metadata(
        state, write_opts, str(path))
    return path, sidecar_path, cast_fields, cast_records, max_roundoff, normalized_sha, source, inputs, calendar, perpet, user_metadata, model_time


def _global_attrs(state, source, model_time, calendar, perpet, user_metadata):
    source_text = "in-memory BasicState"
    if isinstance(source, Mapping) and source.get("path"):
        source_text = str(source["path"])
    elif isinstance(source, Mapping) and source.get("kind"):
        source_text = str(source["kind"])
    attrs = {
        "basic_state_schema_version": "1",
        "sigma_convention": _SIGMA,
        "Conventions": "CF-1.10",
        "python_lbm_version": __version__,
        "title": "python-lbm T42L20 basic state",
        "source": source_text,
        "history": f"created by python_lbm {__version__} basic_io.write_basic_netcdf",
    }
    if model_time is not None:
        attrs["model_time"] = _model_time_text(model_time)
    if calendar is not None:
        attrs["calendar"] = str(calendar)
    if perpet is not None:
        attrs["perpet"] = str(perpet)
    return attrs


def _write_nc_body(temp_path, state, cast_fields, attrs, model_time, calendar,
                   perpet):
    import netCDF4
    with netCDF4.Dataset(str(temp_path), "w", format="NETCDF4") as nc:
        nc.set_auto_maskandscale(False)
        nc.createDimension("sigma", _LEVELS)
        nc.createDimension("lat", _LAT_SIZE)
        nc.createDimension("lon", _LON_SIZE)
        v = nc.createVariable("lat", "f8", ("lat",))
        v.set_auto_maskandscale(False)
        v.units = "degrees_north"
        v.standard_name = "latitude"
        v.axis = "Y"
        v[:] = np.asarray(state.coordinates.lat, dtype=np.float64)
        v = nc.createVariable("lon", "f8", ("lon",))
        v.set_auto_maskandscale(False)
        v.units = "degrees_east"
        v.standard_name = "longitude"
        v.axis = "X"
        v[:] = np.asarray(state.coordinates.lon, dtype=np.float64)
        v = nc.createVariable("sigma", "f8", ("sigma",))
        v.set_auto_maskandscale(False)
        v.units = "1"
        v.standard_name = "sigma"
        v.axis = "Z"
        v[:] = np.asarray(state.coordinates.sigma, dtype=np.float64)
        long_names = {"u": "basic-state zonal wind", "v": "basic-state meridional wind",
                      "t": "basic-state temperature",
                      "ps": "basic-state surface pressure",
                      "q": "basic-state specific humidity"}
        for name in FIELD_ORDER:
            dims = ("lat", "lon") if name == "ps" else ("sigma", "lat", "lon")
            var = nc.createVariable(name, "f4", dims)
            var.set_auto_maskandscale(False)
            var[:] = cast_fields[name]
            var.units = CANONICAL_UNITS[name]
            var.long_name = long_names[name]
        for key, value in attrs.items():
            nc.setncattr(key, value)
    return temp_path


def write_basic_netcdf(basic_or_source, destination, *, overwrite=False,
                       sidecar=None, **options):
    """将规范基本态写出为 NetCDF 文件及 provenance 记录。

    Parameters
    ----------
    basic_or_source : BasicState, str, or pathlib.Path
        待写出的基本态对象或源文件路径。
    destination : str or pathlib.Path
        输出 NetCDF 文件路径。
    overwrite : bool, default=False
        是否允许覆盖已有输出文件。
    sidecar : str or pathlib.Path, optional
        自定义 provenance JSON 输出路径。

    Returns
    -------
    dict
        包含输出路径、哈希与大小的写入报告字典。
    """
    _check_options(options, _READ_OPTIONS | _WRITE_OPTIONS, "basic-state")
    opts = dict(options)
    write_opts = {k: opts.get(k) for k in _WRITE_OPTIONS if k in opts}
    write_opts["overwrite"] = overwrite
    if sidecar is not None and "sidecar" in write_opts:
        _fail("E_USAGE", "sidecar was supplied twice", path="sidecar")
    opts.pop("sidecar", None)
    dry_run = bool(write_opts.get("dry_run", False))
    state, _report, source_path = _normalize_input_for_write(
        basic_or_source, opts, None)
    (path, sidecar_path, cast_fields, cast_records, max_roundoff,
     normalized_sha, source, inputs, calendar, perpet, user_metadata,
     model_time) = _prepare_outputs_and_meta(
         state, destination, sidecar, write_opts, "netcdf", source_path)
    attrs = _global_attrs(state, source, model_time, calendar, perpet, user_metadata)
    warnings = list(state.warnings)
    if dry_run:
        temp_dry = None
        try:
            fd, temp_name = tempfile.mkstemp(prefix="python_lbm-basic-dry-",
                                             suffix=".nc")
            os.close(fd)
            temp_dry = Path(temp_name)
            _write_nc_body(temp_dry, state, cast_fields, attrs, model_time,
                           calendar, perpet)
            output_sha = sha256_file(temp_dry)
            size = int(temp_dry.stat().st_size)
            sidecar_data = None
            if sidecar_path is not None:
                sidecar_data = _build_sidecar(
                    state, cast_fields, cast_records, max_roundoff,
                    normalized_sha, path, output_sha, size, "netcdf",
                    write_opts, model_time, inputs, source, user_metadata,
                    calendar, perpet, warnings)
            return {
                "output": str(path),
                "provenance_path": str(sidecar_path) if sidecar_path else None,
                "sha256": output_sha, "size": size, "format": "netcdf",
                "normalized_sha256": normalized_sha, "dry_run": True,
                "would_write": True, "sidecar": sidecar_data,
                "cast_roundoff_max_abs": float(max_roundoff),
            }
        except OSError as exc:
            _fail("E_IO", f"cannot plan NetCDF output {path}: {exc}",
                  path=str(path))
        finally:
            if temp_dry is not None and Path(temp_dry).exists():
                try:
                    os.unlink(temp_dry)
                except OSError:
                    pass
    temp_out = temp_sc = None
    try:
        fd, temp_name = tempfile.mkstemp(prefix=".basic-nc-", suffix=".tmp.nc",
                                         dir=str(path.parent))
        os.close(fd)
        temp_out = Path(temp_name)
        _write_nc_body(temp_out, state, cast_fields, attrs, model_time,
                       calendar, perpet)
        _fsync_path(temp_out)
        output_sha = sha256_file(temp_out)
        size = int(temp_out.stat().st_size)
        sidecar_data = None
        if sidecar_path is not None:
            sidecar_data = _build_sidecar(
                state, cast_fields, cast_records, max_roundoff, normalized_sha,
                path, output_sha, size, "netcdf", write_opts, model_time,
                inputs, source, user_metadata, calendar, perpet, warnings)
            sidecar_bytes = (_json_dumps_strict(sidecar_data) + "\n").encode("utf-8")
            temp_sc = _write_temp_file(path.parent, ".basic-sidecar-", sidecar_bytes)
        _atomic_place_pair(temp_out, path, temp_sc, sidecar_path)
        return {
            "output": str(path),
            "provenance_path": str(sidecar_path) if sidecar_path else None,
            "sha256": output_sha, "size": size, "format": "netcdf",
            "normalized_sha256": normalized_sha, "dry_run": False,
            "would_write": False, "sidecar": sidecar_data,
            "cast_roundoff_max_abs": float(max_roundoff),
        }
    except BasicStateError:
        raise
    except OSError as exc:
        _fail("E_IO", f"cannot write NetCDF output {path}: {exc}", path=str(path))
    finally:
        for temp in (temp_out, temp_sc):
            if temp is not None and Path(temp).exists():
                try:
                    os.unlink(temp)
                except OSError:
                    pass


def _gtool_chunks(state, cast_fields, model_time):
    when = date(list(model_time) if model_time is not None
                else [0, 1, 1, 0, 0, 0])
    chunks = []
    for name, unit in zip(GTOOL_ORDER, ("m/s", "m/s", "K", "hPa", "kg/kg")):
        field = _GTOOL_TO_FIELD[name]
        grid = cast_fields[field]
        if name == "GAPS":
            grid = grid[None]
        raw_header, payload = record(name, unit, grid, when, when)
        header = bytearray(raw_header)
        header[16:32] = b"Python climatol."
        chunks.extend([bytes(header), payload])
    return chunks


def _gtool_bytes(chunks):
    out = bytearray()
    for chunk in chunks:
        marker = struct.pack(">I", len(chunk))
        out.extend(marker)
        out.extend(chunk)
        out.extend(marker)
    return bytes(out)


def write_basic_gtool(basic_or_source, destination, *, cbs=None,
                      overwrite=False, sidecar=None, **options):
    """将规范基本态写出为模式可读的 Gtool3 ``cbs0`` 文件（5 组变量对）。

    Parameters
    ----------
    basic_or_source : BasicState, str, or pathlib.Path
        待写出的基本态对象或源文件路径。
    destination : str or pathlib.Path
        输出 Gtool3 文件路径。
    overwrite : bool, default=False
        是否允许覆盖已有输出文件。
    sidecar : str or pathlib.Path, optional
        自定义 provenance JSON 输出路径。

    Returns
    -------
    dict
        包含输出路径、哈希与大小的写入报告字典。
    """
    _check_options(options, _READ_OPTIONS | _WRITE_OPTIONS, "basic-state")
    if cbs is not None:
        _fail("E_METHOD_UNSUPPORTED",
              "write_basic_gtool cbs/GrADS output is not implemented in v1; "
              "cbs0 Gtool output is supported", field_name="cbs")
    opts = dict(options)
    write_opts = {k: opts.get(k) for k in _WRITE_OPTIONS if k in opts}
    write_opts["overwrite"] = overwrite
    opts.pop("sidecar", None)
    dry_run = bool(write_opts.get("dry_run", False))
    state, _report, source_path = _normalize_input_for_write(
        basic_or_source, opts, None)
    (path, sidecar_path, cast_fields, cast_records, max_roundoff,
     normalized_sha, source, inputs, calendar, perpet, user_metadata,
     model_time) = _prepare_outputs_and_meta(
         state, destination, sidecar, write_opts, "gtool", source_path)
    chunks = _gtool_chunks(state, cast_fields, model_time)
    payload = _gtool_bytes(chunks)
    output_sha = hashlib.sha256(payload).hexdigest()
    size = len(payload)
    sidecar_data = None
    if sidecar_path is not None:
        sidecar_data = _build_sidecar(
            state, cast_fields, cast_records, max_roundoff, normalized_sha,
            path, output_sha, size, "gtool", write_opts, model_time, inputs,
            source, user_metadata, calendar, perpet, list(state.warnings))
        sidecar_data["output"]["records"] = 10
        sidecar_data["output"]["size"] = int(size)
    if dry_run:
        return {
            "output": str(path),
            "provenance_path": str(sidecar_path) if sidecar_path else None,
            "sha256": output_sha, "size": size, "format": "gtool",
            "normalized_sha256": normalized_sha, "dry_run": True,
            "would_write": True, "sidecar": sidecar_data,
            "cast_roundoff_max_abs": float(max_roundoff),
        }
    temp_out = temp_sc = None
    try:
        temp_out = _write_temp_file(path.parent, ".basic-gt3-", payload)
        if sidecar_path is not None:
            sidecar_bytes = (_json_dumps_strict(sidecar_data) + "\n").encode("utf-8")
            temp_sc = _write_temp_file(path.parent, ".basic-gt3-sidecar-",
                                       sidecar_bytes)
        _atomic_place_pair(temp_out, path, temp_sc, sidecar_path)
        return {
            "output": str(path),
            "provenance_path": str(sidecar_path) if sidecar_path else None,
            "sha256": output_sha, "size": size, "format": "gtool",
            "normalized_sha256": normalized_sha, "dry_run": False,
            "would_write": False, "sidecar": sidecar_data,
            "cast_roundoff_max_abs": float(max_roundoff),
        }
    except BasicStateError:
        raise
    except OSError as exc:
        _fail("E_IO", f"cannot write Gtool output {path}: {exc}", path=str(path))
    finally:
        for temp in (temp_out, temp_sc):
            if temp is not None and Path(temp).exists():
                try:
                    os.unlink(temp)
                except OSError:
                    pass


def convert_basic(source, destination, *, output_format="netcdf",
                  dry_run=False, overwrite=False, **options):
    """校验基本态并在 NetCDF 与 Gtool3 格式之间独占转换。

    Parameters
    ----------
    source : str, pathlib.Path, or BasicState
        源基本态文件或对象。
    destination : str or pathlib.Path
        目标输出文件路径。
    output_format : {"netcdf", "gtool"}, default="netcdf"
        输出文件格式。
    dry_run : bool, default=False
        设为 ``True`` 时只校验不写文件。
    overwrite : bool, default=False
        是否允许覆盖已有输出文件。

    Returns
    -------
    dict
        写入报告字典。
    """
    if output_format == "netcdf":
        output_format = "netcdf"
    elif output_format == "gtool":
        output_format = "gtool"
    elif output_format in ("grads", "cbs"):
        _fail("E_METHOD_UNSUPPORTED",
              f"output_format={output_format!r} (GrADS cbs) is not implemented "
              "in v1; use 'netcdf' or 'gtool'", path="output_format")
    else:
        _fail("E_METHOD_UNSUPPORTED",
              f"unsupported output format {output_format!r}; v1 supports "
              "'netcdf' and 'gtool'", path="output_format")
    _check_options(options, _READ_OPTIONS | _WRITE_OPTIONS, "basic-state")
    opts = dict(options)
    opts["dry_run"] = bool(dry_run)
    writer = write_basic_netcdf if output_format == "netcdf" else write_basic_gtool
    if isinstance(source, (str, os.PathLike)) and isinstance(destination, (str, os.PathLike)):
        try:
            if Path(source).resolve() == Path(destination).resolve():
                _fail("E_IO", "input and output paths must differ",
                      path=str(destination))
        except OSError:
            pass
    sidecar = opts.pop("sidecar", None)
    result = writer(source, destination, overwrite=overwrite,
                    sidecar=sidecar, **opts)
    return result
