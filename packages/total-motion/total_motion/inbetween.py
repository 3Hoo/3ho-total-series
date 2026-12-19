"""Pose-conditioned offline transitions on stationary-root characters."""

from hashlib import sha256
from pathlib import Path
from time import perf_counter

import numpy as np
from scipy.spatial.transform import Rotation, Slerp
from total_core import evaluate_poses

from ._motionbricks import (
    MANIFEST,
    REVISION,
    RIG,
    WEIGHTS,
    cuda_session,
    load_rig,
    predict,
    root_inputs,
    verified_model,
)
from .clip import _load_clip, _publish_candidate
from .correspondence import UE5_SOMA30, compile_map
from .kinematics import _rest_world
from .provenance import Catalog

_TO_MODEL = np.array([[1., 0, 0], [0, 0, 1.], [0, -1., 0]])


def _mat(q):
    return Rotation.from_quat(q.reshape(-1, 4)).as_matrix().reshape(*q.shape[:-1], 3, 3)


def _quat(m):
    return Rotation.from_matrix(m.reshape(-1, 3, 3)).as_quat().reshape(*m.shape[:-2], 4)


def _sample(time, rotations, at):
    return np.stack([Slerp(time, Rotation.from_quat(track))(at).as_quat()
                     for track in rotations.transpose(1, 0, 2)], axis=1)


def _guides(data, mapping, start, end):
    time = np.asarray(data["time_s"], dtype=float)
    if type(start) is not int or type(end) is not int or not 0 <= start < end < len(time):
        raise ValueError("expected ordered start and end sample indices")
    at = np.r_[time[start] + np.arange(-3, 1) / 30, time[end] + np.arange(4) / 30]
    if at[0] < time[0] - 1e-7 or at[-1] > time[-1] + 1e-7 or not np.all(np.diff(at) > 0):
        raise ValueError("need 0.1 s of context before start and after end")
    if data["contacts"] or data["channels"]:
        raise ValueError("retiming annotated tracks is not supported")
    names = data["skeleton"]["names"]
    root, hip = (names.index(mapping["root"][k]) for k in ("source", "anchor"))
    t = np.asarray(data["local"]["translation_m"], dtype=float)
    q = np.asarray(data["local"]["rotation_xyzw"], dtype=float)
    delta = t - data["rest"]["translation_m"]
    delta[:, hip] = 0
    turn = Rotation.from_quat(q[:, root])
    if (np.linalg.norm(delta, axis=-1).max() > 1e-6
            or (turn[0].inv() * turn).magnitude().max() > 1e-6):
        raise ValueError("only stationary roots and pelvis translation are supported")
    at = np.clip(at, time[0], time[-1])
    translations = np.broadcast_to(t[0], (8, *t.shape[1:])).copy()
    translations[:, hip] = np.column_stack([np.interp(at, time, axis) for axis in t[:, hip].T])
    rotations = _sample(time, q, at)
    return at, evaluate_poses(data["skeleton"]["parents"], translations, rotations)[0]


def _heading(right, left):
    across = right - left
    if np.min(np.hypot(across[:, 0], across[:, 2])) < 1e-6:
        raise ValueError("undefined heading")
    return np.unwrap(np.arctan2(across[:, 2], -across[:, 0]))


def _encode(world, names):
    xyz = world[..., :3]
    hips = xyz[:, 0]
    angle = _heading(xyz[:, names.index("RightLeg")], xyz[:, names.index("LeftLeg")])[3] - np.pi / 2
    alignment = Rotation.from_rotvec([0, angle, 0]).as_matrix()
    origin = hips[3] * [1, 0, 1]
    aligned = (xyz - origin) @ alignment
    heading = _heading(aligned[:, names.index("RightLeg")], aligned[:, names.index("LeftLeg")])
    feed = root_inputs(aligned[:, 0], heading)
    centered = aligned[:, 1:] - aligned[:, :1] * [1, 0, 1]
    axes = alignment.T @ _mat(world[..., 3:])
    columns = axes[..., :2].swapaxes(-1, -2)
    pose = np.concatenate((centered.reshape(8, -1), columns.reshape(8, -1)), axis=1)
    feed["local_poses"] = pose[None].astype("f4")
    feed["has_local_poses"] = np.ones((1, 8), "i4")
    if not all(np.isfinite(v).all() for v in feed.values()):
        raise ValueError("nonfinite model inputs")
    return feed, alignment, origin


