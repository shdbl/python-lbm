"""T42L20 NCEP/ERA40 climatological basic states.

Ports solver/util/ncepsbs.f and solver/util/ecmsbs.f (plus Z2PS, SPLINE,
P2S, SPECSM, ZMSW). Monthly means and the vertical transform use the
original float32 inputs and float64 spline arithmetic; disk output stays
big-endian float32 Gtool/GrADS.
"""
import numpy as np
import os
from pathlib import Path
import time
from .io import grids, write_records
from .gtool import read_terrain
from .spectral import ScalarT42

NCEP = dict(z=17, rh=8, q=8, t=17, u=17, v=17, omega=12)
ERA40 = dict(u=23, v=23, t=23, z=23, q=23, slp=1)
NCEP_LEVELS = [1000, 925, 850, 700, 600, 500, 400, 300, 250, 200, 150, 100, 70, 50, 30, 20, 10]
ERA_LEVELS = [1000, 925, 850, 775, 700, 600, 500, 400, 300, 250, 200, 150, 100, 70, 50, 30, 20, 10, 7, 5, 3, 2, 1]
# ncepsbs.f/ecmsbs.f DATA SIG20 (the model's vertical.py SIG is the rounded
# HALF-column formula and differs by up to 1.8e-5 relative).
SIG20 = np.array([0.99500, 0.97999, 0.94995, 0.89988, 0.82977, 0.74468,
                  0.64954, 0.54946, 0.45447, 0.36948, 0.29450, 0.22953,
                  0.17457, 0.12440, 0.0846830, 0.0598005, 0.0449337,
                  0.0349146, 0.0248800, 0.00829901], dtype="f8")
# ecmsbs.f SLP --> Ps constants.
EPSV, RAIR, GRAV, TLAPSX = 0.622, 287.04, 9.8, 6.5e-3


def month_window(kmo, navg):
    """Fortran ISSN path: start at KMO, wrap at month 12, average NAVG months."""
    if not 1 <= kmo <= 12 or not 1 <= navg <= 12:
        raise ValueError("kmo and navg must be in 1..12")
    return (np.arange(navg) + kmo - 1) % 12


def mirror_hemisphere(field, onh=False, osh=False):
    """Mirror the selected hemisphere on the north-to-south Gaussian grid.

    ncepsbs.f and ecmsbs.f copy all variables verbatim, including V wind.
    ONH takes precedence when both switches are set.
    """
    if not (onh or osh):
        return field
    result = np.array(field, copy=True)
    half = result.shape[-2] // 2
    if onh:
        result[..., half:, :] = result[..., :half, :][..., ::-1, :]
    else:
        result[..., :half, :] = result[..., half:, :][..., ::-1, :]
    return result


def _average(path, layout, months, keys=None, *, onh=False, osh=False):
    """Read months in Fortran order and accumulate float32 DAT0/FLOAT(NAVG).

    Only variables actually accumulated by the Fortran routine are checked
    and returned (NCEP reads but discards rh and omega).
    """
    monthly = grids(path, layout, 12)
    scale = np.float32(len(months))
    averaged = {}
    for key in (layout if keys is None else keys):
        size = layout[key]
        field = np.zeros((size, 64, 128), dtype="f4")
        for m in months:
            values = mirror_hemisphere(monthly[key][m, :, ::-1, :], onh, osh)
            if not np.isfinite(values).all() or np.any((values == -999) | (values < -1e19)):
                raise ValueError(f"missing value in {key} month {int(m)+1}")
            field += values / scale
        averaged[key] = field
    return averaged


def z2ps(height, terrain, levels=NCEP_LEVELS):
    """ncepsbs.f/ecmsbs.f Z2PS, with the log-pressure blend in float32."""
    levels = np.asarray(levels, "f4")
    nlev = len(levels)
    height = np.asarray(height, "f4")
    terrain = np.asarray(terrain, "f4")
    shape = terrain.shape
    h = height.reshape(nlev, -1)
    zs = terrain.ravel()
    above = h > zs
    ka = np.where(above.any(axis=0), above.argmax(axis=0) + 1, nlev)
    ka = np.clip(ka, 2, nlev)
    lp = np.log(levels)
    cols = np.arange(zs.size)
    al = lp[ka - 2]
    bl = lp[ka - 1] - al
    lo = h[ka - 2, cols]
    hi = h[ka - 1, cols]
    ps = np.exp(al + bl * (zs - lo) / (hi - lo))
    return ps.reshape(shape).astype("f4")


