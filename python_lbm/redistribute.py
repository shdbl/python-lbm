"""NMRED and NMALL from solver/util/redist.f, using existing AMATRIX files.

Columns are ordered by forcing m, variable, layer, then meridional coefficient.
The routine streams records and does not construct the dynamical matrix.
"""
from pathlib import Path
import numpy as np
from .io import records,write_records


def redistribute(*, cdr, cfo, owall=False, oclassic=True, nmax=42,
                 ntr=None, lmax=None, mmax=None, kmax=20):
    ntr = nmax if ntr is None else ntr
    lmax = nmax if lmax is None else lmax
    mmax = nmax if mmax is None else mmax
    if not (1<=ntr<=mmax<=nmax and 1<=lmax<=nmax and kmax>=1):
        raise ValueError("invalid spectral truncation or layer count")
    vars = [("v",kmax,1e-7),("d",kmax,1e-7),("t",kmax,1e-3),("p",1,1e-5)]
    if not oclassic:
        vars.append(("q",kmax,1e-6))
    total = sum(length for _,length,_ in vars)
    rows = [min(lmax,nmax-m)*2+2 if m else min(lmax,nmax) for m in range(mmax+1)]

    def chunks():
        for m in range(ntr+1):
            active = range(mmax+1) if owall else (m,)
            for key,levels,unit in vars:
                for k in range(1,levels+1):
                    path = Path(cdr)/f"MAT_{key}{k}"/f"AMATRIX{m}"
                    stream = iter(records(path))
                    for _ in range(rows[m]):
                        buffers = []
                        for wave in active:
                            raw = next(stream,None)
                            if raw is None or len(raw)!=rows[wave]*total*8:
                                raise ValueError(f"unexpected AMATRIX record length: {path}")
                            if wave<=ntr:
                                buffers.append((-np.frombuffer(raw,">f8")/unit).astype(">f8").tobytes())
                        yield b"".join(buffers)
                    if next(stream,None) is not None:
                        raise ValueError(f"extra AMATRIX records in {path}")
    write_records(cfo,chunks())