def _unit(x):
    length = np.linalg.norm(x, axis=-1, keepdims=True)
    if np.any(length < 1e-7):
        raise ValueError("degenerate predicted rotation")
    return x / length


def _decode(raw, alignment, origin):
    motion = raw[3:-3].astype(float)
    x, y = motion[:, 92:272].reshape(len(motion), 30, 2, 3).transpose(2, 0, 1, 3)
    x = _unit(x)
    z = _unit(np.cross(x, y))
    basis = np.stack((x, np.cross(z, x), z), axis=-1)
    return motion[:, :3] @ alignment.T + origin, alignment @ basis, np.clip(motion[:, -4:], 0, 1)


def _correct(q, t, guide_q, guide_t):
    alpha = np.linspace(0., 1., len(q))[:, None]
    t += (1 - alpha) * (guide_t[0] - t[0]) + alpha * (guide_t[1] - t[-1])
    rotations = Rotation.from_quat(q.reshape(-1, 4))
    for k, weight in ((0, 1 - alpha), (-1, alpha)):
        delta = Rotation.from_quat(q[k]).inv() * Rotation.from_quat(guide_q[k])
        step = weight[..., None] * delta.as_rotvec()[None]
        rotations = rotations * Rotation.from_rotvec(step.reshape(-1, 3))
    return rotations.as_quat().reshape(q.shape)


class _Bridge:
    def __init__(self, data, mapping, rig):
        self.names = mapping["target_order"]
        self.ids = [rig["names"].index(n) for n in self.names]
        self.parents = rig["parents"]
        self.t = np.asarray(rig["translation_m"])
        self.rest = np.asarray(rig["rest"])
        self.source_parents = np.array(data["skeleton"]["parents"])
        self.root = data["skeleton"]["names"].index(mapping["root"]["source"])
        pairs = mapping["reverse"]
        self.model = [self.names.index(n) for n in pairs]
        self.dst = [rig["names"].index(n) for n in pairs]
        self.src = [data["skeleton"]["names"].index(n) for n in pairs.values()]
        if not self.src or self.model[0] != 0 or self.dst[0] != 0:
            raise ValueError("expected hips first")
        self.hip = self.src[0]
        lookup = dict(zip(self.dst, self.src, strict=True))
        for a, b in zip(self.src[1:], self.dst[1:], strict=True):
            if lookup.get(self.parents[b]) != self.source_parents[a]:
                raise ValueError("incompatible SOMA hierarchy")
        start = _rest_world(data)
        self.center = _TO_MODEL @ start[self.hip, :3]
        if self.center[1] <= 0:
            raise ValueError("expected hips above ground")
        self.scale = self.t[0, 1] / self.center[1]
        # Use the authored A bind for shoulder calibration, not the USD T rest.
        bind = np.asarray(rig["bind"])[self.dst]
        self.offset = (_TO_MODEL @ _mat(start[self.src, 3:])).swapaxes(-1, -2) @ bind
        self.parent = [self.dst.index(self.parents[i]) for i in self.dst[1:]]

    def project_locals(self, world):
        target = _TO_MODEL @ _mat(world[:, self.src, 3:]) @ self.offset
        local = np.broadcast_to(self.rest, (len(world), *self.rest.shape)).copy()
        local[:, 0] = target[:, 0]
        local[:, self.dst[1:]] = target[:, self.parent].swapaxes(-1, -2) @ target[:, 1:]
        xyz = np.broadcast_to(self.t, (len(world), *self.t.shape)).copy()
        xyz[:, 0] += (world[:, self.hip, :3] @ _TO_MODEL.T - self.center) * self.scale
        return xyz, _quat(local)

    def project(self, world):
        return evaluate_poses(self.parents, *self.project_locals(world))[0][:, self.ids]

    def apply_world(self, positions, local, xyz, rotations):
        source = _TO_MODEL.T @ rotations[:, self.model] @ self.offset.swapaxes(-1, -2)
        root = _mat(local[:, self.root])
        local[:, self.hip] = _quat(root.swapaxes(-1, -2) @ source[:, 0])
        local[:, self.src[1:]] = _quat(source[:, self.parent].swapaxes(-1, -2) @ source[:, 1:])
        pelvis = ((xyz - self.t[0]) / self.scale + self.center) @ _TO_MODEL
        positions[:, self.hip] = np.einsum("tji,tj->ti", root, pelvis - positions[:, self.root])

    def recover(self, data, start, end, xyz, rotations):
        t = np.asarray(data["local"]["translation_m"], dtype=float)
        q = np.asarray(data["local"]["rotation_xyzw"], dtype=float)
        time = np.asarray(data["time_s"], dtype=float)
        at = np.linspace(time[start], time[end], len(xyz))
        local = _sample(time, q, at)
        positions = np.broadcast_to(t[0], (len(xyz), *t.shape[1:])).copy()
        self.apply_world(positions, local, xyz, rotations)
        local = _correct(local, positions[:, self.hip], q[[start, end]], t[[start, end], self.hip])
        return positions, local