def p2s(field, ps, levels=NCEP_LEVELS, sig=SIG20):
    """P2S/SPLINE: natural cubic spline in log(p), endpoint values clamped.

    A shorter field (NCEP Q has 8 pressure levels) is padded with zeros up
    to KMAXP; the original leaves QP(9:17) uninitialised, while the
    archived NCEP state matches this deterministic zero fill.
    """
    field = np.asarray(field)
    nlev = len(levels)
    levels = np.asarray(levels, "f8")
    if field.shape[0] < nlev:
        field = np.pad(field, ((0, nlev - field.shape[0]), (0, 0), (0, 0)))
    if field.shape[0] != nlev:
        raise ValueError("field has more pressure levels than P2S expects")
    tail = field.shape[1:]
    lp = np.log(levels)[::-1]
    data = field[::-1].reshape(nlev, -1).astype("f8")
    from scipy.interpolate import CubicSpline
    spline = CubicSpline(lp, data, axis=0, bc_type="natural")
    p = np.asarray(ps, "f8").reshape(-1)
    if p.size != data.shape[1]:
        raise ValueError("surface pressure shape does not match field")
    target = np.log(np.asarray(sig, "f8")[:, None] * p[None, :])
    point = np.clip(target, lp[0], lp[-1])
    index = np.clip(np.searchsorted(lp, point) - 1, 0, nlev - 2)
    dx = point - lp[index]
    cols = np.arange(p.size)
    c = spline.c[:, index, cols]
    out = (((c[0] * dx + c[1]) * dx + c[2]) * dx + c[3])
    return out.reshape((len(sig),) + tail).astype("f4")


def slp_to_ps(ts, qs, slp, terrain):
    """ecmsbs.f SLP --> Ps chain (TVS branches, TVX expansion, float32 PP)."""
    ts = np.asarray(ts, "f4")
    qs = np.asarray(qs, "f4")
    slp = np.asarray(slp, "f4")
    zs = np.asarray(terrain, "f4").astype("f8")
    vtmp = ts.astype("f8") * (1.0 + (1.0 / EPSV - 1.0) * qs.astype("f8"))
    tvs = vtmp * (1.0 + TLAPSX * RAIR / GRAV * (1.0 / SIG20[0] - 1.0))
    tv0 = tvs + zs * TLAPSX
    heat = (tv0 > 290.5) & (tvs <= 290.5)
    warm = (tv0 > 290.5) & (tvs > 290.5)
    cold = ~heat & ~warm & (tvs < 255.0)
    lapse = np.full(tvs.shape, TLAPSX)
    with np.errstate(divide="ignore", invalid="ignore"):
        lapse = np.where(heat, (290.5 - tvs) / zs, lapse)
    tvs = np.where(warm, 0.5 * (290.5 + tvs), tvs)
    lapse = np.where(warm, 0.0, lapse)
    tvs = np.where(cold, 0.5 * (255.0 + tvs), tvs)
    tvx = lapse * zs / tvs
    tvx = 1.0 - tvx / 2.0 + tvx * tvx / 3.0
    tvx = np.exp(GRAV * zs / (RAIR * tvs) * tvx)
    return (slp / tvx.astype("f4")).astype("f4")


def smooth(grid, degree, op=None):
    """SPG2W/SPW2G round trip truncated to total wavenumber ``degree``."""
    if degree is None:
        return np.asarray(grid, "f4")
    if not isinstance(degree, (int, np.integer)) or isinstance(degree, bool) or not 1 <= degree <= 42:
        raise ValueError("smooth_degree must be in 1..42 or None")
    if op is None:
        op = ScalarT42()
    modes = op.analysis(grid)
    for m, values in enumerate(modes):
        values[..., max(0, int(degree) + 1 - m):] = 0
    return op.synthesis(modes).astype("f4")


def specsm(field, degree, op=None):
    """Fortran SPECSM semantics on 2-D / 3-D fields.

    In ncepsbs.f/ecmsbs.f, ACOPY4T8 and ACOPY8T4 take only (JX, JY) and
    ignore the JZ vertical dimension: for a 3-D G4(JX,JY,JZ) they copy
    and store back only the first plane K=1. G2W/W2G still run per level,
    so the net result is that only sigma level 1 is spectrally filtered;
    levels 2..KMAX are returned untouched. Ps and the intermediate
    single-level TS/QS (JZ=1) are filtered completely. The archived NCEP
    state agrees with this reading on every level (levels > 1 keep their
    raw P2S high-wavenumber content).
    """
    if degree is None:
        return np.array(field, "f4", copy=True)
    out = np.array(field, "f4", copy=True)
    if out.ndim == 2:
        return smooth(out, degree, op)
    out[0] = smooth(out[0], degree, op)
    return out


def zonal(field, ozm, osw):
    """ZMSW: zonal mean or zonal asymmetry over the 128 longitudes (float32 sum)."""
    if not (ozm or osw):
        return field
    x = np.asarray(field, "f4")
    zm = np.zeros(x.shape[:-1] + (1,), dtype="f4")
    scale = np.float32(x.shape[-1])
    for i in range(x.shape[-1]):
        zm += x[..., i:i+1] / scale
    if ozm:
        return np.broadcast_to(zm, x.shape).copy()
    return x - zm


