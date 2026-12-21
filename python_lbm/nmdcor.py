"""NMDCOR p-level diffusion corrections and frictional heating.

Implements the CLASSIC tintgr path of ``dynamics/ddifc.F``:

* ``CORDIF`` (``OTPDIF`` / ``OQPDIF``): correct a grid field with the
  vertical gradient of the 2*DELT diffusion tendency implied by WDPI.
* ``CORFRC`` (``OFRICH``): add the horizontal-diffusion frictional heating
  to temperature using the new spectral vorticity/divergence.

The three switches are elements of ``NMDCOR`` in
``proj/tintgr/dstep-2.F:82-91`` and default to ``.FALSE.`` there.  The
effective rates passed here are the same ``DIF{T,Q,V,D}`` arrays used by
the spectral integrator, i.e. with Rayleigh and NMDAMP linear drag already
included.  This module has no mutable state; all rates and flags belong to
the calling experiment's ``Stepper``.
"""
from typing import NamedTuple

import numpy as np

from .vertical import CP, SIG


class CorrectionSpectra(NamedTuple):
    """New-time spectral fields needed by CORDIF and CORFRC (per zonal m)."""

    vor: list
    div: list
    logp: list


def _rate_for_m(rate, m):
    """Return DIF(n=m..42, level) transposed to (level, n) for zonal m."""
    return np.asarray(rate, dtype=float)[m:, :].T


def cordif(field, logp, dt, rate, op, sig=None):
    """Apply CORDIF to a grid field (``ddifc.F:6-67``).

    ``field`` is level-first ``(levels, 64, 128)``.  ``logp`` is the new
    spectral log surface-pressure perturbation grouped by zonal wavenumber,
    and ``rate`` is the effective ``DIFT`` or ``DIFQ`` array shaped
    ``(43, levels)``.  The vertical gradient is evaluated in the original
    bottom-to-top, in-place order: level k uses the already corrected level
    k-1 and the not-yet-corrected level k+1 (``ddifc.F:55-64``).
    """
    sig = np.asarray(SIG if sig is None else sig, dtype=float)
    values = np.asarray(field, dtype=float)
    if values.ndim != 3:
        raise ValueError("CORDIF field must have shape (levels, latitude, longitude)")
    levels = values.shape[0]
    if levels == 1:
        # ddifc.F:43 returns before any work for a one-level model.
        return values.copy()
    if levels != sig.size:
        raise ValueError(
            f"CORDIF expects the {sig.size}-level CLASSIC grid, got {levels} levels")
    if len(logp) != 43:
        raise ValueError("CORDIF logp must contain 43 zonal wavenumbers")
    if len(rate) != 43:
        raise ValueError("CORDIF rate must be shaped (43, levels)")

    scale = sig * (2.0 * dt)
    tendency = []
    for m, coefficient in enumerate(logp):
        coefficient = np.asarray(coefficient, dtype=complex)
        if coefficient.ndim == 2 and coefficient.shape[0] == 1:
            # A 1-level pressure perturbation can carry a leading singleton.
            coefficient = coefficient[0]
        if coefficient.shape != (43 - m,):
            raise ValueError(
                f"CORDIF logp[{m}] must have shape ({43 - m},), got {coefficient.shape}")
        spectrum = -(coefficient[None, :] * _rate_for_m(rate, m)) * scale[:, None]
        tendency.append(spectrum)
    gtpdif = np.asarray(op.synthesis(tendency), dtype=float)

    corrected = values.copy()
    for k in range(levels):
        kp = min(k + 1, levels - 1)
        km = max(k - 1, 0)
        gdds = (corrected[kp] - corrected[km]) / (sig[kp] - sig[km])
        corrected[k] -= gdds * gtpdif[k]
    return corrected


def corfrc(t, u, v, vor, div, dt, rate_v, rate_d, op, cp=CP,
           oraycl_z=None, oraycl_d=None):
    """Apply CORFRC frictional heating (``ddifc.F:69-128``).

    ``vor``/``div`` are the new-time spectral vorticity and divergence per
    zonal wavenumber; ``rate_v``/``rate_d`` are the effective ``DIFV`` and
    ``DIFD`` arrays shaped ``(43, levels)``.  The modified work fields are
    local: the caller's spectral arrays are not overwritten.
    """
    if len(vor) != 43 or len(div) != 43:
        raise ValueError("CORFRC expects 43 zonal wavenumbers")
    if len(rate_v) != 43 or len(rate_d) != 43:
        raise ValueError("CORFRC rates must be shaped (43, levels)")

    wvor = []
    wdiv = []
    for m, (zv, dd) in enumerate(zip(vor, div)):
        zv = np.asarray(zv, dtype=complex)
        dd = np.asarray(dd, dtype=complex)
        rv = _rate_for_m(rate_v, m)
        rd = _rate_for_m(rate_d, m)
        if oraycl_z is None:
            wvor.append(-rv * zv)
        else:
            add = np.asarray(oraycl_z[m], dtype=complex)
            wvor.append(-((rv + add.real) * zv.real
                         + 1j * (rv + add.imag) * zv.imag))
        if oraycl_d is None:
            wdiv.append(-rd * dd)
        else:
            add = np.asarray(oraycl_d[m], dtype=complex)
            wdiv.append(-((rd + add.real) * dd.real
                         + 1j * (rd + add.imag) * dd.imag))
    gtudif, gtvdif = op.wind(wvor, wdiv)
    return (np.asarray(t, dtype=float)
            - (np.asarray(u, dtype=float) * gtudif
               + np.asarray(v, dtype=float) * gtvdif) / cp * (2.0 * dt))


def spectra_from_state(op, basic, state, base_logp):
    """Analyze a grid state for the NMDCOR correction inputs.

    The Python Stepper already has the new spectral state from its time
    integration and passes it directly.  This helper is for callers that
    only hold the synthesized grid state.
    """
    vor, div = op.analyze_wind(state.u, state.v)
    p = np.asarray(state.p)
    if p.ndim == 3 and p.shape[0] == 1:
        p = p[0]
    logp = op.analysis(np.log(p + basic.p) - base_logp)
    return CorrectionSpectra(vor, div, logp)


def apply_nmdcor(state, spectra, dt, settings, op, *, rate_v, rate_d,
                 rate_t, rate_q, cp=CP, sig=None, oraycl_z=None, oraycl_d=None):
    """Apply enabled NMDCOR corrections to the new grid state.

    The order follows ``dstep-2.F:162-185``: OTPDIF, then OQPDIF, then
    OFRICH.  OFRICH sees the temperature after OTPDIF and the unmodified
    new-time grid winds, matching the original CORFRC arguments.  Input
    arrays are never modified; when all flags are false the original state
    object is returned unchanged.
    """
    t = state.t
    q = state.q
    if settings.otpdif:
        t = cordif(t, spectra.logp, dt, rate_t, op, sig)
    if settings.oqpdif:
        q = cordif(q, spectra.logp, dt, rate_q, op, sig)
    if settings.ofrich:
        t = corfrc(t, state.u, state.v, spectra.vor, spectra.div, dt,
                   rate_v, rate_d, op, cp,
                   oraycl_z=oraycl_z, oraycl_d=oraycl_d)
    if t is state.t and q is state.q:
        return state
    return state._replace(t=t, q=q)