def _plants(data, mapping, guides):
    index = data["skeleton"]["names"].index
    chains, feet = [], []
    for side in ("Left", "Right"):
        a, b, c, toe = [index(mapping["reverse"][side + part]) for part in ("Leg", "Shin", "Foot", "ToeBase")]
        chains.append((a, b, c))
        feet.extend((c, toe))
    start, end = guides[:, feet]
    angle = Rotation.from_quat(start[:, 3:]).inv() * Rotation.from_quat(end[:, 3:])
    if np.linalg.norm(start[:, :3] - end[:, :3], axis=1).max() > 1e-6 or angle.magnitude().max() > 1e-6:
        raise ValueError("planted feet require matching ankle and toe poses at both ends")
    return chains, feet


def _plant(data, t, q, guides, chains, feet):
    parents = data["skeleton"]["parents"]
    alpha = np.linspace(0, 1, len(t))[:, None]
    goals = []
    for _, knee, ankle in chains:
        pole = (1 - alpha) * guides[0, knee, :3] + alpha * guides[1, knee, :3]
        goals.append(np.column_stack((np.tile(guides[0, ankle, :3], (len(t), 1)), pole)))
    world, solved = evaluate_poses(parents, t, q, chains=chains, goals=np.stack(goals, axis=1))
    solved = solved.copy()
    for ankle, toe in zip(feet[::2], feet[1::2], strict=True):
        parent = Rotation.from_quat(world[:, parents[ankle], 3:])
        foot = Rotation.from_quat(guides[0, ankle, 3:])
        solved[:, ankle] = (parent.inv() * foot).as_quat()
        solved[:, toe] = (foot.inv() * Rotation.from_quat(guides[0, toe, 3:])).as_quat()
    actual = evaluate_poses(parents, t, solved)[0][:, feet]
    error = np.linalg.norm(actual[..., :3] - guides[0, feet, :3], axis=-1).max()
    if not error <= 1e-5:
        raise ValueError("failed to pin both feet")
    return solved, float(error)


def _measure(data, mapping, t, q, guides, contacts):
    world = evaluate_poses(data["skeleton"]["parents"], t, q)[0]
    ends = world[[0, -1]]
    error = np.linalg.norm(ends[..., :3] - guides[..., :3], axis=-1).max()
    a, b = (Rotation.from_quat(x[..., 3:].reshape(-1, 4)) for x in (ends, guides))
    angle = np.degrees((a.inv() * b).magnitude()).max()
    if not (error <= 0.001 and angle <= 0.01):
        raise ValueError("failed to recover transition endpoints")
    details = {}
    for key, scores in zip(("LeftFoot", "LeftToeBase", "RightFoot", "RightToeBase"), contacts.T, strict=True):
        name = mapping["reverse"][key]
        points = world[:, data["skeleton"]["names"].index(name), :2]
        edges = np.flatnonzero(np.diff(np.r_[False, scores >= 0.5, False]))
        runs = [(i, j) for i, j in edges.reshape(-1, 2) if j - i >= 2]
        drift = [float(np.linalg.norm(points[i:j] - points[i], axis=-1).max()) for i, j in runs]
        details[name] = {"confidence": scores.tolist(), "runs": len(runs), "max_drift_m": max(drift, default=None)}
    return {"max_endpoint_m": float(error), "max_endpoint_deg": float(angle), "predictions": details}


