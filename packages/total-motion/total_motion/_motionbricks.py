import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from total_core import resolve_blender_bin

REVISION = "54fc563aeaaf819a753d72cc9fdc6713989cdd43"
WEIGHTS = "856419dc72aeb14e591eebf4dd0ea05734a2506ddb00bcd39dd6dac2ad60f4fb"
MANIFEST = "ed41ab5bf481383fa46bdf0322b0c1b96426973e5038b731bc31276121051aaa"


def verified_model(root):
    source = json.loads((root / "source.json").read_bytes())
    name = "mmm_v6_soma_fp32.onnx"
    url = f"https://media.githubusercontent.com/media/NVlabs/motionbricks/{REVISION}/motionbricks/assets/onnx/soma/{name}"
    required = {
        "url": url, "revision": REVISION, "sha256": WEIGHTS, "bytes": 757864273,
        "license": "NVIDIA Open Model Agreement", "scope": "local inference only",
        "terms": "https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-agreement/",
    }
    if not isinstance(source, dict) or any(source.get(k) != v for k, v in required.items()):
        raise ValueError("unexpected model provenance")
    manifest = (root / "soma_n1.json").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != MANIFEST:
        raise ValueError("unexpected SOMA interface")
    if (root / name).stat().st_size != required["bytes"]:
        raise ValueError("unexpected SOMA weights")
    raw = (root / name).read_bytes()
    if len(raw) != required["bytes"] or hashlib.sha256(raw).hexdigest() != WEIGHTS:
        raise ValueError("unexpected SOMA weights")
    return raw, json.loads(manifest)


RIG = "4ab93d78a0f1c06d3bcbedee5ceebb5d9d5b002fd0a88638e9399ed80b61871d"


def load_rig(root):
    raw = (root / "rig" / "soma_base_skel_minimal_no_root.usd").read_bytes()
    if hashlib.sha256(raw).hexdigest() != RIG:
        raise ValueError("unexpected SOMA reference rig")
    with TemporaryDirectory() as temp:
        usd = Path(temp) / "rig.usd"
        usd.write_bytes(raw)
        result = usd.with_suffix(".json")
        cmd = [resolve_blender_bin(), "-b", "--factory-startup", "--disable-autoexec",
               "--python-exit-code", "1", "-P", Path(__file__).with_name("_read_soma.py"), "--", usd, result]
        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=60)
        except subprocess.SubprocessError as exc:
            raise ValueError("Blender failed to read verified SOMA skeleton") from exc
        return json.loads(result.read_bytes())


def cuda_session(raw, options=None):
    import onnxruntime as ort

    provider = "CUDAExecutionProvider"
    model = ort.InferenceSession(raw, sess_options=options, providers=[(provider, {"use_tf32": 0})])
    if model.get_providers()[0] != provider:
        raise RuntimeError("CUDA unavailable")
    model.disable_fallback()
    return model


def root_inputs(hips, heading):
    nxt = [1, 2, 3, 3, 5, 6, 7, 7]
    velocity = (hips[nxt] - hips) * 30
    return {
        "global_root_values": np.column_stack((hips, np.cos(heading), np.sin(heading)))[None].astype("f4"),
        "local_root_values": np.column_stack((
            (heading[nxt] - heading) * 30, velocity[:, 0], velocity[:, 2], hips[:, 1],
        ))[None].astype("f4"),
        "has_global_root_values": np.ones((1, 8), "i4"),
        "has_local_root_values": np.array([[1, 1, 1, 0, 1, 1, 1, 0]], "i4"),
        "allowed_pred_num_tokens": np.ones((1, 11), "i4"),
    }


def predict(model, feed):
    motion, tokens = model.run(["pred_global_motions", "pred_num_tokens"], feed)
    if tokens.shape != (1,) or tokens.dtype != np.int32 or not 6 <= tokens[0] <= 16:
        raise ValueError("invalid token prediction")
    if motion.shape != (1, 64, 366) or motion.dtype != np.float32:
        raise ValueError("invalid feature shape")
    valid = motion[0, :4 * int(tokens[0])]
    if not np.isfinite(valid).all() or not np.any(np.diff(valid, axis=0)):
        raise ValueError("nonfinite or static prediction")
    return valid
