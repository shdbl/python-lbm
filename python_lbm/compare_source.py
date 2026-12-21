"""Day-by-day comparison with a separate archived CLASSIC NetCDF."""
import argparse
import json
from pathlib import Path
import numpy as np
from netCDF4 import Dataset
from .io import FIELDS
from .pressure import Pressure, LEVELS
from .spectral import gauss64


def compare(folder, reference):
    last = len(list(folder.glob("day[0-9]*.npz")))
    if not last:
        raise ValueError("no complete daily records in candidate")
    pressure = Pressure(np.load(folder/"basic_pressure.npy"))
    with Dataset(reference) as ds:
        ds.set_auto_mask(False)
        np.testing.assert_allclose(ds["lev"][:],LEVELS,rtol=0,atol=1e-6)
        np.testing.assert_allclose(ds["lat"][:],np.rad2deg(np.arcsin(gauss64()[0][::-1])),
                                   rtol=0,atol=.001)
        np.testing.assert_allclose(ds["lon"][:],np.arange(128)*360/128,rtol=0,atol=1e-6)
        np.testing.assert_allclose(np.diff(ds["time"][:]),24,rtol=0,atol=1e-6)
        n = min(last,len(ds.dimensions["time"]))
        total = {key:np.zeros(7) for key in FIELDS}
        for i in range(n):
            with np.load(folder/f"day{i+1:02d}.npz") as daily:
                for key in FIELDS:
                    raw = daily[key].astype("f4")
                    a = pressure.convert(raw) if key!="p" else raw
                    b = ds[key][i].reshape(a.shape)
                    if not (np.isfinite(a).all() and np.isfinite(b).all()):
                        raise ValueError(f"nonfinite field for {key} day {i+1}")
                    valid = (a!=-999)&(b!=-999)
                    a_only = (a!=-999)&(b==-999)
                    b_only = (b!=-999)&(a==-999)
                    x,y = a[valid].astype(float),b[valid].astype(float)
                    delta = x-y
                    total[key] += x@x,y@y,x@y,delta@delta,valid.sum(),a_only.sum(),b_only.sum()
    return {"candidate":folder.name,"reference":reference.name,"days":n,"fields":{
        k:dict(relative_l2=float(np.sqrt(err/yy)), uncentered_correlation=float(np.clip(xy/np.sqrt(xx*yy),-1,1)),
               least_squares_scale=float(xy/xx),compared=int(count),
               candidate_only=int(a_only),reference_only=int(b_only))
        for k,(xx,yy,xy,err,count,a_only,b_only) in total.items()}}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("candidate",type=Path)
    parser.add_argument("reference",type=Path)
    args=parser.parse_args()
    print(json.dumps(compare(args.candidate,args.reference),indent=2,allow_nan=False))
