"""Grid forcing for mkfrcng.f, CLASSIC T42L20.

The Fortran generator divides horizontal pattern times vertical profile by
S2D (seconds per day) and performs no other unit conversion.  The divisor is
an explicit parameter here; patterns with unknown physical units (for example
rf_ATP.t42.grd, kpre*1e6) are only meaningful for geometric checks.
"""
from pathlib import Path
import numpy as np
from .io import pattern as read_pattern, write_grids, write_records
from .spectral import ScalarT42, gauss64
from .vertical import SIG

LAYOUT = dict(v=20, d=20, t=20, p=1)


def _horizontal(khpr, *, hamp, xdil, ydil, xcnt, ycnt, real_heat, legacy_index,
                lat, lon):
    if khpr == 1:
        if min(xdil, ydil) <= 0:
            raise ValueError("xdil and ydil must be positive")
        # Legacy longitude seam conditions, as in mkfrcng.
        dx = lon - xcnt
        dx = np.where((lon < 180) & (xcnt + xdil >= 360), dx + 360, dx)
        dx = np.where((lon > 180) & (xcnt - xdil <= 0), dx - 360, dx)
        return hamp * np.maximum(0, 1 - np.hypot(dx / xdil, (lat - ycnt) / ydil))
    if khpr == 2:
        return np.broadcast_to(hamp * (np.abs(lat - ycnt) <= ydil), (64, 128))
    if khpr != 5:
        raise ValueError("khpr must be 1, 2 or 5")
    if real_heat is None:
        raise ValueError("khpr=5 requires real_heat (path or 64x128 pattern)")
    if isinstance(real_heat, (str, Path)):
        pattern = read_pattern(real_heat)
    else:
        pattern = np.asarray(real_heat, dtype="f8")
        if pattern.shape != (64, 128):
            raise ValueError("real_heat pattern must have shape (64, 128)")
    if not np.isfinite(pattern).all():
        raise ValueError("real_heat pattern must be finite")
    if not legacy_index:
        return pattern
    # Archived mkfrcng filled consecutive IJ=IJ+1 but read GFRCT((J-1)*129+I):
    # row J shifts left by J-1 columns and the last row loses 63 points.
    # Kept only to reproduce archived frc.grd, never as the default layout.
    flat = np.zeros(64 * 129)
    flat[:64 * 128] = pattern.ravel()
    return flat.reshape(64, 129)[:, :128]


def generate(*, ovor=False, odiv=False, otmp=True, ops=False, osph=False,
             khpr=1, hamp=1., xdil=10., ydil=30., xcnt=220., ycnt=0.,
             kvpr=2, vamp=8., vdil=20., vcnt=.45, oclassic=True,
             real_heat=None, azmannual=None, legacy_index=False, s2d=86400.):
    """Build the sigma forcing fields written by mkfrcng.

    s2d is the explicit seconds-per-day divisor (Fortran DATA S2D=86400).
    khpr=5 uses the corrected row layout by default; legacy_index=True
    reproduces the archived row-shift bug and is valid only with khpr=5.
    kvpr=5 requires 20 explicit azmannual values ordered bottom to top.
    """
    if legacy_index and khpr != 5:
        raise ValueError("legacy_index is a khpr=5-only compatibility switch")
    s2d = float(s2d)
    if not np.isfinite(s2d) or s2d <= 0:
        raise ValueError("s2d must be positive and finite")
    lat = np.rad2deg(np.arcsin(gauss64()[0][::-1]))[:, None]
    lon = np.arange(128) * 360 / 128
    horizontal = _horizontal(khpr, hamp=hamp, xdil=xdil, ydil=ydil, xcnt=xcnt,
                             ycnt=ycnt, real_heat=real_heat,
                             legacy_index=bool(legacy_index), lat=lat, lon=lon)
    if kvpr == 1:
        vertical = vamp * np.sin(np.pi * SIG)
    elif kvpr == 2:
        vertical = vamp * np.exp(-vdil * (SIG - vcnt) ** 2)
    elif kvpr == 3:
        vertical = np.full(20, vamp)
    elif kvpr == 5:
        if azmannual is None:
            raise ValueError("kvpr=5 requires azmannual (20 values, bottom to top)")
        vertical = np.asarray(azmannual, dtype="f8")
        if vertical.shape != (20,) or not np.isfinite(vertical).all():
            raise ValueError("azmannual must contain 20 finite values")
    else:
        raise ValueError("kvpr must be 1, 2, 3 or 5")
    grid = (horizontal[None] * vertical[:, None, None] / s2d).astype("f4")
    if ops:
        # mkfrcng.f line 219: IF (OPS) KV = 1 applies to every variable, not
        # only surface pressure.  GFRCT was zeroed by SETZ, so K=2..KMAX stay
        # zero for v/d/t as well; zero them here to match the original.
        grid[1:] = 0.0
    fields = {k: (grid if enabled else np.zeros_like(grid)) if k != "p"
              else (grid[:1] if enabled else np.zeros_like(grid[:1]))
              for k, enabled in zip(LAYOUT, (ovor, odiv, otmp, ops))}
    if not oclassic:
        fields["q"] = grid if osph else np.zeros_like(grid)
    return fields


def save(path, fields):
    layout = LAYOUT | ({"q":20} if "q" in fields else {})
    write_grids(path,{k:fields[k][None] for k in layout},layout,1)

def save_matrix(path, fields, *, owall=True):
    """mkfrcng spectrum, grouped by zonal wavenumber."""
    op = ScalarT42()
    names = (*LAYOUT,"q") if "q" in fields else tuple(LAYOUT)
    spectra = [op.analysis(fields[k]) for k in names]
    groups = []
    for m, modes in enumerate(zip(*spectra)):
        if m == 0:
            packed = [field[:,1:].real.ravel() for field in modes]
        else:
            packed = [np.stack((field.real,field.imag),axis=-1).ravel() for field in modes]
        groups.append(np.concatenate(packed).astype(">f8").tobytes())
    write_records(path,[b"".join(groups)] if owall else groups)
