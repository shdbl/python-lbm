"""Run independently after simulation and pressure conversion."""
import csv
import json
import re
import sys
from pathlib import Path
import numpy as np
from .io import ROOT, result
from .pressure import LEVELS
from .restart import restart
from .spectral import gauss64


def _historical_step_checks(log, steps):
    """Match archival wind checks by step even when every model step is logged."""
    events = re.compile(
        r"STEP=\s+(\d+)\s+TIME=0000/01/(\d+)-(\d+):(\d+):(\d+)"
        r"|MAX.EDDY-WIND :\s+(\S+)")
    numbers, times, wind_steps, winds = [], [], [], []
    for match in events.finditer(log):
        step, day, hour, minute, second, wind = match.groups()
        if step is not None:
            numbers.append(int(step))
            times.append((int(day)-1)*86400+int(hour)*3600+int(minute)*60+int(second))
        else:
            if not numbers or (wind_steps and wind_steps[-1] == numbers[-1]):
                raise ValueError("invalid archival wind-check sequence")
            wind_steps.append(numbers[-1])
            winds.append(float(wind))
    times = np.array(times)
    winds = np.array(winds)
    if (steps.ndim != 2 or steps.shape[1] != 4
            or not np.array_equal(numbers, steps[:,0])
            or not np.array_equal(times, steps[:,1])):
        raise ValueError("time-step history diverged")
    checks = steps[np.asarray(wind_steps, dtype=int)-1,3]
    if not np.isfinite(checks).all() or checks.shape != winds.shape:
        raise ValueError("time-step history diverged")
    return times, winds, checks


def validate(folder):
    log = (ROOT/"output/SYSOUT").read_text(errors="replace")
    steps = np.genfromtxt(folder/"steps.csv",delimiter=",",skip_header=1)
    times, winds, checks = _historical_step_checks(log, steps)
    expected_dt = np.r_[600,1200,np.diff(np.r_[times[2:],30*86400])]
    if not np.array_equal(steps[:,2],expected_dt):
        raise ValueError("time step length mismatch")
    changes = int(np.count_nonzero(np.diff(steps[2:,2])))
    if changes != log.count("TIME STEP CHANGED"):
        raise ValueError("adaptive step count mismatch")
    summary = dict(changes=changes,steps=len(times), wind_checks=len(winds),
                   max_wind_error=float(abs(winds-checks).max()),fields={},restart={})
    state = restart(Path(__file__).resolve().parents[1]/"scratch/Restart.amat")
    with np.load(folder/"restart.npz") as final:
        for key,(_,_,ref) in state.items():
            delta = final[key]-ref
            summary["restart"][key]=float(np.linalg.norm(delta)/np.linalg.norm(ref))
    obs = result()
    run = result(folder/"result.grd")
    rows = []
    area = gauss64()[1][::-1,None]
    for k,x in run.items():
        y = obs[k].astype(float)
        if not np.array_equal(x==-999,y==-999) or not np.isfinite(x).all():
            raise ValueError(f"mask or nonfinite: {k}")
        mask = y!=-999
        delta = x-y
        y[~mask]=0
        for i in range(30):
            for j in range(x.shape[1]):
                z = delta[i,j]
                ref = y[i,j]
                count = mask[i,j].sum()
                valid = mask[i,j]
                r = ref[valid]
                q = r+z[valid]
                weighted = np.sqrt(np.sum(area*z*z)/np.sum(area*ref*ref))
                rows.append([k,i+1,"surface" if k=="p" else int(LEVELS[j]),count,
                             np.max(abs(z)),np.sqrt((z*z).sum()/count),
                             np.linalg.norm(z)/np.linalg.norm(ref),weighted,
                             np.corrcoef(q,r)[0,1],np.linalg.norm(q)/np.linalg.norm(r)])
        summary["fields"][k] = dict(relative_l2=float(np.linalg.norm(delta)/np.linalg.norm(y)),
            max_abs=float(abs(delta).max()),max_slice=float(max(r[6] for r in rows if r[0]==k)),
            max_weighted=float(max(r[7] for r in rows if r[0]==k)),
            min_corr=float(min(r[8] for r in rows if r[0]==k)),
            max_amplitude_error=float(max(abs(r[9]-1) for r in rows if r[0]==k)),
            valid=int(mask.sum()))
    with (folder/"layers.csv").open("w",newline="") as out:
        writer=csv.writer(out)
        writer.writerow(["variable","day","hPa","valid","max_abs","rms","relative_l2","weighted_l2","corr","amplitude_ratio"])
        writer.writerows(rows)
    (folder/"summary.json").write_text(json.dumps(summary,indent=2,allow_nan=False)+"\n")
    if (len(rows)!=4230 or len(times)!=1772 or len(checks)!=362
            or summary["max_wind_error"]>1e-6 or max(summary["restart"].values())>1e-6
            or any(not np.isfinite(row[4:]).all() or max(row[6:8])>1e-6
                   or row[8]<.999999 or abs(row[9]-1)>1e-6 for row in rows)):
        raise ValueError("historical regression failed, inspect layers.csv")
    return summary


if __name__=="__main__":
    print(validate(Path(sys.argv[1])))
