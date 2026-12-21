"""Strict T42L20 basic-state I/O for NetCDF, xarray and Gtool3."""
from ._basic.common import BasicState, BasicStateError, BasicCoordinates, CANONICAL_UNITS, FIELD_ORDER, GTOOL_ORDER
from ._basic.read_api import inspect_basic, validate_basic, read_basic
from ._basic.writer import write_basic_netcdf, write_basic_gtool, convert_basic

__all__ = ["BasicState", "BasicStateError", "BasicCoordinates", "CANONICAL_UNITS",
           "FIELD_ORDER", "GTOOL_ORDER", "inspect_basic", "validate_basic", "read_basic",
           "write_basic_netcdf", "write_basic_gtool", "convert_basic"]
