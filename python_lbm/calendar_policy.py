"""Original CLASSIC calendar/clock policy for NMCALN and NMTIME.PERPET.

The module keeps the legacy proleptic-Gregorian helpers in ``calendar.py``
unchanged.  Instances of ``CalendarPolicy`` implement the documented CLASSIC
date/serial/seconds semantics, including the original auto-calendar thresholds
and month-carry quirks.  Dates are plain six-integer tuples so non-Gregorian
days such as ``2000/2/30`` and the fixed-365 ``day=0`` quirk remain representable.
"""
from dataclasses import dataclass, replace
import math
from typing import Optional

SECONDS_PER_MINUTE = 60
MINUTES_PER_HOUR = 60
HOURS_PER_DAY = 24
MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
CALENDAR_FIELDS = frozenset({
    "oauto", "ogrego", "oideal", "idaymo", "imonyr", "operpt",
    "iyrpp", "imonpp", "idaypp", "isecmn", "iminhr", "ihrday",
})
POLICY_TOP_FIELDS = frozenset({"calendar", "perpet"})
_TIME_UNITS = ("SEC", "MIN", "HOUR", "DAY", "MON", "YEAR")


def policy_from_integration(section):
    """Return the effective policy when integrate.calendar/perpet is in use.

    Existing configurations that omit both keys keep the legacy proleptic
    Gregorian path.  An explicit ``calendar`` mapping (even ``{}``) or a
    non-null ``perpet`` activates the original NMCALN/NMTIME defaults.
    Non-standard clock factors are intentionally rejected by model workflows
    until every 86400-second consumer is audited.
    """
    if not isinstance(section, dict):
        raise ValueError("integrate section must be an object")
    if section.get("calendar") is None and section.get("perpet") is None:
        return None
    policy = CalendarPolicy.from_config({
        key: section[key] for key in ("calendar", "perpet") if key in section
    })
    if (policy.seconds_per_minute, policy.minutes_per_hour, policy.hours_per_day) != (60, 60, 24):
        raise ValueError(
            "nonstandard NMCALN clock factors are deferred and not supported by model workflows")
    return policy


def _trunc_div(value, divisor):
    """Fortran integer division (truncation toward zero)."""
    quotient = abs(value) // abs(divisor)
    return quotient if (value < 0) == (divisor < 0) else -quotient


def _fortran_mod(value, divisor):
    return value - _trunc_div(value, divisor) * divisor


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


def _six(value):
    values = tuple(value)
    if len(values) != 6:
        raise ValueError("date needs [year, month, day, hour, minute, second]")
    return values


