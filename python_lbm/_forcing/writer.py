"""Writer helpers for steady forcing conversion."""
from __future__ import annotations

from .._regrid import GRID_MATCH_TOLERANCE
from .._regrid import METHOD
from pathlib import Path
from .._regrid import TARGET_LAT
from .._regrid import TARGET_LON
import hashlib
import numpy as np
import os
from ..manifest import sha256_file
import struct
from .common import (CANONICAL_UNITS, LAYOUTS, PAYLOAD_BYTES, ROLES, SIGMA_CONVENTIONS, URL_RE, _fail, _json_dumps_strict)
from .dataset import (ForcingCoordinates, ForcingDataset)
from .grd_read import (_read_grd_raw, _sidecar_default_path)
from .diagnostics import (AREA_WEIGHT_CONVENTION, _target_horizontal_record)
from .provenance import (_build_sidecar, _field_record_fallback, _meta_from_sidecar, _normalized_sha256)


def _grd_bytes(dataset, layout):
    fields = dataset.to_grd_fields(layout=layout)
    marker = struct.pack(">I", PAYLOAD_BYTES)
    chunks = []
    for key in LAYOUTS[layout]:
        arr = fields[key]
        levels = LAYOUTS[layout][key]
        if arr.shape[0] != levels:
            _fail("E_SHAPE", f"field {key}: expected {levels} plane(s), got shape {arr.shape}",
                  path=f"fields.{key}.shape", field=key)
        for layer in range(levels):
            payload = np.ascontiguousarray(arr[layer], dtype=">f4").tobytes(order="C")
            if len(payload) != PAYLOAD_BYTES:
                _fail("E_SHAPE", f"field {key}: plane payload is {len(payload)} bytes, expected {PAYLOAD_BYTES}",
                      path=f"fields.{key}.shape", field=key)
            chunks.append(marker)
            chunks.append(payload)
            chunks.append(marker)
    return b"".join(chunks)


def _destination_checks(destination, sidecar_path=None, *, source_path=None,
                        overwrite=False):
    dest = Path(destination)
    if isinstance(destination, str) and URL_RE.match(destination):
        _fail("E_IO", "output cannot be a URL; only local files are supported", path=str(destination))
    if dest.exists() or os.path.lexists(dest):
        _fail("E_OUTPUT_EXISTS",
              f"output already exists: {dest}; overwrite/force and automatic rename are not supported",
              path=str(dest))
    if overwrite:
        _fail("E_USAGE", "overwrite/force is not supported; destination must not exist", path=str(dest))
    parent = dest.parent if str(dest.parent) else Path(".")
    if not parent.exists() or not parent.is_dir():
        _fail("E_IO", f"output parent directory does not exist: {parent}; it is not created automatically",
              path=str(dest))
    if dest.is_dir():
        _fail("E_IO", f"output path is a directory: {dest}", path=str(dest))
    if sidecar_path is not None:
        sc = Path(sidecar_path)
        if sc.exists() or os.path.lexists(sc):
            _fail("E_OUTPUT_EXISTS",
                  f"sidecar output already exists: {sc}; overwrite/force and automatic rename are not supported",
                  path=str(sc))
        if sc.parent.resolve() != parent.resolve():
            # sidecar always sits beside output in this API; still verify parent
            if not sc.parent.exists() or not sc.parent.is_dir():
                _fail("E_IO", f"sidecar parent directory does not exist: {sc.parent}", path=str(sc))
        if sc == dest:
            _fail("E_IO", "output and sidecar paths must differ", path=str(dest))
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
    return dest


def _fsync_path(path):
    try:
        with open(path, "rb") as stream:
            os.fsync(stream.fileno())
    except OSError:
        pass


def _write_temp_file(parent, prefix, data):
    import tempfile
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
            _fail("E_OUTPUT_EXISTS", f"output already exists: {dest_out}", path=str(dest_out))
        except OSError as exc:
            _fail("E_IO", f"cannot place output {dest_out}: {exc}", path=str(dest_out))
        linked.append(dest_out)
        if temp_sidecar is not None and dest_sidecar is not None:
            try:
                os.link(temp_sidecar, Path(dest_sidecar))
            except FileExistsError:
                _fail("E_OUTPUT_EXISTS", f"sidecar output already exists: {dest_sidecar}",
                      path=str(dest_sidecar))
            except OSError as exc:
                _fail("E_IO", f"cannot place sidecar {dest_sidecar}: {exc}", path=str(dest_sidecar))
            linked.append(Path(dest_sidecar))
        for path in (dest_out, Path(dest_sidecar) if linked and len(linked) > 1 else None):
            if path is not None:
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


