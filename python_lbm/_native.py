"""Native C++ acceleration wrapper with pure-Python fallback.

Attempts to load the compiled ``python_lbm._core`` extension (nanobind + pocketfft).
When unavailable, ``HAS_NATIVE`` is False and ``backend="auto"`` transparently
uses the pure-Python ``Stepper``; ``backend="cpp"`` raises ``RuntimeError``.
"""
from __future__ import annotations

import os

import numpy as np

from . import vertical as vert
from .dynamics import State

try:
    # Windows wheels are compiled with -mavx2 -mfma. Check before loading.
    if os.name == "nt":
        from importlib import import_module
        features = import_module("numpy._core._multiarray_umath" if
                                 int(np.__version__.split(".")[0]) >= 2 else
                                 "numpy.core._multiarray_umath").__cpu_features__
        if not (features.get("AVX2") and features.get("FMA3")):
            raise ImportError("python-lbm C++ requires AVX2 and FMA3")
    from . import _core
    HAS_NATIVE = True
    NATIVE_VERSION = getattr(_core, "__version__", None)
    NATIVE_COMPILER = getattr(_core, "compiler", None)
    _IMPORT_ERROR = None
except ImportError as exc:
    _core = None
    HAS_NATIVE = False
    NATIVE_VERSION = None
    NATIVE_COMPILER = None
    _IMPORT_ERROR = exc


VALID_BACKENDS = ("auto", "cpp", "python")
AUTO_THREAD_CAP = 8


def default_auto_threads():
    """Default automatic C++ thread count when PYTHON_LBM_NUM_THREADS is unset."""
    cpu = os.cpu_count() or 1
    return max(1, min(AUTO_THREAD_CAP, cpu))


def resolve_threads(threads=None):
    """Resolve C++ thread count from explicit argument or PYTHON_LBM_NUM_THREADS.

    An unset or empty environment variable uses the automatic default. Any
    other environment value must be a positive integer; invalid values raise
    ValueError, matching the explicit ``threads`` argument validation.
    """
    if threads is not None:
        if isinstance(threads, bool) or not isinstance(threads, int) or threads <= 0:
            raise ValueError(f"threads must be a positive integer or None; got {threads!r}")
        return int(threads)
    raw = os.environ.get("PYTHON_LBM_NUM_THREADS")
    if raw is None or raw == "":
        return default_auto_threads()
    text = raw.strip()
    if not text:
        raise ValueError(
            f"PYTHON_LBM_NUM_THREADS must be a positive integer or empty; got {raw!r}")
    try:
        val = int(text, 10)
    except ValueError:
        raise ValueError(
            f"PYTHON_LBM_NUM_THREADS must be a positive integer; got {raw!r}") from None
    if val <= 0:
        raise ValueError(
            f"PYTHON_LBM_NUM_THREADS must be a positive integer; got {raw!r}")
    return val


def resolve_backend(backend="auto"):
    """Validate backend option and resolve 'auto' to 'cpp' or 'python'."""
    if backend not in VALID_BACKENDS:
        raise ValueError(f"unknown backend {backend!r}; expected one of {VALID_BACKENDS}")
    if backend == "python":
        return "python"
    if backend == "cpp":
        if not HAS_NATIVE:
            detail = f" ({_IMPORT_ERROR})" if _IMPORT_ERROR is not None else ""
            raise RuntimeError(
                f"C++ native backend requested (backend='cpp'), but python_lbm._core is not available{detail}. "
                "Run 'python -m python_lbm native build' to compile it."
            )
        return "cpp"
    # auto
    return "cpp" if HAS_NATIVE else "python"


