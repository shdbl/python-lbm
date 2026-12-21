"""Wind-dependent Rayleigh friction: NMHDIF.ORAYCL / RAYLC.

Original files and routines (CLASSIC T42L20 target ``ctintgr``):

* ``proj/tintgr/dsetd-2.F:83-105,188-281`` -- ``DSETDF`` namelist
  ``NMHDIF``, defaults ``ORAYCL=.FALSE.`` / ``RAYCL0=30.D0``; the optional
  block copies the basic-state zonal wind ``GFU`` to ``GU``, converts
  ``RAYCL0`` from ``TUNIT`` (DAY) to seconds with ``CXX2SS``, calls
  ``RAYLC(GU,RAYCL)`` and projects the result with
  ``G2W(WR,GU,'    ','POS ',KMAX)``.  ``WR`` is added to ``DIFV`` when
  ``RAYSVK(K)>0`` and to ``DIFD`` when ``RAYSDK(K)>0``.
* ``proj/tintgr/dsetd-2.F:286-369`` -- ``RAYLC``.
* ``dynamics/dsphe.F`` ``G2W`` -> ``util/usphe.F`` ``SPG2W``/``SPZ2W``
  (``NMO`` slot 1 = cosine/real, slot 2 = sine/imag; the second slot for
  M=0 is the FFT Nyquist/auxiliary slot and is not part of the retained
  triangular complex basis).
* ``util/uspst.F`` ``SETNMO``: total wavenumber N=M+L, M=0..MMAX,
  L=0..MIN(LMAX,NMAX-M); ``NMO(1,M,L)=2*NMH-1``, ``NMO(2,M,L)=2*NMH``.
* ``io/irwgd.F`` ``GDREDX`` fills the extra longitude column
  ``I=IMAX+1=129`` with a copy of column 1.  ``RAYLC`` evaluates all 129
  columns; ``G2W`` transforms only the first 128 (FFT99X N=IMAX, JUMP=129).
  The 129th column is a duplicate, so it changes no column-dependent
  quantity, but it is the LAST I in the original loops.  ``ALATN`` is
  shared by all columns (initialised once per level, not per column), so
  the final critical-latitude list is the one left by the last column
  whose crossing count reaches each index.  This implementation keeps
  that exact quirk.

Grid layout: the original arrays are column-major ``(IDIM,JDIM,KMAX)``;
``GU(I,J,K)`` maps to ``basic_u[K-1, J-1, I-1]`` in the python-lbm
``(level, latitude, longitude)`` layout, whose first latitude row is the
northernmost Gaussian latitude (J=1 in the original).  ``ALAT`` is the
radians latitude set up by the original ``GAUSS``/``ASIN``.  The Python
runner passes the *full* 3-D basic-state zonal wind ``basic.u`` (the same
field as the original ``GAU`` read by ``NMINIT``); no zonal-mean or
approximate wind is substituted.

Spectral layout: ``op.analysis`` returns complex coefficients per zonal
wavenumber m, shaped ``(levels, 43-m)``, index l=n-m.  The real part is
the original slot 1 and the imaginary part is slot 2.  For M=0 the
original slot 2 (Nyquist) is not represented; the Python m=0 coefficient
is real, so only slot 1 is used here.
"""
from __future__ import annotations

import math

import numpy as np

IDIM = 129
IMAX = 128
JMAX = 64
KMAX = 20
XMISS = -999.0


