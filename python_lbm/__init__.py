"""python-lbm: T42L20 干线性斜压模式（基于 Watanabe & Kimoto, 2000 框架的独立实现）。"""

__version__ = "0.1.0"

__all__ = ["BasicCoordinates", "BasicState", "BasicStateError", "Dissipation",
           "Experiment", "GridError", "LBM", "Result", "TARGET_LAT",
           "TARGET_LON", "TimeStep", "convert_basic", "data_dir",
           "data_file", "data_provenance", "inspect_basic", "load_batch",
           "load_experiment", "prepare_era5_basic", "prepare_heating",
           "read_basic", "regrid", "regrid_field", "run_batch",
           "run_experiment", "validate_basic", "verify_data",
           "write_basic_gtool", "write_basic_netcdf", "write_pattern",
           "write_provenance"]

_LAZY_IMPORTS = {
    "LBM": (".model", "LBM"),
    "Result": (".model", "Result"),
    "TimeStep": (".config", "TimeStep"),
    "Dissipation": (".config", "Dissipation"),
    "data_dir": (".data", "data_dir"),
    "data_file": (".data", "data_file"),
    "data_provenance": (".data", "data_provenance"),
    "verify_data": (".data", "verify_data"),
    "load_batch": (".batch", "load_batch"),
    "run_batch": (".batch", "run_batch"),
    "prepare_era5_basic": (".era5", "prepare_era5_basic"),
    "prepare_heating": (".era5", "prepare_heating"),
    "write_pattern": (".era5", "write_pattern"),
    "write_provenance": (".era5", "write_provenance"),
    "Experiment": (".experiment", "Experiment"),
    "load_experiment": (".experiment", "load_experiment"),
    "run_experiment": (".experiment", "run_experiment"),
    "GridError": ("._regrid", "GridError"),
    "TARGET_LAT": ("._regrid", "TARGET_LAT"),
    "TARGET_LON": ("._regrid", "TARGET_LON"),
    "regrid": ("._regrid", "regrid"),
    "regrid_field": ("._regrid", "regrid"),
    "BasicCoordinates": (".basic_io", "BasicCoordinates"),
    "BasicState": (".basic_io", "BasicState"),
    "BasicStateError": (".basic_io", "BasicStateError"),
    "convert_basic": (".basic_io", "convert_basic"),
    "inspect_basic": (".basic_io", "inspect_basic"),
    "read_basic": (".basic_io", "read_basic"),
    "validate_basic": (".basic_io", "validate_basic"),
    "write_basic_gtool": (".basic_io", "write_basic_gtool"),
    "write_basic_netcdf": (".basic_io", "write_basic_netcdf"),
}


def __getattr__(name):
    target = _LAZY_IMPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    module_name, attr_name = target
    mod = import_module(module_name, __name__)
    value = getattr(mod, attr_name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
