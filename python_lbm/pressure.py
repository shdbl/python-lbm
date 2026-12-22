"""solver/util/gt2gr.f S2P and SPLINE. Single precision matches GrADS."""
import json
import numpy as np
from pathlib import Path
from .vertical import SIG
from .io import FIELDS, load_basic_pressure, write_records

LEVELS = np.array([1000,950,900,850,700,600,500,400,300,250,
                   200,150,100,70,50,30,20,10,7,5],np.float32)


def log32(x):
    return np.log(x.astype(float)).astype(np.float32)


def _pressure_levels(values):
    levels = np.asarray(values, dtype=np.float32)
    if (levels.ndim != 1 or not levels.size or levels.size > 100
            or not np.isfinite(levels).all()
            or np.any(levels <= 0) or np.any(np.diff(levels) >= 0)):
        raise ValueError("pressure levels must be 1 to 100 positive, strictly descending hPa values")
    return levels


def _pressure_boundary(value):
    if value not in ("gt2gr", "spintp"):
        raise ValueError("pressure boundary must be 'gt2gr' or 'spintp'")
    return value


def _pressure_bcrit(value):
    if (isinstance(value, (bool, np.bool_))
            or not isinstance(value, (int, float, np.integer, np.floating))
            or not np.isfinite(value)):
        raise ValueError("pressure_bcrit must be a finite number")
    result = float(value)
    if not np.isfinite(result):
        raise ValueError("pressure_bcrit must be a finite number")
    return result


def normalize_coordinate_name(value):
    """Validate the optional HPLEV-like coordinate label."""
    if not isinstance(value, str):
        raise ValueError("pressure coordinate name must be a string")
    name = value.strip()
    if not 1 <= len(name) <= 16 or any(not 32 <= ord(char) <= 126 for char in name):
        raise ValueError(
            "pressure coordinate name must contain 1 to 16 printable ASCII characters")
    return name


def metadata_required(pressure_levels_hpa=None, pressure_boundary="gt2gr",
                      pressure_coordinate_name=None, pressure_interpolation="spline"):
    """Whether a GRD sidecar is needed even when levels are unchanged."""
    return (pressure_levels_hpa is not None
            or pressure_boundary != "gt2gr"
            or pressure_coordinate_name is not None
            or pressure_interpolation != "spline")


