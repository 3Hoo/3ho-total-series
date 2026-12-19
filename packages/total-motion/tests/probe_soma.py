"""Opt-in raw ONNX execution check, not a pose generator or clip exporter."""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
from total_motion import UE5_SOMA30, compile_map, fk
from total_motion._motionbricks import (
    WEIGHTS,
    cuda_session,
    predict,
    root_inputs,
    verified_model,
)


def inputs(world, mapping, manifest):
    if mapping["target_order"] != manifest["joint_names"] or mapping["source"] != world["validation"]:
        raise ValueError("unexpected mapping or clip")
    values = {s["name"]: np.zeros(s["shape"], s["dtype"]) for s in manifest["tensor_specs"] if s["mode"] == "input"}
    times = np.asarray(world["time_s"])
    if times[-1] - times[0] < 7 / 30:
        raise ValueError("need two disjoint four-sample windows")
    positions = np.asarray(world["world"]["translation_m"])
    hips_index = world["skeleton"]["names"].index(mapping["reverse"]["Hips"])
    pivot = np.linalg.norm(positions[:, hips_index] - positions[0, hips_index], axis=1).argmax()
    target = np.clip(times[pivot], times[0] + 4 / 30, times[-1] - 3 / 30)
    at = np.r_[times[0] + np.arange(4) / 30, target + np.arange(4) / 30]

    def track(key):
        joint = world["skeleton"]["names"].index(mapping["reverse"][key])
        x, y, z = positions[:, joint].T
        return np.stack([np.interp(at, times, axis) for axis in (x, z, -y)], axis=1)

    hips = track("Hips")
    across = track("RightLeg") - track("LeftLeg")
    if np.min(np.hypot(across[:, 0], across[:, 2])) <= 1e-6:
        raise ValueError("undefined heading")
    heading = np.unwrap(np.arctan2(across[:, 2], -across[:, 0]))
    hips[:, [0, 2]] -= hips[3, [0, 2]]
    values.update(root_inputs(hips, heading))
    # Even masked slots require valid rotation columns: zero vectors produce NaNs.
    values["local_poses"][0, :, 87:] = np.tile([1, 0, 0, 0, 1, 0], 30)
    if not all(np.isfinite(x).all() for x in values.values()):
        raise ValueError("nonfinite input")
    return values, at


def probe(root, clip, catalog):
    import onnxruntime as ort

    ort.set_default_logger_severity(3)
    world = fk(clip, catalog=catalog)
    mapping = compile_map(clip, catalog=catalog, profile=UE5_SOMA30)
    raw, manifest = verified_model(root)
    feed, at = inputs(world, mapping, manifest)
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    provider = "CUDAExecutionProvider"

    start = perf_counter()
    model = cuda_session(raw, opts)
    setup_s = perf_counter() - start
    times, counts = [], []
    for _ in range(21):
        start = perf_counter()
        valid = predict(model, feed)
        times.append((perf_counter() - start) * 1000)
        counts.append(len(valid) // 4)
    del model
    with TemporaryDirectory() as temp:
        opts.enable_profiling = True
        opts.profile_file_prefix = str(Path(temp) / "execution")
        profiled = cuda_session(raw, opts)
        predict(profiled, feed)
        trace = json.loads(Path(profiled.end_profiling()).read_bytes())
        nodes = Counter(e["args"]["provider"] for e in trace if e.get("args", {}).get("provider"))
        gpu_math = Counter(e["args"]["op_name"] for e in trace if e.get("args", {}).get("provider") == provider)
        if not any("MatMul" in op or "Gemm" in op for op in gpu_math):
            raise RuntimeError("no CUDA matrix operations in trace")
    return {
        "diagnostic_only": True, "body_mask": False, "source": world["validation"],
        "profile_sha256": mapping["profile_sha256"], "weights_sha256": WEIGHTS,
        "runtime": ort.__version__, "sample_times": at.tolist(), "setup_s": setup_s,
        "root_inputs": feed["global_root_values"][0].tolist(),
        "first_ms": times[0], "warm_median_ms": float(np.median(times[1:])),
        "warm_p95_ms": float(np.percentile(times[1:], 95)), "tokens": counts,
        "profile_nodes": nodes, "cuda_ops": gpu_math,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("model-dir", "clip", "catalog", "out"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args()
    result = probe(args.model_dir, args.clip, args.catalog)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
    print(result["profile_nodes"], result["warm_median_ms"], result["tokens"])
