"""Compatibility module for the historical python_lbm.regrid import path."""
from types import ModuleType
import sys

from ._regrid import (
    GRID_MATCH_TOLERANCE, KNOWN_DATA_UNITS, METHOD, TARGET_LAT, TARGET_LON,
    TARGET_SHAPE, GridError, regrid, target_grid,
)


class _RegridModule(ModuleType):
    def __call__(self, *args, **kwargs):
        return regrid(*args, **kwargs)


# Preserve callable python_lbm.regrid even when Python binds this submodule on
# its parent package. New code can always use the unambiguous regrid_field.
sys.modules[__name__].__class__ = _RegridModule
