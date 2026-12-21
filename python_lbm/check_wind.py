"""Compare sigma-level daily diagnostics in a local WK snapshot. No extraction."""
from pathlib import Path
import json
import tarfile
import numpy as np
from .io import ROOT
from .vector import VectorT42
from .restart import restart


def daily(f, name):
    out = np.empty((30,20,64,128), dtype=np.float32)
    for day, field in enumerate(out):
        def record(n):
            marker = n.to_bytes(4,"big")
            if f.read(4) != marker:
                raise ValueError("record start")
            data = f.read(n)
            if f.read(4) != marker:
                raise ValueError("record end")
            return data
        header = record(1024)
        for index,expected in [(2,name.upper()),(24,str(12+day*24)),(34,"CSIG20"),(37,"UR4")]:
            if header[index*16:index*16+16].decode().strip() != expected:
                raise ValueError((name,day,index))
        field[:] = np.frombuffer(record(field.nbytes),">f4").reshape(field.shape)
    if f.read(1):
        raise ValueError("unexpected trailing data")
    return out


def compare():
    op = VectorT42()
    fields = {}
    names = ("u","v","psi","chi")
    with tarfile.open(ROOT/"source/server_snapshot.tar.gz","r|*") as tar:
        for m in tar:
            if m.name in {"ln_solver/O/"+k for k in names}:
                k = m.name.split("/")[-1]
                fields[k] = daily(tar.extractfile(m),k)
                if len(fields)==4:
                    break
    state = restart(Path(__file__).resolve().parents[1]/"scratch/Restart.amat")
    errors = {}
    for slot in ("GA","GB"):
        uv = [state[slot+k][2] for k in "UV"]
        for key, x,y in zip("UV",uv,op.wind(*op.analyze_wind(*uv))):
            errors[slot+key] = float(np.max(np.abs(x-y)))
    daily_errors = []
    for day in range(30):
        row = {"day":day+1}
        for stride in ([1,-1] if day==0 else [1]):
            u,v,psi,chi = [fields[k][day,:,::stride,:].astype(float) for k in names]
            for k,c,ref in zip(("psi","chi"),op.analyze_wind(u,v),(psi,chi)):
                grid = op.synthesis(op.laplacian(c,inverse=True))
                row[k if stride==1 else k+"_reversed"] = float(
                    np.linalg.norm(grid-ref)/np.linalg.norm(ref))
        daily_errors.append(row)
    return {"restart_max_abs_m_s":errors,"daily_sigma_relative_l2":daily_errors}


if __name__ == "__main__":
    print(json.dumps(compare(),indent=2,allow_nan=False))