def create_native_stepper(stepper, forcing=None, nthreads=None):
    """Build a NativeStepper initialized from a Python Stepper and optional forcing dict.

    Per-experiment NMPCON constants (CP/GRAV/EPSVT, radius ER and the derived
    vertical profile) and the NMDCOR switches are forwarded explicitly; the
    native kernel never falls back to module-level defaults.
    """
    settings = getattr(stepper, "settings", None)
    from .constants import coerce_constants
    constants = getattr(stepper, "constants", None)
    if constants is None:
        constants = coerce_constants(
            getattr(getattr(stepper, "dyn", None), "constants", None))
    profile = getattr(stepper, "profile", None)
    if profile is None:
        profile = getattr(getattr(stepper, "dyn", None), "profile", None)
    if profile is None:
        profile = vert.default_profile()
    if settings is not None and getattr(settings, "oraycl", False):
        raise NotImplementedError(
            "wind-dependent Rayleigh damping (dissipation.oraycl / "
            "NMHDIF.ORAYCL) is not implemented in the C++ native kernel; use "
            "backend='python' for these experiments or disable oraycl")
    if not HAS_NATIVE:
        raise RuntimeError("python_lbm._core is not available")
    if settings is None:
        raise RuntimeError("stepper.settings is required to create the native stepper")
    resolved_threads = resolve_threads(nthreads)
    dyn = stepper.dyn
    b = dyn.basic
    op = dyn.op
    imp = dyn.implicit
    bf = dyn.flow

    basis_list = [np.ascontiguousarray(p, dtype=np.float64) for p in op.basis]
    dx_imag_list = [np.ascontiguousarray(x.imag, dtype=np.float64) for x in op.dx]
    dy_real_list = [np.ascontiguousarray(y.real, dtype=np.float64) for y in op.dy]
    diff_arr = np.ascontiguousarray(np.stack(stepper.diffusion, axis=0), dtype=np.float64)

    native = _core.NativeStepper(
        float(profile.cp), float(constants.grav), float(profile.epsvt),
        float(settings.tfil),
        np.ascontiguousarray(profile.ds, dtype=np.float64),
        np.ascontiguousarray(profile.half, dtype=np.float64),
        np.ascontiguousarray(profile.sig, dtype=np.float64),
        np.ascontiguousarray(profile.sig - profile.half[1:], dtype=np.float64),
        np.ascontiguousarray(profile.atf, dtype=np.float64),
        np.ascontiguousarray(profile.btf, dtype=np.float64),
        np.ascontiguousarray(profile.alpha, dtype=np.float64),
        np.ascontiguousarray(profile.beta, dtype=np.float64),
        np.ascontiguousarray(profile.skappa, dtype=np.float64),
        np.ascontiguousarray(profile.ww, dtype=np.float64),
        np.ascontiguousarray(b.p, dtype=np.float64),
        np.ascontiguousarray(dyn.logp, dtype=np.float64),
        np.ascontiguousarray(b.t, dtype=np.float64),
        np.ascontiguousarray(b.q, dtype=np.float64),
        np.ascontiguousarray(b.u, dtype=np.float64),
        np.ascontiguousarray(b.v, dtype=np.float64),
        np.ascontiguousarray(dyn.bx, dtype=np.float64),
        np.ascontiguousarray(dyn.by, dtype=np.float64),
        np.ascontiguousarray(dyn.bd, dtype=np.float64),
        np.ascontiguousarray(dyn.absolute, dtype=np.float64),
        np.ascontiguousarray(dyn.tv, dtype=np.float64),
        np.ascontiguousarray(dyn.tvbar, dtype=np.float64),
        np.ascontiguousarray(dyn.btbar, dtype=np.float64),
        np.ascontiguousarray(bf.sigma_dot, dtype=np.float64),
        np.ascontiguousarray(bf.omega_factor, dtype=np.float64),
        np.ascontiguousarray(imp.gg, dtype=np.float64),
        np.ascontiguousarray(imp.tmtx, dtype=np.float64),
        np.ascontiguousarray(imp.whmtx, dtype=np.float64),
        np.ascontiguousarray(imp.gcmtx, dtype=np.float64),
        np.ascontiguousarray(stepper.rate_z, dtype=np.float64),
        np.ascontiguousarray(stepper.rate_d, dtype=np.float64),
        np.ascontiguousarray(stepper.rate_t, dtype=np.float64),
        np.ascontiguousarray(stepper.rate_q, dtype=np.float64),
        diff_arr,
        np.ascontiguousarray(op.weights, dtype=np.float64),
        basis_list,
        dx_imag_list,
        dy_real_list,
        nthreads=resolved_threads,
        er=float(constants.er),
        otpdif=bool(settings.otpdif),
        oqpdif=bool(settings.oqpdif),
        ofrich=bool(settings.ofrich),
    )
    if forcing:
        fp_arr = None
        if "p" in forcing:
            fp_arr = np.ascontiguousarray(forcing["p"], dtype=np.float64)
            if fp_arr.ndim == 3 and fp_arr.shape[0] == 1:
                fp_arr = fp_arr[0]
        native.set_forcing(
            np.ascontiguousarray(forcing["v"], dtype=np.float64) if "v" in forcing else None,
            np.ascontiguousarray(forcing["d"], dtype=np.float64) if "d" in forcing else None,
            np.ascontiguousarray(forcing["t"], dtype=np.float64) if "t" in forcing else None,
            fp_arr,
            np.ascontiguousarray(forcing["q"], dtype=np.float64) if "q" in forcing else None,
        )
    return native


