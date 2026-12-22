"""Options and experiment validation for the original T42L20 CLASSIC route.

All durations use explicit units in the field name (days except
``day_length_seconds``); vertical profiles are 20 values ordered from the
surface to the top.  Validation errors carry the JSON path of the field.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
import math
import json
import os
import re
import struct
from pathlib import Path

from .constants import CONSTANT_FIELDS

UNITS = ("SEC", "MIN", "HOUR", "DAY")
CALENDAR_UNITS = UNITS + ("MON", "YEAR")
DRAG_DAYS = (1, 1, 1, 5, 15) + (30,)*13 + (1, 1)
VDIF_DAYS = (1000,)*20


class ConfigError(ValueError):
    """Invalid experiment configuration value or combination."""

    def __init__(self, path, message, *, source=None, expected=None, actual=None):
        self.path = path
        self.message = message
        self.pointer = _pointer(path)
        self.source = source
        self.expected = expected
        self.actual = actual
        super().__init__(f"{path}: {message}")

    def __str__(self):
        text = f"{self.path}: {self.message}"
        return f"{self.source}: {text}" if self.source else text


def _pointer(path):
    """Convert the dotted validation path to an RFC 6901 JSON Pointer."""
    if path in ("$", ""):
        return ""
    text = path[1:] if path.startswith("$.") else path
    text = text.replace("$.", "")
    parts = []
    for piece in text.replace("]", "").replace("[", ".").split("."):
        if piece:
            parts.append(piece.replace("~", "~0").replace("/", "~1"))
    return "/" + "/".join(parts)


def _fail(path, message, **details):
    raise ConfigError(path, message, **details)


def _finite(value, path):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        _fail(path, "must be a finite number", expected="finite number", actual=value)
    return value


def _number(value, path, low=None, high=None, low_open=False, high_open=False):
    _finite(value, path)
    if low is not None and (value < low or (low_open and value == low)):
        _fail(path, f"must be {'>' if low_open else '>='} {low}",
              expected=f"{'>' if low_open else '>='} {low}", actual=value)
    if high is not None and (value > high or (high_open and value == high)):
        _fail(path, f"must be {'<' if high_open else '<='} {high}",
              expected=f"{'<' if high_open else '<='} {high}", actual=value)
    return value


def _integer(value, path, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(path, "must be an integer", expected="integer", actual=value)
    if low is not None and value < low:
        _fail(path, f"must be >= {low}", expected=f">= {low}", actual=value)
    if high is not None and value > high:
        _fail(path, f"must be <= {high}", expected=f"<= {high}", actual=value)
    return value


def _boolean(value, path):
    if not isinstance(value, bool):
        _fail(path, "must be true or false", expected="boolean", actual=value)
    return value


def _text(value, path):
    if not isinstance(value, str):
        _fail(path, "must be a string", expected="string", actual=value)
    return value


def _path(value, path, *, optional=True):
    if value is None:
        if not optional:
            _fail(path, "is required")
        return value
    if not isinstance(value, (str, os.PathLike)) or not str(value).strip():
        _fail(path, "must be a non-empty path string")
    return value


def _local(value, path):
    if not isinstance(value, str) or not value or Path(value).name != value:
        _fail(path, "must be a local filename without directories")
    return value


def _list(value, path, *, length=None):
    if not isinstance(value, (list, tuple)):
        _fail(path, "must be a list", expected="list", actual=value)
    if length is not None and len(value) != length:
        _fail(path, f"must contain {length} values", expected=f"{length} values",
              actual=len(value))
    return value


def _unknown(value, allowed, path):
    if not isinstance(value, dict):
        _fail(path, "must be an object")
    extra = sorted(set(value) - set(allowed))
    if extra:
        _fail(f"{path}.{extra[0]}", f"unknown field(s): {', '.join(map(str, extra))}",
              expected=sorted(allowed), actual=sorted(set(value)))


def _choice(value, allowed, path):
    if value not in allowed:
        _fail(path, f"must be one of {', '.join(map(str, allowed))}",
              expected=list(allowed), actual=value)
    return value


def _date_value(value, path, policy=None):
    """Check a six-integer model date or a string accepted by calendar.date."""
    from .calendar import date
    if isinstance(value, str):
        parsed = value
    else:
        _list(value, path, length=6)
        if any(isinstance(x, bool) or not isinstance(x, int) for x in value):
            _fail(path, "needs six integers [year, month, day, hour, minute, second]")
        parsed = list(value)
    try:
        return date(parsed, policy) if policy is not None else date(parsed)
    except Exception as exc:
        _fail(path, f"invalid model date ({exc})")


def _check_time_step(values, path):
    values = dict(values)
    _unknown(values, TIME_STEP_FIELDS, path)
    for name in ("delt", "intcal", "dtmin", "dtlcm", "safer"):
        if name in values:
            _finite(values[name], f"{path}.{name}")
    if "tunit" in values:
        unit = _text(values["tunit"], f"{path}.tunit")
        _choice(unit.upper(), UNITS, f"{path}.tunit")
    elif "tunit" not in values:
        values["tunit"] = "MIN"
    # Fill defaults so cross-field checks see the effective settings.
    defaults = {f.name: f.default for f in fields(TimeStep)}
    for name in ("delt", "tunit", "inistp", "intcal", "dtmin", "dtlcm", "safer"):
        values.setdefault(name, defaults[name])
    _integer(values["inistp"], f"{path}.inistp", 0)
    if values["delt"] <= 0:
        _fail(f"{path}.delt", "must be > 0", expected="> 0", actual=values["delt"])
    if values["dtmin"] <= 0:
        _fail(f"{path}.dtmin", "must be > 0", expected="> 0", actual=values["dtmin"])
    if values["dtlcm"] < values["dtmin"]:
        _fail(f"{path}.dtlcm", "must be >= dtmin",
              expected=f">= {values['dtmin']}", actual=values["dtlcm"])
    if values["safer"] <= 0:
        _fail(f"{path}.safer", "must be > 0", expected="> 0", actual=values["safer"])
    seconds = values["delt"] * {"SEC": 1, "MIN": 60, "HOUR": 3600, "DAY": 86400}[values["tunit"].upper()]
    if seconds / 2**values["inistp"] < 1:
        _fail(f"{path}.inistp", "step after startup halving must be at least 1 second",
              expected=">= 1 second", actual=seconds / 2**values["inistp"])
    return values


@dataclass(frozen=True)
class TimeStep:
    delt: float = 40
    tunit: str = "MIN"
    inistp: int = 2
    intcal: float = 120
    dtmin: float = 1
    dtlcm: float = 60
    safer: float = .8

    def seconds(self, length):
        return length * {"SEC": 1, "MIN": 60, "HOUR": 3600, "DAY": 86400}[self.tunit.upper()]

    def to_dict(self):
        """返回与配置校验/YAML 兼容的字典副本。"""
        return {f.name: getattr(self, f.name) for f in fields(self)}

    def __post_init__(self):
        _check_time_step(self.to_dict(), "time_step")


def _profile(value, path):
    values = _list(value, path, length=20)
    for index, item in enumerate(values):
        _finite(item, f"{path}[{index}]")
    return tuple(values)


def _optional_days(value, path):
    if value is not None:
        _number(value, path, low=0, low_open=True)
    return value


def _optional_profile(value, path):
    values = _list(value, path, length=20)
    for index, item in enumerate(values):
        if item is not None:
            _number(item, f"{path}[{index}]", low=0, low_open=True)
    return tuple(values)


def _order_profile(value, path):
    values = _list(value, path, length=20)
    for index, item in enumerate(values):
        if item is not None:
            _integer(item, f"{path}[{index}]")
            _choice(item, (2, 4, 6, 8), f"{path}[{index}]")
    return tuple(values)


def _check_dissipation(values, path):
    values = dict(values)
    _unknown(values, DISSIPATION_FIELDS, path)
    defaults = {f.name: f.default for f in fields(Dissipation)}
    for name in ("order", "tefold_days", "tfil"):
        values.setdefault(name, defaults[name])
    _integer(values["order"], f"{path}.order")
    _choice(values["order"], (2, 4, 6, 8), f"{path}.order")
    _number(values["tefold_days"], f"{path}.tefold_days", low=0, low_open=True)
    _number(values["tfil"], f"{path}.tfil", low=0, high=.5, high_open=True)
    # dstep-2.F NMDCOR: boolean switches, all false by default in tintgr.
    for name in ("otpdif", "oqpdif", "ofrich", "oraycl"):
        values[name] = _boolean(values.get(name, defaults[name]), f"{path}.{name}")
    for name in ("ddragv", "ddragd", "ddragt", "ddragq",
                 "vdifv", "vdifd", "vdift", "vdifq"):
        values[name] = _profile(values.get(name, defaults[name]), f"{path}.{name}")
    for name in ("tefv_days", "tefd_days", "teft_days", "tefq_days"):
        values[name] = _optional_days(values.get(name, defaults[name]), f"{path}.{name}")
    values["ray0_days"] = values.get("ray0_days", defaults["ray0_days"])
    values["ray0d_days"] = values.get("ray0d_days", defaults["ray0d_days"])
    _number(values["ray0_days"], f"{path}.ray0_days", low=0)
    if values["ray0d_days"] is not None:
        _number(values["ray0d_days"], f"{path}.ray0d_days", low=0)
    values["orderk"] = _order_profile(values.get("orderk", defaults["orderk"]), f"{path}.orderk")
    for name in ("tefolk_days", "tefvk_days", "tefdk_days", "teftk_days", "tefqk_days",
                 "raylei_days", "rayled_days"):
        values[name] = _optional_profile(values.get(name, defaults[name]), f"{path}.{name}")
    values["z_sclh_m"] = _number(values.get("z_sclh_m", defaults["z_sclh_m"]),
                                 f"{path}.z_sclh_m", low=0, low_open=True)
    values["rz_sclh_m"] = _number(values.get("rz_sclh_m", defaults["rz_sclh_m"]),
                                  f"{path}.rz_sclh_m", low=0, low_open=True)
    if values.get("rzofts_m", defaults["rzofts_m"]) is not None:
        values["rzofts_m"] = _finite(values.get("rzofts_m"), f"{path}.rzofts_m")
    else:
        values["rzofts_m"] = None
    # dsetd-2.F NMHDIF: RAYCL0 is a time scale (days, default 30) divided
    # by in RAYLC.  The original has no guard, but zero/negative would make
    # the damping rate non-finite or negative, so require a positive finite
    # number; disabling wind-dependent damping is ORAYCL=false.
    values["raycl0_days"] = _number(values.get("raycl0_days", defaults["raycl0_days"]),
                                    f"{path}.raycl0_days", low=0, low_open=True)
    return values


@dataclass(frozen=True)
class Dissipation:
    order: int = 4
    tefold_days: float = .5
    ddragv: tuple = DRAG_DAYS
    ddragd: tuple = DRAG_DAYS
    ddragt: tuple = DRAG_DAYS
    ddragq: tuple = (0,)*20
    vdifv: tuple = VDIF_DAYS
    vdifd: tuple = VDIF_DAYS
    vdift: tuple = VDIF_DAYS
    vdifq: tuple = (0,)*20
    tfil: float = .05
    # dstep-2.F NMDCOR: default false/false/false in the tintgr SPECIAL
    # dstep-2.F, unlike the unlinked standard-library dynamics/dstep.F.
    otpdif: bool = False
    oqpdif: bool = False
    ofrich: bool = False
    # dsetd-2.F NMHDIF: None means "inherit the scalar/global value".
    tefv_days: float | None = None
    tefd_days: float | None = None
    teft_days: float | None = None
    tefq_days: float | None = None
    orderk: tuple = (None,)*20
    tefolk_days: tuple = (None,)*20
    tefvk_days: tuple = (None,)*20
    tefdk_days: tuple = (None,)*20
    teftk_days: tuple = (None,)*20
    tefqk_days: tuple = (None,)*20
    ray0_days: float = 30.
    ray0d_days: float | None = None
    raylei_days: tuple = (None,)*20
    rayled_days: tuple = (None,)*20
    z_sclh_m: float = 8000.
    rz_sclh_m: float = 7000.
    rzofts_m: float | None = None
    oraycl: bool = False
    raycl0_days: float = 30.

    def __post_init__(self):
        values = _check_dissipation({f.name: getattr(self, f.name) for f in fields(self)},
                                    "dissipation")
        for name, value in values.items():
            object.__setattr__(self, name, value)

    def to_dict(self):
        """返回与配置校验/YAML 兼容的字典副本（tuple 字段转为 list）。"""
        return {
            f.name: list(val) if isinstance(val := getattr(self, f.name), tuple) else val
            for f in fields(self)
        }

    @property
    def nmdcor_enabled(self):
        """True when any NMDCOR correction switch is enabled."""
        return self.otpdif or self.oqpdif or self.ofrich


BASIC_FIELDS = frozenset({
    "cncep", "cncep2", "cecm", "calt", "kmo", "navg", "ozm", "osw", "onh", "osh", "ousez",
    "smooth_degree", "intermediates", "cbs0", "cbs"})
FORCING_FIELDS = frozenset({
    "out", "conversion", "cfm", "owall", "ovor", "odiv", "otmp", "ops", "osph", "khpr",
    "hamp", "xdil", "ydil", "xcnt", "ycnt", "kvpr", "vamp", "vdil", "vcnt",
    "oclassic", "real_heat", "real_heat_input", "real_heat_provenance", "azmannual", "legacy_index", "s2d"})
INTEGRATE_FIELDS = frozenset({
    "out", "days", "scale", "fast", "backend", "threads", "time_step", "dissipation",
    "constants", "basic_state",
    "steady", "steady_case", "steady_enabled", "initial", "initial_case",
    "initial_vordiv", "force_end_day", "terrain", "start_date", "end_date",
    "fsend", "init_window", "name", "checks", "history", "restart",
    "history_files", "history_defaults", "restart_schedule", "checks_all",
    "monitor", "tbar0", "day_length_seconds", "duration", "duration_unit",
    "calendar", "perpet"})
POST_FIELDS = frozenset({"opl", "fact", "filename", "netcdf", "nc_name",
                         "sources", "select", "pressure_levels_hpa",
                         "pressure_interpolation", "pressure_boundary",
                         "pressure_bcrit", "pressure_coordinate_name"})
POSTPROCESS_FIELDS = POST_FIELDS | {"groups"}
REDISTRIBUTE_FIELDS = frozenset({"cdr", "cfo", "owall", "oclassic",
                                 "nmax", "ntr", "lmax", "mmax", "kmax"})
TIME_STEP_FIELDS = frozenset(f.name for f in fields(TimeStep))
DISSIPATION_FIELDS = frozenset(f.name for f in fields(Dissipation))
HISTORY_ENTRY_FIELDS = frozenset({
    "file", "tintv", "tavrg", "tunit", "fact", "dfmt", "square", "psmlt",
    "start", "end", "xsel", "ysel", "zsel", "diur"})
INIT_WINDOW_FIELDS = frozenset({"tunit", "tinit", "dtbfr", "dtaftr"})
RESTART_SCHEDULE_FIELDS = frozenset({"file", "tintv", "tunit", "overwt", "start"})
CONFIG_FIELDS = frozenset({"schema_version", "basic", "forcing", "integrate",
                           "postprocess", "redistribute"})
WORKFLOW_FILES = frozenset({"manifest.json", "stdout.log", "stderr.log"})
RESERVED_OUTPUTS = frozenset({"steps.csv", "run.json", "basic_pressure.npy", "resume_state.npz"}) | WORKFLOW_FILES


def is_daily_output(name):
    return isinstance(name, str) and re.fullmatch(r"day\d+\.npz", name) is not None


def output_name_conflicts(name, extra=()):
    return (name in RESERVED_OUTPUTS or is_daily_output(name)
            or name in {item for item in extra if item is not None})


def dissipation_record(settings, *, full=False):
    """Old run.json keeps its original 11 dissipation fields by default."""
    base = ("order", "tefold_days", "ddragv", "ddragd", "ddragt", "ddragq",
            "vdifv", "vdifd", "vdift", "vdifq", "tfil")
    record = {name: getattr(settings, name) for name in base}
    if full:
        for item in fields(Dissipation):
            if item.name not in record:
                record[item.name] = getattr(settings, item.name)
        return record
    defaults = Dissipation()
    for item in fields(Dissipation):
        if item.name in record:
            continue
        value = getattr(settings, item.name)
        if value != getattr(defaults, item.name):
            record[item.name] = value
    return record


def _validate_time_step(values, path):
    _check_time_step(values, path)


def _validate_dissipation(values, path):
    _check_dissipation(values, path)


def _validate_constants(values, path):
    """NMPCON constants: all optional, positive finite, no derived overrides."""
    if values is None:
        _fail(path, "must be an object")
    _unknown(values, CONSTANT_FIELDS, path)
    for name in CONSTANT_FIELDS:
        if name in values:
            _number(values[name], f"{path}.{name}", low=0, low_open=True)


def _validate_basic(section, path, stage):
    _unknown(section, BASIC_FIELDS, path)
    for key in ("cncep", "cncep2", "cecm", "calt", "cbs0", "cbs", "intermediates"):
        _path(section.get(key), f"{path}.{key}")
    cncep, cecm = section.get("cncep"), section.get("cecm")
    if (cncep is None) == (cecm is None):
        _fail(f"{path}.cncep", "provide exactly one of cncep and cecm")
    for key in ("kmo", "navg"):
        if key in section:
            _integer(section[key], f"{path}.{key}", 1, 12)
    for key in ("ozm", "osw", "onh", "osh"):
        if key in section:
            _boolean(section[key], f"{path}.{key}")
    if "smooth_degree" in section and section["smooth_degree"] is not None:
        _integer(section["smooth_degree"], f"{path}.smooth_degree", 1, 42)
    if "ousez" in section and section["ousez"] is not None:
        _boolean(section["ousez"], f"{path}.ousez")
    if cecm is not None:
        if section.get("cncep2") is not None:
            _fail(f"{path}.cncep2", "ERA40 has no standalone Ps input; cncep2 is NCEP-only")
        if section.get("ousez") is not None:
            _fail(f"{path}.ousez", "ERA40 has no OUSEZ switch")
        if section.get("calt") is None:
            _fail(f"{path}.calt", "required for the ERA40 topography and SLP chain")
    else:
        usez = True if section.get("ousez") is None else section["ousez"]
        if usez and section.get("calt") is None:
            _fail(f"{path}.calt", "required to derive surface pressure from Z")
        if not usez and section.get("cncep2") is None:
            _fail(f"{path}.cncep2", "ousez=false requires the standalone NCEP Ps climatology")
    if stage in ("basic", "run") and section.get("cbs0") is None and section.get("cbs") is None:
        _fail(path, "basic needs cbs0 or cbs")
    if cecm is None and section.get("cncep2") is not None:
        usez = True if section.get("ousez") is None else section["ousez"]
        if usez:
            _fail(f"{path}.cncep2", "cncep2 is only used when ousez=false")


def _validate_forcing(section, path, integration, stage):
    _unknown(section, FORCING_FIELDS, path)
    if section.get("out") is None:
        _fail(f"{path}.out", "is required")
    _path(section["out"], f"{path}.out", optional=False)
    if "conversion" in section:
        from .forcing_conversion import validate_conversion
        if set(section) - {"out", "conversion"}:
            _fail(path, "conversion is mutually exclusive with forcing generator fields")
        validate_conversion(section["conversion"], f"{path}.conversion")
        if integration.get("steady_case", 1) != 1 and not integration.get("steady"):
            _fail("integrate.steady_case", "converted forcing output has one case")
        return
    _path(section.get("cfm"), f"{path}.cfm")
    pattern = section.get("real_heat")
    deferred = section.get("real_heat_input")
    if "real_heat_input" in section:
        from .real_heating_input import validate_real_heating_input
        if "real_heat" in section or "real_heat_provenance" in section:
            _fail(f"{path}.real_heat_input", "conflicts with real_heat or real_heat_provenance")
        validate_real_heating_input(deferred, f"{path}.real_heat_input")
    if isinstance(pattern, list):
        _list(pattern, f"{path}.real_heat", length=64)
        for j, row in enumerate(pattern):
            _list(row, f"{path}.real_heat[{j}]", length=128)
            for i, value in enumerate(row):
                _finite(value, f"{path}.real_heat[{j}][{i}]")
    else:
        _path(pattern, f"{path}.real_heat")
    if "real_heat_provenance" in section:
        provenance = section["real_heat_provenance"]
        if not isinstance(provenance, dict):
            _fail(f"{path}.real_heat_provenance", "must be a JSON object")
        try:
            json.dumps(provenance, allow_nan=False)
        except (TypeError, ValueError) as exc:
            _fail(f"{path}.real_heat_provenance", f"must contain finite JSON values ({exc})")
        if pattern is None:
            _fail(f"{path}.real_heat_provenance", "requires real_heat")
    for key in ("owall", "ovor", "odiv", "otmp", "ops", "osph", "oclassic", "legacy_index"):
        if key in section:
            _boolean(section[key], f"{path}.{key}")
    khpr = section.get("khpr", 1)
    _integer(khpr, f"{path}.khpr")
    _choice(khpr, (1, 2, 5), f"{path}.khpr")
    for key in ("hamp", "xdil", "ydil", "xcnt", "ycnt", "s2d"):
        if key in section:
            _finite(section[key], f"{path}.{key}")
    if section.get("s2d", 86400.) <= 0:
        _fail(f"{path}.s2d", "must be > 0")
    if khpr == 1:
        for key in ("xdil", "ydil"):
            if section.get(key, {"xdil": 10., "ydil": 30.}[key]) <= 0:
                _fail(f"{path}.{key}", "must be > 0 for khpr=1")
    elif khpr == 2 and section.get("ydil", 30.) <= 0:
        _fail(f"{path}.ydil", "must be > 0 for khpr=2")
    if khpr == 5 and pattern is None and deferred is None:
        _fail(f"{path}.real_heat", "khpr=5 requires a pattern or real_heat_input")
    if khpr != 5 and (pattern is not None or deferred is not None):
        _fail(f"{path}.real_heat_input" if deferred is not None else f"{path}.real_heat",
              "only used with khpr=5")
    if section.get("legacy_index", False) and khpr != 5:
        _fail(f"{path}.legacy_index", "only valid with khpr=5")
    kvpr = section.get("kvpr", 2)
    _integer(kvpr, f"{path}.kvpr")
    _choice(kvpr, (1, 2, 3, 5), f"{path}.kvpr")
    for key in ("vamp", "vdil", "vcnt"):
        if key in section:
            _finite(section[key], f"{path}.{key}")
    az = section.get("azmannual")
    if az is not None:
        values = _list(az, f"{path}.azmannual", length=20)
        for index, item in enumerate(values):
            _finite(item, f"{path}.azmannual[{index}]")
    if kvpr == 5 and az is None:
        _fail(f"{path}.azmannual", "kvpr=5 requires 20 values bottom to top")
    if kvpr != 5 and az is not None:
        _fail(f"{path}.azmannual", "only used with kvpr=5")
    if stage == "run" and section.get("oclassic", True) is False and not integration.get("steady"):
        _fail(f"{path}.oclassic", "non-CLASSIC forcing needs explicit integrate.steady; generate it as a separate stage")


def _validate_init_window(window, path, policy=None):
    _unknown(window, INIT_WINDOW_FIELDS, path)
    unit = window.get("tunit", "DAY")
    _text(unit, f"{path}.tunit")
    _choice(unit.upper(), UNITS, f"{path}.tunit")
    if policy is not None and unit != unit.upper():
        _fail(f"{path}.tunit", "must be uppercase for original calendar policy")
    if "tinit" in window:
        _date_value(window["tinit"], f"{path}.tinit", policy)
    for key in ("dtbfr", "dtaftr"):
        _number(window.get(key, 0), f"{path}.{key}", low=0)


def _validate_history_bound(value, path, policy=None):
    """Validate optional NMHIST/NMHISD START/END dates.

    The value is a six-integer date or null.  A negative first component is
    the original sentinel (START=registration time, END=no end), so it is not
    passed to calendar conversion; remaining components are ignored by the
    original model in that case.
    """
    if value is None:
        return None
    _list(value, path, length=6)
    if any(isinstance(item, bool) or not isinstance(item, int) for item in value):
        _fail(path, "needs six integers [year, month, day, hour, minute, second]")
    if value[0] < 0:
        return None
    if not 1 <= value[1] <= 12:
        _fail(path, "month must be in 1..12")
    if not 1 <= value[2] <= 31:
        _fail(path, "day must be in 1..31")
    if not 0 <= value[3] <= 23:
        _fail(path, "hour must be in 0..23")
    if not 0 <= value[4] <= 59:
        _fail(path, "minute must be in 0..59")
    if not 0 <= value[5] <= 59:
        _fail(path, "second must be in 0..59")
    _date_value(list(value), path, policy)
    return value


def _validate_history_entry(entry, path, policy=None):
    _unknown(entry, HISTORY_ENTRY_FIELDS, path)
    if "file" in entry:
        _local(entry["file"], f"{path}.file")
    if "tintv" in entry:
        _number(entry["tintv"], f"{path}.tintv", low=0, low_open=True)
    if "tavrg" in entry:
        _finite(entry["tavrg"], f"{path}.tavrg")
    if "tunit" in entry:
        unit = _text(entry["tunit"], f"{path}.tunit")
        _choice(unit.upper(), CALENDAR_UNITS, f"{path}.tunit")
        if policy is not None and unit != unit.upper():
            _fail(f"{path}.tunit", "must be uppercase for original calendar policy")
    if "fact" in entry:
        _finite(entry["fact"], f"{path}.fact")
    if "dfmt" in entry:
        dfmt = _text(entry["dfmt"], f"{path}.dfmt")
        if dfmt not in ("UR4", "UR8"):
            _fail(f"{path}.dfmt",
                  "only unformatted Gtool3 UR4/UR8 is supported; formatted ASCII is not implemented")
    if "square" in entry:
        _boolean(entry["square"], f"{path}.square")
    if "psmlt" in entry:
        _boolean(entry["psmlt"], f"{path}.psmlt")
    if "start" in entry:
        _validate_history_bound(entry["start"], f"{path}.start", policy)
    if "end" in entry:
        _validate_history_bound(entry["end"], f"{path}.end", policy)
    for key in ("xsel", "ysel", "zsel"):
        if key in entry:
            _integer(entry[key], f"{path}.{key}")
    if "diur" in entry:
        _integer(entry["diur"], f"{path}.diur")
    return entry


def _validate_calendar(section, path):
    from .calendar_policy import CALENDAR_FIELDS
    if "calendar" in section:
        calendar = section["calendar"]
        if not isinstance(calendar, dict):
            _fail(f"{path}.calendar", "must be an object")
        _unknown(calendar, CALENDAR_FIELDS, f"{path}.calendar")
        for name in ("oauto", "ogrego", "oideal", "operpt"):
            if name in calendar:
                _boolean(calendar[name], f"{path}.calendar.{name}")
        for name in ("idaymo", "imonyr", "isecmn", "iminhr", "ihrday"):
            if name in calendar:
                _integer(calendar[name], f"{path}.calendar.{name}", 1)
        if "iyrpp" in calendar:
            _integer(calendar["iyrpp"], f"{path}.calendar.iyrpp", 0)
        if "imonpp" in calendar:
            _integer(calendar["imonpp"], f"{path}.calendar.imonpp", 1)
            if calendar["imonpp"] > 12:
                _fail(f"{path}.calendar.imonpp", "must be in 1..12")
        if "idaypp" in calendar:
            _integer(calendar["idaypp"], f"{path}.calendar.idaypp", 1)
            if calendar["idaypp"] > 31:
                _fail(f"{path}.calendar.idaypp", "must be in 1..31")
        for name, default in (("isecmn", 60), ("iminhr", 60), ("ihrday", 24)):
            if name in calendar and calendar[name] != default:
                _fail(f"{path}.calendar.{name}",
                      "nonstandard NMCALN clock factors are deferred and not supported in workflows")
    if "perpet" in section and section["perpet"] is not None:
        values = _list(section["perpet"], f"{path}.perpet", length=6)
        for index, item in enumerate(values):
            if isinstance(item, bool) or not isinstance(item, int):
                _fail(f"{path}.perpet[{index}]",
                      "needs six integers [year, month, day, hour, minute, second]")
        if values[0] >= 0:
            if not 1 <= values[1] <= 12:
                _fail(f"{path}.perpet[1]", "month must be in 1..12")
            if not 1 <= values[2] <= 31:
                _fail(f"{path}.perpet[2]", "day must be in 1..31")


def _validate_integrate(section, path, stage):
    _unknown(section, INTEGRATE_FIELDS, path)
    _validate_calendar(section, path)
    from .calendar_policy import policy_from_integration
    try:
        policy = policy_from_integration(section)
    except ValueError as exc:
        _fail(path, str(exc))
    if stage in ("integrate", "postprocess", "run") and "out" not in section:
        _fail(f"{path}.out", "is required")
    if "out" in section:
        _path(section["out"], f"{path}.out", optional=False)
    for key in ("basic_state", "steady", "initial"):
        if section.get(key) == "":
            _fail(f"{path}.{key}", "must be a path or null, not an empty string")
        _path(section.get(key), f"{path}.{key}")
    terrain = section.get("terrain")
    if terrain is not None and terrain != "":
        _path(terrain, f"{path}.terrain")
    if "terrain" in section and not isinstance(terrain, (str, os.PathLike)) and terrain is not None:
        _fail(f"{path}.terrain", "must be a path or null")
    if "days" in section:
        _integer(section["days"], f"{path}.days", 1)
    if "scale" in section:
        _finite(section["scale"], f"{path}.scale")
    for key in ("fast", "steady_enabled", "initial_vordiv", "checks", "checks_all", "monitor"):
        if key in section:
            _boolean(section[key], f"{path}.{key}")
    if "backend" in section:
        backend = _text(section["backend"], f"{path}.backend")
        _choice(backend, ("auto", "cpp", "python"), f"{path}.backend")
    if "threads" in section and section["threads"] is not None:
        _integer(section["threads"], f"{path}.threads", 1)
    for key in ("steady_case", "initial_case"):
        if key in section:
            _integer(section[key], f"{path}.{key}", 1)
    if "name" in section:
        _text(section["name"], f"{path}.name")
    if "time_step" in section:
        _validate_time_step(section["time_step"], f"{path}.time_step")
    if "dissipation" in section:
        _validate_dissipation(section["dissipation"], f"{path}.dissipation")
    if "constants" in section:
        _validate_constants(section["constants"], f"{path}.constants")
    for key in ("start_date", "end_date"):
        if section.get(key) is not None:
            _date_value(section[key], f"{path}.{key}", policy)
    if section.get("duration") is not None:
        _finite(section["duration"], f"{path}.duration")
    if "duration_unit" in section:
        unit = _text(section["duration_unit"], f"{path}.duration_unit")
        _choice(unit.upper(), CALENDAR_UNITS, f"{path}.duration_unit")
        if policy is not None and unit != unit.upper():
            _fail(f"{path}.duration_unit", "must be uppercase for original calendar policy")
    active_duration = section.get("duration") is not None and section["duration"] >= 0
    if active_duration or section.get("end_date") is not None:
        from .calendar import date, integration_seconds
        origin = date(section.get("start_date") or [0, 1, 1, 0, 0, 0], policy)
        duration_unit = section.get("duration_unit", "DAY")
        if (policy is not None and policy.perpetual and active_duration
                and duration_unit.upper() in ("MON", "YEAR")):
            _fail(f"{path}.duration_unit",
                  "OPERPT/PERPET with MON/YEAR duration is not supported in workflows")
        stop = integration_seconds(
            origin, end_date=section.get("end_date"), duration=section.get("duration"),
            duration_unit=duration_unit, policy=policy)
        time_path = f"{path}.duration" if active_duration else f"{path}.end_date"
        if stop <= 0:
            _fail(time_path, "must follow start_date")
        if stop % 86400:
            _fail(time_path, "must be a whole number of days after start_date")
        if "days" in section and section["days"] != stop // 86400:
            _fail(f"{path}.days", f"conflicts with {time_path} ({int(stop // 86400)} days)")
    if "force_end_day" in section and section["force_end_day"] is not None:
        _number(section["force_end_day"], f"{path}.force_end_day", low=0, low_open=True)
    fsend = section.get("fsend")
    if fsend is not None:
        _list(fsend, f"{path}.fsend", length=6)
        if any(isinstance(x, bool) or not isinstance(x, int) for x in fsend):
            _fail(f"{path}.fsend", "needs six integers [year, month, day, hour, minute, second]")
        if fsend[0] >= 0:
            _date_value(list(fsend), f"{path}.fsend", policy)
            from .calendar import date, seconds
            origin = date(section.get("start_date") or [0, 1, 1, 0, 0, 0], policy)
            if seconds(origin, date(list(fsend), policy), policy=policy) <= 0:
                _fail(f"{path}.fsend", "must be after start_date")
            if section.get("force_end_day") is not None:
                _fail(f"{path}.fsend", "use fsend or force_end_day, not both")
    if section.get("init_window") is not None:
        _validate_init_window(section["init_window"], f"{path}.init_window", policy)
    history = section.get("history")
    if history is not None:
        from .gtool import ITEMS
        _list(history, f"{path}.history")
        for index, name in enumerate(history):
            if name not in ITEMS:
                _fail(f"{path}.history[{index}]", f"unknown history field {name!r}")
        if len(set(history)) != len(history):
            _fail(f"{path}.history", "duplicate history field")
    restart = section.get("restart", "restart.npz")
    if restart is not None:
        _local(restart, f"{path}.restart")
        if not restart.endswith(".npz"):
            _fail(f"{path}.restart", "must end in .npz")
        if is_daily_output(restart):
            _fail(f"{path}.restart", "conflicts with a daily output filename")
    history_defaults = section.get("history_defaults")
    if history_defaults is not None:
        _validate_history_entry(history_defaults, f"{path}.history_defaults", policy)
        if "square" in history_defaults:
            _fail(f"{path}.history_defaults.square",
                  "SQUARE is NMHIST-only and cannot be set in history_defaults")
        if not section.get("history_files"):
            _fail(f"{path}.history_defaults", "requires history_files")
    from .gtool import ITEMS
    history_files = section.get("history_files")
    files = {}
    if history_files is not None:
        if not isinstance(history_files, dict):
            _fail(f"{path}.history_files", "must be an object")
        for field, entry in history_files.items():
            field_path = f"{path}.history_files.{field}"
            if field not in ITEMS:
                _fail(field_path, f"unknown history field {field!r}")
            if not isinstance(entry, dict):
                _fail(field_path, "must be an object")
            _validate_history_entry(entry, field_path, policy)
            effective = {"file": field} | dict(history_defaults or {}) | entry
            file = effective.get("file", field)
            _local(file, f"{field_path}.file")
            if is_daily_output(file):
                _fail(f"{field_path}.file", "conflicts with a daily output filename")
            unit = str(effective.get("tunit", "DAY")).upper()
            if unit not in CALENDAR_UNITS:
                _fail(f"{field_path}.tunit", f"must be one of {', '.join(CALENDAR_UNITS)}")
            if policy is not None and policy.perpetual and unit in ("MON", "YEAR"):
                _fail(f"{field_path}.tunit",
                      "OPERPT/PERPET with MON/YEAR history units is not supported in workflows")
            if unit in ("MON", "YEAR"):
                avg = effective.get("tavrg", 1)
                if int(avg) != avg:
                    _fail(f"{field_path}.tavrg", "calendar averaging windows need whole months or years")
            if file in files:
                _fail(f"{field_path}.file", f"duplicates history file of {files[file]}")
            files[file] = field
    schedule = section.get("restart_schedule")
    ck_name = None
    if schedule is not None:
        spath = f"{path}.restart_schedule"
        _unknown(schedule, RESTART_SCHEDULE_FIELDS, spath)
        ck_name = schedule.get("file", "Restart.amat")
        _local(ck_name, f"{spath}.file")
        _number(schedule.get("tintv", 1), f"{spath}.tintv", low=0, low_open=True)
        unit = _text(schedule.get("tunit", "MON"), f"{spath}.tunit")
        _choice(unit.upper(), CALENDAR_UNITS, f"{spath}.tunit")
        if policy is not None and unit != unit.upper():
            _fail(f"{spath}.tunit", "must be uppercase for original calendar policy")
        if policy is not None and policy.perpetual and unit.upper() in ("MON", "YEAR"):
            _fail(f"{spath}.tunit",
                  "OPERPT/PERPET with MON/YEAR restart schedule units is not supported in workflows")
        if "overwt" in schedule:
            _boolean(schedule["overwt"], f"{spath}.overwt")
        if "start" in schedule:
            _validate_history_bound(schedule["start"], f"{spath}.start", policy)
    reserved = {restart} if restart is not None else set()
    if ck_name is not None and output_name_conflicts(ck_name, reserved):
        _fail(f"{path}.restart_schedule.file", "conflicts with another output filename")
    if ck_name is not None:
        reserved.add(ck_name)
    for file, field in files.items():
        if output_name_conflicts(file, reserved):
            _fail(f"{path}.history_files.{field}.file", f"conflicts with output filename {file!r}")
    if "tbar0" in section and section["tbar0"] is not None:
        _number(section["tbar0"], f"{path}.tbar0", low=0, low_open=True)
    if "day_length_seconds" in section:
        _number(section["day_length_seconds"], f"{path}.day_length_seconds", low=0, low_open=True)


def _validate_post_options(options, path):
    _unknown(options, POST_FIELDS, path)
    for key in ("opl", "netcdf"):
        if key in options:
            _boolean(options[key], f"{path}.{key}")
    for key in ("filename", "nc_name"):
        if key in options:
            _local(options[key], f"{path}.{key}")
    if "fact" in options:
        fact = options["fact"]
        from .io import FIELDS
        if not isinstance(fact, dict):
            _fail(f"{path}.fact", "must map variable names to numbers")
        for name, value in fact.items():
            if name not in FIELDS:
                _fail(f"{path}.fact.{name}", "unknown output variable")
            _finite(value, f"{path}.fact.{name}")
    if options.get("pressure_levels_hpa") is not None:
        levels = _list(options["pressure_levels_hpa"], f"{path}.pressure_levels_hpa")
        if not levels:
            _fail(f"{path}.pressure_levels_hpa", "must not be empty")
        if len(levels) > 100:
            _fail(f"{path}.pressure_levels_hpa", "must contain at most 100 values")
        for index, value in enumerate(levels):
            _number(value, f"{path}.pressure_levels_hpa[{index}]", low=0, low_open=True)
        try:
            stored_levels = [struct.unpack(">f", struct.pack(">f", float(value)))[0]
                             for value in levels]
        except (OverflowError, struct.error):
            _fail(f"{path}.pressure_levels_hpa", "values must fit finite single-precision storage")
        if any(not math.isfinite(value) or value <= 0 for value in stored_levels):
            _fail(f"{path}.pressure_levels_hpa", "values must remain positive in single-precision storage")
        if any(left <= right for left, right in zip(stored_levels, stored_levels[1:])):
            _fail(f"{path}.pressure_levels_hpa", "must be strictly descending")
    if "pressure_interpolation" in options:
        value = _text(options["pressure_interpolation"], f"{path}.pressure_interpolation")
        _choice(value, ("linear", "spline"), f"{path}.pressure_interpolation")
    if "pressure_boundary" in options:
        value = _text(options["pressure_boundary"], f"{path}.pressure_boundary")
        _choice(value, ("gt2gr", "spintp"), f"{path}.pressure_boundary")
    if "pressure_bcrit" in options:
        _finite(options["pressure_bcrit"], f"{path}.pressure_bcrit")
    if "pressure_coordinate_name" in options:
        from .pressure import normalize_coordinate_name
        try:
            normalize_coordinate_name(options["pressure_coordinate_name"])
        except ValueError as exc:
            _fail(f"{path}.pressure_coordinate_name", str(exc))
    if "sources" in options:
        sources = options["sources"]
        from .io import FIELDS
        if not isinstance(sources, dict) or not sources:
            _fail(f"{path}.sources", "must map variable names to Gtool paths")
        for name, value in sources.items():
            if name not in FIELDS:
                _fail(f"{path}.sources.{name}", "unknown output variable")
            _path(value, f"{path}.sources.{name}", optional=False)
    if "select" in options:
        from .io import FIELDS
        select = _list(options["select"], f"{path}.select")
        if not select:
            _fail(f"{path}.select", "must not be empty")
        for index, name in enumerate(select):
            if name not in FIELDS:
                _fail(f"{path}.select[{index}]", f"unknown output variable {name!r}")
        if len(set(select)) != len(select):
            _fail(f"{path}.select", "duplicate output variable")
    return options


def _validate_postprocess(section, path, config):
    _unknown(section, POSTPROCESS_FIELDS, path)
    options = {k: v for k, v in section.items() if k != "groups"}
    _validate_post_options(options, path)
    groups = section.get("groups", [{}])
    _list(groups, f"{path}.groups")
    if not groups:
        _fail(f"{path}.groups", "must not be empty")
    history_files = (config.get("integrate") or {}).get("history_files") or {}
    seen_filenames, seen_nc = {}, {}
    for index, group in enumerate(groups):
        gpath = f"{path}.groups[{index}]"
        if not isinstance(group, dict):
            _fail(gpath, "must be an object")
        _validate_post_options(group, gpath)
        effective = options | group
        pressure_option_keys = ("pressure_levels_hpa", "pressure_interpolation",
                                "pressure_boundary", "pressure_bcrit",
                                "pressure_coordinate_name")
        if effective.get("opl", True) is False and (
                any(key in effective for key in pressure_option_keys)):
            _fail(gpath, "pressure-level options require opl=true")
        if ("pressure_bcrit" in effective
                and effective.get("pressure_boundary", "gt2gr") != "spintp"):
            _fail(f"{gpath}.pressure_bcrit",
                  "pressure_bcrit requires pressure_boundary='spintp'")
        select = effective.get("select")
        sources = effective.get("sources")
        if select is not None:
            if sources is not None:
                missing = [name for name in select if name not in sources]
                if missing:
                    _fail(f"{gpath}.select", f"variables not in sources: {', '.join(missing)}")
            elif history_files:
                missing = [name for name in select if name not in history_files]
                if missing:
                    _fail(f"{gpath}.select", f"variables not in history_files: {', '.join(missing)}")
            else:
                _fail(f"{gpath}.select", "needs sources or integrate.history_files")
        filename = effective.get("filename", "result.grd")
        if filename in seen_filenames:
            _fail(f"{gpath}.filename", f"duplicates output of group {seen_filenames[filename]}")
        seen_filenames[filename] = index
        if effective.get("netcdf", True):
            nc_name = effective.get("nc_name", "prediction.nc")
            if nc_name in seen_nc:
                _fail(f"{gpath}.nc_name", f"duplicates NetCDF output of group {seen_nc[nc_name]}")
            seen_nc[nc_name] = index


def _validate_redistribute(section, path):
    _unknown(section, REDISTRIBUTE_FIELDS, path)
    for key in ("cdr", "cfo"):
        if section.get(key) is None:
            _fail(f"{path}.{key}", "is required")
        _path(section[key], f"{path}.{key}", optional=False)
    for key in ("owall", "oclassic"):
        if key in section:
            _boolean(section[key], f"{path}.{key}")
    nmax = section.get("nmax", 42)
    _integer(nmax, f"{path}.nmax", 1, 42)
    ntr = section.get("ntr", nmax)
    lmax = section.get("lmax", nmax)
    mmax = section.get("mmax", nmax)
    kmax = section.get("kmax", 20)
    for key, value in (("ntr", ntr), ("lmax", lmax), ("mmax", mmax)):
        _integer(value, f"{path}.{key}", 1, 42)
    _integer(kmax, f"{path}.kmax", 1, 20)
    if not (1 <= ntr <= mmax <= nmax and 1 <= lmax <= nmax):
        _fail(f"{path}.ntr", "need 1 <= ntr <= mmax <= nmax and 1 <= lmax <= nmax")


def validate_config(config, stage=None):
    """在创建输出或触碰文件前校验所有已出现的配置段。

    Parameters
    ----------
    config : dict
        待校验的原始试验配置字典（不会在此处解析或改写路径）。
    stage : str, optional
        若指定，额外校验该阶段必需的配置段。

    Returns
    -------
    dict
        校验通过后返回原配置字典。

    Raises
    ------
    ConfigError
        存在未知字段、非法类型、越界数值或字段冲突时抛出。
    """
    if stage is not None and stage not in {"basic", "forcing", "integrate",
                                           "postprocess", "redistribute", "run"}:
        _fail("$", f"unknown stage {stage!r}")
    if not isinstance(config, dict):
        _fail("$", "configuration must be a JSON object")
    extra = sorted(set(config) - CONFIG_FIELDS)
    if extra:
        _fail("$", f"unknown section(s) {', '.join(extra)}")
    if "schema_version" in config:
        version = config["schema_version"]
        if isinstance(version, bool) or not isinstance(version, int) or version != 1:
            _fail("schema_version", "must be 1", expected=1, actual=version)
    if stage == "basic" and "basic" not in config:
        _fail("$", "stage basic needs a basic section")
    if stage == "forcing" and "forcing" not in config:
        _fail("$", "stage forcing needs a forcing section")
    if stage in ("integrate", "postprocess", "run") and "integrate" not in config:
        _fail("$", f"stage {stage} needs an integrate section")
    if stage == "redistribute" and "redistribute" not in config:
        _fail("$", "stage redistribute needs a redistribute section")
    if "basic" in config:
        _validate_basic(config["basic"], "basic", stage)
    integration = config.get("integrate") or {}
    if "integrate" in config:
        _validate_integrate(config["integrate"], "integrate", stage)
    if "forcing" in config:
        _validate_forcing(config["forcing"], "forcing", integration, stage)
    if "postprocess" in config:
        _validate_postprocess(config["postprocess"], "postprocess", config)
    if "redistribute" in config:
        _validate_redistribute(config["redistribute"], "redistribute")
    return config
