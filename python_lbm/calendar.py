"""Model timestamps with an optional original CLASSIC calendar policy.

The module keeps the legacy proleptic-Gregorian helpers as the default path.
Passing an explicit ``CalendarPolicy`` (or using policy-bound ``CalendarDate``
objects) activates the columns verified against the original NMCALN calendar.
"""
import datetime
import math
import re

from .calendar_policy import CalendarPolicy

SECONDS = {"SEC":1, "MIN":60, "HOUR":3600, "DAY":86400}
POLICY_UNITS = ("SEC", "MIN", "HOUR", "DAY", "MON", "YEAR")


def _date_values(value):
    if isinstance(value, str):
        value = tuple(int(part) for part in re.split(r"[ T:/-]", value))
    elif isinstance(value, CalendarDate):
        value = value._values
    elif all(hasattr(value, name) for name in
             ("year", "month", "day", "hour", "minute", "second")):
        value = (value.year, value.month, value.day,
                 value.hour, value.minute, value.second)
    else:
        value = tuple(value)
    if len(value) != 6:
        raise ValueError("model date needs [year, month, day, hour, minute, second]")
    result = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError("model date needs six integer components")
        if isinstance(item, float) and not item.is_integer():
            raise ValueError("model date needs six integer components")
        result.append(int(item))
    return tuple(result)


def _calendar_date(value, policy):
    if isinstance(value, CalendarDate):
        if value.policy != policy:
            raise ValueError("date uses a different calendar policy")
        return value
    return date(value, policy)


class CalendarDate:
    """A six-component model date bound to an explicit CalendarPolicy."""

    __slots__ = ("policy", "_values", "_absolute")

    def __init__(self, policy, when, absolute=None):
        if not isinstance(policy, CalendarPolicy):
            raise TypeError("policy must be a CalendarPolicy")
        self.policy = policy
        self._values = _date_values(when)
        if absolute is not None:
            if (isinstance(absolute, bool)
                    or not isinstance(absolute, (int, float))
                    or not math.isfinite(absolute)):
                raise ValueError("absolute seconds must be a finite number or None")
        object.__setattr__(self, "_absolute", absolute)

    def __setattr__(self, name, value):
        if name in ("policy", "_values", "_absolute") and hasattr(self, name):
            raise AttributeError("CalendarDate is immutable")
        object.__setattr__(self, name, value)

    @property
    def year(self):
        return self._values[0]

    @property
    def month(self):
        return self._values[1]

    @property
    def day(self):
        return self._values[2]

    @property
    def hour(self):
        return self._values[3]

    @property
    def minute(self):
        return self._values[4]

    @property
    def second(self):
        return self._values[5]

    @property
    def daysinmonth(self):
        return self.policy.days_in_month(self.year, self.month)

    def _seconds(self):
        if self._absolute is not None:
            return self._absolute
        return self.policy.seconds_from_date(self._values)

    def __repr__(self):
        return f"CalendarDate({self._values!r}, {self.policy!r})"

    def __eq__(self, other):
        if not isinstance(other, CalendarDate):
            return NotImplemented
        return self.policy == other.policy and self._seconds() == other._seconds()

    def __hash__(self):
        return hash((self.policy, self._seconds()))

    def __lt__(self, other):
        if not isinstance(other, CalendarDate) or other.policy != self.policy:
            return NotImplemented
        return self._seconds() < other._seconds()

    def __le__(self, other):
        if not isinstance(other, CalendarDate) or other.policy != self.policy:
            return NotImplemented
        return self._seconds() <= other._seconds()

    def __gt__(self, other):
        if not isinstance(other, CalendarDate) or other.policy != self.policy:
            return NotImplemented
        return self._seconds() > other._seconds()

    def __ge__(self, other):
        if not isinstance(other, CalendarDate) or other.policy != self.policy:
            return NotImplemented
        return self._seconds() >= other._seconds()

    def __add__(self, delta):
        if isinstance(delta, datetime.timedelta):
            return add(self, delta.total_seconds())
        return NotImplemented

    __radd__ = __add__

    def __sub__(self, other):
        if isinstance(other, datetime.timedelta):
            return add(self, -other.total_seconds())
        if isinstance(other, CalendarDate):
            return datetime.timedelta(seconds=seconds(other, self))
        return NotImplemented


def date(value, policy=None):
    if policy is None:
        from cftime import DatetimeProlepticGregorian
        if isinstance(value, CalendarDate):
            return value
        if isinstance(value, str):
            value = tuple(map(int, re.split(r"[ T:/-]", value)))
        if len(value) != 6:
            raise ValueError("model date needs [year, month, day, hour, minute, second]")
        y,m,d,h,mi,s = value
        return DatetimeProlepticGregorian(y,m,1)+datetime.timedelta(days=d-1,hours=h,minutes=mi,seconds=s)
    if isinstance(value, CalendarDate):
        if value.policy != policy:
            raise ValueError("date uses a different calendar policy")
        return value
    return CalendarDate(policy, _date_values(value))


