from collections import Counter
from hashlib import sha256
from pathlib import Path

from total_core import (
    CANONICAL_FRONT_AXIS,
    CANONICAL_UP_AXIS,
    GlbMotion,
    load_glb_motion,
)

from .clip import _publish_candidate
from .provenance import Catalog, check_lineage


def _clip(motion: GlbMotion) -> dict:
    counts = Counter(motion.names)
    names = []
    for index, name in zip(motion.nodes, motion.names, strict=True):
        if not name or name.strip() != name or counts[name] > 1:
            name = f"node@{index}"
            while name in counts:
                name = "@" + name
        names.append(name)
    return {
        "schema": "total.motion.clip/1",
        "source": {"format": "glTF", "version": "2.0"},
        "axes": {"up": CANONICAL_UP_AXIS, "front": CANONICAL_FRONT_AXIS, "unit": "m"},
        "skeleton": {"names": names, "parents": list(motion.parents)},
        "rest": {
            "translation_m": motion.rest_translation_m.tolist(),
            "rotation_xyzw": motion.rest_rotation_xyzw.tolist(),
        },
        "time_s": motion.time_s.tolist(),
        "local": {
            "translation_m": motion.translation_m.tolist(),
            "rotation_xyzw": motion.rotation_xyzw.tolist(),
        },
        "channels": {},
        "contacts": {},
    }


def import_glb(
    mesh: str | Path,
    *,
    catalog: str | Path,
    out: str | Path,
    scene_index: int | None = None,
    skin_index: int | None = None,
    animation_index: int | None = None,
    rate_hz: float | None = None,
) -> dict:
    raw = Path(mesh).read_bytes()
    digest = sha256(raw).hexdigest()
    source = check_lineage(digest, Catalog(catalog))
    motion = load_glb_motion(
        raw, expected_sha256=digest, scene_index=scene_index, skin_index=skin_index,
        animation_index=animation_index, rate_hz=rate_hz,
    )
    clip = _clip(motion)
    return _publish_candidate(clip, out, {
        "schema": "total.motion.import/1",
        "source_sha256": digest,
        "source_approval": source,
        "scene_index": motion.scene_index,
        "skin_index": motion.skin_index,
        "animation_index": motion.animation_index,
        "animation_name": motion.animation_name,
        "joint_nodes": list(motion.nodes),
        "joint_names": list(motion.names),
        "rate_hz": float(rate_hz) if rate_hz is not None else None,
    })
