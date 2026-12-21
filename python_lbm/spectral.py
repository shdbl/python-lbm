"""T42 scalars. util/uspst.F LGNDRE, usphe.F SPG2W and solver/util/mkfrcng.f."""
from decimal import Decimal, localcontext
from functools import lru_cache
import numpy as np

_fft = None


def _get_fft():
    global _fft
    if _fft is None:
        try:
            from scipy import fft as _scipy_fft
            _fft = _scipy_fft
        except ImportError:  # separated environments without scipy keep the numpy backend
            _fft = np.fft
    return _fft


@lru_cache(maxsize=1)
def gauss64():
    """Refine near-pole nodes and weights before rounding to float64."""
    pairs = []
    with localcontext() as ctx:
        ctx.prec = 42
        for seed in np.polynomial.legendre.leggauss(64)[0]:
            x = Decimal.from_float(float(seed))
            for _ in range(4):
                a, b = Decimal(1), x
                for k in range(2,65):
                    a, b = b, ((2*k-1)*x*b-(k-1)*a)/k
                derivative = 64*(a-x*b)/(1-x*x)
                x -= b/derivative
            pairs.append((float(x),float(2/((1-x*x)*derivative**2))))
    return np.array(pairs).T


class ScalarT42:
    _instance = None

    def __new__(cls):
        if cls is ScalarT42:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
            return cls._instance
        return super().__new__(cls)

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        x, w = gauss64().copy()
        self.mu, self.weights = x[::-1], w[::-1] / 2
        self.basis = []
        diag = np.ones(64)
        for m in range(43):
            if m:
                diag = diag * np.sqrt((2*m+1)/(2*m)*(1-self.mu**2))
            p = [diag]
            for n in range(m+1, 43):
                e = np.sqrt((n*n-m*m)/(4*n*n-1))
                prev = 0 if n == m+1 else last * p[-2]
                p.append((self.mu*p[-1]-prev)/e)
                last = e
            self.basis.append(np.stack(p, axis=1))
        # Complex copies keep both analysis and synthesis on the same BLAS
        # complex kernels; values are identical to the real basis.
        self.basis_complex = [p.astype(complex) for p in self.basis]
        self._initialized = True

    def analysis(self, grid):
        if grid.shape[-2:] != (64,128):
            raise ValueError("expected 64x128 grid")
        f = _get_fft().rfft(np.asarray(grid, dtype="f8"), norm="forward")
        return [(f[..., m]*self.weights) @ p
                for m,p in enumerate(self.basis_complex)]

    def synthesis(self, spectra):
        if len(spectra) != 43:
            raise ValueError("expected 43 zonal wavenumbers")
        # Build the full 65-column spectrum directly so the FFT backend does
        # not have to pad the 43 retained zonal columns on every call.
        leading = spectra[0].shape[:-1]
        f = np.zeros((*leading, 64, 65), complex)
        for m,(c,p) in enumerate(zip(spectra,self.basis_complex)):
            f[..., :, m] = c @ p.T
        return _get_fft().irfft(f, n=128, norm="forward")


def pack_heating(spectra):
    """Dry OWALL, 20 temperature levels in K/s. No global mean."""
    groups = []
    for m, c in enumerate(spectra):
        t = c[:,1:].real if not m else np.stack([c.real,c.imag],axis=-1).reshape(20,-1)
        group = np.zeros((61,t.shape[1]))
        group[40:60] = t
        groups.append(group.ravel())
    return np.concatenate(groups)