@dataclass(frozen=True)
class CalendarPolicy:
    """Effective NMCALN policy after NMTIME.PERPET precedence.

    Fields follow the original names but use Python spelling: ``auto`` is
    OAUTO, ``gregorian`` is OGREGO, ``ideal`` is OIDEAL, and so on.  The
    constructor assumes effective values; use ``from_config`` for the
    ``integrate.calendar`` / ``integrate.perpet`` mapping.
    """

    auto: bool = True
    gregorian: bool = True
    ideal: bool = False
    days_per_month: int = 30
    months_per_year: int = 12
    seconds_per_minute: int = 60
    minutes_per_hour: int = 60
    hours_per_day: int = 24
    perpetual: bool = False
    perpet_date: tuple = (0, 3, 21)
    calendar_perpetual: Optional[bool] = None
    calendar_perpet_date: Optional[tuple] = None

    def __post_init__(self):
        for name in ("auto", "gregorian", "ideal", "perpetual"):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"{name} must be a boolean")
        for name in ("days_per_month", "months_per_year", "seconds_per_minute",
                     "minutes_per_hour", "hours_per_day"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        date = tuple(self.perpet_date)
        if (len(date) != 3 or any(isinstance(v, bool) or not isinstance(v, int) for v in date)
                or date[0] < 0 or not 1 <= date[1] <= 12 or not 1 <= date[2] <= 31):
            raise ValueError("perpet_date must be [year, month, day] with year>=0")
        object.__setattr__(self, "perpet_date", date)
        if self.calendar_perpetual is None:
            object.__setattr__(self, "calendar_perpetual", self.perpetual)
        elif not isinstance(self.calendar_perpetual, bool):
            raise ValueError("calendar_perpetual must be a boolean")
        if self.calendar_perpet_date is None:
            object.__setattr__(self, "calendar_perpet_date", self.perpet_date)
        else:
            calendar_date = tuple(self.calendar_perpet_date)
            if (len(calendar_date) != 3
                    or any(isinstance(v, bool) or not isinstance(v, int)
                           for v in calendar_date)
                    or calendar_date[0] < 0 or not 1 <= calendar_date[1] <= 12
                    or not 1 <= calendar_date[2] <= 31):
                raise ValueError(
                    "calendar_perpet_date must be [year, month, day] with year>=0")
            object.__setattr__(self, "calendar_perpet_date", calendar_date)

    @classmethod
    def from_config(cls, section):
        """Build a policy from an ``integrate`` section.

        Recognized keys are ``calendar`` (the twelve NMCALN controls) and
        ``perpet`` (the six-integer NMTIME.PERPET value or None).  Defaults
        are the original NMCALN/NMTIME defaults.  A perpet first component
        >= 0 triggers CPERPT and overrides operpt/iyrpp/imonpp/idaypp; a
        negative first component leaves the explicit operpt controls alone.
        """
        if not isinstance(section, dict):
            raise ValueError("integrate section must be an object")
        unknown_top = set(section) - POLICY_TOP_FIELDS
        if unknown_top:
            raise ValueError(f"unknown integrate fields: {sorted(unknown_top)}")
        calendar_value = section.get("calendar")
        if calendar_value is None:
            calendar = {}
        elif isinstance(calendar_value, dict):
            calendar = dict(calendar_value)
        else:
            raise ValueError("calendar must be an object")
        unknown = set(calendar) - CALENDAR_FIELDS
        if unknown:
            raise ValueError(f"unknown calendar fields: {sorted(unknown)}")
        values = {
            "oauto": True, "ogrego": True, "oideal": False,
            "idaymo": 30, "imonyr": 12, "operpt": False,
            "iyrpp": 0, "imonpp": 3, "idaypp": 21,
            "isecmn": 60, "iminhr": 60, "ihrday": 24,
        }
        for name in ("oauto", "ogrego", "oideal", "operpt"):
            if name in calendar:
                item = calendar[name]
                if not isinstance(item, bool):
                    raise ValueError(f"calendar.{name} must be a boolean")
                values[name] = item
        for name in ("idaymo", "imonyr", "iyrpp", "imonpp", "idaypp",
                     "isecmn", "iminhr", "ihrday"):
            if name in calendar:
                item = calendar[name]
                if isinstance(item, bool) or not isinstance(item, int):
                    raise ValueError(f"calendar.{name} must be an integer")
                values[name] = item
        perpet = section.get("perpet")
        calendar_perpetual = values["operpt"]
        calendar_date = (values["iyrpp"], values["imonpp"], values["idaypp"])
        if perpet is not None:
            if (isinstance(perpet, (str, bytes)) or not isinstance(perpet, (list, tuple))
                    or len(perpet) != 6
                    or any(isinstance(v, bool) or not isinstance(v, int) for v in perpet)):
                raise ValueError("perpet must be six integers or null")
            if perpet[0] >= 0:
                values["operpt"] = True
                values["iyrpp"], values["imonpp"], values["idaypp"] = perpet[:3]
        return cls(
            auto=values["oauto"], gregorian=values["ogrego"],
            ideal=values["oideal"], days_per_month=values["idaymo"],
            months_per_year=values["imonyr"], seconds_per_minute=values["isecmn"],
            minutes_per_hour=values["iminhr"], hours_per_day=values["ihrday"],
            perpetual=values["operpt"],
            perpet_date=(values["iyrpp"], values["imonpp"], values["idaypp"]),
            calendar_perpetual=calendar_perpetual,
            calendar_perpet_date=calendar_date,
        )

    def _calendar_state_policy(self):
        """Return the pre-CPERPT NMCALN state used to compute initial TEND."""
        if (self.calendar_perpetual == self.perpetual
                and tuple(self.calendar_perpet_date) == tuple(self.perpet_date)):
            return self
        return replace(self, perpetual=self.calendar_perpetual,
                       perpet_date=self.calendar_perpet_date)

    @staticmethod
    def is_leap(year):
        """Original OCLEAP: year zero is a leap year; 1900 is not, 2000 is."""
        return (_fortran_mod(year, 4) == 0
                and (_fortran_mod(year, 100) != 0
                     or _fortran_mod(_trunc_div(year, 100), 4) == 0))

    @property
    def seconds_per_hour(self):
        return self.seconds_per_minute * self.minutes_per_hour

    @property
    def seconds_per_day(self):
        return self.seconds_per_hour * self.hours_per_day

    def _for_year(self, year):
        if self.auto:
            if year >= 1900:
                return True, False, self.days_per_month, self.months_per_year
            if year >= 1000:
                return False, False, self.days_per_month, self.months_per_year
            return False, True, 30, 12
        return self.gregorian, self.ideal, self.days_per_month, self.months_per_year

    def _for_serial(self, serial):
        if self.auto:
            if serial >= 693961:
                return True, False, self.days_per_month, self.months_per_year
            if serial >= 365000:
                return False, False, self.days_per_month, self.months_per_year
            return False, True, 30, 12
        return self.gregorian, self.ideal, self.days_per_month, self.months_per_year

    def days_in_month(self, year, month):
        gregorian, ideal, days, _ = self._for_year(year)
        if gregorian:
            if not 1 <= month <= 12:
                raise ValueError("month must be in 1..12")
            return MONTH_DAYS[month - 1] + (1 if month == 2 and self.is_leap(year) else 0)
        if not ideal:
            if not 1 <= month <= 12:
                raise ValueError("month must be in 1..12")
            return MONTH_DAYS[month - 1]
        return days

    def days_in_year(self, year):
        gregorian, ideal, days, months = self._for_year(year)
        if gregorian:
            return 366 if self.is_leap(year) else 365
        if not ideal:
            return 365
        return days * months

    def months_in_year(self, year=None):
        """CMONYR: OAUTO gives 12; otherwise IMONYR even for Gregorian."""
        return 12 if self.auto else self.months_per_year

    def _normalize_ym(self, year, month):
        if month > 0:
            jyear = year + _trunc_div(month - 1, 12)
            jmonth = _fortran_mod(month - 1, 12) + 1
        else:
            jyear = year - _trunc_div(-month, 12) - 1
            jmonth = 12 - _fortran_mod(-month, 12)
        return jyear, jmonth

    def serial_from_date(self, year, month, day):
        """CYM2DD: date components to original serial day (0000/01/01 -> 1)."""
        gregorian, ideal, days, months = self._for_year(year)
        if gregorian or not ideal:
            jyear, jmonth = self._normalize_ym(year, month)
            if gregorian:
                days0 = (jyear * 365 + _trunc_div(jyear + 3, 4)
                         - _trunc_div(jyear + 99, 100)
                         + _trunc_div(jyear + 399, 400))
                leap = self.is_leap(jyear)
            else:
                days0 = jyear * 365
                leap = False
            offset = 0
            for index in range(1, jmonth):
                offset += MONTH_DAYS[index - 1] + (1 if leap and index == 2 else 0)
            return days0 + offset + day
        return year * days * months + (month - 1) * days + day

    def date_from_serial(self, serial, *, apply_perpetual=True):
        """CDD2YM: serial day to (year, month, day), including carry quirks."""
        serial = math.trunc(serial)
        if apply_perpetual and self.perpetual:
            return tuple(self.perpet_date)
        gregorian, ideal, days, months = self._for_serial(serial)
        if gregorian:
            jy = math.trunc(serial / 365.24)
            while True:
                days0 = (jy * 365 + _trunc_div(jy + 3, 4)
                         - _trunc_div(jy + 99, 100)
                         + _trunc_div(jy + 399, 400))
                if serial <= days0:
                    jy -= 1
                    if jy >= 0:
                        continue
                break
            year = jy
            idy = serial - days0
            leap = self.is_leap(year)
        elif not ideal:
            year = _trunc_div(serial, 365)
            idy = serial - year * 365
            leap = False
        else:
            days_year = days * months
            year = _trunc_div(serial - 1, days_year)
            month = _trunc_div(serial - 1 - year * days_year, days) + 1
            return year, month, serial - year * days_year - (month - 1) * days
        previous = 0
        for month, length in enumerate(MONTH_DAYS, 1):
            length += 1 if leap and month == 2 else 0
            if idy <= previous + length:
                return year, month, idy - previous
            previous += length
        raise ValueError(f"serial day {serial} does not fit a 12-month year")

    def seconds_from_date(self, when):
        year, month, day, hour, minute, second = _six(when)
        serial = self.serial_from_date(year, month, day)
        return ((serial - 1) * self.seconds_per_day
                + hour * self.seconds_per_hour + minute * self.seconds_per_minute + second)

    def _split_seconds(self, seconds):
        seconds = float(seconds)
        day_seconds = self.seconds_per_day
        idays = math.trunc(seconds / day_seconds) + 1
        rsec = seconds - (idays - 1) * day_seconds
        if _nint(rsec) >= day_seconds:
            idays += 1
            rsec -= day_seconds
        return idays, rsec

    def date_from_seconds(self, seconds, *, apply_perpetual=True):
        idays, rsec = self._split_seconds(seconds)
        year, month, day = self.date_from_serial(
            idays, apply_perpetual=apply_perpetual)
        hour = math.trunc(rsec / self.seconds_per_hour)
        minute = math.trunc(
            (rsec - hour * self.seconds_per_hour) / self.seconds_per_minute)
        second = _nint(rsec - hour * self.seconds_per_hour - minute * self.seconds_per_minute)
        if second >= self.seconds_per_minute:
            minute += 1
            second -= self.seconds_per_minute
        if minute == self.minutes_per_hour:
            hour += 1
            minute -= self.minutes_per_hour
        return year, month, day, hour, minute, second

    def format_cc(self, when):
        year, month, day, hour, minute, second = _six(when)
        return f"{year:04d}/{month:02d}/{day:02d}-{hour:02d}:{minute:02d}:{second:02d}"

    def advance(self, seconds, length, unit):
        """CSSAFT: advance absolute model seconds by a duration.

        Only canonical uppercase units SEC/MIN/HOUR/DAY/MON/YEAR are accepted.
        Month/year branches reproduce CPERPT/CYM2DD behaviour: the current
        date is first converted (possibly to the perpetual fixed date), then
        the serial day is reconstructed from that date.  Fractions are
        truncated toward zero for MON/YEAR and multiplied for other units.
        """
        if not isinstance(unit, str) or unit not in _TIME_UNITS:
            raise ValueError("unit must be one of " + "/".join(_TIME_UNITS))
        if isinstance(length, bool) or not isinstance(length, (int, float)) or not math.isfinite(length):
            raise ValueError("duration must be finite")
        if unit in ("YEAR", "MON"):
            idays, rsec = self._split_seconds(seconds)
            year, month, day = self.date_from_serial(idays, apply_perpetual=True)
            change = int(length)
            if unit == "YEAR":
                year += change
            else:
                month += change
            new_days = self.serial_from_date(year, month, day)
            return (new_days - 1) * self.seconds_per_day + rsec
        if unit == "SEC":
            factor = 1
        elif unit == "MIN":
            factor = self.seconds_per_minute
        elif unit == "HOUR":
            factor = self.seconds_per_hour
        else:
            factor = self.seconds_per_day
        return seconds + length * factor

    def interval_due(self, time, previous, origin, interval, unit):
        """OINTVL: original history interval predicate on model seconds."""
        if not isinstance(unit, str) or unit not in _TIME_UNITS:
            raise ValueError("unit must be one of " + "/".join(_TIME_UNITS))
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError("interval must be finite and positive")
        if time == previous:
            return True
        if unit in ("YEAR", "MON"):
            year, month, day = self.date_from_seconds(
                time, apply_perpetual=True)[:3]
            prev_year, prev_month, prev_day = self.date_from_seconds(
                previous, apply_perpetual=True)[:3]
            if unit == "YEAR":
                index = (year - prev_year
                         + (month - prev_month) / self.months_in_year(year)
                         + (day - prev_day) / self.days_in_year(year))
            else:
                months = 0
                for current in range(prev_year, year):
                    months += self.months_in_year(current)
                index = (month - prev_month + months
                         + (day - prev_day) / self.days_in_month(year, month))
        else:
            factor = {"SEC": 1, "MIN": self.seconds_per_minute,
                      "HOUR": self.seconds_per_hour,
                      "DAY": self.seconds_per_day}[unit]
            ddt = interval * factor
            if time < origin:
                return False
            return (math.floor((time - origin) / ddt)
                    > math.floor((previous - origin) / ddt))
        return time >= origin and index >= interval

    def integration_seconds(self, start, *, days=30, end_date=None, duration=None,
                            duration_unit="DAY"):
        """Resolve NMTIME time span in model seconds for this policy."""
        origin = self.seconds_from_date(start)
        if duration is not None and duration >= 0:
            return self._calendar_state_policy().advance(
                origin, duration, duration_unit) - origin
        if end_date is not None:
            return self.seconds_from_date(end_date) - origin
        return days * self.seconds_per_day


class CalendarState:
    """Mutable CPERPO/CPERPT state for explicit original call sequences.

    ``CalendarPolicy`` remains the immutable, post-configuration view used by
    model workflows.  ``CalendarState`` exists for the stateful NMCALN helpers:
    CPERPT changes the fixed date (and enables OPERPT), while CPERPO toggles
    whether that fixed date is visible to date_from_serial/date_from_seconds.
    """

    def __init__(self, policy):
        if not isinstance(policy, CalendarPolicy):
            raise TypeError("policy must be a CalendarPolicy")
        self._base = policy
        self._operpt = policy.perpetual
        self._perpet_date = tuple(policy.perpet_date)
        self._ooperz = True

    @property
    def operpt(self):
        return self._operpt

    @property
    def perpet_date(self):
        return self._perpet_date

    @property
    def ooperz(self):
        return self._ooperz

    def cperpo(self, enabled):
        """CPERPO: temporarily/permanently enable or disable the fixed date."""
        if not isinstance(enabled, bool):
            raise ValueError("CPERPO expects a boolean")
        self._ooperz = enabled
        return self

    def cperpt(self, year, month, day):
        """CPERPT: set the fixed date and enable perpetual mode."""
        if any(isinstance(v, bool) or not isinstance(v, int)
               for v in (year, month, day)):
            raise ValueError("CPERPT needs integer year, month, day")
        # Reuse CalendarPolicy validation (range and fixed-date representation).
        replace(self._base, perpetual=True, perpet_date=(year, month, day))
        self._operpt = True
        self._perpet_date = (year, month, day)
        return self

    def _effective(self, apply_perpetual=True):
        perpetual = self._operpt and (self._ooperz if apply_perpetual else False)
        if (perpetual == self._base.perpetual
                and self._perpet_date == tuple(self._base.perpet_date)
                and perpetual == self._base.calendar_perpetual
                and self._perpet_date == tuple(self._base.calendar_perpet_date)):
            return self._base
        return replace(self._base, perpetual=perpetual,
                       perpet_date=self._perpet_date,
                       calendar_perpetual=perpetual,
                       calendar_perpet_date=self._perpet_date)

    @property
    def effective_policy(self):
        return self._effective()

    def seconds_from_date(self, when):
        return self._effective().seconds_from_date(when)

    def date_from_serial(self, serial, *, apply_perpetual=True):
        return self._effective(apply_perpetual).date_from_serial(serial)

    def date_from_seconds(self, seconds, *, apply_perpetual=True):
        return self._effective(apply_perpetual).date_from_seconds(seconds)

    def advance(self, seconds, length, unit):
        return self._effective().advance(seconds, length, unit)

    def interval_due(self, time, previous, origin, interval, unit):
        return self._effective().interval_due(
            time, previous, origin, interval, unit)

    def integration_seconds(self, start, *, days=30, end_date=None,
                            duration=None, duration_unit="DAY"):
        # CalendarState follows its current CPERPO/CPERPT state for this
        # convenience method, while CalendarPolicy.integration_seconds remains
        # the SETPAR pre-CPERPT snapshot (calendar_perpetual/date).
        return self._effective().integration_seconds(
            start, days=days, end_date=end_date, duration=duration,
            duration_unit=duration_unit)

    def format_seconds(self, seconds):
        """CSS2CC: format a real date, then leave OOPERZ enabled."""
        self._ooperz = False
        try:
            when = self.date_from_seconds(seconds)
        finally:
            self._ooperz = True
        return self._base.format_cc(when)
