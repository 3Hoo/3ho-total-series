import json
from graphlib import TopologicalSorter
from hashlib import sha256
from pathlib import Path

import numpy as np
from total_core import CANONICAL_FRONT_AXIS, CANONICAL_UP_AXIS

from .provenance import Catalog, check_lineage, fields, label, parse


def _digest(value) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode()).hexdigest()


def _numbers(values, shape, name):
    try:
        data = np.asarray(values, dtype=object)
        if data.shape != shape or any(type(n) not in (int, float) for n in data.flat):
            raise ValueError
        data = data.astype(np.float64)
    except (ValueError, OverflowError, TypeError) as exc:
        raise ValueError(f"{name}: expected numeric array {shape}") from exc
    if not np.isfinite(data).all():
        raise ValueError(f"{name}: non-finite value")
    data[data == 0] = 0
    return data


def _pose(obj, shape):
    fields(obj, "translation_m", "rotation_xyzw")
    t = _numbers(obj["translation_m"], (*shape, 3), "translation_m")
    q = _numbers(obj["rotation_xyzw"], (*shape, 4), "rotation_xyzw")
    if np.any(np.abs(q) > 1.000001) or np.any(np.abs(np.linalg.norm(q, axis=-1) - 1) > 1e-6):
        raise ValueError("expected unit quaternion")
    pivot = np.argmax(np.abs(q), axis=-1, keepdims=True)
    q *= np.sign(np.take_along_axis(q, pivot, axis=-1))
    q[q == 0] = 0
    return {"translation_m": t.tolist(), "rotation_xyzw": q.tolist()}


def _skeleton(obj):
    fields(obj, "names", "parents")
    names, parents = obj["names"], obj["parents"]
    if not isinstance(names, list) or not names or len({label(n) for n in names}) != len(names):
        raise ValueError("expected unique joint names")
    if not isinstance(parents, list) or len(parents) != len(names):
        raise ValueError("expected one parent per joint")
    if any(type(p) is not int or not -1 <= p < len(names) for p in parents) or parents.count(-1) != 1:
        raise ValueError("expected valid parent indices and a single root")
    TopologicalSorter({i: [] if p == -1 else [p] for i, p in enumerate(parents)}).prepare()
    return names


def validate(clip: str | Path, *, catalog: str | Path) -> dict:
    return _load_clip(clip, Catalog(catalog))[1]


def _load_clip(clip: str | Path, catalog: Catalog) -> tuple[dict, dict]:
    return _read_clip(Path(clip).read_bytes(), catalog)


def _read_clip(raw: bytes, catalog: Catalog) -> tuple[dict, dict]:
    digest = sha256(raw).hexdigest()
    provenance = check_lineage(digest, catalog)
    obj = parse(raw)
    return obj, {**_validate_samples(obj), "clip_sha256": digest, **provenance}


def _encode_clip(clip: dict) -> bytes:
    return json.dumps(clip, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _publish_candidate(clip: dict, out: str | Path, metadata: dict, *, residual: bytes | None = None) -> dict:
    samples = _validate_samples(clip)
    encoded = _encode_clip(clip)
    report = {
        **samples,
        **metadata,
        "clip_sha256": sha256(encoded).hexdigest(),
        "requires_derived_approval": True,
    }
    directory = Path(out)
    directory.mkdir(parents=True, exist_ok=False)
    if residual is not None:
        with (directory / "residual.bin").open("xb") as stream:
            stream.write(residual)
    with (directory / "report.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, sort_keys=True, allow_nan=False)
    with (directory / "clip.json").open("xb") as stream:
        stream.write(encoded)
    return report


def _validate_samples(obj: dict) -> dict:
    fields(obj, "schema", "source", "axes", "skeleton", "rest", "time_s", "local", "contacts", "channels")
    if obj["schema"] != "total.motion.clip/1":
        raise ValueError("unsupported motion schema")
    fields(obj["source"], "format", "version")
    for value in obj["source"].values():
        label(value)
    if obj["axes"] != {"up": CANONICAL_UP_AXIS, "front": CANONICAL_FRONT_AXIS, "unit": "m"}:
        raise ValueError("expected canonical axes and metres")
    names = _skeleton(obj["skeleton"])
    joints = len(names)
    if not isinstance(obj["time_s"], list) or not obj["time_s"]:
        raise ValueError("expected at least one sample")
    frames = len(obj["time_s"])
    time = _numbers(obj["time_s"], (frames,), "time_s")
    if np.any(time[1:] <= time[:-1]) or not np.isfinite(float(time[-1]) - float(time[0])):
        raise ValueError("expected strictly increasing finite timeline")
    rest = _pose(obj["rest"], (joints,))
    local = _pose(obj["local"], (frames, joints))
    if not isinstance(obj["contacts"], dict) or not isinstance(obj["channels"], dict):
        raise ValueError("contacts and channels must be objects")
    for joint, track in obj["contacts"].items():
        if joint not in names or not isinstance(track, list) or len(track) != frames:
            raise ValueError("invalid joint contact track")
        if not all(isinstance(v, bool) for v in track):
            raise ValueError("expected boolean contacts")
    channels = {
        label(key): _numbers(track, (frames,), key).tolist()
        for key, track in obj["channels"].items()
    }
    return {
        "schema": "total.motion.validation/1",
        "source": obj["source"],
        "skeleton_sha256": _digest(obj["skeleton"]),
        "rest_sha256": _digest(rest),
        "time_sha256": _digest(time.tolist()),
        "motion_sha256": _digest([local, obj["contacts"], channels]),
        "joints": joints,
        "frames": frames,
        "duration_s": float(time[-1]) - float(time[0]),
    }
