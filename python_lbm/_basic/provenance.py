"""Provenance helpers for basic-state I/O."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
import hashlib
import json
import re
import numpy as np
from ..manifest import sha256_file
from .common import (FIELD_ORDER, _fail)


def _normalized_sha256(fields):
    digest = hashlib.sha256()
    digest.update(b"python_lbm.basic_io normalized fields v1\0")
    for key in FIELD_ORDER:
        arr = np.ascontiguousarray(np.asarray(fields[key], dtype="<f4"))
        digest.update(key.encode("ascii") + b"\0")
        digest.update(json.dumps(list(arr.shape)).encode("ascii") + b"\0")
        digest.update(arr.tobytes(order="C"))
    return digest.hexdigest()


def _sidecar_default_path(path):
    path = Path(path)
    return path.with_name(path.name + ".provenance.json")


def _reject_json_constant(value):
    raise ValueError(f"non-finite JSON constant {value}")


def _verify_sidecar_if_present(raw, options, normalized_sha):
    path = raw.get("path")
    sidecar_opt = options.get("sidecar", None)
    verify = options.get("verify_sidecar", True)
    if sidecar_opt is False or verify is False:
        return None
    sidecar_path = None
    if sidecar_opt not in (None, True, False):
        sidecar_path = Path(sidecar_opt)
        if not sidecar_path.is_file():
            _fail("E_SIDECAR_INVALID", f"sidecar not found: {sidecar_path}",
                  path=sidecar_path)
    elif path is not None:
        candidate = _sidecar_default_path(path)
        if candidate.is_file():
            sidecar_path = candidate
        elif sidecar_opt is True:
            _fail("E_SIDECAR_INVALID", f"sidecar not found: {candidate}",
                  path=candidate)
    if sidecar_path is None:
        return None
    try:
        data = json.loads(sidecar_path.read_text(encoding="utf-8"),
                          parse_constant=_reject_json_constant)
    except (OSError, ValueError, TypeError) as exc:
        _fail("E_SIDECAR_INVALID", f"invalid sidecar JSON {sidecar_path}: {exc}",
              path=sidecar_path)
    if not isinstance(data, Mapping) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        _fail("E_SIDECAR_INVALID", f"sidecar {sidecar_path} expected JSON "
              "object with schema_version=1", path=sidecar_path)
    if "kind" in data and data.get("kind") != "basic_state":
        _fail("E_SIDECAR_INVALID", f"sidecar {sidecar_path} has kind "
              f"{data.get('kind')!r}, expected 'basic_state'", path=sidecar_path)
    output = data.get("output")
    if not isinstance(output, Mapping) or "sha256" not in output or "size" not in output:
        _fail("E_SIDECAR_INVALID", f"sidecar {sidecar_path} missing output "
              "sha256/size records", path=sidecar_path)
    if (not isinstance(output.get("sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", output["sha256"]) is None
            or type(output.get("size")) is not int or output["size"] < 0):
        _fail("E_SIDECAR_INVALID", "sidecar output hash/size have invalid types", path=sidecar_path)
    for record in (data, output):
        value = record.get("normalized_sha256")
        if "normalized_sha256" in record and (not isinstance(value, str)
                or re.fullmatch(r"[0-9a-f]{64}", value) is None):
            _fail("E_SIDECAR_INVALID", "invalid normalized_sha256", path=sidecar_path)
    if path is not None:
        actual_sha = sha256_file(path)
        actual_size = int(Path(path).stat().st_size)
        if str(output.get("sha256")) != actual_sha:
            _fail("E_SIDECAR_MISMATCH", f"sidecar {sidecar_path} output sha256 "
                  f"{output.get('sha256')!r} differs from actual {actual_sha!r}",
                  path=sidecar_path)
        if int(output.get("size", -1)) != actual_size:
            _fail("E_SIDECAR_MISMATCH", f"sidecar {sidecar_path} output size "
                  f"{output.get('size')!r} differs from actual {actual_size}",
                  path=sidecar_path)
    if "normalized_sha256" in output and str(output["normalized_sha256"]) != normalized_sha:
        _fail("E_SIDECAR_MISMATCH", f"sidecar {sidecar_path} normalized_sha256 "
              f"{output['normalized_sha256']!r} differs from actual "
              f"{normalized_sha!r}", path=sidecar_path)
    if ("normalized_sha256" in data
            and str(data["normalized_sha256"]) != normalized_sha):
        _fail("E_SIDECAR_MISMATCH", f"sidecar {sidecar_path} top-level "
              f"normalized_sha256 {data['normalized_sha256']!r} differs from "
              f"actual {normalized_sha!r}", path=sidecar_path)
    raw.setdefault("inputs", []).append({
        "path": str(sidecar_path.resolve()), "sha256": sha256_file(sidecar_path),
        "size": sidecar_path.stat().st_size, "kind": "basic_provenance"})
    return data
