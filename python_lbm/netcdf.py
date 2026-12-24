"""Convert the predicted 30-day GRD into a self-contained NetCDF."""
from pathlib import Path
import os
import sys
import time
import numpy as np
from .io import grids, read_metadata
from .pressure import (LEVELS, _pressure_bcrit, _pressure_boundary,
                       _pressure_levels, normalize_coordinate_name, output_layout)
from .spectral import gauss64
from .vertical import SIG


def export(folder, days=30, *, opl=True, fact=None, filename="result.grd", nc_name="prediction.nc",
           pressure_levels_hpa=None, pressure_interpolation=None,
           pressure_boundary=None, pressure_bcrit=None,
           pressure_coordinate_name=None, calendar=None, perpet=None):
    """将积分目录中的逐日结果导出为 NetCDF 文件。

    Parameters
    ----------
    folder : str or pathlib.Path
        积分输出目录。
    days : int, default=30
        导出的天数。
    opl : bool, default=True
        ``True`` 输出气压层；``False`` 输出原生 σ 层。
    nc_name : str, default="prediction.nc"
        输出 NetCDF 文件名。
    pressure_levels_hpa : list of float, optional
        自定义输出气压层列表 (hPa)。

    Returns
    -------
    pathlib.Path
        写出的 NetCDF 文件路径。
    """
    from netCDF4 import Dataset
    from .calendar_policy import policy_from_integration
    folder = Path(folder)
    policy = policy_from_integration({"calendar": calendar, "perpet": perpet})
    if policy is not None:
        raise ValueError(
            "NetCDF output under original NMCALN/NMTIME calendar policy is not "
            "implemented; omit integrate.calendar/perpet for legacy proleptic "
            "Gregorian labels or disable postprocess.netcdf")
    if (pressure_interpolation is not None
            and pressure_interpolation not in ("linear", "spline")):
        raise ValueError("pressure interpolation must be 'linear' or 'spline'")
    provided_boundary = (None if pressure_boundary is None
                         else _pressure_boundary(pressure_boundary))
    provided_bcrit = (None if pressure_bcrit is None
                      else _pressure_bcrit(pressure_bcrit))
    if (provided_boundary is not None and provided_boundary != "spintp"
            and provided_bcrit not in (None, -1.0)):
        raise ValueError("pressure_bcrit requires pressure_boundary='spintp'")
    coordinate_name = (normalize_coordinate_name(pressure_coordinate_name)
                       if pressure_coordinate_name is not None else None)
    if (not opl and provided_bcrit is not None and provided_bcrit != -1.0
            and (provided_boundary is None or provided_boundary != "spintp")):
        raise ValueError("pressure_bcrit requires pressure_boundary='spintp'")
    if not opl and (pressure_levels_hpa is not None
                    or pressure_interpolation is not None
                    or provided_boundary is not None
                    or provided_bcrit is not None
                    or coordinate_name is not None):
        raise ValueError("pressure options require opl=True")
    if pressure_levels_hpa is not None:
        pressure_levels_hpa = _pressure_levels(pressure_levels_hpa)
    if Path(nc_name).name!=nc_name:
        raise ValueError("nc_name must be local to the output directory")
    destination = folder/nc_name
    if destination.exists():
        raise FileExistsError(f"output already exists: {destination}")
    meta = folder/(filename+".json")
    details = read_metadata(meta) if meta.exists() else None
    recorded_boundary = "gt2gr"
    recorded_bcrit = -1.0
    recorded_coordinate = None
    if details is not None:
        recorded_boundary = _pressure_boundary(details.get("pressure_boundary", "gt2gr"))
        recorded_bcrit = _pressure_bcrit(details.get("pressure_bcrit", -1.0))
        if details.get("pressure_coordinate_name") is not None:
            recorded_coordinate = normalize_coordinate_name(
                details["pressure_coordinate_name"])
        if provided_boundary is not None and provided_boundary != recorded_boundary:
            raise ValueError(
                f"pressure boundary differs from recorded metadata: {meta}")
        if provided_bcrit is not None and provided_bcrit != recorded_bcrit:
            raise ValueError(
                f"pressure_bcrit differs from recorded metadata: {meta}")
        if coordinate_name is not None and recorded_coordinate is not None:
            if coordinate_name != recorded_coordinate:
                raise ValueError(
                    f"pressure coordinate name differs from recorded metadata: {meta}")
    pressure_boundary = (recorded_boundary if provided_boundary is None
                         else provided_boundary)
    pressure_bcrit = (recorded_bcrit if provided_bcrit is None
                      else provided_bcrit)
    if pressure_boundary != "spintp" and pressure_bcrit != -1.0:
        raise ValueError("pressure_bcrit requires pressure_boundary='spintp'")
    if coordinate_name is None:
        coordinate_name = recorded_coordinate
    recorded_interpolation = (details.get("pressure_interpolation")
                              if details is not None else None)
    if recorded_interpolation is not None and recorded_interpolation not in ("linear", "spline"):
        raise ValueError(f"invalid pressure interpolation in recorded metadata: {meta}")
    if pressure_interpolation is None:
        pressure_interpolation = recorded_interpolation or "spline"
    elif (recorded_interpolation is not None
          and pressure_interpolation != recorded_interpolation):
        raise ValueError(
            f"pressure interpolation differs from recorded metadata: {meta}")
    recorded_levels = None
    if details is not None and opl and details.get("pressure_levels_hpa") is not None:
        try:
            recorded_levels = _pressure_levels(details["pressure_levels_hpa"])
        except ValueError as exc:
            raise ValueError(
                f"invalid pressure levels in recorded metadata: {meta}: {exc}") from exc
    levels = None
    if opl:
        if pressure_levels_hpa is not None:
            levels = pressure_levels_hpa
            if recorded_levels is not None:
                if not np.array_equal(recorded_levels, levels):
                    raise ValueError(
                        f"pressure levels differ from recorded metadata: {meta}")
        elif recorded_levels is not None:
            custom_levels = not np.array_equal(recorded_levels, LEVELS)
            legacy_external = (details is not None
                               and "origin" in details and "relative_days" in details
                               and "days" not in details)
            if custom_levels and not legacy_external:
                raise ValueError(
                    "recorded pressure metadata contains unconfirmed custom pressure "
                    f"levels; pass pressure_levels_hpa explicitly to confirm the GRD "
                    f"source: {meta}")
            levels = recorded_levels
        else:
            levels = LEVELS
    layout = details["layout"] if details else output_layout(folder, levels)
    if details is not None:
        expected_planes = len(levels) if opl else len(SIG)
        for name, count in layout.items():
            expected = 1 if name == "p" else expected_planes
            if count != expected:
                raise ValueError(
                    f"recorded pressure metadata layout does not match output levels: {meta}")
        recorded_days = (len(details["relative_days"]) if "relative_days" in details
                         else details.get("days"))
        if recorded_days is not None and recorded_days != days:
            raise ValueError(
                f"recorded pressure metadata days ({recorded_days}) differ from "
                f"requested days ({days}): {meta}")
    day_axis = details.get("relative_days", np.arange(days)+.5) if details else np.arange(days)+.5
    data=grids(folder/filename,layout,days)
    units=dict(psi="m2 s-1",chi="m2 s-1",u="m s-1",v="m s-1",w="hPa s-1",
               t="K",z="m",p="hPa")
    temporary = folder / f".{nc_name}.{os.getpid()}.{time.time_ns()}.tmp"
    # Some Windows builds of netCDF-C use different encodings for creating
    # and reopening a file. Drop the common Unicode prefix when possible.
    if os.name == "nt" and not str(temporary).isascii() and temporary.is_relative_to(Path.cwd()):
        temporary = temporary.relative_to(Path.cwd())
    try:
        with Dataset(temporary,"w",clobber=False) as ds:
            ds.title="python-lbm T42L20 Python daily perturbations"
            ds.comment="Relative model time. Daily means labelled at nominal noon. p is surface pressure perturbation."
            for key,x,unit in [("day",day_axis,"days"),("lev",levels if opl else SIG,"hPa" if opl else "1"),
                               ("lat",np.degrees(np.arcsin(gauss64()[0][::-1])),"degrees_north"),
                               ("lon",np.arange(128)*360/128,"degrees_east")]:
                ds.createDimension(key,len(x))
                axis=ds.createVariable(key,"f8",(key,))
                axis.units=unit
                axis[:]=x
            ds["lev"].positive="down"
            if coordinate_name is not None:
                ds.pressure_coordinate_name=coordinate_name
            if details and "origin" in details:
                y,m,d,h,minute,s = details["origin"]
                ds["day"].units=f"days since {y:04d}-{m:02d}-{d:02d} {h:02d}:{minute:02d}:{s:02d}"
                ds["day"].calendar="proleptic_gregorian"
                ds.comment="Time labels preserved from Gtool input records."
            for name,x in data.items():
                dims=("day","lat","lon") if name=="p" else ("day","lev","lat","lon")
                v=ds.createVariable(name,"f4",dims,fill_value=-999.)
                v.units=units[name]
                v[:]=x[:,0] if name=="p" else x
        with Dataset(temporary) as ds:
            ds.set_auto_mask(False)
            for name,x in data.items():
                np.testing.assert_array_equal(ds[name][:],x[:,0] if name=="p" else x)
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


if __name__=="__main__":
    export(Path(sys.argv[1]))