def add(start, seconds, policy=None):
    effective = policy or getattr(start, "policy", None)
    if effective is not None:
        when = _calendar_date(start, effective)
        total = when._seconds() + seconds
        return CalendarDate(effective, effective.date_from_seconds(
            total, apply_perpetual=False), absolute=total)
    return start+datetime.timedelta(seconds=seconds)


def seconds(start, end, policy=None):
    effective = policy or getattr(start, "policy", None) or getattr(end, "policy", None)
    if effective is not None:
        left = _calendar_date(start, effective)
        right = _calendar_date(end, effective)
        return right._seconds() - left._seconds()
    return (end-start).total_seconds()


def integration_seconds(start, *, days=30, end_date=None, duration=None,
                        duration_unit="DAY", policy=None):
    """Resolve NMTIME, preserving SETPAR's DUR >= 0 precedence over END.

    CSSAFT truncates month/year counts toward zero and carries excess days
    into the following month. Negative DUR retains END (or the days fallback).
    """
    effective = policy or getattr(start, "policy", None)
    if effective is not None:
        if isinstance(start, CalendarDate) and start.policy != effective:
            raise ValueError("date uses a different calendar policy")
        end = None
        if end_date is not None:
            if isinstance(end_date, CalendarDate) and end_date.policy != effective:
                raise ValueError("date uses a different calendar policy")
            end = _date_values(end_date)
        return effective.integration_seconds(
            _date_values(start), days=days, end_date=end, duration=duration,
            duration_unit=duration_unit)
    if duration is not None and duration >= 0:
        unit = duration_unit.upper()
        if unit in ("MON", "YEAR"):
            return seconds(start, shift(start, int(duration), unit))
        return duration * SECONDS[unit]
    if end_date is not None:
        return seconds(start, date(end_date))
    return days * 86400


def bucket(origin, now, interval, unit, policy=None):
    effective = policy or getattr(origin, "policy", None) or getattr(now, "policy", None)
    if effective is not None:
        if unit not in POLICY_UNITS:
            raise ValueError("unit must be one of " + "/".join(POLICY_UNITS))
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError("interval must be finite and positive")
        left = _calendar_date(origin, effective)
        right = _calendar_date(now, effective)
        factors = {"SEC":1, "MIN":effective.seconds_per_minute,
                   "HOUR":effective.seconds_per_hour, "DAY":effective.seconds_per_day}
        if unit in factors:
            elapsed = right._seconds() - left._seconds()
            return math.floor(elapsed / (interval * factors[unit]))
        left_seconds = left._seconds()
        right_seconds = right._seconds()
        left_year, left_month, left_day = effective.date_from_seconds(
            left_seconds, apply_perpetual=True)[:3]
        right_year, right_month, right_day = effective.date_from_seconds(
            right_seconds, apply_perpetual=True)[:3]
        if unit == "YEAR":
            index = right_year - left_year
            index += (right_month - left_month) / effective.months_in_year(right_year)
            index += (right_day - left_day) / effective.days_in_year(right_year)
        else:
            index = ((right_year - left_year) * effective.months_in_year(right_year)
                     + right_month - left_month)
            index += (right_day - left_day) / effective.days_in_month(right_year, right_month)
        return math.floor(index / interval)
    unit = unit.upper()
    if not math.isfinite(interval) or interval<=0:
        raise ValueError("interval must be finite and positive")
    if unit in SECONDS:
        return math.floor(seconds(origin,now)/(interval*SECONDS[unit]))
    if unit not in ("MON","YEAR"):
        raise ValueError(f"unsupported time unit {unit}")
    if unit=="YEAR":
        index = now.year-origin.year
        index += (now.month-origin.month)/12+(now.day-origin.day)/now.daysinmonth
    else:
        index = (now.year-origin.year)*12+now.month-origin.month

    return math.floor(index/interval)


def shift(now, length, unit, policy=None):
    effective = policy or getattr(now, "policy", None)
    if effective is not None:
        if unit not in POLICY_UNITS:
            raise ValueError("unit must be one of " + "/".join(POLICY_UNITS))
        if not math.isfinite(length):
            raise ValueError("length must be finite")
        when = _calendar_date(now, effective)
        absolute = when._seconds()
        advanced = effective.advance(absolute, length, unit)
        return CalendarDate(effective, effective.date_from_seconds(
            advanced, apply_perpetual=False), absolute=advanced)
    unit = unit.upper()
    if unit in SECONDS:
        return add(now,length*SECONDS[unit])
    if unit not in ("MON","YEAR") or int(length)!=length:
        raise ValueError("calendar averaging windows require whole months or years")
    year,month = divmod(now.year*12+now.month-1+int(length)*(12 if unit=="YEAR" else 1),12)
    return date((year,month+1,now.day,now.hour,now.minute,now.second))


def unpack(value):
    return [value.year,value.month,value.day,value.hour,value.minute,value.second]


def stamp(value):
    y,m,d,h,mi,s = unpack(value)
    return f"{y:04d}{m:02d}{d:02d} {h:02d}{mi:02d}{s:02d}"


def parse_stamp(value, policy=None):
    when = [int(value[a:b]) for a,b in ((0,4),(4,6),(6,8),(9,11),(11,13),(13,15))]
    return date(when, policy) if policy is not None else date(when)
