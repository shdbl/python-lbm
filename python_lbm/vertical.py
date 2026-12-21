"""Bottom-up CSIG20. SETSI, DSETVH, DSETVD, WHYDRO and GHYDRO.

All vertical arrays use axis 0. Units: K, kg/kg, m, m²/s².
The archived build promoted single-precision DATA literals to REAL*8.
"""
import numpy as np

from .constants import coerce_constants

CP, R, G = np.array([1004.6,287.04,9.8],dtype="f4").astype("f8")
KAPPA = R/CP
EPSVT = 0.606047889759080  # SYSOUT
HALF = np.array([1,.99,.97,.93,.87,.79,.70,.60,.50,.41,.33,.26,.20,.15,
                 .10,.07,.05,.04,.03,.02,0],dtype="f4").astype("f8")
DS = -np.diff(HALF)
SIG = (-np.diff(HALF**(1+KAPPA))/(DS*(1+KAPPA)))**(1/KAPPA)
DSM = -np.diff(np.r_[1,SIG,0])
ALPHA = (HALF[:-1]/SIG)**KAPPA - 1
BETA = 1 - (HALF[1:]/SIG)**KAPPA
SKAPPA = (HALF[:-1]*ALPHA + HALF[1:]*BETA)/DS
ATF = np.r_[0, ALPHA[1:]/(1-(SIG[1:]/SIG[:-1])**KAPPA)]
BTF = np.r_[BETA[:-1]/((SIG[:-1]/SIG[1:])**KAPPA-1), 0]
ATF[-1] = BTF[-2] = .5
WW = CP*(np.tril(np.broadcast_to(ALPHA,(20,20))) +
         np.tril(np.broadcast_to(BETA,(20,20)),-1))
SS = (HALF[:-1,None]-np.triu(np.ones((20,20))))*DS


class VerticalProfile:
    """SETSI/DSETVD arrays derived from per-experiment NMPCON constants.

    The module-level arrays above remain the archived defaults for existing
    callers.  This class recomputes every constant-dependent array privately;
    it never mutates the module globals or another experiment's profile.
    """

    def __init__(self, constants=None):
        self.constants = c = coerce_constants(constants)
        self.cp = np.float64(c.cp)
        self.rair = np.float64(c.rair)
        self.rvap = np.float64(c.rvap)
        self.er = np.float64(c.er)
        self.grav = np.float64(c.grav)
        self.el = np.float64(c.el)
        self.kappa = self.rair / self.cp
        self.half = HALF
        self.ds = DS
        self.ss = SS
        kappa = self.kappa
        sig = (-np.diff(HALF**(1+kappa))/(DS*(1+kappa)))**(1/kappa)
        self.sig = sig
        self.dsm = -np.diff(np.r_[1, sig, 0])
        self.alpha = (HALF[:-1]/sig)**kappa - 1
        self.beta = 1 - (HALF[1:]/sig)**kappa
        self.skappa = (HALF[:-1]*self.alpha + HALF[1:]*self.beta)/DS
        atf = np.r_[0, self.alpha[1:]/(1-(sig[1:]/sig[:-1])**kappa)]
        btf = np.r_[self.beta[:-1]/((sig[:-1]/sig[1:])**kappa-1), 0]
        atf[-1] = btf[-2] = .5
        self.atf = atf
        self.btf = btf
        self.ww = self.cp*(np.tril(np.broadcast_to(self.alpha,(20,20))) +
                            np.tril(np.broadcast_to(self.beta,(20,20)),-1))
        self.epsv = np.float64(c.epsv)
        self.epsvt = np.float64(c.epsvt)

    def virtual(self, t, q, dt=None, dq=None):
        if (dt is None) != (dq is None):
            raise ValueError("provide both perturbations")
        t,q = np.asarray(t,float),np.asarray(q,float)
        if dt is None:
            return t*(1+self.epsvt*q)
        dt,dq = np.asarray(dt,float),np.asarray(dq,float)
        return dt + self.epsvt*(dt*q+t*dq)

    def geopotential(self, temp):
        t = np.asarray(temp)
        if t.ndim == 0 or t.shape[0] != 20:
            raise ValueError("expected 20 full levels on axis 0")
        return (self.ww @ t.reshape(20,-1)).reshape(t.shape)

    def height(self, tv, surface=0.):
        return np.asarray(surface) + self.geopotential(tv)/self.grav


_DEFAULT_PROFILE = None


def default_profile():
    """Shared read-only default profile; custom experiments build their own."""
    global _DEFAULT_PROFILE
    if _DEFAULT_PROFILE is None:
        _DEFAULT_PROFILE = VerticalProfile()
    return _DEFAULT_PROFILE


def virtual(t, q, dt=None, dq=None, *, profile=None):
    """VIRTMB or VIRTMP, without perturbation products."""
    return (default_profile() if profile is None else profile).virtual(
        t, q, dt, dq)


def geopotential(temp, *, profile=None):
    """WHYDRO. Zero surface contribution, accepts complex spectral modes."""
    return (default_profile() if profile is None else profile).geopotential(temp)


def height(tv, surface=0., *, profile=None):
    """GHYDRO in metres, including optional surface height."""
    return (default_profile() if profile is None else profile).height(tv, surface)


class Implicit:
    """DSETVD operators, set once from basic-state temperature (not Tv)."""
    def __init__(self, temp, tbar0=None, *, profile=None):
        p = default_profile() if profile is None else profile
        t = np.asarray(temp,float)
        if t.shape not in [(20,),(20,64,128)]:
            raise ValueError("expected 20-level profile or T42L20 grid")
        # DSETVD sums IJDIM slots, including the repeated first longitude.
        if t.ndim == 3:
            t = np.concatenate((t,t[:,:,:1]),axis=2)
        if tbar0 is None:
            self.tbar = b = t.reshape(20,-1).mean(axis=1)
            self.tbarm = h = np.r_[b[0],p.atf[1:]*b[1:]+p.btf[:-1]*b[:-1]]
        else:
            # NMTBAR OTBAR0: both TBAR and TBARM are the constant TBAR0.
            if (isinstance(tbar0, bool) or not np.isscalar(tbar0)
                    or not np.isfinite(tbar0) or tbar0 <= 0):
                raise ValueError("tbar0 must be a positive finite temperature")
            self.tbar = b = np.full(20, float(tbar0))
            self.tbarm = h = b.copy()
        self.gg = p.cp*p.skappa*b
        qq = np.diag((h-b)/p.ds)+np.diag((b[:-1]-h[1:])/p.ds[:-1],1)
        rr = -b[:,None]/p.ds[:,None]*(p.ww.T/p.cp)*p.ds
        self.tmtx = qq @ p.ss - rr
        self.whmtx = p.ww @ self.tmtx
        self.gcmtx = np.outer(self.gg,p.ds)
