import json
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy.spatial.transform import Rotation
from total_core import evaluate_poses, load_glb, load_glb_motion, resolve_blender_bin

from .clip import _load_clip, _numbers
from .provenance import Catalog, check_lineage, fields, label, parse


def _rules(rules, data, root):
    fields(rules, "floor_m", "travel_xy_m", "supports", "loop")
    _numbers(rules["floor_m"], (), "floor_m")
    travel = _numbers(rules["travel_xy_m"], (2,), "travel_xy_m")
    frames = len(data["time_s"])
    if not isinstance(rules["supports"], list) or not rules["supports"]:
        raise ValueError("declare planted support intervals")
    names = data["skeleton"]["names"]
    for item in rules["supports"]:
        fields(item, "bones", "first", "last")
        bones = item["bones"]
        if (not isinstance(bones, list) or not bones or any(label(n) not in names for n in bones)
                or len(set(bones)) != len(bones)):
            raise ValueError("expected unique known support bones")
        a, b = item["first"], item["last"]
        if type(a) is not int or type(b) is not int or not 0 <= a < b < frames:
            raise ValueError("support needs at least two consecutive samples")
    if travel.any() and np.max(np.linalg.norm(root - root[0], axis=1)) > 1e-6:
        raise ValueError("game travel requires stationary root translation")
    loop = rules["loop"]
    if loop is not None:
        fields(loop, "root_xy_m", "max_linear_jump_m_s", "max_angular_jump_deg_s")
        delta = _numbers(loop["root_xy_m"], (2,), "root_xy_m")
        if frames < 4 or (travel.any() and delta.any()):
            raise ValueError("loop needs four samples and a single movement authority")
        for key in ("max_linear_jump_m_s", "max_angular_jump_deg_s"):
            if _numbers(loop[key], (), key) < 0:
                raise ValueError("negative velocity limit")


def _loop(world, times, names, loop):
    first, second, penultimate, last = world[[0, 1, -2, -1]]
    a, b, c, d = (Rotation.from_quat(pose[:, 3:]) for pose in (first, second, penultimate, last))
    start_dt, end_dt = times[1] - times[0], times[-1] - times[-2]
    shift = np.array([*loop["root_xy_m"], 0.0])
    linear = (second[:, :3] - first[:, :3]) / start_dt - (last[:, :3] - penultimate[:, :3]) / end_dt
    angular = (b * a.inv()).as_rotvec() / start_dt - (d * c.inv()).as_rotvec() / end_dt
    checks = {
        "position_m": (np.linalg.norm(last[:, :3] - first[:, :3] - shift, axis=1), 0.001),
        "rotation_deg": (np.degrees((d * a.inv()).magnitude()), 0.5),
        "linear_jump_m_s": (np.linalg.norm(linear, axis=1), loop["max_linear_jump_m_s"]),
        "angular_jump_deg_s": (np.degrees(np.linalg.norm(angular, axis=1)), loop["max_angular_jump_deg_s"]),
    }
    return {
        key: {"max": float(values.max()), "joint": names[values.argmax()], "limit": limit,
              "passed": bool(values.max() <= limit)}
        for key, (values, limit) in checks.items()
    }


def _skin(raw, data, rules, world):
    with TemporaryDirectory() as folder:
        path = Path(folder)
        (path / "skin.glb").write_bytes(raw)
        (path / "job.json").write_text(json.dumps([data, rules], allow_nan=False), encoding="utf-8")
        np.save(path / "world.npy", world)
        cmd = [resolve_blender_bin(), "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
               "-P", Path(__file__).with_name("_audit_skin.py"), "--", path]
        try:
            result = subprocess.run(cmd, check=False, capture_output=True, timeout=300)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("skin replay timed out") from exc
        if result.returncode:
            detail = (result.stdout + result.stderr).decode(errors="replace")[-900:]
            raise ValueError(f"Blender skin replay failed: {detail}")
        return parse((path / "skin.json").read_bytes())


def audit(clip, *, mesh, rules, catalog, out):
    ledger = Catalog(catalog)
    data, approval = _load_clip(clip, ledger)
    raw = Path(mesh).read_bytes()
    digest = sha256(raw).hexdigest()
    source = check_lineage(digest, ledger)
    policy = Path(rules).read_bytes()
    settings = parse(policy)
    skeleton = data["skeleton"]
    names, parents = skeleton["names"], skeleton["parents"]
    world = evaluate_poses(parents, **data["local"])[0]
    _rules(settings, data, world[:, parents.index(-1), :3])
    rig = load_glb_motion(raw)
    rotation = Rotation.from_quat(data["rest"]["rotation_xyzw"])
    if (list(rig.names) != names or list(rig.parents) != parents
            or not np.allclose(rig.rest_translation_m, data["rest"]["translation_m"], rtol=0, atol=1e-7)
            or (Rotation.from_quat(rig.rest_rotation_xyzw) * rotation.inv()).magnitude().max() > 1e-7):
        raise ValueError("skin rig or rest mismatch")
    scene = load_glb(raw)
    loop = settings["loop"]
    seam = _loop(world, data["time_s"], names, loop) if loop is not None else {}
    skin = _skin(raw, data, settings, world)
    if skin["triangles"] != sum(len(s.indices) for s in scene.surfaces):
        raise ValueError("Blender did not replay the complete geometry")
    passed = skin["passed"] and all(test["passed"] for test in seam.values())
    report = {
        "schema": "total.motion.audit/1", "passed": passed, "validation": approval,
        "mesh_sha256": digest, "mesh_approval": source, "rules": settings,
        "rules_sha256": sha256(policy).hexdigest(), "loop": seam or None, "skin": skin,
    }
    encoded = json.dumps(report, allow_nan=False, sort_keys=True)
    directory = Path(out)
    directory.mkdir(parents=True, exist_ok=False)
    with (directory / "report.json").open("x", encoding="utf-8") as stream:
        stream.write(encoded)
    return report