def _write_grd_files(dataset, destination, *, layout="classic", create_sidecar=True,
                     overwrite=False, command=None, source_path=None, dry_run=False):
    dataset.validate_canonical(for_write=True)
    dest = Path(destination)
    sidecar_path = _sidecar_default_path(dest) if create_sidecar else None
    _destination_checks(dest, sidecar_path, source_path=source_path, overwrite=overwrite)
    if layout not in LAYOUTS:
        _fail("E_USAGE", f"unknown layout {layout!r}", path="layout")
    if dataset.geometry_only or any(dataset.units.get(k) is None for k in LAYOUTS[layout]):
        _fail("E_UNITS_MISSING",
              "cannot write GRD/sidecar with undeclared units; geometry-only results are not written "
              "as canonical forcing", path="units")
    conv = dataset.sigma_convention
    if conv not in SIGMA_CONVENTIONS:
        _fail("E_SIGMA_CONVENTION_MISMATCH",
              "cannot write GRD/sidecar without a declared sigma_convention", path="sigma_convention")
    if "q" in dataset.fields and layout == "classic":
        _fail("E_Q_GRD_REQUIRES_LAYOUT",
              "q is present but layout 'classic' excludes q; pass layout='classic_q' explicitly",
              path="layout")
    if "q" not in dataset.fields and layout == "classic_q":
        _fail("E_SHAPE", "layout 'classic_q' requires a q field", path="fields.q", field="q")
    payload = _grd_bytes(dataset, layout)
    sha = hashlib.sha256(payload).hexdigest()
    normalized_sha = _normalized_sha256(dataset, layout)
    sidecar = _build_sidecar(
        dataset, output_path=dest, output_sha=sha, output_size=len(payload),
        layout=layout, normalized_sha=normalized_sha, command=command)
    sidecar_bytes = (_json_dumps_strict(sidecar) + "\n").encode("utf8")
    result = {
        "output": str(dest), "provenance_path": str(sidecar_path) if sidecar_path else None,
        "sha256": sha, "size": len(payload), "layout": layout,
        "normalized_sha256": normalized_sha, "sidecar": sidecar,
        "dry_run": bool(dry_run), "would_write": True,
    }
    if dry_run:
        return result
    temp_out = temp_sc = None
    try:
        temp_out = _write_temp_file(dest.parent, ".forcing-grd-", payload)
        if create_sidecar:
            temp_sc = _write_temp_file(dest.parent, ".forcing-sidecar-", sidecar_bytes)
        _atomic_place_pair(temp_out, dest, temp_sc, sidecar_path)
    except OSError as exc:
        _fail("E_IO", f"cannot write GRD output {dest}: {exc}", path=str(dest))
    finally:
        for temp in (temp_out, temp_sc):
            if temp is not None and Path(temp).exists():
                try:
                    os.unlink(temp)
                except OSError:
                    pass
    return result

