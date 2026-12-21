"""WK tintgr grid tendencies, dgdyn-2.F and dterm-2.F.

State fields have levels first (bottom up), hPa surface pressure is 2-D.
Fixed-case OPT_CLASSIC excludes convection, but retains virtual temperature.
"""
from typing import NamedTuple
import numpy as np
from . import vertical as vert
from .constants import coerce_constants
from .vector import RADIUS, VectorT42


def col(x):
    return x[:, None, None]


class State(NamedTuple):
    u: np.ndarray
    v: np.ndarray
    t: np.ndarray
    p: np.ndarray
    q: np.ndarray

    @classmethod
    def from_gtool(cls, fields, prefix="GA"):
        u,v,t,p,q = (np.asarray(fields[prefix+k],dtype=float) for k in ("U","V","T","PS","Q"))
        return cls(u,v,t,p[0],q)

    def zero(self):
        return State(*(np.zeros_like(x) for x in self))


class Waves(NamedTuple):
    vor: list
    div: list
    t: list
    logp: list
    q: list


class Column(NamedTuple):
    adv: np.ndarray
    integral: np.ndarray
    sigma_dot: np.ndarray
    logp_dot: np.ndarray
    omega_factor: np.ndarray


def continuity(div, adv, *, profile=None):
    """PSDOT/PSDOTB, including the full-level OMGF multiplier."""
    p = vert.default_profile() if profile is None else profile
    ds_col, half_col = col(p.ds), col(p.half)
    sig_col = col(p.sig)
    flux = div+adv
    integ = np.cumsum((flux*ds_col)[::-1],axis=0)[::-1]
    sd = half_col*integ[0]
    sd[:-1] -= integ
    omega = sig_col*adv - col(p.sig-p.half[1:])*flux
    omega[:-1] -= integ[1:]
    return Column(adv,integ,sd,-integ[0],omega)


def centered(field, sd, *, profile=None):
    """Sigma advection of either wind component or humidity."""
    p = vert.default_profile() if profile is None else profile
    f = field[1:] - field[:-1]
    f *= sd[1:-1]
    f *= .5
    out = np.empty_like(field)
    out[0] = f[0]
    out[1:-1] = f[:-1] + f[1:]
    out[-1] = f[-1]
    out /= col(p.ds)
    return out


def thermal(t, tv, flow, *, profile=None):
    """GRTADV compression and interface temperature transport."""
    p = vert.default_profile() if profile is None else profile
    mid = col(p.atf[1:])*t[1:]
    tmp = col(p.btf[:-1])*t[:-1]
    mid += tmp
    flux = flow.sigma_dot[1:-1]
    raw = col(p.alpha)*tv
    raw *= flow.integral
    np.negative(raw, out=raw)
    tmp = mid - t[1:]
    tmp *= flux
    raw[1:] -= tmp
    tmp = t[:-1] - mid
    tmp *= flux
    tmp2 = col(p.beta[:-1])*tv[:-1]
    tmp2 *= flow.integral[1:]
    tmp += tmp2
    raw[:-1] -= tmp
    raw /= col(p.ds)
    tmp = col(p.skappa)*tv
    tmp *= flow.adv
    raw += tmp
    return raw


