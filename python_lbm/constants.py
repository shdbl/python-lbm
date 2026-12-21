"""Physical constants from the original ``NMPCON`` namelist.

The archived tintgr build assigns default single-precision literals to
``REAL*8`` variables (``admin/apcon.F:48-64``).  The effective defaults below
therefore retain the float32-promoted values used by the existing
``vertical.py`` globals, so an omitted ``constants`` section is bit-for-bit
identical to the original code path.  Explicit values are used as double
precision, matching a Fortran namelist read into REAL*8 variables.

``EPSV`` and ``EPSVT`` are always derived from ``RAIR``/``RVAP`` as in
``admin/apcon.F:73-74`` and are intentionally not configurable fields.
"""
from dataclasses import dataclass, fields
import math

# Effective defaults from admin/apcon.F:48-64 after the archived build's
# single-precision literal promotion (see vertical.py's CP, R, G).
CP_DEFAULT = 1004.5999755859375          # 1004.6
RAIR_DEFAULT = 287.0400085449219         # 287.04
RVAP_DEFAULT = 461.0
ER_DEFAULT = 6_370_000.0
GRAV_DEFAULT = 9.800000190734863         # 9.8
EL_DEFAULT = 2_500_000.0

CONSTANT_FIELDS = ("cp", "rair", "rvap", "er", "grav", "el")


@dataclass(frozen=True)
class PhysicalConstants:
    """Per-experiment NMPCON constants (all positive, finite doubles)."""

    cp: float = CP_DEFAULT
    rair: float = RAIR_DEFAULT
    rvap: float = RVAP_DEFAULT
    er: float = ER_DEFAULT
    grav: float = GRAV_DEFAULT
    el: float = EL_DEFAULT

    def __post_init__(self):
        for item in fields(self):
            value = getattr(self, item.name)
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value <= 0):
                raise ValueError(
                    f"{item.name} must be a positive finite number; got {value!r}")
            object.__setattr__(self, item.name, float(value))

    @property
    def epsv(self):
        """PCONST: EPSV = RAIR/RVAP (admin/apcon.F:73)."""
        return self.rair / self.rvap

    @property
    def epsvt(self):
        """PCONST: EPSVT = 1/EPSV - 1 (admin/apcon.F:74)."""
        return 1.0 / self.epsv - 1.0

    @property
    def kappa(self):
        """SETSI: AK=RAIR/CP (admin/asets.F:64)."""
        return self.rair / self.cp

    def as_record(self):
        """Return an effective record only when anything differs from default."""
        if self == DEFAULT_CONSTANTS:
            return {}
        return {name: getattr(self, name) for name in CONSTANT_FIELDS}


DEFAULT_CONSTANTS = PhysicalConstants()


def coerce_constants(value=None, *, path="constants"):
    """Validate a mapping/instance and return an isolated PhysicalConstants."""
    if value is None:
        return DEFAULT_CONSTANTS
    if isinstance(value, PhysicalConstants):
        return value
    if not isinstance(value, dict):
        raise ValueError(f"{path}: must be an object")
    extra = sorted(set(value) - set(CONSTANT_FIELDS))
    if extra:
        raise ValueError(
            f"{path}.{extra[0]}: unknown field(s): {', '.join(map(str, extra))}")
    values = {}
    for name in CONSTANT_FIELDS:
        if name not in value:
            continue
        item = value[name]
        if (isinstance(item, bool) or not isinstance(item, (int, float))
                or not math.isfinite(item) or item <= 0):
            raise ValueError(
                f"{path}.{name}: must be a positive finite number; got {item!r}")
        values[name] = float(item)
    return PhysicalConstants(**values)
