from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from .clip import _load_clip, _publish_candidate
from .correspondence import _parents
from .kinematics import _rest_world
from .provenance import Catalog, label


def _transfer(source, target, anchor):
    parents = _parents(source)
    if parents != _parents(target):
        raise ValueError("retargeting requires identical named hierarchies")
    skeleton = target["skeleton"]
    root = skeleton["parents"].index(-1)
    names = skeleton["names"]
    if parents.get(label(anchor)) != names[root]:
        raise ValueError("expected an anchor directly below the motion root")
    hip = names.index(anchor)
    index = {name: i for i, name in enumerate(source["skeleton"]["names"])}
    order = [index[name] for name in names]
    start = _rest_world(source)[order]
    end = _rest_world(target)
    offsets = Rotation.from_quat(start[:, 3:]).inv() * Rotation.from_quat(end[:, 3:])
    delta = (np.asarray(source["local"]["translation_m"])[:, order]
             - np.asarray(source["rest"]["translation_m"])[order])
    rest = np.asarray(target["rest"]["translation_m"], dtype=np.float64)
    frames = len(delta)
    translation = np.broadcast_to(rest, (frames, *rest.shape)).copy()
    translation[:, root] += delta[:, root]
    translation[:, hip] += offsets[root].inv().apply(delta[:, hip])
    delta[:, [root, hip]] = 0
    if np.linalg.norm(delta, axis=-1).max() > 1e-6:
        raise ValueError("animated translation outside root and anchor")

    # G_target = G_source * offset; the parent's world rotation cancels in local space.
    source_q = np.asarray(source["local"]["rotation_xyzw"])[:, order]
    local_q = np.empty_like(source_q, dtype=np.float64)
    for joint, parent in enumerate(skeleton["parents"]):
        q = Rotation.from_quat(source_q[:, joint]) * offsets[joint]
        if parent >= 0:
            q = offsets[parent].inv() * q
        local_q[:, joint] = q.as_quat()
    flips = np.sum(local_q[1:] * local_q[:-1], axis=2) < 0
    local_q[1:] *= np.cumprod(np.where(flips, -1, 1), axis=0)[..., None]
    return {
        **source,
        "source": {"format": "total.motion.retarget", "version": "1"},
        "skeleton": skeleton,
        "rest": target["rest"],
        "local": {"translation_m": translation.tolist(), "rotation_xyzw": local_q.tolist()},
    }


def retarget(
    clip: str | Path,
    *,
    counterpart: str | Path,
    anchor: str,
    catalog: str | Path,
    out: str | Path,
) -> dict:
    approved = Catalog(catalog)
    source, source_report = _load_clip(clip, approved)
    target, target_report = _load_clip(counterpart, approved)
    result = _transfer(source, target, anchor)
    return _publish_candidate(result, out, {
        "schema": "total.motion.retarget/1",
        "source_approval": source_report,
        "counterpart_approval": target_report,
        "anchor": anchor,
        "contacts_verified": False,
    })