class Pressure:
    def __init__(self, ps, levels=LEVELS, interpolation="spline",
                 boundary="gt2gr", bcrit=-1.0):
        self.levels = _pressure_levels(levels)
        if interpolation not in ("linear", "spline"):
            raise ValueError("pressure interpolation must be 'linear' or 'spline'")
        boundary = _pressure_boundary(boundary)
        bcrit = _pressure_bcrit(bcrit)
        if boundary != "spintp" and bcrit != -1.0:
            raise ValueError("pressure_bcrit requires pressure_boundary='spintp'")
        self.interpolation = interpolation
        self.boundary = boundary
        self.bcrit = bcrit
        self.ps = np.asarray(ps,np.float32).reshape(-1)
        self.x = x = log32(SIG.astype(np.float32)[:,None]*self.ps)
        self.target = target = log32(self.levels)[:,None]
        self.col = np.arange(self.ps.size)
        self.upper = np.clip(np.sum(x[:,None,:]>=target,axis=0),1,19)
        self.lower = self.upper-1
        self.h = x[self.upper,self.col]-x[self.lower,self.col]
        self.a = (x[self.upper,self.col]-target)/self.h
        self.b = (target-x[self.lower,self.col])/self.h
        # Tridiagonal spline factors depend only on the sigma-pressure
        # coordinates; precompute them and the interpolation gather indices.
        self.dx = np.diff(x, axis=0)
        self.width = x[2:] - x[:-2]
        self.f = (x[1:-1] - x[:-2]) / self.width
        yfac = np.zeros_like(x)
        p = np.empty_like(self.f)
        for k in range(18):
            pk = self.f[k]*yfac[k] + 2
            p[k] = pk
            yfac[k+1] = (self.f[k]-1)/pk
        self.yfac = yfac
        self.p = p
        a, b, h = self.a, self.b, self.h
        self.ia = a*(a*a-1)
        self.ib = b*(b*b-1)
        self.h2 = h*h
        self.low = target > x[0]
        self.high = target <= x[-1]
        self.below = self.levels[:, None] > self.ps
        # SPINTP masks with REAL*8 B values.  Re-evaluate the bracket and B in
        # float64 so a point exactly on the BCRIT threshold is not flipped by
        # float32 log arithmetic.  SPINTP's interpolation weights and spline
        # recurrence are also evaluated in float64 below (is2po.F is REAL*8);
        # the default gt2gr single-precision output path is left unchanged.
        ps64 = self.ps.astype(np.float64)
        x64 = np.log(SIG.astype(np.float64)[:, None] * ps64)
        target64 = np.log(np.asarray(levels, dtype=np.float64).reshape(-1))[:, None]
        upper64 = np.clip(np.sum(x64[:, None, :] >= target64, axis=0), 1, 19)
        lower64 = upper64 - 1
        h64 = x64[upper64, self.col] - x64[lower64, self.col]
        self._bcrit_b = (target64 - x64[lower64, self.col]) / h64
        self._spintp64 = None
        if boundary == "spintp":
            a64 = (x64[upper64, self.col] - target64) / h64
            b64 = (target64 - x64[lower64, self.col]) / h64
            spintp64 = {
                "a": a64,
                "b": b64,
                "ia": a64 * (a64 * a64 - 1.0),
                "ib": b64 * (b64 * b64 - 1.0),
                "h2": h64 * h64,
            }
            if interpolation == "spline":
                dx64 = np.diff(x64, axis=0)
                width64 = x64[2:] - x64[:-2]
                f64 = (x64[1:-1] - x64[:-2]) / width64
                yfac64 = np.zeros_like(x64)
                p64 = np.empty_like(f64)
                for k in range(18):
                    pk = f64[k] * yfac64[k] + 2.0
                    p64[k] = pk
                    yfac64[k + 1] = (f64[k] - 1.0) / pk
                spintp64.update({
                    "dx": dx64,
                    "width": width64,
                    "f": f64,
                    "yfac": yfac64,
                    "p": p64,
                })
            self._spintp64 = spintp64
        ncol = self.ps.size
        self.flat_low = (self.lower*ncol + self.col).astype(np.intp)
        self.flat_high = (self.upper*ncol + self.col).astype(np.intp)

    def _convert_spintp(self, data):
        """Evaluate SPINTP (REAL*8 in is2po.F) in float64, then cast output."""
        z = np.asarray(data, np.float32).reshape(self.x.shape)
        z64 = z.astype(np.float64)
        zf = z64.ravel()
        sp = self._spintp64
        i, j = self.flat_low, self.flat_high
        out = sp["a"] * zf[i] + sp["b"] * zf[j]
        if self.interpolation == "spline":
            u = np.zeros_like(z64)
            slope = np.diff(z64, axis=0) / sp["dx"]
            for k in range(18):
                u[k + 1] = (6 * (slope[k + 1] - slope[k]) / sp["width"][k]
                            - sp["f"][k] * u[k]) / sp["p"][k]
            for k in range(18, 0, -1):
                u[k] = sp["yfac"][k] * u[k + 1] + u[k]
            uf = u.ravel()
            out += (sp["ia"] * uf[i] + sp["ib"] * uf[j]) * sp["h2"] / 6.0
        out[self._bcrit_b < self.bcrit] = -999.0
        return out.astype(np.float32).reshape((self.levels.size,) + data.shape[1:])

    def convert(self, data):
        if self.boundary == "spintp":
            return self._convert_spintp(data)
        x = self.x
        z = np.asarray(data,np.float32).reshape(x.shape)
        u = np.zeros_like(z)
        slope = np.diff(z, axis=0) / self.dx
        for k in range(18):
            u[k+1] = (6*(slope[k+1]-slope[k])/self.width[k] - self.f[k]*u[k])/self.p[k]
        for k in range(18, 0, -1):
            u[k] = self.yfac[k]*u[k+1] + u[k]
        zf, uf = z.ravel(), u.ravel()
        i, j = self.flat_low, self.flat_high
        out = self.a*zf[i] + self.b*zf[j]
        if self.interpolation == "spline":
            out += (self.ia*uf[i] + self.ib*uf[j])*self.h2/6
        if self.boundary == "gt2gr":
            out = np.where(self.low, z[0], out)
            out = np.where(self.high, z[-1], out)
            out[self.below] = -999
        else:
            out[self._bcrit_b < self.bcrit] = -999
        return out.reshape((self.levels.size,) + data.shape[1:])


def output_layout(folder, pressure_levels_hpa=None):
    manifest = folder/"run.json"
    if manifest.exists():
        selected = set(json.loads(manifest.read_text(encoding="utf8"))["history"])
        fields = {name:count for name,count in FIELDS.items() if name in selected}
    else:
        fields = dict(FIELDS)
    if pressure_levels_hpa is not None:
        count = len(pressure_levels_hpa)
        fields = {name: count if name != "p" else 1 for name in fields}
    return fields


def _metadata(folder, filename, days, levels, interpolation,
              boundary="gt2gr", bcrit=-1.0, coordinate_name=None):
    if interpolation not in ("linear", "spline"):
        raise ValueError("pressure interpolation must be 'linear' or 'spline'")
    boundary = _pressure_boundary(boundary)
    bcrit = _pressure_bcrit(bcrit)
    if boundary != "spintp" and bcrit != -1.0:
        raise ValueError("pressure_bcrit requires pressure_boundary='spintp'")
    if coordinate_name is not None:
        coordinate_name = normalize_coordinate_name(coordinate_name)
    levels = _pressure_levels(levels)
    result = {"layout": output_layout(folder, levels),
              "days": days,
              "pressure_levels_hpa": [float(value) for value in levels],
              "pressure_interpolation": interpolation}
    if boundary != "gt2gr":
        result["pressure_boundary"] = boundary
        result["pressure_bcrit"] = bcrit
    if coordinate_name is not None:
        result["pressure_coordinate_name"] = coordinate_name
    return result