class Dynamics:
    def __init__(self, basic, op=None, *, tbar0=None, day_length_seconds=86400.,
                 constants=None):
        self.constants = c = coerce_constants(constants)
        self.profile = vert.VerticalProfile(c)
        if op is None:
            self.op = s = (VectorT42() if c.er == float(RADIUS)
                           else VectorT42(radius=c.er))
        else:
            self.op = s = op
            radius = getattr(s, "radius", RADIUS)
            if float(radius) != c.er:
                raise ValueError(
                    "spectral operator radius does not match physical constant ER")
        self.basic = b = basic
        if (isinstance(day_length_seconds, bool) or not np.isfinite(day_length_seconds)
                or day_length_seconds <= 0):
            raise ValueError("day_length_seconds must be positive and finite")
        self.implicit = vert.Implicit(b.t, tbar0, profile=self.profile)
        self.tbar = col(self.implicit.tbar)
        self.tv = self.profile.virtual(b.t,b.q)
        self.tvbar = self.tv-self.tbar
        self.btbar = b.t-self.tbar
        self.k = self.profile.cp*col(self.profile.skappa)
        self.logp = np.log(b.p)
        self.bx,self.by = s.gradient(s.analysis(self.logp))
        self.bz,self.bd = map(s.synthesis,s.analyze_wind(b.u,b.v))
        self.absolute = self.bz + (4*np.pi/float(day_length_seconds))*s.mu[:,None]
        self.flow = continuity(self.bd,b.u*self.bx+b.v*self.by,
                               profile=self.profile)

    def tendency(self, a, forcing=None):
        """Undamped explicit split. Forcing fields v,d,t,p,q in tendency units."""
        s,b = self.op,self.basic
        f = {} if forcing is None else forcing
        z,d = map(s.synthesis,s.analyze_wind(a.u,a.v))
        px,py = s.gradient(s.analysis(np.log(b.p+a.p)-self.logp))
        adv = a.u*self.bx
        adv += b.u*px
        adv += a.v*self.by
        adv += b.v*py
        flow = continuity(d,adv,profile=self.profile)
        pi = flow.logp_dot + (col(self.profile.ds)*d).sum(axis=0) + f.get("p",0)
        tv = self.profile.virtual(b.t,b.q,a.t,a.q)
        bf = self.flow
        du = a.v*self.absolute
        du += b.v*z
        tmp = tv*self.bx
        tmp += self.tvbar*px
        tmp *= self.k
        du -= tmp
        du += centered(b.u,flow.sigma_dot,profile=self.profile)
        du += centered(a.u,bf.sigma_dot,profile=self.profile)
        dv = a.u*self.absolute
        np.negative(dv, out=dv)
        dv -= b.u*z
        tmp = tv*self.by
        tmp += self.tvbar*py
        tmp *= self.k
        dv -= tmp
        dv += centered(b.v,flow.sigma_dot,profile=self.profile)
        dv += centered(a.v,bf.sigma_dot,profile=self.profile)
        ke = self.profile.geopotential(tv-a.t)
        ke += a.u*b.u
        ke += a.v*b.v
        wz,wd = s.analyze_wind(du,dv)
        wd = [y-lap for y,lap in zip(wd,s.laplacian(s.analysis(ke)))]
        for key, target in (("v",wz),("d",wd)):
            if key in f and np.any(f[key]):
                for dest,src in zip(target,s.analysis(f[key])):
                    dest += src

        heat = thermal(a.t,tv,bf,profile=self.profile)
        heat += thermal(b.t,self.tv,flow,profile=self.profile)
        heat += (self.implicit.tmtx @ d.reshape(20,-1)).reshape(d.shape)
        heat += f.get("t",0)
        moist = centered(b.q,flow.sigma_dot,profile=self.profile)
        moist += centered(a.q,bf.sigma_dot,profile=self.profile)
        moist += f.get("q",0)

        def transport_terms(x,ref,local):
            flux_x = a.u*ref
            flux_x += b.u*x
            flux_y = a.v*ref
            flux_y += b.v*x
            tmp = x*self.bd
            tmp += local
            tmp += ref*d
            return flux_x, flux_y, s.analysis(tmp)

        t_fx,t_fy,t_raw = transport_terms(a.t,self.btbar,heat)
        q_fx,q_fy,q_raw = transport_terms(a.q,b.q,moist)
        div = s.analyze_divergence(np.stack([t_fx,q_fx]), np.stack([t_fy,q_fy]))
        wt = [val - flux[0] for val,flux in zip(t_raw,div)]
        wq = [val - flux[1] for val,flux in zip(q_raw,div)]
        omega = flow.omega_factor*b.p
        omega += bf.omega_factor*a.p
        return Waves(wz,wd,wt,s.analysis(pi),wq),omega
