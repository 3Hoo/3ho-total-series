"""Offline exchange with the pinned SOMA USD rig. No model session is needed."""

from hashlib import sha256
from pathlib import Path

import numpy as np
import zstandard as zstd
from scipy.spatial.transform import Rotation
from total_core import evaluate_poses

from ._motionbricks import RIG, load_rig
from .clip import _encode_clip, _load_clip, _publish_candidate, _read_clip
from .correspondence import UE5_SOMA30, _map_clips
from .inbetween import _TO_MODEL, _Bridge, _mat, _quat
from .provenance import Catalog, check_lineage


def _world(data):
    return evaluate_poses(data["skeleton"]["parents"], **data["local"])[0]


def _canonical(t, q):
    # USD joint axes remain parent-relative. Only the world root changes basis.
    t[:, 0] = t[:, 0] @ _TO_MODEL
    q[:, 0] = _quat(_TO_MODEL.T @ _mat(q[:, 0]))
    return {"translation_m": t.tolist(), "rotation_xyzw": q.tolist()}


def _reference(rig):
    skeleton = {key: rig[key] for key in ("names", "parents")}
    rest = _canonical(np.array(rig["translation_m"])[None], _quat(np.asarray(rig["rest"]))[None])
    return skeleton, {k: v[0] for k, v in rest.items()}


def _project(data, mapping, rig, bridge):
    skeleton, rest = _reference(rig)
    t = np.array(data["local"]["translation_m"], dtype=float)
    delta = t[:, bridge.src[1:]] - np.asarray(data["rest"]["translation_m"])[bridge.src[1:]]
    if np.linalg.norm(delta, axis=-1).max() > 1e-6:
        raise ValueError("animated offsets on paired joints other than hips")
    return {
        **data,
        "source": {"format": "total.motion.soma", "version": "1"},
        "skeleton": skeleton, "rest": rest,
        "local": _canonical(*bridge.project_locals(_world(data))),
        "contacts": {mapping["forward"][k]: v for k, v in data["contacts"].items() if k in mapping["forward"]},
    }


def _reverse(projected, reference, mapping, rig, bridge):
    skeleton, rest = _reference(rig)
    if projected["skeleton"] != skeleton or projected["rest"] != rest:
        raise ValueError("SOMA hierarchy or reference pose mismatch")
    if projected["time_s"] != reference["time_s"]:
        raise ValueError("SOMA timeline mismatch")
    xyz = np.asarray(projected["local"]["translation_m"])
    q = np.asarray(projected["local"]["rotation_xyzw"])
    if np.linalg.norm(xyz[:, 1:] - bridge.t[1:], axis=-1).max() > 1e-6:
        raise ValueError("SOMA joint offsets changed")
    others = sorted(set(range(len(bridge.parents))) - set(bridge.dst))
    if np.abs(_mat(q[:, others]) - bridge.rest[others]).max() > 1e-7:
        raise ValueError("no source mapping for edited SOMA joint")
    if projected["contacts"].keys() - mapping["reverse"].keys():
        raise ValueError("no source mapping for SOMA contact")
    world = _world(projected)[:, bridge.ids]
    t = np.array(reference["local"]["translation_m"], dtype=float)
    local = np.array(reference["local"]["rotation_xyzw"], dtype=float)
    bridge.apply_world(t, local, world[:, 0, :3] @ _TO_MODEL.T, _TO_MODEL @ _mat(world[..., 3:]))
    contacts = {k: v for k, v in reference["contacts"].items() if k not in mapping["forward"]}
    contacts.update({mapping["reverse"][k]: v for k, v in projected["contacts"].items()})
    return {
        **reference, "source": {"format": "total.motion.from_soma", "version": "1"},
        "local": {"translation_m": t.tolist(), "rotation_xyzw": local.tolist()},
        "contacts": contacts, "channels": projected["channels"],
    }


def _measure(data, result, bridge):
    a, b = _world(data), _world(result)
    errors = np.linalg.norm(a[..., :3] - b[..., :3], axis=-1)
    ra, rb = (Rotation.from_quat(v[:, bridge.src, 3:].reshape(-1, 4)) for v in (a, b))
    return {
        "paired_joints": len(bridge.src),
        "max_paired_angle_deg": float(np.degrees((ra.inv() * rb).magnitude()).max()),
        "max_paired_position_m": float(errors[:, bridge.src].max()),
        "max_root_m": float(errors[:, bridge.root].max()),
        "contacts_equal": result["contacts"] == data["contacts"],
        "channels_equal": result["channels"] == data["channels"],
    }


_MAGIC = b"total.motion.residual/1\n"
_MAX_BYTES = 128 << 20


def _bounded(path, limit):
    with Path(path).open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("oversized residual bundle")
    return raw


def _binding(projected, profile_hash):
    return _MAGIC + sha256(projected).digest() + bytes.fromhex(RIG) + bytes.fromhex(profile_hash)


def _dictionary(projected):
    return zstd.ZstdCompressionDict(projected, dict_type=zstd.DICT_TYPE_RAWCONTENT)


