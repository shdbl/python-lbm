"""Run the T42L20 2024 case offline. Output is native sigma, independent of historical outputs."""
import argparse
from contextvars import ContextVar
from dataclasses import asdict
import json
import math
import os
from pathlib import Path
import time
import numpy as np
from .dynamics import Dynamics, State
from .integrator import Stepper
from .io import basic,forcing
from .config import (TimeStep, Dissipation, dissipation_record, WORKFLOW_FILES,
                     output_name_conflicts, _validate_history_bound)
from .constants import DEFAULT_CONSTANTS, coerce_constants
from .time_control import TimeControl
from .vertical import virtual,height
from .calendar import add, date, integration_seconds, seconds, unpack
from .gtool import write_checkpoint
from .checks import check_state, perturbation_finite
from .history import History
from .manifest import sha256_file

# Optional, process-local observation of completed time steps. No observer is
# installed in ordinary library or CLI runs. The callback must not alter state.
step_observer = ContextVar("lbm_step_observer", default=None)

def timestep(speed, options=TimeStep(), constants=None):
    settings = coerce_constants(constants)
    return TimeControl.from_options(options, radius=settings.er).step_size(speed)


def _restart_due(when, previous, origin, interval, unit, policy):
    """OINTVL restart predicate, including the explicit-START phase.

    ``origin`` is the restart schedule's TSTRTI (explicit START or model
    TSTART), not the integration origin.  The previous due time is TPREVI.
    """
    if when == previous:
        return True
    if policy is not None:
        def absolute_seconds(value):
            if hasattr(value, "_seconds"):
                return value._seconds()
            return policy.seconds_from_date((
                value.year, value.month, value.day,
                value.hour, value.minute, value.second))
        return policy.interval_due(
            absolute_seconds(when), absolute_seconds(previous),
            absolute_seconds(origin), interval, unit)
    unit = unit.upper()
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("interval must be finite and positive")
    if unit in ("SEC", "MIN", "HOUR", "DAY"):
        factors = {"SEC": 1, "MIN": 60, "HOUR": 3600, "DAY": 86400}
        if when < origin:
            return False
        ddt = interval * factors[unit]
        return (math.floor(seconds(origin, when) / ddt)
                > math.floor(seconds(origin, previous) / ddt))
    if unit not in ("MON", "YEAR"):
        raise ValueError(f"unsupported time unit {unit}")
    if when < origin:
        return False
    if unit == "YEAR":
        leap = when.year % 4 == 0 and (when.year % 100 != 0
                                      or (when.year // 100) % 4 == 0)
        days_in_year = 366 if leap else 365
        index = (when.year - previous.year
                 + (when.month - previous.month) / 12
                 + (when.day - previous.day) / days_in_year)
    else:
        months = (when.year - previous.year) * 12 + when.month - previous.month
        index = months + (when.day - previous.day) / when.daysinmonth
    return index >= interval


def trajectory(model, force, days, *, options=TimeStep(), initial=None, initial_previous=None,
               force_end=None, duration=None, clock_offset=0, monitor=False,
               start_clock=0, start_step=0, start_last_check=-1, start_dt=None):
    a = model.dyn.basic.zero() if initial is None else initial
    b = a if initial_previous is None else initial_previous
    clock = int(start_clock)
    last_check = int(start_last_check)
    step = int(start_step)
    settings = getattr(getattr(model, "dyn", None), "constants", DEFAULT_CONSTANTS)
    control = TimeControl.from_options(options, radius=settings.er)
    dt = control.nominal if start_dt is None else float(start_dt)
    stop = days*86400 if duration is None else duration
    while clock < stop:
        step += 1
        maximum = None
        index = control.check_index(clock, clock_offset)
        check = clock == 0 or (control.interval > 0 and index != last_check)
        if check or monitor:
            maximum = float(np.sqrt(np.max(a.u**2+a.v**2)))
            if not np.isfinite(maximum):
                raise FloatingPointError(f"nonfinite wind at {step}")
        if check:
            dt = control.step_size(maximum)
            last_check = index
        startup = step<=options.inistp
        delta = dt/2**(options.inistp-step+1) if startup else min(math.floor(dt+.5),stop-clock)
        if delta <= 0:
            raise ValueError("time step is too short for the model clock")
        active = force if force_end is None or clock<=force_end else None
        new,prev,omega = model.step(a,b,delta,active,startup)
        yield step,clock,delta,maximum,a,b,omega,new,prev
        a,b = new,prev
        if not startup:
            clock += delta


def diagnostics(dyn,a,b,omega):
    s = dyn.op
    # UV2VDG submits both slots to HISTAX on normal steps.
    z,d = s.analyze_wind((a.u+b.u)*.5,(a.v+b.v)*.5)
    psi,chi = (s.synthesis(s.laplacian(x,True)) for x in (z,d))
    profile = getattr(dyn, "profile", None)
    if profile is None:
        tv = virtual(dyn.basic.t,dyn.basic.q,a.t,a.q)
        z = height(tv)
    else:
        tv = profile.virtual(dyn.basic.t,dyn.basic.q,a.t,a.q)
        z = profile.height(tv)
    return dict(u=a.u,v=a.v,t=a.t,p=a.p,w=omega,z=z,psi=psi,chi=chi)


def _save_npz_atomic(path, **arrays):
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp.npz")
    try:
        with tmp.open("wb") as stream:
            np.savez(stream, **arrays)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _checkpoint_steps(path, max_step):
    lines = path.read_text(encoding="ascii").splitlines(keepends=True)
    if not lines:
        raise ValueError("steps.csv is empty; cannot resume")
    header = lines[0]
    if not header.startswith("step,"):
        raise ValueError("steps.csv has an unexpected header")
    kept = [header]
    for line in lines[1:]:
        stripped = line.strip()
        if not stripped:
            continue
        step_num = int(stripped.split(",", 1)[0])
        if step_num <= max_step:
            kept.append(stripped + chr(10))
    return kept


def _steps_hash(path, max_step):
    import hashlib
    return hashlib.sha256("".join(_checkpoint_steps(path, max_step)).encode("ascii")).hexdigest()


def _trim_steps_csv(path, max_step):
    kept = _checkpoint_steps(path, max_step)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    try:
        with tmp.open("w", encoding="ascii") as stream:
            stream.writelines(kept)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _state_to_dict(prefix, state):
    return {f"{prefix}_{name}": np.asarray(val)
            for name, val in zip(State._fields, state)}


def _state_from_npz(data, prefix):
    return State(*(np.array(data[f"{prefix}_{name}"], copy=True)
                   for name in State._fields))


def _completed_daily_hashes(folder, day):
    return [sha256_file(folder / f"day{index:02d}.npz")
            for index in range(1, day + 1)]


def _array_hash(value):
    import hashlib
    array = np.ascontiguousarray(value)
    digest = hashlib.sha256()
    digest.update(str(array.dtype).encode("ascii"))
    digest.update(str(array.shape).encode("ascii"))
    digest.update(memoryview(array).cast("B"))
    return digest.hexdigest()


def _save_checkpoint(path, *, day, step, clock, dt, last_check, last,
                     current, previous, completed_hashes):
    _save_npz_atomic(
        path, day=np.int64(day), step=np.int64(step), clock=np.int64(clock),
        dt=np.float64(dt), last_check=np.int64(last_check), last=np.int64(last),
        daily_hashes=np.asarray(completed_hashes, dtype="U64"),
        steps_hash=np.asarray(_steps_hash(path.parent / "steps.csv", step)),
        **_state_to_dict("state_a", current),
        **_state_to_dict("state_b", previous),
    )


def run(out,days=30,scale=1.,fast=False, *,
        backend="auto", threads=None,
        options=TimeStep(), dissipation=Dissipation(), constants=None,
        basic_state=None, steady=None,
        initial=None, initial_previous=None, force_end=None, name="linear model", checks=False,
        history=("u","v","t","p","w","z","psi","chi"), restart="restart.npz", terrain=None,
        start_date=None,end_date=None, duration=None, duration_unit="DAY",
        history_files=None, history_defaults=None,
        restart_schedule=None, checks_all=False, monitor=False,
        tbar0=None, day_length_seconds=86400., _out_ready=False, resume=False,
        checkpoint_every_days=1, calendar=None, perpet=None):
    if type(days) is not int or days<1:
        raise ValueError("days must be a positive integer")
    if type(checkpoint_every_days) is not int or checkpoint_every_days<0:
        raise ValueError("checkpoint_every_days must be a non-negative integer")
    if duration is not None and (isinstance(duration, bool) or not np.isfinite(duration)):
        raise ValueError("duration must be a finite number")
    settings_constants = coerce_constants(constants)
    from .calendar_policy import policy_from_integration
    policy = policy_from_integration({"calendar": calendar, "perpet": perpet})
    if policy is not None:
        if duration_unit != duration_unit.upper():
            raise ValueError("duration_unit must be uppercase for original calendar policy")
        if (policy.perpetual and duration is not None and duration >= 0
                and duration_unit in ("MON", "YEAR")):
            raise ValueError("OPERPT/PERPET with MON/YEAR duration is not supported in workflows")
        if policy.perpetual:
            for field, entry in (history_files or {}).items():
                unit = str((dict(history_defaults or {}) | entry).get("tunit", "DAY")).upper()
                if unit in ("MON", "YEAR"):
                    raise ValueError(
                        "OPERPT/PERPET with MON/YEAR history units is not supported "
                        f"in workflows (history_files.{field}.tunit={unit})")
            if restart_schedule is not None:
                unit = str(restart_schedule.get("tunit", "MON")).upper()
                if unit in ("MON", "YEAR"):
                    raise ValueError(
                        "OPERPT/PERPET with MON/YEAR restart schedule units is not "
                        f"supported in workflows (tunit={unit})")
    origin = date(start_date or [0,1,1,0,0,0], policy)
    stop = integration_seconds(origin, days=days, end_date=end_date,
                               duration=duration, duration_unit=duration_unit, policy=policy)
    if stop <= 0:
        raise ValueError("integration end must follow start_date")
    stop = int(stop)
    days = stop // 86400
    clock_offset = int(seconds(date([0,1,1,0,0,0], policy), origin))
    if len(set(history))!=len(history) or set(history)-{"u","v","t","p","w","z","psi","chi"}:
        raise ValueError("history contains an unknown or duplicate variable")
    if restart is not None and (Path(restart).name!=restart or not restart.endswith(".npz")):
        raise ValueError("restart must be a local .npz filename or null")
    if output_name_conflicts(restart):
        raise ValueError("restart conflicts with a daily output filename")
    if basic_state is None:
        basic_state = State.from_gtool(basic())
    if steady is None:
        steady = forcing()
    perturbation_finite(basic_state)
    for state in (initial, initial_previous):
        if state is not None:
            perturbation_finite(state)
    if not all(np.isfinite(value).all() for value in steady.values()) or not np.isfinite(scale):
        raise FloatingPointError("nonfinite forcing or scale")
    from ._native import NativeStepperAdapter, ensure_dt, resolve_backend, resolve_threads
    resolved_backend = resolve_backend(backend)
    if resolved_backend == "cpp" and getattr(dissipation, "oraycl", False):
        raise NotImplementedError(
            "wind-dependent Rayleigh damping (dissipation.oraycl / "
            "NMHDIF.ORAYCL) is not implemented in the C++ native kernel; use "
            "backend='python' for these experiments or disable oraycl")
    if not _out_ready and not resume:
        out.mkdir(parents=True,exist_ok=False)
    elif resume and not out.is_dir():
        raise FileNotFoundError(f"cannot resume; output directory does not exist: {out}")
    streams = History(out,origin,history_files,history_defaults) if history_files else None
    if restart_schedule:
        ck = dict(restart_schedule)
        ck_name = ck.pop("file","Restart.amat")
        ck_interval = ck.pop("tintv",1)
        ck_unit = ck.pop("tunit","MON")
        ck_overwrite = ck.pop("overwt",True)
        ck_start_value = ck.pop("start", None)
        if ck or Path(ck_name).name!=ck_name or not ck_name:
            raise ValueError("invalid restart schedule or filename")
        _validate_history_bound(ck_start_value, "restart_schedule.start", policy)
        if ck_start_value is not None and ck_start_value[0] >= 0:
            ck_start = date(list(ck_start_value), policy)
        else:
            ck_start = origin
        ck_previous = ck_start
        if output_name_conflicts(ck_name, {restart}):
            raise ValueError("restart schedule conflicts with an output filename")
    if streams and any(output_name_conflicts(
            x.file, {restart, ck_name if restart_schedule else None})
                       for x in streams.spec.values()):
        raise ValueError("history filename conflicts with another output")
    start = time.perf_counter()
    control = TimeControl.from_options(options, radius=settings_constants.er)
    d = Dynamics(basic_state, tbar0=tbar0, day_length_seconds=day_length_seconds,
                 constants=settings_constants)
    if checks:
        check_state(basic_state,"start GF",checks_all)
    stepper = Stepper(d,dissipation)
    f = {k:x.astype(float)*scale for k,x in steady.items()}
    model = (NativeStepperAdapter(stepper, forcing=f, nthreads=threads)
             if resolved_backend == "cpp" else stepper)
    record = dict(name=name,days=days,scale=scale,backend=resolved_backend,
        time_step=asdict(options),dissipation=dissipation_record(dissipation),
        force_end=force_end,fast=fast,history=history,restart=restart,checks=checks,
        start_date=unpack(origin),duration_seconds=stop,history_files=history_files,
        restart_schedule=restart_schedule,monitor=monitor)
    if settings_constants != DEFAULT_CONSTANTS:
        record["constants"] = settings_constants.as_record()
    if calendar is not None or perpet is not None:
        record["calendar"] = calendar
        record["perpet"] = perpet
    record["threads"] = resolve_threads(threads) if resolved_backend == "cpp" else None
    numerical_files = ("run.py", "constants.py", "calendar.py", "calendar_policy.py",
                       "time_control.py", "dynamics.py", "integrator.py",
                       "nmdcor.py", "rayleigh.py", "spectral.py", "vector.py",
                       "vertical.py", "config.py",
                       "_native.py")
    record["numerical_code_hashes"] = {
        name: sha256_file(Path(__file__).with_name(name)) for name in numerical_files
    }
    if resolved_backend == "cpp":
        from ._native import _core
        record["numerical_code_hashes"]["native"] = sha256_file(_core.__file__)
    if tbar0 is not None:
        record["tbar0"] = tbar0
    if day_length_seconds != 86400.:
        record["day_length_seconds"] = day_length_seconds
    record["input_hashes"] = {
        "basic": [_array_hash(value) for value in basic_state],
        "forcing": {key: _array_hash(value) for key, value in f.items()},
        "initial": None if initial is None else [_array_hash(value) for value in initial],
        "initial_previous": None if initial_previous is None else
        [_array_hash(value) for value in initial_previous],
        "terrain": None if terrain is None else _array_hash(terrain),
    }

    resuming = False
    ckpt_path = out/"resume_state.npz"
    if resume:
        if history_files:
            raise ValueError("resume is not supported when history_files is enabled")
        if restart_schedule:
            raise ValueError("resume is not supported when restart_schedule is enabled")
        run_json_path = out/"run.json"
        if not run_json_path.is_file():
            raise FileNotFoundError(f"cannot resume; missing {run_json_path}")
        prev_record = json.loads(run_json_path.read_text(encoding="utf8"))
        # Verify critical integration parameters match before resuming.
        for key in ("days", "scale", "time_step", "dissipation", "force_end",
                    "constants",
                    "backend", "fast", "history", "restart", "start_date", "duration_seconds",
                    "history_files", "restart_schedule", "input_hashes",
                    "numerical_code_hashes", "calendar", "perpet"):
            expected_val = json.loads(json.dumps(record.get(key)))
            if prev_record.get(key) != expected_val:
                raise ValueError(f"run.json parameter mismatch on resume for {key!r}")
        for key in ("tbar0", "day_length_seconds"):
            if prev_record.get(key) != record.get(key):
                raise ValueError(f"run.json parameter mismatch on resume for {key!r}")
        if not ckpt_path.is_file():
            raise FileNotFoundError(f"cannot resume; missing checkpoint {ckpt_path}")
        with np.load(ckpt_path, allow_pickle=False) as ckpt:
            resumed_day = int(ckpt["day"])
            start_step = int(ckpt["step"])
            start_clock = int(ckpt["clock"])
            start_dt = float(ckpt["dt"])
            start_last_check = int(ckpt["last_check"])
            last = int(ckpt["last"])
            state_a = _state_from_npz(ckpt, "state_a")
            state_b = _state_from_npz(ckpt, "state_b")
            if "daily_hashes" not in ckpt:
                raise ValueError("checkpoint lacks daily output hashes; cannot verify resume")
            completed_hashes = ckpt["daily_hashes"].tolist()
            steps_hash = str(ckpt["steps_hash"])
        for d_idx in range(1, resumed_day + 1):
            if not (out/f"day{d_idx:02d}.npz").is_file():
                raise FileNotFoundError(f"cannot resume; missing daily output day{d_idx:02d}.npz")
        if completed_hashes != _completed_daily_hashes(out, resumed_day):
            raise ValueError("daily output hash mismatch on resume")
        if steps_hash != _steps_hash(out/"steps.csv", start_step):
            raise ValueError("step log hash mismatch on resume")
        if not np.array_equal(np.load(out/"basic_pressure.npy", allow_pickle=False), basic_state.p):
            raise ValueError("basic pressure output mismatch on resume")
        if start_clock >= stop:
            # Already completed all requested days; ensure restart exists if requested.
            if restart is not None and not (out/restart).is_file():
                _save_npz_atomic(out/restart, **{"G"+slot+n:x for slot,st in
                    (("A",state_a),("B",state_b)) for n,x in zip(("U","V","T","PS","Q"),st)})
            return
        _trim_steps_csv(out/"steps.csv", start_step)
        resuming = True
    else:
        np.save(out/"basic_pressure.npy",basic_state.p)
        (out/"run.json").write_text(json.dumps(record,indent=2),encoding="utf8")

    sums = {}
    duration = 0
    if not resuming:
        completed_hashes = []
        last = 0
        start_clock = 0
        start_step = 0
        start_last_check = -1
        start_dt = None
        state_a = initial
        state_b = initial_previous

    new = state_a
    prev = state_b
    log_mode = "a" if resuming else "w"
    observer = step_observer.get()
    use_cpp_segment = (
        resolved_backend == "cpp"
        and observer is None
        and fast
        and not checks
        and not history_files
        and not restart_schedule
    )
    with (out/"steps.csv").open(log_mode,encoding="ascii") as log:
        if not resuming:
            print("step,time_s,delta_s,wind_m_s",file=log)
        if use_cpp_segment:
            native = model.native
            a = d.basic.zero() if state_a is None else state_a
            b = a if state_b is None else state_b
            clock = int(start_clock)
            last_check = int(start_last_check)
            step_num = int(start_step)
            dt = control.nominal if start_dt is None else float(start_dt)
            has_force_end = force_end is not None
            force_end_val = float(force_end) if has_force_end else 0.0
            while clock < stop:
                seg = native.run_fast_segment(
                    np.ascontiguousarray(a.u, dtype=np.float64),
                    np.ascontiguousarray(a.v, dtype=np.float64),
                    np.ascontiguousarray(a.t, dtype=np.float64),
                    np.ascontiguousarray(a.p[0] if a.p.ndim == 3 else a.p, dtype=np.float64),
                    np.ascontiguousarray(a.q, dtype=np.float64),
                    np.ascontiguousarray(b.u, dtype=np.float64),
                    np.ascontiguousarray(b.v, dtype=np.float64),
                    np.ascontiguousarray(b.t, dtype=np.float64),
                    np.ascontiguousarray(b.p[0] if b.p.ndim == 3 else b.p, dtype=np.float64),
                    np.ascontiguousarray(b.q, dtype=np.float64),
                    sums if sums else None,
                    {
                        "duration": int(duration),
                        "last": int(last),
                        "clock": int(clock),
                        "step": int(step_num),
                        "last_check": int(last_check),
                        "dt": float(dt),
                        "stop": int(stop),
                        "clock_offset": int(clock_offset),
                        "has_force_end": bool(has_force_end),
                        "force_end": force_end_val,
                        "monitor": bool(monitor),
                        **control.native_settings(),
                    },
                )
                for s_i, s_clk, s_dt, s_wind in seg["steps"]:
                    s_dt_out = s_dt if s_i <= options.inistp else int(s_dt)
                    print(s_i, s_clk, s_dt_out, "" if s_wind is None else s_wind, sep=",", file=log)
                a = State(*seg["a"])
                b = State(*seg["b"])
                new, prev = a, b
                sums = dict(seg["sums"])
                duration = int(seg["duration"])
                last = int(seg["last"])
                clock = int(seg["clock"])
                step_num = int(seg["step"])
                last_check = int(seg["last_check"])
                dt = float(seg["dt"])
                if seg["need_dt"] > 0:
                    ensure_dt(native, stepper, seg["need_dt"])
                    continue
                if seg["day_done"]:
                    perturbation_finite(new)
                    perturbation_finite(prev)
                    day = int(seg["completed_day"])
                    avg = State(*(sums[k] for k in State._fields))
                    daily = diagnostics(d, avg, avg._replace(u=sums["bu"], v=sums["bv"]), sums["w"])
                    _save_npz_atomic(out/f"day{day:02d}.npz", duration=duration,
                                     **{k: daily[k]/duration for k in history})
                    completed_hashes.append(sha256_file(out/f"day{day:02d}.npz"))
                    print(
                        f"Day {day:3d}/{days} | steps={step_num:5d} | "
                        f"t={clock:7.0f}s | max|u|={float(np.max(abs(new.u))):6.2f} m/s | "
                        f"{time.perf_counter()-start:5.2f}s",
                        flush=True,
                    )
                    log.flush()
                    sums = {}
                    duration = 0
                    if checkpoint_every_days and (
                            day % checkpoint_every_days == 0 or clock == stop):
                        saved_last_check = control.check_index(int(seg["last_step_clock"]), clock_offset)
                        _save_checkpoint(
                            ckpt_path, day=day, step=step_num, clock=clock,
                            dt=seg["last_delta"], last_check=saved_last_check,
                            last=last, current=new, previous=prev,
                            completed_hashes=completed_hashes)
        else:
            for i,clock,dt,wind,a,b,w,new,prev in trajectory(
                    model,f,days,options=options,initial=state_a,initial_previous=state_b,
                    force_end=force_end,duration=stop,clock_offset=clock_offset,monitor=monitor,
                    start_clock=start_clock,start_step=start_step,
                    start_last_check=start_last_check,start_dt=start_dt):
                print(i,clock,dt,"" if wind is None else wind,sep=",",file=log)
                advanced = i>options.inistp
                next_clock = clock+dt if advanced else clock
                if observer is not None and advanced:
                    observer(i, int(next_clock), new)
                if checks:
                    perturbation_finite(new)
                    check_state(a,"before DYNMCS",checks_all)
                computed = diagnostics(d,a,b,w) if streams and advanced else None
                if computed is not None:
                    streams.sample(computed,clock,last,next_clock,terrain,final=next_clock==stop)
                if restart_schedule and advanced:
                    when = add(origin,next_clock)
                    due = _restart_due(when, ck_previous, ck_start,
                                       ck_interval, ck_unit, policy)
                    final = next_clock == stop and when != ck_previous
                    if due or final:
                        write_checkpoint(out/ck_name,new,prev,when,origin,overwrite=ck_overwrite)
                    if due:
                        ck_previous = when
                duration += clock-last
                if clock>last:
                    if fast:
                        # All diagnostic transforms are linear for a fixed basic state.
                        fields = dict(u=a.u,v=a.v,t=a.t,p=a.p,q=a.q,w=w,bu=b.u,bv=b.v)
                    else:
                        fields = computed if computed is not None else diagnostics(d,a,b,w)
                    for k,val in fields.items():
                        if k not in sums:
                            sums[k] = np.zeros_like(val)
                        sums[k] += val*(clock-last)
                last = clock
                day = (clock+dt)//86400
                if i>options.inistp and day>clock//86400:
                    perturbation_finite(new)
                    perturbation_finite(prev)
                    if fast:
                        avg = State(*(sums[k] for k in State._fields))
                        sums = diagnostics(d,avg,avg._replace(u=sums["bu"],v=sums["bv"]),sums["w"])
                    _save_npz_atomic(out/f"day{day:02d}.npz", duration=duration,
                                     **{k:sums[k]/duration for k in history})
                    completed_hashes.append(sha256_file(out/f"day{day:02d}.npz"))
                    print(
                        f"Day {day:3d}/{days} | steps={i:5d} | "
                        f"t={clock+dt:7.0f}s | max|u|={float(np.max(abs(new.u))):6.2f} m/s | "
                        f"{time.perf_counter()-start:5.2f}s",
                        flush=True,
                    )
                    log.flush()
                    sums = {}
                    duration = 0
                    if checkpoint_every_days and not history_files and not restart_schedule and (
                            day % checkpoint_every_days == 0 or next_clock == stop):
                        _save_checkpoint(
                            ckpt_path, day=day, step=i, clock=next_clock, dt=dt,
                            last_check=control.check_index(clock, clock_offset),
                            last=last, current=new, previous=prev,
                            completed_hashes=completed_hashes)
    perturbation_finite(new)
    perturbation_finite(prev)
    if restart is not None:
        _save_npz_atomic(out/restart,**{"G"+slot+name:x for slot,state in
             (("A",new),("B",prev)) for name,x in zip(("U","V","T","PS","Q"),state)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out",type=Path)
    parser.add_argument("--days",type=int,default=30)
    parser.add_argument("--scale",type=float,default=1.)
    parser.add_argument("--fast",action="store_true",help="defer linear diagnostics to daily output")
    args = parser.parse_args()
    run(args.out,args.days,args.scale,args.fast)
