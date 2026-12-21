"""ACHKV-style checks using the CLASSIC source ranges."""
import warnings
import numpy as np

RANGES = ((-200,200),(-200,200),(100,400),(400,1100),(-.01,.05))


def check_state(fields, label, detailed=False):
    messages = []
    for name,x,(lo,hi) in zip(("U","V","T","PS","Q"),fields,RANGES):
        if not np.isfinite(x).all():
            raise FloatingPointError(f"{label} {name}: nonfinite value")
        mask = (x<lo)|(x>hi)
        if mask.any() or detailed:
            messages.append(f"{name} min={x.min():.6g} max={x.max():.6g} "
                            f"outside [{lo},{hi}]={mask.sum()}")
        if detailed:
            grid = x.reshape(-1,64,128)
            messages.append(f"{name} level means {grid.mean(axis=(1,2)).tolist()}")
    if messages:
        warnings.warn(label+" | "+" | ".join(messages),RuntimeWarning,stacklevel=2)


def perturbation_finite(fields):
    if not all(np.isfinite(x).all() for x in fields):
        raise FloatingPointError("nonfinite perturbation")