def prepare(*, cncep=None, cncep2=None, cecm=None, calt=None, kmo=12, navg=3,
            ozm=False, osw=False, onh=False, osh=False, ousez=None, smooth_degree=42,
            intermediates=None):
    """Build the five T42L20 basic-state fields (GAU,GAV,GAT,GAPS,GAQ).

    NCEP uses Z2PS from the averaged geopotential (ousez=True) or the
    standalone Ps record of month KMO (ousez=False, needs cncep2). ERA40
    always follows ecmsbs.f: Z2PS is only the temporary Ps for the first
    T/Q transform, then TS/QS and SLP give the final Ps. There is no
    OUSEZ switch in ecmsbs.f. ``smooth_degree=42`` is the documented
    SPECSM truncation; ``None`` skips spectral filtering for diagnostics.
    When ``intermediates`` is a .npz path, monthly means and stage fields
    are written there (caller chooses a new path; scratch is never
    overwritten implicitly).
    """
    if (cncep is None) == (cecm is None):
        raise ValueError("provide exactly one of cncep and cecm")
    months = month_window(kmo, navg)
    era = cecm is not None
    if era:
        if cncep2 is not None:
            raise ValueError("ERA40 has no standalone Ps input; cncep2 is NCEP-only")
        if calt is None:
            raise ValueError("calt is required for ERA40 topography and SLP chain")
    else:
        if ousez is None:
            ousez = True
        if ousez and calt is None:
            raise ValueError("calt is required to derive surface pressure from Z")
        if not ousez and cncep2 is None:
            raise ValueError("ousez=false requires the standalone NCEP Ps climatology cncep2")
    if smooth_degree is not None:
        if (not isinstance(smooth_degree, (int, np.integer))
                or isinstance(smooth_degree, bool)
                or not 1 <= smooth_degree <= 42):
            raise ValueError("smooth_degree must be in 1..42 or None")
        smooth_degree = int(smooth_degree)
    layout, levels = (ERA40, ERA_LEVELS) if era else (NCEP, NCEP_LEVELS)
    needed = tuple(layout) if era else ("u", "v", "t", "q", "z")
    averaged = _average(cncep or cecm, layout, months, needed, onh=onh, osh=osh)
    terrain = None
    if calt is not None:
        terrain = mirror_hemisphere(read_terrain(calt), onh, osh)
    op = ScalarT42() if smooth_degree is not None else None
    extra = dict(months=months, smooth_degree=-1 if smooth_degree is None else smooth_degree)
    for key in averaged:
        extra["avg_" + key] = averaged[key]

    if era:
        # ecmsbs.f: temporary Z2PS, T/Q at that P, then TS/QS -> SLP -> Ps.
        ps_z = z2ps(averaged["z"], terrain, levels)
        extra["ps_z"] = ps_z
        ps_first = specsm(ps_z, smooth_degree, op)
        extra["ps_first"] = ps_first
        t_first = p2s(averaged["t"], ps_first, levels)
        q_first = p2s(averaged["q"], ps_first, levels)
        ts = specsm(t_first[0], smooth_degree, op)
        qs = specsm(q_first[0], smooth_degree, op)
        extra["ts"], extra["qs"] = ts, qs
        ps_raw = slp_to_ps(ts, qs, averaged["slp"], terrain)
        extra["ps_slp"] = ps_raw
        ps = specsm(ps_raw, smooth_degree, op)
    else:
        if ousez:
            ps_raw = z2ps(averaged["z"], terrain, levels)
            extra["ps_z"] = ps_raw
        else:
            raw = mirror_hemisphere(grids(cncep2, {"p": 1}, 12)["p"][kmo-1, 0, ::-1, :],
                                    onh, osh)
            extra["ps_file"] = raw
            ps_raw = raw
        ps = specsm(ps_raw, smooth_degree, op)
    extra["ps"] = ps

    raw = {}
    for name, key in (("GAU", "u"), ("GAV", "v"), ("GAT", "t"), ("GAQ", "q")):
        raw[name] = p2s(averaged[key], ps, levels)
        extra["sigma_" + name + "_raw"] = raw[name]

    result = {}
    for name in ("GAU", "GAV", "GAT", "GAQ"):
        value = specsm(raw[name], smooth_degree, op)
        result[name] = zonal(value, ozm, osw)
    result["GAPS"] = zonal(ps[None], ozm, osw)

    if intermediates is not None:
        path = Path(intermediates)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
        try:
            with temporary.open("xb") as stream:
                np.savez(stream, **extra)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return result


def save(fields, *, cbs0=None, cbs=None):
    order = ("GAU", "GAV", "GAT", "GAPS", "GAQ")
    if cbs0 is not None:
        from .calendar import date
        from .gtool import record
        when = date([0, 1, 1, 0, 0, 0])
        items = []
        for name, unit in zip(order, ("m/s", "m/s", "K", "hPa", "kg/kg")):
            raw_header, payload = record(name, unit, fields[name], when, when)
            header = bytearray(raw_header)
            header[16:32] = b"Python climatol."
            items.extend([bytes(header), payload])
        write_records(cbs0, items)
    if cbs is not None:
        write_records(cbs, (layer.astype(">f4").tobytes()
                           for k in order for layer in fields[k]))
