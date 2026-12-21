"""Physical scalar and vector operators on the WK T42 Gaussian grid.

Grid axes (..., latitude, longitude), north first. Spectra are grouped by m.
See dynamics/dvect.F (HGRAD, UV2VDW, VDW2UV) and dsetc.F (DSETED).
"""
import numpy as np
from .spectral import ScalarT42, _get_fft

RADIUS = 6_370_000.0  # m, include/zcpar.F ER and historical SYSOUT


class VectorT42(ScalarT42):
    _instance = None

    def __new__(cls, radius=None):
        if cls is VectorT42 and radius is None:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
            return cls._instance
        return super().__new__(cls)

    def __init__(self, radius=None):
        if getattr(self, "_vector_initialized", False):
            return
        super().__init__()
        r = RADIUS if radius is None else radius
        if (isinstance(r, bool) or not isinstance(r, (int, float))
                or not np.isfinite(r) or r <= 0):
            raise ValueError("radius must be a positive finite number")
        self.radius = float(r)
        self.coslat = np.sqrt(1 - self.mu**2)
        self.dx, self.dy, self.eigen = [], [], []
        for m, p in enumerate(self.basis):
            n = np.arange(m, 43, dtype=float)
            # (1-mu^2) dP/dmu, with normalized P and zero P_(m-1)^m.
            d = -self.mu[:, None] * n * p
            d[:, 1:] += p[:, :-1] * np.sqrt(
                (n[1:]**2 - m*m)*(2*n[1:]+1)/(2*n[1:]-1))
            scale = 1 / (self.radius * self.coslat[:, None])
            self.dx.append(np.asarray(1j*m*p*scale, complex))
            self.dy.append(np.asarray(d*scale, complex))
            self.eigen.append(-n*(n+1)/self.radius**2)
        self._vector_initialized = True

    def laplacian(self, c, inverse=False):
        """Inverse chooses the zero-mean solution, dropping the constant."""
        if len(c) != 43:
            raise ValueError("expected 43 zonal wavenumbers")
        if inverse:
            return [np.divide(np.asarray(a, dtype=complex), e,
                              out=np.zeros_like(a, dtype=complex), where=e != 0)
                    for a,e in zip(c,self.eigen)]
        return [a*e for a,e in zip(c,self.eigen)]

    def gradient(self, c):
        """Eastward and northward physical derivatives per metre."""
        if len(c) != 43:
            raise ValueError("expected 43 zonal wavenumbers")
        leading = c[0].shape[:-1]
        fx = np.zeros((*leading, 64, 65), complex)
        fy = np.zeros((*leading, 64, 65), complex)
        for m, (x, y) in enumerate(zip(self.dx, self.dy)):
            value = c[m]
            fx[..., :, m] = value @ x.T
            fy[..., :, m] = value @ y.T
        fft = _get_fft()
        return (fft.irfft(fx, n=128, norm="forward"),
                fft.irfft(fy, n=128, norm="forward"))

    def _fourier_winds(self, u, v):
        if u.shape != v.shape or u.shape[-2:] != (64,128):
            raise ValueError("expected two matching 64x128 grids")
        fft = _get_fft()
        return [fft.rfft(np.asarray(a,dtype=float), norm="forward")
                for a in (u,v)]

    def analyze_wind(self, u, v):
        """Project m/s winds onto relative vorticity and divergence (1/s).

        Integration by parts puts the derivatives on the test functions.
        """
        fu, fv = self._fourier_winds(u, v)
        zeta, div = [], []
        for m,(x,y) in enumerate(zip(self.dx,self.dy)):
            a,b = fu[...,m]*self.weights, fv[...,m]*self.weights
            zeta.append(a @ y + b @ x)
            div.append(a @ x - b @ y)
        return zeta, div

    def analyze_divergence(self, u, v):
        """Project m/s winds onto divergence only (1/s)."""
        fu, fv = self._fourier_winds(u, v)
        div = []
        for m,(x,y) in enumerate(zip(self.dx,self.dy)):
            a,b = fu[...,m]*self.weights, fv[...,m]*self.weights
            div.append(a @ x - b @ y)
        return div

    def wind(self, zeta, div):
        """Invert vorticity and divergence to eastward and northward winds."""
        px, py = self.gradient(self.laplacian(zeta, inverse=True))
        cx, cy = self.gradient(self.laplacian(div, inverse=True))
        return cx-py, cy+px