def _allowed_tokens(max_duration_s):
    if max_duration_s is None:
        return np.ones((1, 11), "i4")
    if type(max_duration_s) not in (float, int) or not 0 < max_duration_s < float("inf"):
        raise ValueError("expected a finite positive maximum duration")
    # Four frames per token, six discarded boundary frames, then N-1 intervals.
    mask = (4 * np.arange(6, 17) - 7) / 30 <= max_duration_s
    if not mask.any():
        raise ValueError("minimum duration is 17/30 seconds")
    return mask[None].astype("i4")


def inbetween(clip, *, start, end, model_dir, catalog, out, plant_feet=False, max_duration_s=None):
    if type(plant_feet) is not bool:
        raise ValueError("plant_feet must be boolean")
    allowed = _allowed_tokens(max_duration_s)
    if Path(out).exists():
        raise FileExistsError("choose a new transition output directory")
    data, report = _load_clip(clip, Catalog(catalog))
    mapping = compile_map(clip, profile=UE5_SOMA30, catalog=catalog)
    if mapping["source"] != report:
        raise ValueError("changed source or catalog")
    at, guides = _guides(data, mapping, start, end)
    plants = _plants(data, mapping, guides[3:5]) if plant_feet else None
    root = Path(model_dir)
    raw, manifest = verified_model(root)
    if mapping["target_order"] != manifest["joint_names"]:
        raise ValueError("SOMA model joint order mismatch")
    bridge = _Bridge(data, mapping, load_rig(root))
    feed, alignment, origin = _encode(bridge.project(guides), bridge.names)
    feed["allowed_pred_num_tokens"] = allowed
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise ValueError("inbetween requires a separate ONNX Runtime GPU environment") from exc
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    session = cuda_session(raw, opts)
    begin = perf_counter()
    result = predict(session, feed)
    elapsed = perf_counter() - begin
    if not allowed[0, len(result) // 4 - 6]:
        raise ValueError("predicted duration exceeds the allowed token budget")
    xyz, rotations, scores = _decode(result, alignment, origin)
    t, q = bridge.recover(data, start, end, xyz, rotations)
    metrics = _measure(data, mapping, t, q, guides[3:5], scores)
    if plants:
        before = metrics["predictions"]
        q, error = _plant(data, t, q, guides[3:5], *plants)
        metrics = _measure(data, mapping, t, q, guides[3:5], scores)
        metrics["max_pin_error_m"] = error
        metrics["before_pin_drift_m"] = {name: item["max_drift_m"] for name, item in before.items()}
    flips = np.sum(q[1:] * q[:-1], axis=-1) < 0
    q[1:] *= np.cumprod(np.where(flips, -1, 1), axis=0)[..., None]
    output = {
        **data,
        "source": {"format": "total.motion.inbetween", "version": "1"},
        "time_s": (np.arange(len(t)) / 30).tolist(),
        "local": {"translation_m": t.tolist(), "rotation_xyzw": q.tolist()},
    }
    return _publish_candidate(output, out, {
        "schema": "total.motion.inbetween/1", "source_approval": report,
        "revision": REVISION, "weights_sha256": WEIGHTS, "rig_sha256": RIG, "manifest_sha256": MANIFEST,
        "profile_sha256": mapping["profile_sha256"], "guide_times_s": at.tolist(),
        "samples": [start, end], "plant_feet": plant_feet, "tokens": len(result) // 4, "runtime": ort.__version__,
        "max_duration_s": max_duration_s, "provider": session.get_providers()[0], "inference_s": elapsed,
        "raw_sha256": sha256(result.tobytes()).hexdigest(), "contacts_verified": False, **metrics,
    })
