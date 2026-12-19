"""Check an isolated walk probe capture against its pinned handoff, not editor tick estimates."""

import json
from hashlib import sha256
from pathlib import Path

import numpy as np


def check(path):
    path = Path(path)
    captured = json.loads(path.read_bytes())
    raw = (path.parent / "handoff.json").read_bytes()
    if "error" in captured or captured["handoff_sha256"] != sha256(raw).hexdigest():
        raise ValueError("incomplete run or handoff mismatch")
    if len(captured.get("verified_packages", {})) != 3:
        raise ValueError("missing package checks")
    plan = json.loads(raw)
    controls = plan["controls"]
    period = plan["time_s"][-1]
    expected = [(e["id"], e["time_s"]) for e in controls["events"]]
    if (not captured["engine"].startswith("5.9.") or abs(period - 32/30) > 1e-6
            or controls["movement"] != [{"owner": "clip_root", "start_s": 0, "end_s": period}]
            or len(expected) != 2 or not all(e["fixed"] for e in controls["events"])):
        raise ValueError("expected two fixed steps on the root-driven UE 5.9 walking fixture")
    warp, = controls["warps"]
    begin, end = warp["start_s"], warp["end_s"]
    frames = np.array(captured["frames"], float)
    origins = np.array(captured["origins"], float)
    if (frames.ndim != 2 or frames.shape[1] != 7 or origins.shape != (2, 3)
            or not np.isfinite(frames).all() or not np.isfinite(origins).all()):
        raise ValueError("invalid playback measurements")
    cut = int((frames[:, 0] == 0).sum())
    results = []
    events = []
    for phase, cycles, offset, ticks in ((0, 3, 0, frames[:cut]), (1, 1, cut, frames[cut:])):
        if (len(ticks) < 2 or not np.all(ticks[:, 0] == phase) or not np.all(ticks[:-1, 6] == 1)
                or ticks[-1, 6] != 0):
            raise ValueError("incomplete montage")
        times = ticks[:, 1].copy()
        times[-1] = period
        cycle = np.cumsum(np.r_[0, np.diff(times) < -0.5 * period])
        elapsed = times + period * cycle
        if (cycle[-1] != cycles - 1 or times.min() < 0 or times.max() > period + 1e-6
                or np.diff(elapsed).min() < -1e-6 or np.diff(np.r_[0, elapsed]).max() > 0.1):
            raise ValueError("playback discontinuity")
        for turn in range(cycles):
            for name, instant in expected:
                events.append((phase, name, instant, offset, elapsed, turn * period + instant))
        xyz = ticks[:, 2:5] - origins[phase]
        if np.abs(xyz[:, [0, 2]]).max() > 1:
            raise ValueError("off-axis motion")
        predicted = 94 * elapsed / period
        if phase:
            if np.linalg.norm(origins[1] - frames[cut - 1, 2:5]) > 0.01:
                raise ValueError("actor repositioned")
            shifted = 89.3 - 94 * end / period
            predicted += shifted * np.clip((elapsed - begin) / (end - begin), 0, 1)
        error = float(np.max(np.abs(predicted - xyz[:, 1])))
        if abs(float(xyz[-1, 1]) - (112.8 if phase else 282.0)) > 0.05:
            raise ValueError("wrong final displacement")
        if error > 1:
            raise ValueError(f"root trajectory differs by {error:.4f} cm")
        results.append({"ticks": len(ticks), "distance_cm": float(xyz[-1, 1]), "max_error_cm": error})
    errors = []
    for row, target in zip(captured["events"], events, strict=True):
        phase, name, observed, index = row
        step, key, instant, offset, elapsed, absolute = target
        i = index - offset
        if ((phase, name) != (step, key) or not np.isfinite(observed) or abs(instant - observed) > 1e-5
                or not 0 <= i < len(elapsed) or (i and elapsed[i-1] > absolute + 1e-5)
                or elapsed[i] < absolute - 1e-5):
            raise ValueError("event order, cycle or timestamp mismatch")
        errors.append(abs(instant - observed))
    return {"motions": results, "events": len(errors), "max_event_error_s": max(errors)}


if __name__ == "__main__":
    import sys

    print(json.dumps(check(sys.argv[1]), indent=2))