def _raylc_level(u_level, ray, lat):
    """Evaluate RAYLC for one level on the 129-column original grid.

    ``u_level`` is ``(64,129)`` north-first; ``lat`` is ``(64,)`` radians.
    Returns ``(64,129)``; the input array is not modified.
    """
    jdim, idim = u_level.shape
    maxnode = jdim
    alatj = np.broadcast_to(lat[:, None], (jdim, idim))
    # ALATN is shared by all I within a level (original :306-309 only
    # initialises it once per K, not per column).
    alatn = np.full(maxnode, XMISS)
    inode_max = 0
    for i in range(idim):
        inode = 0
        u0 = u_level[0, i]
        for j in range(1, jdim):
            below = u_level[j, i]
            u1 = u0 * below
            u0 = below
            # DSIGN(1.D0, u1) == -1 iff the sign bit of u1 is set.
            if np.signbit(u1):
                inode += 1
                if inode > maxnode:
                    raise RuntimeError(
                        "RAYLC: TOO MANY CRITICAL SFCs at J=%d" % (j + 1))
                alatn[inode - 1] = lat[j]
        if inode > inode_max:
            inode_max = inode

    # GU was zeroed north of J=1 before the accumulation and GUTMP holds
    # the original (basic-state) zonal wind.  The accumulation over the
    # valid node list is independent of I except through ALATJ.
    value = np.zeros((jdim, idim))
    for node in range(inode_max):
        arg = 8.0 * (alatj - alatn[node])
        a = np.tanh(arg) ** 2
        r = (1.0 - (2.0 / 3.0) * a) / ray
        value += np.maximum(r, 0.0)
    negative = u_level < 0.0
    value[negative] = 1.0 / ray
    return value


def raycl_grid(basic_u, ray, op):
    """Run RAYLC on the 129-column grid for all levels.

    ``basic_u`` is ``(K,64,128)`` north-first.  Returns the Kx64x129
    damping field including the duplicated last longitude column.
    """
    u = np.asarray(basic_u, dtype=float)
    if u.ndim != 3 or u.shape[1:] != (JMAX, IMAX) or u.shape[0] < 1:
        raise ValueError(f"expected zonal wind shaped (K,{JMAX},{IMAX}) with K>=1")
    if not np.isfinite(u).all():
        raise ValueError("basic zonal wind contains non-finite values")
    if not (isinstance(ray, (float, int, np.floating)) and not isinstance(ray, bool)
            and not math.isnan(float(ray)) and float(ray) > 0.0):
        raise ValueError("RAY must be a positive finite number in seconds")
    lat = np.arcsin(np.asarray(op.mu, dtype=float))
    extended = np.concatenate([u, u[:, :, :1]], axis=2)
    return np.stack([_raylc_level(extended[k], float(ray), lat)
                     for k in range(u.shape[0])])


def wind_rayleigh_spectra(basic_u, ray, op):
    """Project the RAYLC field with the original G2W semantics.

    ``ray`` is ``RAYCL0`` converted to seconds (``days * 86400``).
    Returns a list of 43 complex arrays shaped ``(20,43-m)`` with the
    DSETDF ``K<=4`` rule already applied: the bottom four levels are
    zeroed for every mode with total wavenumber N>0; the M=0,L=0 (N=0)
    mode is not zeroed.  No Rayleigh-enable gating is applied here (the
    original multiplies/adds WR to DIFV/DIFD only when the level's
    RAYSVK/RAYSDK is positive; the caller applies that per-level mask).
    """
    grid = raycl_grid(basic_u, ray, op)
    spectra = op.analysis(grid[:, :, :IMAX])
    result = []
    for m, coefficient in enumerate(spectra):
        c = np.asarray(coefficient, dtype=complex).copy()
        if m == 0:
            # N=0 mode (l=0): K<=4 not zeroed by the original.
            c[:4, 1:] = 0.0
            # The original slot 2 at M=0 is the Nyquist/auxiliary slot;
            # Python's m=0 coefficient has no such slot.
            c = c.real + 0j
        else:
            c[:4, :] = 0.0
        result.append(c)
    return result


def mode_rate_components(base_rate, additions, m):
    """Return effective (real-part, imag-part) rates for zonal mode m.

    ``base_rate`` is the Stepper's ``(43,20)`` rate keyed by total
    wavenumber; ``additions`` is the per-m WR list from
    :func:`wind_rayleigh_spectra` (already masked), or ``None``.  The
    returned real arrays are shaped ``(20,43-m)`` (level, l=n-m).
    """
    base = np.asarray(base_rate, dtype=float)[m:, :].T
    if additions is None:
        return base, base
    add = np.asarray(additions[m], dtype=complex)
    return base + add.real, base + add.imag


def multiply_by_rate_components(array, rate_real, rate_imag):
    """Multiply a complex spectral array by slot-dependent real rates."""
    value = np.asarray(array, dtype=complex)
    return rate_real * value.real + 1j * rate_imag * value.imag
