"""Fixed historical T42L20 dry case: DMTRIX, TINTGR, SOLVDF, DADVNC."""
import numpy as np
from .dynamics import State, Waves
from .constants import coerce_constants
from .config import Dissipation
from .nmdcor import CorrectionSpectra, apply_nmdcor
from .vector import RADIUS
from .vertical import default_profile

N = np.arange(43)
LAP = -N*(N+1)/RADIUS**2
DAY = 86400.
DRAG = 1/(np.array([1,1,1,5,15]+[30]*13+[1,1])*DAY)


def rayleigh_coefficients(settings, profile=None):
    """DSETDF RAY0/RAYLEI/RAYLED profiles, their rates and enable masks.

    The masks reproduce the original ``RAYSVK(K)>0`` / ``RAYSDK(K)>0``
    tests that gate the addition of ``WR`` to ``DIFV`` / ``DIFD``.  A
    zero RAY0/RAY0D disables the corresponding profile unless a positive
    per-level RAYLEI/RAYLED override enables it.
    """
    p = default_profile() if profile is None else profile
    def rayleigh(days):
        if days <= 0:
            return np.zeros(20)
        if settings.rzofts_m is None:
            arg = (settings.z_sclh_m/settings.rz_sclh_m)*np.log(p.sig[-1]/p.sig)
        else:
            arg = (-settings.z_sclh_m*np.log(p.sig)-settings.rzofts_m)/settings.rz_sclh_m
        return np.maximum(1.+np.tanh(arg), 1e-20)/(days*DAY)
    rz = rayleigh(settings.ray0_days)
    rd = rz.copy() if settings.ray0d_days is None else rayleigh(settings.ray0d_days)
    base_d = settings.ray0_days if settings.ray0d_days is None else settings.ray0d_days
    mask_z = np.full(20, settings.ray0_days > 0, dtype=bool)
    mask_d = np.full(20, base_d > 0, dtype=bool)
    for k, value in enumerate(settings.raylei_days):
        if value is not None:
            rz[k] = rd[k] = 1/(value*DAY)
            mask_z[k] = mask_d[k] = True
    for k, value in enumerate(settings.rayled_days):
        if value is not None:
            rd[k] = 1/(value*DAY)
            mask_d[k] = True
    return rz, rd, mask_z, mask_d