def read_forcing_grd(path, *, layout="classic", case=1, sidecar=None, verify_sidecar=True):
    """Read a CLASSIC GRD structure into the canonical dataset view.

    Without a valid sidecar the read is structural only: units and sigma
    convention are undeclared/unknown and no numeric conversion is attempted.
    """
    raw = _read_grd_raw(path, layout=layout, case=case,
                        verify_sidecar=verify_sidecar, sidecar=sidecar)
    sidecar_data = raw["sidecar"]
    conv = raw["sigma_convention"]
    sigma = raw["sigma_values"]
    coords = ForcingCoordinates(
        TARGET_LAT, TARGET_LON,
        None if sigma is None else np.asarray(sigma, dtype="f8"),
        sigma_convention=conv)
    if sidecar_data is not None:
        meta = _meta_from_sidecar(sidecar_data, source_path=raw["path"],
                                  inputs=raw["inputs"], layout=raw["layout"],
                                  case=raw["case"], case_count=raw["case_count"],
                                  warnings=raw["warnings"])
        provenance = dict(sidecar_data)
        units_status = raw["units_status"]
    else:
        fields_meta = {}
        for key, arr in raw["fields"].items():
            rec = _field_record_fallback(key, arr, raw["units"], "undeclared")
            rec["unit_policy"] = "strict"
            fields_meta[key] = rec
        lat_summary = {
            "dim": "lat", "units": "degrees_north", "order": "descending",
            "direction": "north_to_south", "size": 64,
            "values": TARGET_LAT.tolist(), "coverage_degrees": None, "periodic": None,
        }
        lon_summary = {
            "dim": "lon", "units": "degrees_east", "convention": "0..360",
            "order": "ascending", "direction": "west_to_east", "size": 128,
            "values": TARGET_LON.tolist(), "coverage_degrees": 360.0, "periodic": True,
        }
        meta = {
            "fields": fields_meta,
            "horizontal": {
                "method": METHOD, "regridded": False, "grid_match": True,
                "grid_match_tolerance_degrees": GRID_MATCH_TOLERANCE,
                "extrapolation": False, "conservative": False,
                "target": _target_horizontal_record(),
                "source_summary": {
                    "lat": lat_summary, "lon": lon_summary,
                    "normalization": ["GRD structure read without sidecar; no interpolation"],
                    "area_weight_convention": AREA_WEIGHT_CONVENTION,
                },
                "notes": ["structural read only; units and sigma convention are undeclared"],
            },
            "vertical": {
                "sigma_convention": None, "levels": 20, "order": "bottom_to_top",
                "vertical_interpolation": "none", "source": "grd_undeclared",
                "target_sigma": "unknown",
            },
            "source": {"kind": "grd", "path": raw["path"]},
            "inputs": list(raw["inputs"]),
            "compatibility": {
                "legacy_io_forcing_readable": True, "q_in_classic": False,
                "notes": ["structural read without sidecar"],
            },
            "user_metadata": {}, "warnings": list(raw["warnings"]),
            "layout": raw["layout"], "case": raw["case"], "case_count": raw["case_count"],
        }
        provenance = {
            "schema_version": 1, "kind": "steady_forcing", "format": "grd",
            "layout": raw["layout"], "case": raw["case"], "case_count": raw["case_count"],
            "units_status": "unknown", "warnings": list(raw["warnings"]),
            "inputs": list(raw["inputs"]), "source": {"kind": "grd", "path": raw["path"]},
        }
        units_status = "unknown"
    dataset = ForcingDataset(
        raw["fields"], raw["units"], coords, provenance=provenance,
        warnings=raw["warnings"], units_status=units_status,
        layout=raw["layout"], case=raw["case"], case_count=raw["case_count"],
        sigma_convention=conv, geometry_only=False, source_kind="grd", meta=meta)
    return dataset


def write_forcing_grd(dataset, path, *, layout="classic", create_sidecar=True,
                      overwrite=False, command=None, case=None):
    """Atomically write a canonical GRD plus deterministic provenance sidecar."""
    if not isinstance(dataset, ForcingDataset):
        _fail("E_TYPE", "write_forcing_grd expects a ForcingDataset", path="dataset")
    if case is not None and case != 1:
        _fail("E_USAGE", "write_forcing_grd writes a single case; case must be 1 or None",
              path="case")
    return _write_grd_files(dataset, path, layout=layout, create_sidecar=create_sidecar,
                            overwrite=overwrite, command=command)