def ensure_dt(native, stepper, dt):
    """Register dt matrices into NativeStepper if not already cached."""
    dt = float(dt)
    if not native.has_dt(dt):
        solve, diff, factors = stepper.matrices(dt)
        native.register_dt_matrices(
            dt,
            np.ascontiguousarray(solve, dtype=np.float64),
            [np.ascontiguousarray(m, dtype=np.float64) for m in diff],
            factors["one_d"],
            factors["one_t"],
            factors["two_z"],
            factors["two_t"],
            factors["two_q"],
        )


class NativeStepperAdapter:
    """Adapter exposing Stepper.step(current, previous, dt, forcing, startup) over NativeStepper.

    Like the underlying NativeStepper and its ThreadPool, an adapter is not
    safe for concurrent calls from multiple Python threads.
    """

    def __init__(self, stepper, forcing=None, nthreads=None):
        self.stepper = stepper
        self.dyn = stepper.dyn
        self.native = create_native_stepper(stepper, forcing=forcing, nthreads=nthreads)
        self._forcing_id = id(forcing) if forcing else None

    def step(self, current, previous, dt, forcing=None, startup=False):
        use_forcing = bool(forcing)
        if use_forcing and id(forcing) != self._forcing_id:
            fp_arr = None
            if "p" in forcing:
                fp_arr = np.ascontiguousarray(forcing["p"], dtype=np.float64)
                if fp_arr.ndim == 3 and fp_arr.shape[0] == 1:
                    fp_arr = fp_arr[0]
            self.native.set_forcing(
                np.ascontiguousarray(forcing["v"], dtype=np.float64) if "v" in forcing else None,
                np.ascontiguousarray(forcing["d"], dtype=np.float64) if "d" in forcing else None,
                np.ascontiguousarray(forcing["t"], dtype=np.float64) if "t" in forcing else None,
                fp_arr,
                np.ascontiguousarray(forcing["q"], dtype=np.float64) if "q" in forcing else None,
            )
            self._forcing_id = id(forcing)
        ensure_dt(self.native, self.stepper, dt)
        ap_arr = np.ascontiguousarray(current.p, dtype=np.float64)
        if ap_arr.ndim == 3 and ap_arr.shape[0] == 1:
            ap_arr = ap_arr[0]
        bp_arr = np.ascontiguousarray(previous.p, dtype=np.float64)
        if bp_arr.ndim == 3 and bp_arr.shape[0] == 1:
            bp_arr = bp_arr[0]
        new_t, prev_t, omega = self.native.step(
            np.ascontiguousarray(current.u, dtype=np.float64),
            np.ascontiguousarray(current.v, dtype=np.float64),
            np.ascontiguousarray(current.t, dtype=np.float64),
            ap_arr,
            np.ascontiguousarray(current.q, dtype=np.float64),
            np.ascontiguousarray(previous.u, dtype=np.float64),
            np.ascontiguousarray(previous.v, dtype=np.float64),
            np.ascontiguousarray(previous.t, dtype=np.float64),
            bp_arr,
            np.ascontiguousarray(previous.q, dtype=np.float64),
            float(dt),
            use_forcing,
            bool(startup),
        )
        return State(*new_t), State(*prev_t), omega