def horizontal_rates(settings, *, profile=None):
    """DSETDF: horizontal diffusion plus Rayleigh damping, shape (43, 20)."""
    p = default_profile() if profile is None else profile
    base = N*(N+1)/(42*43)
    orders = np.array([settings.order if value is None else value
                       for value in settings.orderk])
    exponent = (orders//2)[None,:]
    def rates(scalar, layer):
        days = np.full(20, settings.tefold_days if scalar is None else scalar)
        for k in range(20):
            if settings.tefolk_days[k] is not None:
                days[k] = settings.tefolk_days[k]
            value = layer[k]
            if value is not None:
                days[k] = value
        return base[:,None]**exponent/(days*DAY)[None,:]
    def velocity(h):
        return np.maximum(h-h[1:2,:], 0.)
    rz, rd, _, _ = rayleigh_coefficients(settings, profile)
    h = {
        "z": velocity(rates(settings.tefv_days, settings.tefvk_days)),
        "d": velocity(rates(settings.tefd_days, settings.tefdk_days)),
        "t": rates(settings.teft_days, settings.teftk_days),
        "q": rates(settings.tefq_days, settings.tefqk_days),
    }
    return {
        "z": h["z"] + rz[None,:],
        "d": h["d"] + rd[None,:],
        "t": h["t"],
        "q": h["q"],
    }


def vertical_diffusion(profile=None):
    """dsetd-2.F lines 546-565, top and bottom use reflected neighbours."""
    p = default_profile() if profile is None else profile
    lower = 1/(p.ds*p.dsm[:-1])
    upper = 1/(p.ds*p.dsm[1:])
    diag = -(lower+upper)
    lower[-1], upper[0] = -diag[-1], -diag[0]
    return (np.diag(diag)+np.diag(lower[1:],-1)+np.diag(upper[:-1],1))/(1000*DAY)


class Stepper:
    def __init__(self, dynamics, settings=None):
        self.dyn = dynamics
        self.settings = c = settings or Dissipation()
        self.constants = getattr(dynamics, "constants", None)
        if self.constants is None:
            self.constants = coerce_constants(None)
        self.profile = getattr(dynamics, "profile", None) or default_profile()
        self.lap = -N*(N+1)/self.constants.er**2
        self.ww = self.profile.ww
        self.ds = self.profile.ds
        def rate(days):
            ds = np.asarray(days,float)
            return np.divide(1.,ds*DAY,out=np.zeros_like(ds),where=ds>0)
        rates = horizontal_rates(c, profile=self.profile)
        self.rate_z = rates["z"]+rate(c.ddragv)
        self.rate_d = rates["d"]+rate(c.ddragd)
        self.rate_t = rates["t"]+rate(c.ddragt)
        self.rate_q = rates["q"]+rate(c.ddragq)
        self.oraycl_wr = None
        self.oraycl_z = None
        self.oraycl_d = None
        if c.oraycl:
            from .rayleigh import wind_rayleigh_spectra
            _, _, enabled_z, enabled_d = rayleigh_coefficients(c, self.profile)
            wr = wind_rayleigh_spectra(dynamics.basic.u, float(c.raycl0_days)*DAY,
                                       dynamics.op)
            self.oraycl_wr = wr
            self.oraycl_z = [item*enabled_z[:,None] for item in wr]
            self.oraycl_d = [item*enabled_d[:,None] for item in wr]
        diff = vertical_diffusion(self.profile)
        self.diffusion = [diff * (rate(profile)*1000*DAY)[:,None]
                          if min(profile)>0 else np.zeros_like(diff)
                          for profile in (c.vdifv,c.vdifd,c.vdift,c.vdifq)]
        self.cache = {}
        self.lp = dynamics.logp
        self.basep = np.exp(self.lp)

    def matrices(self, dt):
        if dt not in self.cache:
            a = self.dyn.implicit
            ident = np.eye(20)
            mt = 1+2*dt*self.rate_t
            rate_d_matrix = self.rate_d
            if self.oraycl_d is not None:
                # DMTRIX uses DIFD(NMO(1,0,N),K): the m=0, l=N real slot.
                rate_d_matrix = self.rate_d + self.oraycl_d[0].real.T
            mv = 1+2*dt*rate_d_matrix
            matrix = ((mv*mt)[:,:,None]*ident -
                      (dt**2*self.lap)[:,None,None]*(a.whmtx+mt[:,:,None]*a.gcmtx))
            diff = [np.linalg.inv(ident-dt*rate) for rate in self.diffusion]
            # Per-step coefficients depend on dt only; slice them per zonal
            # wavenumber instead of recomputing them at every step.
            factors = {
                "one_d": np.ascontiguousarray((1+dt*self.rate_d).T),
                "one_t": np.ascontiguousarray((1+dt*self.rate_t).T),
                "two_z": np.ascontiguousarray((1+2*dt*self.rate_z).T),
                "two_t": np.ascontiguousarray((1+2*dt*self.rate_t).T),
                "two_q": np.ascontiguousarray((1+2*dt*self.rate_q).T),
            }
            if self.oraycl_d is not None:
                from .rayleigh import mode_rate_components
                one_d_re, one_d_im, two_z_re, two_z_im = [], [], [], []
                for m in range(43):
                    dr, di = mode_rate_components(self.rate_d, self.oraycl_d, m)
                    zr, zi = mode_rate_components(self.rate_z, self.oraycl_z, m)
                    one_d_re.append(1+dt*dr)
                    one_d_im.append(1+dt*di)
                    two_z_re.append(1+2*dt*zr)
                    two_z_im.append(1+2*dt*zi)
                factors["oraycl_one_d_re"] = one_d_re
                factors["oraycl_one_d_im"] = one_d_im
                factors["oraycl_two_z_re"] = two_z_re
                factors["oraycl_two_z_im"] = two_z_im
            self.cache[dt] = np.linalg.inv(matrix),diff,factors
        return self.cache[dt]

    def advance_spectral(self, old, tendency, dt):
        a = self.dyn.implicit
        solve,diff,factors = self.matrices(dt)
        out = Waves([],[],[],[],[])
        two_dt = 2*dt
        if self.oraycl_d is not None:
            for m, (prev,rhs) in enumerate(zip(zip(*old),zip(*tendency))):
                z,d,t,p,q = prev
                rz,rd,rt,rp,rq = rhs
                mt = factors["two_t"][:,m:]
                tmp = t*factors["one_t"][:,m:]
                tmp += dt*rt
                phi = self.ww @ tmp
                phi += mt*a.gg[:,None]*(p+dt*rp)
                od_r = factors["oraycl_one_d_re"][m]
                od_i = factors["oraycl_one_d_im"][m]
                tmp = (d.real*od_r + 1j*d.imag*od_i)
                tmp += dt*rd
                tmp *= mt
                tmp -= dt*self.lap[m:]*phi
                right = tmp
                mean = (solve[m:] @ right.T[:, :, None])[..., 0].T
                numerator = z+two_dt*rz
                next_z = (numerator.real/factors["oraycl_two_z_re"][m]
                          + 1j*numerator.imag/factors["oraycl_two_z_im"][m])
                next_d = 2*mean-d
                next_t = (t+two_dt*(rt-a.tmtx@mean))/mt
                next_p = p+two_dt*(rp-self.ds@mean)
                next_q = (q+two_dt*rq)/factors["two_q"][:,m:]
                j = max(0,2-m)
                for wind, mat in zip((next_z,next_d),diff):
                    wind[:,j:] = mat @ wind[:,j:]
                for seq,value in zip(out,(next_z,next_d,diff[2]@next_t,next_p,diff[3]@next_q)):
                    seq.append(value)
            return out
        for m, (prev,rhs) in enumerate(zip(zip(*old),zip(*tendency))):
            z,d,t,p,q = prev
            rz,rd,rt,rp,rq = rhs
            mt = factors["two_t"][:,m:]
            tmp = t*factors["one_t"][:,m:]
            tmp += dt*rt
            phi = self.ww @ tmp
            phi += mt*a.gg[:,None]*(p+dt*rp)
            tmp = d*factors["one_d"][:,m:]
            tmp += dt*rd
            tmp *= mt
            tmp -= dt*self.lap[m:]*phi
            right = tmp
            mean = (solve[m:] @ right.T[:, :, None])[..., 0].T
            next_z = (z+two_dt*rz)/factors["two_z"][:,m:]
            next_d = 2*mean-d
            next_t = (t+two_dt*(rt-a.tmtx@mean))/mt
            next_p = p+two_dt*(rp-self.ds@mean)
            next_q = (q+two_dt*rq)/factors["two_q"][:,m:]
            j = max(0,2-m)
            for wind, mat in zip((next_z,next_d),diff):
                wind[:,j:] = mat @ wind[:,j:]
            for seq,value in zip(out,(next_z,next_d,diff[2]@next_t,next_p,diff[3]@next_q)):
                seq.append(value)
        return out

    def step(self, current, previous, dt, forcing=None, startup=False):
        s = self.dyn.op
        old = Waves(*s.analyze_wind(previous.u,previous.v),
                    s.analysis(previous.t),s.analysis(np.log(previous.p+self.dyn.basic.p)-self.lp),
                    s.analysis(previous.q))
        tendency,omega = self.dyn.tendency(current,forcing)
        y = self.advance_spectral(old,tendency,dt)
        updated = State(*s.wind(y.vor,y.div),s.synthesis(y.t),
                        np.exp(self.lp+s.synthesis(y.logp))-self.basep,s.synthesis(y.q))
        # The second TFILT call is commented out in tintgr/aadmn-2.F.
        if not startup:
            beta = self.settings.tfil/(1-self.settings.tfil)
            alpha = 1-beta
            blended = []
            for a,b in zip(current,previous):
                value = beta*b
                term = alpha*a
                if value.shape == term.shape:
                    value += term
                else:
                    value = value + term
                blended.append(value)
            previous = State(*blended)
        if self.settings.nmdcor_enabled:
            # Original dstep-2.F applies NMDCOR after DADVNC and GENGD, to
            # the new A state only; the time-filtered previous state above
            # therefore remains untouched.
            updated = apply_nmdcor(
                updated, CorrectionSpectra(y.vor, y.div, y.logp), dt,
                self.settings, self.dyn.op,
                rate_v=self.rate_z, rate_d=self.rate_d,
                rate_t=self.rate_t, rate_q=self.rate_q,
                oraycl_z=self.oraycl_z, oraycl_d=self.oraycl_d,
                cp=self.constants.cp, sig=self.profile.sig)
        return updated,previous,omega
