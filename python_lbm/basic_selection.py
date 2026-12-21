"""Shared Gtool background selection for forcing and integration."""
from pathlib import Path
from .io import ROOT, basic
from .calendar import SECONDS, add, date
from .calendar_policy import policy_from_integration
from .gtool import iter_basic


def read_basic_fields(basic_state=None, *, start_date=None, init_window=None,
                      calendar=None, perpet=None, source_format=None):
    policy = policy_from_integration({"calendar": calendar, "perpet": perpet})
    path = basic_state or ROOT/"input/ncepwin.t42l20"
    fmt = "auto" if source_format is None else str(source_format).lower()
    if fmt not in ("auto", "netcdf", "gtool"):
        raise ValueError(
            f"E_USAGE: source_format must be auto, netcdf or gtool, got {source_format!r}")
    netcdf_magic = (b"CDF\x01", b"CDF\x02", b"CDF\x05", b"\x89HDF\r\n\x1a\n")
    looks_netcdf = False
    try:
        with open(path, "rb") as stream:
            looks_netcdf = stream.read(8).startswith(netcdf_magic)
    except (OSError, TypeError):
        looks_netcdf = False
    if fmt == "netcdf" or (fmt == "auto" and looks_netcdf):
        from .basic_io import BasicStateError, read_basic
        if init_window is not None:
            raise BasicStateError(
                "E_INIT_WINDOW_UNSUPPORTED",
                "init_window requires a Gtool basic-state file; NetCDF basic "
                "state has no Gtool time axis and is not window-selected",
                path=path, field_name="init_window")
        state = read_basic(path, source_format="netcdf")
        return state.to_gtool_fields()
    if init_window is None:
        # Ordinary legacy Gtool files retain their original fast read path.
        if Path(str(path) + ".provenance.json").is_file():
            from .basic_io import read_basic
            return read_basic(path, source_format="gtool").to_gtool_fields()
        return basic(path)

    if Path(str(path) + ".provenance.json").is_file():
        from .basic_io import read_basic
        read_basic(path, source_format="gtool")
    window = dict(init_window)
    unit = window.pop("tunit", "DAY")
    if policy is not None and unit != unit.upper():
        raise ValueError("init_window.tunit must be uppercase for original calendar policy")
    unit = unit.upper()
    center = date(window.pop("tinit", start_date or [0, 1, 1, 0, 0, 0]), policy)
    lo = add(center, -window.pop("dtbfr", 0)*SECONDS[unit])
    hi = add(center, window.pop("dtaftr", 0)*SECONDS[unit])
    if window or lo > center or hi < center:
        raise ValueError("invalid initialization window")
    selected = next((when for name, when, _ in iter_basic(path, policy)
                     if name == "GAU" and lo <= when <= hi), None)
    if selected is None:
        raise ValueError("no GAU record in the requested NMINIT window")
    fields_init = {}
    for key, when, grid in iter_basic(path, policy):
        if when == selected and key not in fields_init:
            fields_init[key] = grid
    expected_items = ("GAU", "GAV", "GAT", "GAPS", "GAQ")
    if set(fields_init) != set(expected_items):
        raise ValueError(
            f"incomplete Gtool basic time block in {path} at time "
            f"{selected!r}: expected items {'/'.join(expected_items)}, "
            f"got {sorted(fields_init)}")
    return fields_init
