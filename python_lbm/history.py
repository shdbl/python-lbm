"""NMHIST per-field Fortran sampling and Gtool3 output."""
from dataclasses import dataclass
from pathlib import Path
import math
import struct
from typing import Optional
import numpy as np
from .calendar import add,bucket,date,seconds,shift,unpack
from .gtool import ITEMS,UNITS,record


_HISTORY_RMISS = -999.0
RMISS = _HISTORY_RMISS


def _nint(value):
    """Fortran NINT: nearest integer with ties away from zero."""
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


def _fortran_mod_int(a, b):
    """Fortran integer MOD(a,b): sign follows a."""
    quotient = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        quotient = -quotient
    return a - quotient * b


def _absolute_seconds(when):
    """Absolute model seconds used by original GETTIM/DIURAV."""
    policy = getattr(when, "policy", None)
    if policy is not None:
        if hasattr(when, "_seconds"):
            return when._seconds()
        return policy.seconds_from_date(unpack(when))
    return seconds(date([0, 1, 1, 0, 0, 0]), when)


def _diur_longitudes(nx):
    """T42-style longitudes: DBLE(I-1)/DBLE(IMAX*MINT)*2.D0*PI."""
    return [((i / float(nx)) * 2.0) * math.pi for i in range(nx)]


def _diur_bins(grid, diur, time_seconds, seconds_per_day, seconds_per_hour,
               longitudes=None, ixsel=0):
    """Original DIURAV binning for a single-layer history field.

    DIURAV runs after XSEL/YSEL/ZSEL (and after PSMLT/SQUARE in the model)
    and before HSTADD accumulation.  The returned (bins, axis) pair is
    (None, None) for KMAXD != 1 or DIUR=0, so 3-D fields and the default
    path remain untouched.  Empty bins use the original RMISS=-999.
    Original out-of-range K writes (|DIUR|>hours/2 with a nondivisor)
    are dropped exactly as HSTADX ignores layers outside 1..KMAXD.
    """
    if diur == 0:
        return None, None
    data = np.asarray(grid)
    if data.ndim == 2:
        data = data[None, ...]
    if data.ndim != 3:
        raise ValueError("DIUR history fields need level/lat/lon data")
    if data.shape[0] != 1:
        return None, None
    _, ny, nx = data.shape
    if longitudes is None:
        alon = np.asarray(_diur_longitudes(nx), dtype=np.float64)
    else:
        alon = np.asarray(longitudes, dtype=np.float64)
        if alon.ndim != 1 or (ixsel == 0 and alon.shape != (nx,)):
            raise ValueError("longitudes must match the longitude grid size")
    if ixsel < 0 or (ixsel == 0 and alon.size != nx) or ixsel > alon.size:
        raise ValueError("ixsel exceeds the longitude array")
    day_seconds = int(seconds_per_day)
    hour_seconds = int(seconds_per_hour)
    kmaxd = max(day_seconds // (hour_seconds * abs(diur)), 1)
    idays = int(time_seconds / day_seconds)
    rsec = time_seconds - idays * day_seconds
    if _nint(rsec) >= day_seconds:
        rsec -= day_seconds
    dtype = data.dtype if np.issubdtype(data.dtype, np.floating) else np.float64
    out = np.full((kmaxd, ny, nx), RMISS, dtype=dtype)
    for i in range(nx):
        alon_i = float(alon[ixsel - 1] if ixsel > 0 else alon[i])
        isec = _nint(rsec + day_seconds * alon_i / (2.0 * math.pi))
        ihr = _nint(_fortran_mod_int(isec, day_seconds) / hour_seconds)
        if diur > 0 or _fortran_mod_int(ihr, abs(diur)) == 0:
            k = _nint(ihr / abs(diur)) + 1
            if k > kmaxd:
                k -= kmaxd
            if k != 1:
                if 1 <= k <= kmaxd:
                    out[k - 1, :, i] = data[0, :, i]
                out[0, :, i] = RMISS
            else:
                out[0, :, i] = data[0, :, i]
    return out, f"DIUR{kmaxd:02d}"


def _fortran_g10_4(value):
    """Format a REAL*8 value like the original HISIZE ``(G10.4)`` write."""
    value = float(value)
    if value == 0.0:
        return "0.000"
    sign = "-" if value < 0.0 else ""
    x = abs(value)
    exponent = math.floor(math.log10(x)) + 1
    if x < 0.1 or x >= 1.0e4:
        mantissa = x / (10.0 ** exponent)
        text = f"{mantissa:.4f}"
        if text == "1.0000":
            text = "0.1000"
            exponent += 1
        # gfortran 4.8.5 (G10.4) omits the leading zero for negative
        # scientific values: -0.02435 -> -.2435E-01.
        if sign and text.startswith("0."):
            text = text[1:]
        return f"{sign}{text}E{exponent:+03d}"
    decimals = max(0, 4 - exponent)
    return f"{sign}{x:.{decimals}f}"


def _selection_active(spec):
    return spec.xsel >= 0 or spec.ysel >= 0 or spec.zsel >= 0


def _latitude_coordinates(ny):
    if ny == 64:
        from .spectral import gauss64
        return np.arcsin(np.asarray(gauss64()[0][::-1], dtype=np.float64))
    return np.linspace(math.pi / 2, -math.pi / 2, ny, dtype=np.float64)


def _latitude_weights(ny):
    if ny == 64:
        from .spectral import gauss64
        return np.asarray(gauss64()[1][::-1], dtype=np.float64) / 2.0
    return np.full(ny, 1.0 / ny, dtype=np.float64)


def _vertical_coordinates(nk):
    if nk == 20:
        from .vertical import SIG
        return np.asarray(SIG, dtype=np.float64)
    if nk == 1:
        return np.asarray([1.0], dtype=np.float64)
    return None


def _vertical_weights(nk):
    if nk == 20:
        from .vertical import DS
        return np.asarray(DS, dtype=np.float64)
    if nk == 1:
        return np.ones(1, dtype=np.float64)
    return np.full(nk, 1.0 / nk, dtype=np.float64)


def _select_history(grid, spec):
    """Apply original X/Y/Z selection to one sampled field.

    Order follows HSTADD: XAVR/XSEL, then YAVR/YSEL, then ZAVR/ZSEL.
    XAVR/YAVR/ZAVR use the original DLON/DLAT/DSIG weights and skip the
    RMISS sentinel (-999) cell-by-cell, exactly as iavrg.F does.  The
    returned axis metadata mirrors HISIZE for gtool.record.
    """
    arr = np.asarray(grid, dtype=np.float64)
    if arr.ndim == 2:
        arr = arr[None, :, :]
    if arr.ndim != 3:
        raise ValueError("history selection expects a 2-D or 3-D field")
    nk, ny, nx = arr.shape

    # X axis
    if spec.xsel < 0:
        xaxis = ("GLON128", None, nx)
    elif spec.xsel == 0:
        weights = np.full(nx, 1.0 / nx, dtype=np.float64)
        valid = arr != _HISTORY_RMISS
        num = np.sum(np.where(valid, arr * weights, 0.0), axis=2, keepdims=True)
        den = np.sum(valid.astype(np.float64) * weights, axis=2, keepdims=True)
        arr = np.full(num.shape, _HISTORY_RMISS, dtype=np.float64)
        np.divide(num, den, out=arr, where=den > 0.0)
        xaxis = ("", "=AV", 1)
    else:
        if spec.xsel <= nx:
            arr = arr[..., spec.xsel - 1:spec.xsel].copy()
        else:
            arr = np.full((nk, ny, 1), _HISTORY_RMISS, dtype=np.float64)
        label = ("=" + _fortran_g10_4(2.0 * math.pi * (spec.xsel - 1) / nx)
                 if 1 <= spec.xsel <= nx else "=OUT")
        xaxis = ("", label, 1)

    # Y axis
    nk, ny, nx = arr.shape
    if spec.ysel < 0:
        yaxis = ("GGLA64", None, ny)
    elif spec.ysel == 0:
        weights = _latitude_weights(ny)
        valid = arr != _HISTORY_RMISS
        num = np.sum(np.where(valid, arr * weights[None, :, None], 0.0),
                     axis=1, keepdims=True)
        den = np.sum(valid.astype(np.float64) * weights[None, :, None],
                     axis=1, keepdims=True)
        arr = np.full(num.shape, _HISTORY_RMISS, dtype=np.float64)
        np.divide(num, den, out=arr, where=den > 0.0)
        yaxis = ("", "=AV", 1)
    else:
        if spec.ysel <= ny:
            arr = arr[:, spec.ysel - 1:spec.ysel, :].copy()
        else:
            arr = np.full((nk, 1, nx), _HISTORY_RMISS, dtype=np.float64)
        lat = _latitude_coordinates(ny)
        label = ("=" + _fortran_g10_4(lat[spec.ysel - 1])
                 if 1 <= spec.ysel <= ny else "=OUT")
        yaxis = ("", label, 1)

    # Z axis
    nk, ny, nx = arr.shape
    if spec.zsel < 0:
        zaxis = ("CSIG20" if nk == 20 else ("SFC1" if nk == 1 else f"LEV{nk}"), None, nk)
    elif spec.zsel == 0:
        weights = _vertical_weights(nk)
        valid = arr != _HISTORY_RMISS
        num = np.sum(np.where(valid, arr * weights[:, None, None], 0.0),
                     axis=0, keepdims=True)
        den = np.sum(valid.astype(np.float64) * weights[:, None, None],
                     axis=0, keepdims=True)
        arr = np.full(num.shape, _HISTORY_RMISS, dtype=np.float64)
        np.divide(num, den, out=arr, where=den > 0.0)
        zaxis = ("", "=AV", 1)
    else:
        if spec.zsel <= nk:
            arr = arr[spec.zsel - 1:spec.zsel, :, :].copy()
        else:
            arr = np.full((1, ny, nx), _HISTORY_RMISS, dtype=np.float64)
        coords = _vertical_coordinates(nk)
        label = ("=" + _fortran_g10_4(coords[spec.zsel - 1])
                 if coords is not None and 1 <= spec.zsel <= nk else "=OUT")
        zaxis = ("", label, 1)
    return arr, [xaxis, yaxis, zaxis]


def _history_bound(value, origin, path):
    """Validate an optional six-integer START/END date.

    A negative year is the original ``-999``-style sentinel for an
    unspecified bound (START=registration time, END=no end).  Dates use the
    same calendar policy as the model origin.
    """
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        values = tuple(value)
        if len(values) != 6 or any(isinstance(item, bool) or not isinstance(item, int)
                                    for item in values):
            raise ValueError(
                f"{path} needs six integers [year, month, day, hour, minute, second]")
    elif all(hasattr(value, name) for name in
             ("year", "month", "day", "hour", "minute", "second")):
        values = tuple(int(getattr(value, name)) for name in
                       ("year", "month", "day", "hour", "minute", "second"))
    else:
        raise ValueError(f"{path} needs six integers or null")
    if values[0] < 0:
        return None
    if not 1 <= values[1] <= 12:
        raise ValueError(f"{path} month must be in 1..12")
    if not 1 <= values[2] <= 31:
        raise ValueError(f"{path} day must be in 1..31")
    if not 0 <= values[3] <= 23:
        raise ValueError(f"{path} hour must be in 0..23")
    if not 0 <= values[4] <= 59:
        raise ValueError(f"{path} minute must be in 0..59")
    if not 0 <= values[5] <= 59:
        raise ValueError(f"{path} second must be in 0..59")
    policy = getattr(origin, "policy", None)
    try:
        date(values, policy)
    except Exception as exc:
        raise ValueError(f"invalid {path} ({exc})") from exc
    return values


@dataclass(frozen=True)
class HistoryEntry:
    file: str
    tintv: float = 1
    tavrg: float = 1
    tunit: str = "DAY"
    fact: float = 1.0
    dfmt: str = "UR4"
    square: bool = False
    psmlt: bool = False
    start: Optional[tuple] = None
    end: Optional[tuple] = None
    xsel: int = -1
    ysel: int = -1
    zsel: int = -1
    diur: int = 0


class History:
    def __init__(self, folder, origin, specs, defaults=None):
        # Match the original model's displayed start: CSS2YH normalizes the
        # NMTIME origin (including day 0 at a calendar boundary) before
        # TBEGIN/first-window bookkeeping.  The normalized date keeps the
        # original absolute model seconds as CalendarDate metadata, so the
        # display normalization never changes TBEGIN/TIMEM arithmetic even
        # at auto-calendar thresholds or noncanonical day-0 boundaries.
        origin = add(origin, 0)
        self.origin = origin
        self.spec = {}
        self.samples = {}
        self.last_output = {}
        self.phase = {}
        self.end = {}
        self.explicit_start = {}
        self.active = {}
        self.stopped = {}
        self.valid_seconds = {}
        self.diur_duration = {}
        self.diur_axis = {}
        self.folder = folder
        # NMHISD has no SQUARE field and config.validation rejects
        # history_defaults.square; keep the public History API consistent
        # instead of silently accepting a default that applies to NMHIST only.
        if defaults is not None and "square" in defaults:
            raise ValueError(
                "SQUARE is NMHIST-only and cannot be set in history_defaults")
        for field, options in specs.items():
            if field not in ITEMS:
                raise ValueError(f"unknown history field {field}")
            raw = dict(file=field)|dict(defaults or {})|options
            raw["start"] = _history_bound(raw.get("start"), origin, f"{field}.start")
            raw["end"] = _history_bound(raw.get("end"), origin, f"{field}.end")
            entry = HistoryEntry(**raw)
            if Path(entry.file).name!=entry.file or not entry.file:
                raise ValueError("history filenames must be local")
            if any(x.file==entry.file for x in self.spec.values()):
                raise ValueError("history variables need distinct files")
            if not math.isfinite(entry.tavrg):
                raise ValueError("tavrg must be finite")
            policy = getattr(origin, "policy", None)
            if (policy is not None and policy.perpetual
                    and entry.tunit.upper() in ("MON", "YEAR")):
                raise ValueError(
                    "OPERPT/PERPET with MON/YEAR history units is not supported in workflows")
            if not math.isfinite(entry.fact):
                raise ValueError("fact must be finite")
            if entry.dfmt not in ("UR4", "UR8"):
                raise ValueError("dfmt must be UR4 or UR8 (unformatted Gtool3)")
            if not isinstance(entry.square, bool):
                raise ValueError("square must be boolean")
            if not isinstance(entry.psmlt, bool):
                raise ValueError("psmlt must be boolean")
            for key in ("xsel", "ysel", "zsel"):
                value = getattr(entry, key)
                if isinstance(value, bool) or not isinstance(value, int):
                    raise ValueError(f"{key} must be integer")
            if isinstance(entry.diur, bool) or not isinstance(entry.diur, int):
                raise ValueError("diur must be an integer")
            policy = getattr(origin, "policy", None)
            phase = date(entry.start, policy) if entry.start is not None else origin
            end = date(entry.end, policy) if entry.end is not None else None
            bucket(phase,phase,entry.tintv,entry.tunit)
            shift(phase,abs(entry.tavrg),entry.tunit)
            self.spec[field] = entry
            self.phase[field] = phase
            self.end[field] = end
            self.explicit_start[field] = entry.start is not None
            self.last_output[field] = phase
            # HISTRZ activates immediately when registration TIME + |TAVRG|
            # already reaches TSTRTH; otherwise the first sample call that
            # reaches the threshold starts the accumulation window.
            initially_active = (
                entry.start is None
                or shift(origin, abs(entry.tavrg), entry.tunit) >= phase)
            self.active[field] = initially_active
            self.samples[field] = (
                (None, 0, origin, origin, 0.0) if initially_active
                else (None, 0, phase, phase, 0.0))
            self.stopped[field] = False
            self.diur_duration[field] = None
            self.diur_axis[field] = None
        policy = getattr(origin, "policy", None)
        self.seconds_per_day = getattr(policy, "seconds_per_day", 86400)
        self.seconds_per_hour = getattr(policy, "seconds_per_hour", 3600)
        self.origin_seconds = (
            _absolute_seconds(origin)
            if any(entry.diur for entry in self.spec.values()) else None)

    def sample(self, fields, clock, before, next_clock, terrain, final=False):
        time = add(self.origin,clock)
        next_time = add(self.origin,next_clock)
        dt = clock-before
        for field, spec in self.spec.items():
            if self.stopped[field]:
                continue
            phase = self.phase[field]
            end = self.end[field]
            # Clean END semantics: never emit a record whose output time is
            # after END, and stop before sampling past it.  The original
            # target binary flips INDEXH every step (ihist.F:212-214) and
            # keeps writing corrupted records; that defect is deliberately
            # not replicated here.
            if end is not None and next_time > end:
                self.stopped[field] = True
                self.samples[field] = (None, 0, phase, phase, 0.0)
                self.valid_seconds[field] = None
                self.diur_duration[field] = None
                self.diur_axis[field] = None
                continue
            acc,duration,begin,last,tdur = self.samples[field]
            vsec = self.valid_seconds.get(field)
            prev = self.last_output[field]
            activated_now = False
            if not self.active[field]:
                if shift(time, abs(spec.tavrg), spec.tunit) >= phase:
                    self.active[field] = True
                    acc,duration,begin,last,tdur = None,0,time,time,0.0
                    vsec = None
                    self.diur_duration[field] = None
                    activated_now = True
                else:
                    continue
            grid = fields[field]
            # SPSMLT: every PSMLT-enabled history field is multiplied by the
            # surface pressure field, including the single-layer p field itself
            # (original OPSMLT has no KMAXD>1 guard; t32 confirmed p*Ps = p^2).
            # POUT is not exposed: t37 found the target CLASSIC linear anomaly
            # mode makes POUT=.TRUE. 3-D history fields unusable
            # (unusable_classic_defect).  If the total-pressure architecture is
            # re-evaluated and POUT is added later, it would take priority and
            # require skipping this scaling for POUT=.TRUE. fields.
            if spec.psmlt:
                surface = fields.get("p")
                if surface is None:
                    raise ValueError("PSMLT requires surface pressure field 'p'")
                grid = grid * np.asarray(surface)
            if spec.square:
                if np.any(np.asarray(grid) == _HISTORY_RMISS):
                    grid = np.where(np.asarray(grid) != _HISTORY_RMISS,
                                    np.square(grid), grid)
                else:
                    grid = np.square(grid)
            selected = _selection_active(spec)
            original_nx = int(np.asarray(grid).shape[-1])
            axes = None
            if selected:
                grid, axes = _select_history(grid, spec)
                if vsec is None or vsec.shape != grid.shape:
                    vsec = np.zeros(grid.shape, dtype=np.float64)
            # DIURAV runs after PSMLT/SQUARE and after XSEL/YSEL/ZSEL,
            # before HSTADD accumulation.  When XSEL>0 the selected axis is
            # one column; original DIURAV still uses ALON(IXSEL) for it.
            diur_axis = None
            if spec.diur:
                if spec.xsel > 0:
                    bins, diur_axis = _diur_bins(
                        grid, spec.diur, self.origin_seconds + clock,
                        self.seconds_per_day, self.seconds_per_hour,
                        longitudes=_diur_longitudes(original_nx),
                        ixsel=spec.xsel)
                else:
                    bins, diur_axis = _diur_bins(
                        grid, spec.diur, self.origin_seconds + clock,
                        self.seconds_per_day, self.seconds_per_hour)
            else:
                bins = None
            self.diur_axis[field] = diur_axis
            if selected and diur_axis is not None:
                axes = (axes[0], axes[1], (diur_axis, None, bins.shape[0]))
            if dt>0 and not activated_now:
                # Original HISTAX always accumulates TDUR += DELTZ
                # (io/ihist.F:263-269), independently of the TAVRG sign.
                # Use that raw elapsed time only for HEAD(28); the averaging
                # weights below use TDELT=NINT(dt) (io/ihist.F:276-280,
                # io/ihsub.F:221-222).
                tdur += dt
                tdelt = _nint(dt)
                if bins is not None:
                    valid = bins != RMISS
                    if spec.tavrg == 0:
                        acc = np.where(valid, bins * spec.fact, RMISS)
                        duration = 0
                        begin = time
                        self.diur_duration[field] = None
                    elif spec.tavrg < 0:
                        scaled = np.where(valid, bins * spec.fact, 0.0)
                        weights = valid.astype(np.float64)
                        if acc is None:
                            acc, self.diur_duration[field] = scaled, weights
                        else:
                            acc = acc + scaled
                            self.diur_duration[field] += weights
                    else:
                        scaled = np.where(valid, bins * (tdelt * spec.fact), 0.0)
                        weights = np.where(valid, float(tdelt), 0.0)
                        if acc is None:
                            acc, self.diur_duration[field] = scaled, weights
                        else:
                            acc = acc + scaled
                            self.diur_duration[field] += weights
                        duration += tdelt
                    last = time
                elif selected:
                    valid = grid != _HISTORY_RMISS
                    if spec.tavrg == 0:
                        acc = np.where(valid, grid * spec.fact, _HISTORY_RMISS)
                        duration = 0
                        begin = time
                        vsec = None
                    elif spec.tavrg < 0:
                        scaled = np.where(valid, grid * spec.fact, 0.0)
                        acc = scaled.copy() if acc is None else acc + scaled
                        vsec = vsec + valid.astype(np.float64)
                    else:
                        scaled = np.where(valid, grid * (tdelt * spec.fact), 0.0)
                        acc = scaled if acc is None else acc + scaled
                        duration += tdelt
                        vsec = vsec + np.where(valid, float(tdelt), 0.0)
                    last = time
                else:
                    if spec.tavrg==0:
                        acc,duration,begin = grid*spec.fact,0,time
                    elif spec.tavrg<0:
                        scaled = grid*spec.fact
                        acc = scaled.copy() if acc is None else acc+scaled
                    else:
                        scaled = grid*(tdelt*spec.fact)
                        acc = scaled if acc is None else acc+scaled
                        duration += tdelt
                    last = time
            # The original HISTOU skips output/reset while TIME <= TPREVO.
            # This guard matters for a future START and keeps END-aligned
            # explicit configurations conservative.
            if (self.explicit_start[field] or end is not None) and next_time <= prev:
                self.samples[field] = (acc,duration,begin,last,tdur)
                self.valid_seconds[field] = vsec
                if end is not None and next_time == end:
                    self.stopped[field] = True
                continue
            past = bucket(phase,prev,spec.tintv,spec.tunit)
            due = bucket(phase,next_time,spec.tintv,spec.tunit)>past
            # Explicit START/END follows the original t28 snapshot behavior:
            # a TAVRG=0 snapshot is emitted on a due boundary/final only when
            # OOUT is true, not merely because the model is ending.  The
            # unconstrained legacy path keeps its pre-existing terminal-final
            # behavior unchanged.
            include_final = final and not (
                spec.tavrg == 0 and (self.explicit_start[field] or end is not None))
            if acc is not None and (due or include_final):
                midpoint = (add(begin,seconds(begin,next_time)/2)
                            if spec.tavrg > 0 and tdur > 0 else next_time)
                if self.diur_duration[field] is not None:
                    weights = self.diur_duration[field]
                    if spec.tavrg > 0:
                        value = np.divide(
                            acc, weights,
                            out=np.full(acc.shape, RMISS, dtype=acc.dtype),
                            where=weights > 0)
                    else:
                        value = np.where(weights > 0, acc, RMISS)
                elif diur_axis is not None:
                    value = acc
                elif selected:
                    if spec.tavrg > 0:
                        if vsec is None:
                            value = acc
                        else:
                            value = np.full(acc.shape, _HISTORY_RMISS,
                                            dtype=acc.dtype)
                            np.divide(acc, vsec, out=value, where=vsec > 0.0)
                    elif spec.tavrg < 0:
                        if vsec is None:
                            value = np.full(acc.shape, _HISTORY_RMISS)
                        else:
                            value = np.where(vsec > 0.0, acc, _HISTORY_RMISS)
                    else:
                        value = acc
                else:
                    if spec.tavrg > 0:
                        if duration:
                            value = acc/duration
                        else:
                            value = np.full(np.asarray(acc).shape,
                                            _HISTORY_RMISS,
                                            dtype=np.asarray(acc).dtype)
                    else:
                        value = acc
                with (self.folder/spec.file).open("ab") as stream:
                    precision = 8 if spec.dfmt == "UR8" else 4
                    if axes is None:
                        chunks = record(ITEMS[field],UNITS[field],value,midpoint,self.origin,
                                        begin,last,tdur,precision=precision,
                                        z_axis=diur_axis)
                    else:
                        chunks = record(ITEMS[field],UNITS[field],value,midpoint,self.origin,
                                        begin,last,tdur,precision=precision,axes=axes)
                    for chunk in chunks:
                        marker = struct.pack(">I",len(chunk))
                        stream.write(marker+chunk+marker)
                self.last_output[field] = next_time
                acc,duration,begin,tdur = None,0,next_time,0.0
                vsec = None
                self.diur_duration[field] = None
            elif (bucket(phase,shift(next_time,abs(spec.tavrg),spec.tunit),
                         spec.tintv,spec.tunit)<=past or spec.tavrg==0):
                acc,duration,begin,tdur = None,0,next_time,0.0
                vsec = None
                self.diur_duration[field] = None
            if end is not None and next_time == end:
                self.stopped[field] = True
            self.samples[field] = acc,duration,begin,last,tdur
            self.valid_seconds[field] = vsec