def _pack(raw, projected, profile_hash):
    if max(len(raw), len(projected)) > _MAX_BYTES:
        raise ValueError("residual exchange supports clips up to 128 MiB")
    patch = zstd.ZstdCompressor(level=7, dict_data=_dictionary(projected), write_checksum=True).compress(raw)
    return _binding(projected, profile_hash) + sha256(raw).digest() + sha256(patch).digest() + patch


def _unpack(projected, blob, profile_hash, catalog):
    binding = _binding(projected, profile_hash)
    if not blob.startswith(binding) or len(blob) <= len(binding) + 64:
        raise ValueError("edited projection or stale residual")
    source_id = blob[len(binding):len(binding) + 32].hex()
    patch = blob[len(binding) + 64:]
    if sha256(patch).digest() != blob[len(binding) + 32:len(binding) + 64]:
        raise ValueError("corrupt residual")
    if catalog.entries[sha256(projected).hexdigest()]["parents"] != [source_id]:
        raise ValueError("projection must be approved as a direct derivative of the original")
    check_lineage(source_id, catalog)
    try:
        params = zstd.get_frame_parameters(patch)
        if not 0 < params.content_size <= _MAX_BYTES or params.window_size > _MAX_BYTES:
            raise ValueError("invalid residual size")
        raw = zstd.ZstdDecompressor(dict_data=_dictionary(projected)).decompress(
            patch, max_output_size=_MAX_BYTES, allow_extra_data=False,
        )
    except zstd.ZstdError as exc:
        raise ValueError("invalid residual data") from exc
    if sha256(raw).hexdigest() != source_id:
        raise ValueError("restored source mismatch")
    return raw


def _binding_for(data, report, rig_dir):
    mapping = _map_clips(data, report, UE5_SOMA30.read_bytes())
    rig = load_rig(Path(rig_dir))
    return mapping, rig, _Bridge(data, mapping, rig)


def to_soma(clip, *, rig_dir, catalog, out, preserve=False):
    if type(preserve) is not bool:
        raise ValueError("preserve must be boolean")
    raw = _bounded(clip, _MAX_BYTES) if preserve else Path(clip).read_bytes()
    data, report = _read_clip(raw, Catalog(catalog))
    mapping, rig, bridge = _binding_for(data, report, rig_dir)
    projected = _project(data, mapping, rig, bridge)
    reverse = _reverse(projected, data, mapping, rig, bridge)
    metrics = _measure(data, reverse, bridge)
    if not (metrics["max_paired_angle_deg"] <= 1 and metrics["max_paired_position_m"] <= .01
            and metrics["max_root_m"] <= .01 and metrics["contacts_equal"] and metrics["channels_equal"]):
        raise ValueError("SOMA numeric roundtrip failed")
    residual = None
    if preserve:
        residual = _pack(raw, _encode_clip(projected), mapping["profile_sha256"])
    return _publish_candidate(projected, out, {
        "schema": "total.motion.to_soma/1", "source_approval": report, "rig_sha256": RIG,
        "profile_sha256": mapping["profile_sha256"], "reference_only": mapping["unmapped_source"],
        "separate_root": mapping["root"]["source"], "roundtrip": metrics,
        "residual_sha256": sha256(residual).hexdigest() if residual else None,
    }, residual=residual)


def from_soma(clip, *, counterpart, rig_dir, catalog, out):
    approved = Catalog(catalog)
    projected, report = _load_clip(clip, approved)
    reference, reference_report = _load_clip(counterpart, approved)
    mapping, rig, bridge = _binding_for(reference, reference_report, rig_dir)
    result = _reverse(projected, reference, mapping, rig, bridge)
    return _publish_candidate(result, out, {
        "schema": "total.motion.from_soma/1", "source_approval": report,
        "counterpart_approval": reference_report, "profile_sha256": mapping["profile_sha256"],
        "rig_sha256": RIG, "reference_only": mapping["unmapped_source"],
        "separate_root": mapping["root"]["source"], "contacts_verified": False,
    })


def restore_soma(clip, *, residual, rig_dir, catalog, out):
    approved = Catalog(catalog)
    projected = _bounded(clip, _MAX_BYTES)
    _, report = _read_clip(projected, approved)
    blob = _bounded(residual, _MAX_BYTES + (1 << 20))
    profile = UE5_SOMA30.read_bytes()
    raw = _unpack(projected, blob, sha256(profile).hexdigest(), approved)
    data, original = _read_clip(raw, approved)
    mapping = _map_clips(data, original, profile)
    rig = load_rig(Path(rig_dir))
    check = _project(data, mapping, rig, _Bridge(data, mapping, rig))
    if _encode_clip(check) != projected:
        raise ValueError("projection does not match the approved original")
    result = {
        "schema": "total.motion.restore_soma/1", "source_approval": report,
        "original_approval": original, "clip_sha256": original["clip_sha256"],
        "profile_sha256": mapping["profile_sha256"], "rig_sha256": RIG,
        "residual_sha256": sha256(blob).hexdigest(), "byte_exact": True,
    }
    directory = Path(out)
    directory.mkdir(parents=True, exist_ok=False)
    with (directory / "report.json").open("xb") as stream:
        stream.write(_encode_clip(result))
    with (directory / "clip.json").open("xb") as stream:
        stream.write(raw)
    return result