def write_metadata(folder, filename, days, levels, interpolation,
                   boundary="gt2gr", bcrit=-1.0, coordinate_name=None):
    metadata = _metadata(folder, filename, days, levels, interpolation,
                         boundary, bcrit, coordinate_name)
    path = folder/(filename+".json")
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"pressure output metadata is invalid: {path}") from exc
        if existing != metadata:
            raise ValueError(f"pressure output metadata differs: {path}")
        return
    from .manifest import write_text_exclusive
    write_text_exclusive(path, json.dumps(metadata))


def export(folder, days=30, *, opl=True, fact=None, filename="result.grd",
           pressure_levels_hpa=None, pressure_interpolation=None,
           pressure_boundary=None, pressure_bcrit=None,
           pressure_coordinate_name=None):
    """将积分目录中的逐日状态转换为气压层或 σ 层 GRD 结果文件。

    Parameters
    ----------
    folder : str or pathlib.Path
        包含 ``dayNN.npz`` 的积分输出目录。
    days : int, default=30
        导出的天数。
    opl : bool, default=True
        ``True`` 插值到气压层；``False`` 保留原生 σ 层。
    filename : str, default="result.grd"
        输出 GRD 文件名。
    pressure_levels_hpa : list of float, optional
        自定义输出气压层列表 (hPa)。
    pressure_interpolation : {"linear", "spline"}, optional
        垂直插值方式。

    Returns
    -------
    pathlib.Path
        写出的 GRD 文件路径。
    """
    if pressure_interpolation is not None and pressure_interpolation not in ("linear", "spline"):
        raise ValueError("pressure interpolation must be 'linear' or 'spline'")
    boundary = _pressure_boundary(pressure_boundary if pressure_boundary is not None else "gt2gr")
    bcrit = _pressure_bcrit(pressure_bcrit if pressure_bcrit is not None else -1.0)
    if boundary != "spintp" and bcrit != -1.0:
        raise ValueError("pressure_bcrit requires pressure_boundary='spintp'")
    coordinate_name = (normalize_coordinate_name(pressure_coordinate_name)
                       if pressure_coordinate_name is not None else None)
    if not opl and (pressure_levels_hpa is not None or pressure_interpolation is not None
                    or pressure_boundary is not None or pressure_bcrit is not None
                    or coordinate_name is not None):
        raise ValueError("pressure options require opl=True")
    if pressure_interpolation is None:
        pressure_interpolation = "spline"
    levels = None if pressure_levels_hpa is None else _pressure_levels(pressure_levels_hpa)
    if opl and levels is None:
        levels = LEVELS
    converter = (Pressure(load_basic_pressure(folder), levels, pressure_interpolation, boundary, bcrit)
                 if opl else None)
    scale = {} if fact is None else fact
    if set(scale)-set(FIELDS):
        raise ValueError("unknown output multiplier")
    if Path(filename).name!=filename:
        raise ValueError("filename must be a local output name")
    layout = output_layout(folder, levels if opl else None)
    if not layout:
        raise ValueError("no history fields selected")
    destination = folder/filename
    if destination.exists():
        raise FileExistsError(f"output already exists: {destination}")
    metadata_path = folder/(filename+".json")
    needs_metadata = metadata_required(
        pressure_levels_hpa, boundary, coordinate_name, pressure_interpolation)
    metadata_existed = metadata_path.exists()
    if not needs_metadata and metadata_existed:
        raise ValueError(
            f"pressure output metadata exists for default-level output: {metadata_path}; "
            "remove it or specify matching pressure_levels_hpa")
    def chunks():
        for day in range(1,days+1):
            with np.load(folder/f"day{day:02d}.npz") as fields:
                for name in layout:
                    grid = fields[name]
                    planes = (grid[None] if name=="p" else converter.convert(grid) if opl else grid)
                    if scale.get(name,1)!=1:
                        planes = np.where(planes==-999, -999, planes*scale[name])
                    for plane in planes:
                        yield plane.astype(">f4").tobytes()
    try:
        if needs_metadata:
            # Validate an existing sidecar before publication; a newly created
            # sidecar is removed below when the GRD write fails so a failed
            # attempt leaves no orphan metadata that blocks a later retry.
            write_metadata(folder, filename, days, converter.levels,
                           pressure_interpolation, boundary, bcrit,
                           coordinate_name)
        write_records(destination, chunks())
    except BaseException:
        if needs_metadata and not metadata_existed:
            metadata_path.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    import sys
    from pathlib import Path
    export(Path(sys.argv[1]))