def _write_netcdf_files(dataset, destination, *, layout="classic", create_sidecar=True,
                        overwrite=False, command=None, source_path=None, dry_run=False):
    import tempfile
    try:
        import netCDF4
    except ImportError as exc:
        _fail("E_UNSUPPORTED_FEATURE", f"netCDF4 is required to write NetCDF output: {exc}",
              path=str(destination))
    dataset.validate_canonical(for_write=True)
    dest = Path(destination)
    sidecar_path = _sidecar_default_path(dest) if create_sidecar else None
    _destination_checks(dest, sidecar_path, source_path=source_path, overwrite=overwrite)
    if layout not in LAYOUTS:
        _fail("E_USAGE", f"unknown layout {layout!r}", path="layout")
    if dataset.geometry_only or any(dataset.units.get(k) is None for k in LAYOUTS[layout]):
        _fail("E_UNITS_MISSING",
              "cannot write NetCDF with undeclared units; geometry-only results are not written "
              "as canonical forcing", path="units")
    conv = dataset.sigma_convention
    if conv not in SIGMA_CONVENTIONS:
        _fail("E_SIGMA_CONVENTION_MISMATCH",
              "cannot write NetCDF without a declared sigma_convention", path="sigma_convention")
    if "q" in dataset.fields and layout == "classic":
        _fail("E_Q_GRD_REQUIRES_LAYOUT",
              "q is present but layout 'classic' excludes q; pass layout='classic_q' explicitly",
              path="layout")
    if "q" not in dataset.fields and layout == "classic_q":
        _fail("E_SHAPE", "layout 'classic_q' requires a q field", path="fields.q", field="q")
    sigma_values = (np.asarray(dataset.coordinates.sigma, "f8")
                    if dataset.coordinates.sigma is not None
                    else SIGMA_CONVENTIONS[conv][0])
    normalized_sha = _normalized_sha256(dataset, layout)
    if dry_run:
        return {
            "output": str(dest), "provenance_path": str(sidecar_path) if sidecar_path else None,
            "sha256": None, "size": None, "layout": layout,
            "normalized_sha256": normalized_sha, "dry_run": True, "would_write": True,
        }
    temp_path = temp_sc = None
    try:
        fd, temp_name = tempfile.mkstemp(prefix=".forcing-nc-", suffix=".tmp.nc", dir=str(dest.parent))
        temp_path = Path(temp_name)
        os.close(fd)
        with netCDF4.Dataset(str(temp_path), "w", format="NETCDF4") as nc:
            nc.createDimension("sigma", 20)
            nc.createDimension("lat", 64)
            nc.createDimension("lon", 128)
            vlat = nc.createVariable("lat", "f8", ("lat",))
            vlat.set_auto_maskandscale(False)
            vlat.units = "degrees_north"
            vlat.standard_name = "latitude"
            vlat.axis = "Y"
            vlat[:] = TARGET_LAT
            vlon = nc.createVariable("lon", "f8", ("lon",))
            vlon.set_auto_maskandscale(False)
            vlon.units = "degrees_east"
            vlon.standard_name = "longitude"
            vlon.axis = "X"
            vlon[:] = TARGET_LON
            vsig = nc.createVariable("sigma", "f8", ("sigma",))
            vsig.set_auto_maskandscale(False)
            vsig.units = "1"
            vsig.standard_name = "sigma"
            vsig.axis = "Z"
            vsig[:] = sigma_values
            for key in LAYOUTS[layout]:
                arr = np.asarray(dataset.fields[key], dtype="f4")
                if key == "p":
                    var = nc.createVariable("p", "f4", ("lat", "lon"))
                    var.set_auto_maskandscale(False)
                    var[:] = arr
                else:
                    var = nc.createVariable(key, "f4", ("sigma", "lat", "lon"))
                    var.set_auto_maskandscale(False)
                    var[:] = arr
                var.units = CANONICAL_UNITS[key]
                var.long_name = ROLES[key]
            nc.sigma_convention = conv
            nc.forcing_layout = layout
            nc.kind = "steady_forcing"
            nc.producer = "python_lbm.forcing_v1"
        _fsync_path(temp_path)
        payload_sha = sha256_file(temp_path)
        size = temp_path.stat().st_size
        if create_sidecar:
            sidecar = _build_sidecar(
                dataset, output_path=dest, output_sha=payload_sha,
                output_size=size, layout=layout, normalized_sha=normalized_sha,
                command=command)
            sidecar["format"] = "netcdf"
            sidecar["output"].update({
                "dtype": "float32", "records": 0, "format": "netcdf",
                "file_format": "NETCDF4",
            })
            sidecar_bytes = (_json_dumps_strict(sidecar) + "\n").encode("utf8")
            temp_sc = _write_temp_file(dest.parent, ".forcing-nc-sidecar-", sidecar_bytes)
        _atomic_place_pair(temp_path, dest, temp_sc, sidecar_path)
        return {
            "output": str(dest), "provenance_path": str(sidecar_path) if sidecar_path else None,
            "sha256": payload_sha, "size": int(size), "layout": layout,
            "normalized_sha256": normalized_sha, "sidecar": sidecar if create_sidecar else None,
            "dry_run": False, "would_write": False,
        }
    except OSError as exc:
        _fail("E_IO", f"cannot write NetCDF output {dest}: {exc}", path=str(dest))
    finally:
        for temp in (temp_path, temp_sc):
            if temp is not None and Path(temp).exists():
                try:
                    os.unlink(temp)
                except OSError:
                    pass
