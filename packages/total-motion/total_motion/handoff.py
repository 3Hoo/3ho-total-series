import json
import math
from hashlib import file_digest, sha256
from pathlib import Path

import numpy as np

from .clip import _digest, _load_clip, _numbers
from .provenance import Catalog, check_lineage, fields, label, local_path, parse


def _number(value, low, high):
    if type(value) not in (float, int) or not low <= value <= high or not math.isfinite(value):
        raise ValueError(f"expected a number in [{low}, {high}]")
    return value


def _window(item, times):
    start = _number(item["start_s"], times[0], times[-1])
    end = _number(item["end_s"], start, times[-1])
    if start == end and len(times) > 1:
        raise ValueError("empty interval")
    return start, end


def _movement(segments, clip, root):
    times = clip["time_s"]
    indices = {t: i for i, t in enumerate(times)}
    if not segments or (len(times) == 1 and len(segments) != 1):
        raise ValueError("expected complete movement ownership")
    previous = times[0]
    for item in segments:
        fields(item, "start_s", "end_s", "owner")
        start, end = _window(item, times)
        if start != previous or end not in indices:
            raise ValueError("movement segments must partition the timeline at samples")
        previous = end
        if item["owner"] == "clip_root":
            continue
        if item["owner"] != "mover":
            raise ValueError("unknown movement owner")
        span = slice(indices[start], indices[end] + 1)
        positions = np.array([row[root] for row in clip["local"]["translation_m"][span]], dtype=float)
        rotations = np.array([row[root] for row in clip["local"]["rotation_xyzw"][span]], dtype=float)
        rotations /= np.linalg.norm(rotations, axis=1, keepdims=True)
        rotations[(rotations @ rotations[0]) < 0] *= -1
        if (np.any(np.abs(positions - positions[0]) > 1e-6)
                or np.any(np.abs(rotations - rotations[0]) > 1e-6)):
            raise ValueError("mover requires stationary root throughout the segment")
    if previous != times[-1]:
        raise ValueError("movement does not cover clip")


def _events(plan, times):
    ids = set()
    for event in plan["events"]:
        fields(event, "id", "time_s", "fixed")
        key = label(event["id"])
        t = _number(event["time_s"], times[0], times[-1])
        if key in ids or type(event["fixed"]) is not bool:
            raise ValueError("invalid event ID or fixed flag")
        if event["fixed"] and t not in times:
            raise ValueError("fixed event is not on a sample")
        ids.add(key)
    previous = times[0]
    for warp in plan["warps"]:
        fields(warp, "target", "start_s", "end_s")
        label(warp["target"])
        start, end = _window(warp, times)
        if start == end or start < previous:
            raise ValueError("expected ordered non-overlapping warp windows")
        if not any(s["owner"] == "clip_root" and s["start_s"] <= start and end <= s["end_s"]
                   for s in plan["movement"]):
            raise ValueError("warp requires one clip_root segment")
        previous = end


def _layers(plan, clip, root):
    times = clip["time_s"]
    names = clip["skeleton"]["names"]
    masks = plan["masks"]
    curves = plan["curves"]
    if not all(isinstance(table, dict) for table in (masks, curves, plan["layers"])):
        raise ValueError("expected masks, curves and layers as objects")
    for name, mask in masks.items():
        label(name)
        if not isinstance(mask, dict) or not mask or not mask.keys() <= set(names):
            raise ValueError("invalid mask joints")
        for value in mask.values():
            _number(value, 0, 1)
        if mask.get(names[root], 0) or not any(mask.values()):
            raise ValueError("mask must affect non-root joints only")
    for name, track in curves.items():
        if label(name) in clip["channels"]:
            raise ValueError("curve shadows a clip channel")
        _numbers(track, (len(times),), name)
    weights = clip["channels"] | curves
    active = []
    for name, layer in plan["layers"].items():
        label(name)
        keys = ("mode", "start_s", "end_s", "priority", "mask", "weight")
        if isinstance(layer, dict) and layer.get("mode") == "additive":
            fields(layer, *keys, "base")
            reference = layer["base"]
            if reference != "rest" and (type(reference) not in (int, float) or reference not in times):
                raise ValueError("additive base must be rest or a sample time")
        else:
            fields(layer, *keys)
            if layer["mode"] != "override":
                raise ValueError("expected override or additive overlay")
        start, end = _window(layer, times)
        priority = layer["priority"]
        if type(priority) is not int or priority <= 0:
            raise ValueError("overlay priority must be a positive integer")
        weight = layer["weight"]
        if isinstance(weight, str):
            if weight not in weights:
                raise ValueError("unknown weight curve")
            for value in weights[weight]:
                _number(value, 0, 1)
        else:
            _number(weight, 0, 1)
        mask = masks.get(label(layer["mask"]))
        if mask is None:
            raise ValueError("unknown mask")
        joints = {joint for joint, value in mask.items() if value > 0}
        for a, b, rank, others in active:
            if priority == rank and (len(times) == 1 or start < b and a < end) and joints & others:
                raise ValueError("ambiguous concurrent bone control")
        active.append((start, end, priority, joints))


def _videos(items, folder, catalog, validation):
    ancestors = {row["sha256"] for row in validation["lineage"]}
    extracted = {key for key in ancestors if "video_roles" in catalog.entries[key]}
    videos = {}
    for item in items:
        fields(item, "path", "role")
        role = label(item["role"])
        path = local_path(folder, item["path"])
        with path.open("rb") as stream:
            key = file_digest(stream, "sha256").hexdigest()
        if key in videos or (role == "extract") != (key in ancestors):
            raise ValueError("video role conflicts with clip ancestry")
        approval = check_lineage(key, catalog, video_role=role)
        videos[key] = {"role": role, "lineage": approval["lineage"]}
    if not extracted <= videos.keys():
        raise ValueError("missing extraction video")
    return videos


def handoff(clip: str | Path, plan: str | Path, *, catalog: str | Path,
            out: str | Path | None = None, check: str | Path | None = None) -> dict:
    if out is not None and check is not None:
        raise ValueError("choose publication or verification")
    approved = Catalog(catalog)
    data, report = _load_clip(clip, approved)
    raw = Path(plan).read_bytes()
    controls = parse(raw)
    fields(controls, "schema", "movement", "masks", "layers", "curves", "events", "warps", "videos")
    if controls["schema"] != "total.motion.plan/1":
        raise ValueError("invalid game plan")
    if any(not isinstance(controls[k], list) for k in ("movement", "events", "warps", "videos")):
        raise ValueError("expected movement, event, warp and video lists")
    root = data["skeleton"]["parents"].index(-1)
    _movement(controls["movement"], data, root)
    _events(controls, data["time_s"])
    _layers(controls, data, root)
    videos = _videos(controls.pop("videos"), Path(plan).parent, approved, report)
    controls.pop("schema")
    result = {
        "schema": "total.motion.handoff/1",
        "engine_status": "pending",
        "validation": report,
        "plan_sha256": sha256(raw).hexdigest(),
        "root": data["skeleton"]["names"][root],
        "time_s": data["time_s"],
        "contacts": data["contacts"],
        "channels": data["channels"],
        "controls": controls,
        "videos": videos,
    }
    result["handoff_sha256"] = _digest(result)
    encoded = json.dumps(result, sort_keys=True, allow_nan=False)
    if check is not None and json.dumps(parse(Path(check).read_bytes()), sort_keys=True) != encoded:
        raise ValueError("stale or altered handoff")
    if out is not None:
        directory = Path(out)
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / "handoff.json").open("x", encoding="utf-8") as stream:
            stream.write(encoded)
    return result
