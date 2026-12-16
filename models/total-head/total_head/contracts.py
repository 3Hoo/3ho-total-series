"""Canonical contracts, coordinate transforms, and total.head.intent/1 schemas for TotalHead."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, Iterable, Mapping, Sequence, Tuple
import uuid

import numpy as np

ARCHETYPES: Tuple[str, ...] = ("anime_sheet", "stylized_globe")
ARCHETYPE_TO_ID: Dict[str, int] = {name: i for i, name in enumerate(ARCHETYPES)}

PART_LABELS: Tuple[str, ...] = (
    "skin",
    "eye_left",
    "eye_right",
    "brow_lash",
    "oral",
    "other",
)
PART_TO_ID: Dict[str, int] = {name: i for i, name in enumerate(PART_LABELS)}

EXPR_CHANNELS: Tuple[str, ...] = (
    "blink_l",
    "blink_r",
    "jaw_open",
    "smile_l",
    "smile_r",
    "brow_up",
    "look_left",
    "look_right",
    "look_up",
    "look_down",
)
EXPR_TO_ID: Dict[str, int] = {name: i for i, name in enumerate(EXPR_CHANNELS)}

NUM_LANDMARK_PTS = 58
LANDMARK_SLICES: Dict[str, slice] = {
    "upper_lid_l": slice(0, 9),
    "lower_lid_l": slice(9, 18),
    "upper_lid_r": slice(18, 27),
    "lower_lid_r": slice(27, 36),
    "brow_l": slice(36, 41),
    "brow_r": slice(41, 46),
    "mouth_outer": slice(46, 58),
}

CANONICAL_YAWS_DEG: Tuple[float, ...] = (0.0, -35.0, 35.0, -70.0, 70.0)

INTENT_SCHEMA_V1 = "total.head.intent/1"

EXPORT_PART_SLOTS: Tuple[str, ...] = (
    "Skin",
    "Eye_L",
    "Eye_R",
    "Eyebrow_Eyelash",
    "Oral",
)
EXPORT_PART_TO_ID: Dict[str, int] = {name: i for i, name in enumerate(EXPORT_PART_SLOTS)}
INTERNAL_TO_EXPORT_PART: Dict[str, str] = {
    "skin": "Skin",
    "eye_left": "Eye_L",
    "eye_right": "Eye_R",
    "brow_lash": "Eyebrow_Eyelash",
    "oral": "Oral",
}
BLENDER_PART_ALIASES: Dict[str, str] = {
    "Skin": "Skin",
    "Eye_L": "Eye_L",
    "Eye.L": "Eye_L",
    "Eye_R": "Eye_R",
    "Eye.R": "Eye_R",
    "Eyebrow_Eyelash": "Eyebrow_Eyelash",
    "Brow_Lash": "Eyebrow_Eyelash",
    "Oral": "Oral",
}

INTENT_MASK_CHANNELS: Tuple[str, ...] = (
    "skin",
    "eye_left",
    "eye_right",
    "brow_lash",
    "oral",
    "occlusion",
)
OCCLUSION_MASK_INDEX = 5

EXPORT_CONTROL_CHANNELS: Tuple[str, ...] = (
    "Blink_L",
    "Blink_R",
    "JawOpen",
    "Smile_L",
    "Smile_R",
    "BrowUp",
    "LookLeft",
    "LookRight",
    "LookUp",
    "LookDown",
)
EXPORT_CONTROL_TO_ID: Dict[str, int] = {name: i for i, name in enumerate(EXPORT_CONTROL_CHANNELS)}
EXPR_TO_EXPORT_CHANNEL: Dict[str, str] = dict(zip(EXPR_CHANNELS, EXPORT_CONTROL_CHANNELS))
EXPORT_TO_EXPR_CHANNEL: Dict[str, str] = dict(zip(EXPORT_CONTROL_CHANNELS, EXPR_CHANNELS))
BASE_9_EXPORT_CHANNELS: Tuple[str, ...] = tuple(c for c in EXPORT_CONTROL_CHANNELS if c != "BrowUp")
VISEME_CHANNELS_M7: Tuple[str, ...] = (
    "Viseme_A",
    "Viseme_I",
    "Viseme_U",
    "Viseme_E",
    "Viseme_O",
)
EMOTION_CHANNELS_M7: Tuple[str, ...] = (
    "Angry",
    "Sad",
    "Surprised",
)
EXPORT_CONTROL_CHANNELS_M7_18: Tuple[str, ...] = (
    *EXPORT_CONTROL_CHANNELS,
    *VISEME_CHANNELS_M7,
    *EMOTION_CHANNELS_M7,
)
EXPORT_CONTROL_M7_18_TO_ID: Dict[str, int] = {
    name: i for i, name in enumerate(EXPORT_CONTROL_CHANNELS_M7_18)
}
HAIR_MODES: Tuple[str, ...] = ("auto_hairdeck", "external_glb", "none")
HAIR_SLOT_NAME = "Hair"

TOTAL_SERIES_DOMAINS: Tuple[str, ...] = (
    "TotalHead",
    "TotalBody",
    "TotalCloth",
    "TotalProp",
    "HairDeck",
)
TOTAL_CLOTH_SUBMODES: Tuple[str, ...] = ("soft_garment", "rigid_armor_acc")
TARGET_ENGINES: Tuple[str, ...] = ("unreal", "godot", "unity")
PRIMARY_TARGET_ENGINE = "unreal"

ASSET_STATUSES: Tuple[str, ...] = ("preview", "review_required", "rejected", "verified")
ENGINE_STATUSES: Tuple[str, ...] = ("pending", "verified", "failed")
SCALE_SOURCES: Tuple[str, ...] = ("socket", "measured", "uncalibrated")

MIDPOLY_BUDGET_V1: Dict[str, Any] = {
    "skin_quads_range": (1700, 3600),
    "total_tris_2qt_range": (4500, 13500),
    "skin_sdf_tex_size": 2048,
    "eye_card_tex_size": 1024,
}

UNREAL_CARTOON_BINDING_DEFAULTS: Dict[str, Any] = {
    "shading_model": "MSM_Unlit",
    "view_transform": "Standard",
    "static_switches": {
        "Use Base Color": True,
        "Use Shadow Gradient": True,
        "Use Specular": True,
        "Outline": True,
    },
    "texture_parameters": (
        "Base Texture",
        "FaceSDF_Map",
        "ILM_Mask_Map",
    ),
    "curve_atlas_parameter": "Curve Atlas Shadow",
}


@dataclass(frozen=True)
class CanonicalBox:
    """Stores invertible normalization transform between world meters and [-1, 1]^3 canonical frame."""

    center: np.ndarray
    scale: float

    def to_canonical(self, pts: np.ndarray) -> np.ndarray:
        return ((pts - self.center[None, :]) / np.float32(self.scale)).astype(np.float32)

    def to_world(self, pts_canon: np.ndarray) -> np.ndarray:
        return (pts_canon * np.float32(self.scale) + self.center[None, :]).astype(np.float32)


def fit_canonical_box(vertices: np.ndarray, margin: float = 1.05) -> CanonicalBox:
    """Fit a uniform-scale canonical bounding box in Blender (+Z up, -Y front, +X anatomical left)."""
    lo = vertices.min(axis=0)
    hi = vertices.max(axis=0)
    center = ((lo + hi) * 0.5).astype(np.float32)
    half_ext = float(np.max(hi - lo) * 0.5 * margin)
    return CanonicalBox(center=center, scale=max(half_ext, 1e-6))


def ict_to_blender(pts: np.ndarray) -> np.ndarray:
    """Convert ICT-FaceKit coordinates (+Y up, +Z front, +X anatomical left) to Blender (+Z up, -Y front, +X left)."""
    out = np.empty_like(pts, dtype=np.float32)
    out[..., 0] = pts[..., 0]
    out[..., 1] = -pts[..., 2]
    out[..., 2] = pts[..., 1]
    return out


def gltf_to_blender(pts: np.ndarray) -> np.ndarray:
    """Convert standard glTF Y-up coordinates (+Y up, +Z front, +X anatomical left) to Blender (+Z up, -Y front, +X left)."""
    out = np.empty_like(pts, dtype=np.float32)
    out[..., 0] = pts[..., 0]
    out[..., 1] = -pts[..., 2]
    out[..., 2] = pts[..., 1]
    return out


def blender_to_gltf(pts: np.ndarray) -> np.ndarray:
    """Convert Blender canonical coordinates (+Z up, -Y front, +X anatomical left) to glTF Y-up (+Y up, +Z front, +X left)."""
    out = np.empty_like(pts, dtype=np.float32)
    out[..., 0] = pts[..., 0]
    out[..., 1] = pts[..., 2]
    out[..., 2] = -pts[..., 1]
    return out


def normalize_channel_name(name: str) -> str:
    if name in EXPORT_CONTROL_TO_ID:
        return name
    if name in EXPR_TO_EXPORT_CHANNEL:
        return EXPR_TO_EXPORT_CHANNEL[name]
    raise KeyError(f"Unknown facial control channel: {name!r}")


def map_named_channel_deltas(
    channel_names: Sequence[str],
    deltas: np.ndarray,
    num_vertices: int,
) -> Tuple[np.ndarray, np.ndarray]:
    """Map named channel deltas into the fixed 10-channel contract without blind positional indexing."""
    if len(channel_names) != deltas.shape[0]:
        raise ValueError(
            f"Channel name count ({len(channel_names)}) must match delta axis 0 ({deltas.shape[0]})."
        )
    if deltas.ndim != 3 or deltas.shape[1:] != (num_vertices, 3):
        raise ValueError(f"Expected deltas shape (C, {num_vertices}, 3), got {deltas.shape}.")

    out = np.zeros((len(EXPORT_CONTROL_CHANNELS), num_vertices, 3), dtype=np.float32)
    valid = np.zeros((len(EXPORT_CONTROL_CHANNELS),), dtype=np.uint8)
    seen: set[str] = set()
    for src_idx, raw_name in enumerate(channel_names):
        canon_name = normalize_channel_name(raw_name)
        if canon_name in seen:
            raise ValueError(f"Duplicate control channel {canon_name!r} in channel_names.")
        seen.add(canon_name)
        dst_idx = EXPORT_CONTROL_TO_ID[canon_name]
        out[dst_idx] = np.asarray(deltas[src_idx], dtype=np.float32)
        valid[dst_idx] = 1
    return out, valid


def _to_little_c_array(arr: np.ndarray) -> np.ndarray:
    arr = np.asarray(arr)
    if arr.dtype.kind == "O":
        raise TypeError("Object-dtype arrays are forbidden in total.head.intent/1 NPZ packets.")
    target_dtype = arr.dtype.newbyteorder("<") if arr.dtype.byteorder == ">" else arr.dtype
    return np.ascontiguousarray(arr, dtype=target_dtype)


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_topology_sha256(faces: np.ndarray, face_slot: np.ndarray) -> str:
    faces_c = _to_little_c_array(np.asarray(faces, dtype=np.int32))
    slots_c = _to_little_c_array(np.asarray(face_slot, dtype=np.uint8))
    if faces_c.ndim != 2 or faces_c.shape[1] != 4:
        raise ValueError(f"faces must have shape (F, 4), got {faces_c.shape}")
    if slots_c.shape != (faces_c.shape[0],):
        raise ValueError(f"face_slot must have shape ({faces_c.shape[0]},), got {slots_c.shape}")
    digest = hashlib.sha256()
    digest.update(f"F={faces_c.shape[0]};".encode("ascii"))
    digest.update(faces_c.tobytes(order="C"))
    digest.update(slots_c.tobytes(order="C"))
    return digest.hexdigest()


def compute_triangle_budget_2qt(faces: np.ndarray) -> Tuple[int, int, int]:
    """Return (quad_count, tri_count, 2*Q + T) from an (F, 4) face table where tri rows end in -1."""
    faces_arr = np.asarray(faces, dtype=np.int32)
    if faces_arr.ndim != 2 or faces_arr.shape[1] != 4:
        raise ValueError(f"Expected (F, 4) faces array, got {faces_arr.shape}")
    tri_mask = faces_arr[:, 3] == -1
    tri_count = int(np.sum(tri_mask))
    quad_count = int(faces_arr.shape[0] - tri_count)
    return quad_count, tri_count, 2 * quad_count + tri_count


def atomic_write_json(path: str | Path, payload: Mapping[str, Any]) -> Path:
    dst = Path(path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / f".{dst.name}.{uuid.uuid4().hex}.tmp"
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, dst)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    return dst


def atomic_save_npz(path: str | Path, arrays: Mapping[str, np.ndarray], compressed: bool = True) -> Path:
    dst = Path(path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    sanitized = {k: _to_little_c_array(v) for k, v in arrays.items()}
    fd, tmp_str = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
    tmp = Path(tmp_str)
    try:
        with os.fdopen(fd, "wb") as fh:
            if compressed:
                np.savez_compressed(fh, **sanitized)
            else:
                np.savez(fh, **sanitized)
        os.replace(tmp, dst)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    return dst


def load_npz_strict(path: str | Path) -> Dict[str, np.ndarray]:
    with np.load(Path(path), allow_pickle=False) as data:
        return {k: _to_little_c_array(data[k]) for k in data.files}


def _require_array(
    arrays: Mapping[str, np.ndarray],
    key: str,
    ndim: int,
    dtypes: Iterable[np.dtype],
    expected_shape: Tuple[int | None, ...] | None = None,
) -> np.ndarray:
    if key not in arrays:
        raise KeyError(f"Missing required NPZ array: {key!r}")
    arr = np.asarray(arrays[key])
    allowed = tuple(np.dtype(dt) for dt in dtypes)
    if arr.dtype not in allowed:
        raise TypeError(f"Array {key!r} must have dtype in {allowed}, got {arr.dtype}")
    if arr.ndim != ndim:
        raise ValueError(f"Array {key!r} must have ndim={ndim}, got shape={arr.shape}")
    if expected_shape is not None:
        for axis, exp in enumerate(expected_shape):
            if exp is not None and arr.shape[axis] != exp:
                raise ValueError(f"Array {key!r} axis {axis} expected {exp}, got shape={arr.shape}")
    if np.issubdtype(arr.dtype, np.floating) and not np.all(np.isfinite(arr)):
        raise ValueError(f"Array {key!r} contains NaN or Inf values.")
    return arr


def _validate_faces_and_corner_uv(
    faces: np.ndarray,
    face_slot: np.ndarray,
    uv: np.ndarray,
    num_vertices: int,
) -> None:
    if faces.shape[0] == 0:
        raise ValueError("faces cannot be empty.")
    if np.any(faces[:, :3] < 0) or np.any(faces[:, :3] >= num_vertices):
        raise ValueError("faces[:, :3] indices out of bounds.")
    fourth = faces[:, 3]
    if np.any((fourth < -1) | (fourth >= num_vertices)):
        raise ValueError("faces[:, 3] must be -1 (triangle) or a valid vertex index.")
    tri_mask = fourth == -1
    if np.any(tri_mask) and not np.all(uv[tri_mask, 3, :] == 0.0):
        raise ValueError("Triangle faces (faces[f, 3] == -1) must pad uv[f, 3, :] with zeros.")
    if np.any(face_slot >= len(EXPORT_PART_SLOTS)):
        raise ValueError(
            f"External face_slot values must be in 0..{len(EXPORT_PART_SLOTS) - 1}, "
            f"got max={int(face_slot.max())}."
        )


def validate_master_bundle(catalog: Mapping[str, Any], arrays: Mapping[str, np.ndarray]) -> None:
    required_meta = ("schema", "master_id", "family_id", "archetype", "topology_sha256", "rights_id")
    for field in required_meta:
        if field not in catalog or not catalog[field]:
            raise KeyError(f"catalog.json missing required non-empty field: {field!r}")
    if catalog["schema"] != INTENT_SCHEMA_V1:
        raise ValueError(f"Unsupported schema {catalog['schema']!r}, expected {INTENT_SCHEMA_V1!r}")
    if catalog["archetype"] not in ARCHETYPES:
        raise ValueError(f"Invalid archetype {catalog['archetype']!r}")

    v0 = _require_array(arrays, "V0", 2, (np.float32,), (None, 3))
    n_verts = v0.shape[0]
    faces = _require_array(arrays, "faces", 2, (np.int32,), (None, 4))
    n_faces = faces.shape[0]
    face_slot = _require_array(arrays, "face_slot", 1, (np.uint8,), (n_faces,))
    uv0 = _require_array(arrays, "uv0", 3, (np.float32,), (n_faces, 4, 2))
    _validate_faces_and_corner_uv(faces, face_slot, uv0, n_verts)

    _require_array(arrays, "delta0", 3, (np.float32,), (len(EXPORT_CONTROL_CHANNELS), n_verts, 3))
    bone_id = _require_array(arrays, "bone_id", 2, (np.int32,), (n_verts, 4))
    weight = _require_array(arrays, "weight", 2, (np.float32,), (n_verts, 4))
    if np.any(bone_id < -1):
        raise ValueError("bone_id values must be >= -1.")
    if np.any(weight < 0.0):
        raise ValueError("skinning weights must be non-negative.")

    loop_offsets = _require_array(arrays, "loop_offsets", 1, (np.int32,))
    loop_vid = _require_array(arrays, "loop_vid", 1, (np.int32,))
    if loop_offsets.shape[0] < 1 or loop_offsets[0] != 0 or loop_offsets[-1] != loop_vid.shape[0]:
        raise ValueError("loop_offsets must start at 0 and end at len(loop_vid).")
    if np.any(np.diff(loop_offsets) < 0):
        raise ValueError("loop_offsets must be monotonically non-decreasing.")
    if loop_vid.shape[0] > 0 and (np.any(loop_vid < 0) or np.any(loop_vid >= n_verts)):
        raise ValueError("loop_vid contains out-of-range vertex indices.")

    loop_names = catalog.get("loop_names")
    if loop_names is not None and len(loop_names) != loop_offsets.shape[0] - 1:
        raise ValueError("len(catalog['loop_names']) must equal len(loop_offsets) - 1.")

    topo_hash = compute_topology_sha256(faces, face_slot)
    if catalog["topology_sha256"] != topo_hash:
        raise ValueError(
            f"topology_sha256 mismatch: catalog={catalog['topology_sha256']} vs computed={topo_hash}"
        )


def validate_intent_bundle(
    meta: Mapping[str, Any],
    arrays: Mapping[str, np.ndarray],
    expected_num_vertices: int | None = None,
    expected_topology_sha256: str | None = None,
) -> None:
    required_meta = (
        "schema",
        "run_id",
        "sample_id",
        "image_sha256",
        "checkpoint_sha256",
        "master_id",
        "topology_sha256",
        "archetype",
        "camera",
        "scale_source",
        "status",
    )
    for field in required_meta:
        if field not in meta:
            raise KeyError(f"intent.json missing required field: {field!r}")
    if meta["schema"] != INTENT_SCHEMA_V1:
        raise ValueError(f"Unsupported schema {meta['schema']!r}")
    if meta["archetype"] not in ARCHETYPES:
        raise ValueError(f"Invalid archetype {meta['archetype']!r}")
    if meta["scale_source"] not in SCALE_SOURCES:
        raise ValueError(f"Invalid scale_source {meta['scale_source']!r}")
    if expected_topology_sha256 is not None and meta["topology_sha256"] != expected_topology_sha256:
        raise ValueError("intent.json topology_sha256 does not match master topology_sha256.")

    cam = meta["camera"]
    for cam_key in ("width_px", "height_px", "camera_to_canonical", "projection_gl", "confidence"):
        if cam_key not in cam:
            raise KeyError(f"intent.json camera missing field: {cam_key!r}")
    h_px = int(cam["height_px"])
    w_px = int(cam["width_px"])
    c2c = np.asarray(cam["camera_to_canonical"], dtype=np.float32)
    proj = np.asarray(cam["projection_gl"], dtype=np.float32)
    if c2c.shape != (4, 4) or proj.shape != (4, 4):
        raise ValueError("camera_to_canonical and projection_gl must be 4x4 matrices.")

    _require_array(arrays, "route_p", 1, (np.float32,), (len(ARCHETYPES),))
    _require_array(arrays, "masks", 3, (np.float16, np.float32), (len(INTENT_MASK_CHANNELS), h_px, w_px))
    _require_array(arrays, "mask_valid", 1, (np.uint8,), (len(INTENT_MASK_CHANNELS),))
    _require_array(arrays, "lm_px", 2, (np.float32,), (NUM_LANDMARK_PTS, 2))
    _require_array(arrays, "lm_xyz", 2, (np.float32,), (NUM_LANDMARK_PTS, 3))
    _require_array(arrays, "lm_conf", 1, (np.float32,), (NUM_LANDMARK_PTS,))

    dv = _require_array(arrays, "dv", 2, (np.float32,), (expected_num_vertices, 3))
    n_verts = dv.shape[0]
    _require_array(arrays, "v_conf", 1, (np.float32,), (n_verts,))
    _require_array(arrays, "expr_res", 3, (np.float32,), (len(EXPORT_CONTROL_CHANNELS), n_verts, 3))
    _require_array(arrays, "expr_valid", 1, (np.uint8,), (len(EXPORT_CONTROL_CHANNELS),))

    has_depth = "depth" in arrays
    has_normal = "normal" in arrays
    valid_key = "depth_valid" if "depth_valid" in arrays else ("valid" if "valid" in arrays else None)
    if has_depth or has_normal or valid_key is not None:
        if not (has_depth and has_normal and valid_key is not None):
            raise ValueError("Optional depth/normal evidence must provide depth, normal, and depth_valid together.")
        _require_array(arrays, "depth", 2, (np.float32,), (h_px, w_px))
        _require_array(arrays, "normal", 3, (np.float16, np.float32), (h_px, w_px, 3))
        _require_array(arrays, valid_key, 2, (np.uint8,), (h_px, w_px))


def validate_assembly_bundle(
    sculpt_arrays: Mapping[str, np.ndarray],
    cage_arrays: Mapping[str, np.ndarray],
    bindings: Mapping[str, Any],
    expected_topology_sha256: str | None = None,
) -> None:
    v_cage = _require_array(cage_arrays, "V", 2, (np.float32,), (None, 3))
    n_verts = v_cage.shape[0]
    faces = _require_array(cage_arrays, "faces", 2, (np.int32,), (None, 4))
    n_faces = faces.shape[0]
    face_slot = _require_array(cage_arrays, "face_slot", 1, (np.uint8,), (n_faces,))
    uv = _require_array(cage_arrays, "uv", 3, (np.float32,), (n_faces, 4, 2))
    _validate_faces_and_corner_uv(faces, face_slot, uv, n_verts)
    _require_array(cage_arrays, "delta", 3, (np.float32,), (len(EXPORT_CONTROL_CHANNELS), n_verts, 3))
    _require_array(cage_arrays, "bone_id", 2, (np.int32,), (n_verts, 4))
    _require_array(cage_arrays, "weight", 2, (np.float32,), (n_verts, 4))

    if expected_topology_sha256 is not None:
        if compute_topology_sha256(faces, face_slot) != expected_topology_sha256:
            raise ValueError("cage.npz topology_sha256 drifted from master topology_sha256.")

    v_sculpt = _require_array(sculpt_arrays, "V", 2, (np.float32,), (None, 3))
    m_verts = v_sculpt.shape[0]
    tri = _require_array(sculpt_arrays, "tri", 2, (np.int32,), (None, 3))
    n_tris = tri.shape[0]
    slot = _require_array(sculpt_arrays, "slot", 1, (np.uint8,), (n_tris,))
    parent_face = _require_array(sculpt_arrays, "parent_face", 1, (np.int32,), (m_verts,))
    _require_array(sculpt_arrays, "parent_uv", 2, (np.float32,), (m_verts, 2))
    if np.any(tri < 0) or np.any(tri >= m_verts):
        raise ValueError("sculpt.npz tri indices out of bounds.")
    if np.any(slot >= len(EXPORT_PART_SLOTS)):
        raise ValueError("sculpt.npz slot values out of range.")
    if np.any(parent_face < 0) or np.any(parent_face >= n_faces):
        raise ValueError("sculpt.npz parent_face indices out of bounds.")

    if bindings.get("schema") != INTENT_SCHEMA_V1:
        raise ValueError(f"bindings.json schema must be {INTENT_SCHEMA_V1!r}")
    target_engine = bindings.get("target_engine", PRIMARY_TARGET_ENGINE)
    if target_engine not in TARGET_ENGINES:
        raise ValueError(f"Unsupported target_engine {target_engine!r}")
    for sock in bindings.get("sockets", []):
        for req in ("owner", "mate", "socket_id", "local_to_owner_m", "ring_order", "tolerance_m"):
            if req not in sock:
                raise KeyError(f"Socket binding missing key: {req!r}")


def validate_asset_manifest(asset: Mapping[str, Any]) -> None:
    required = ("schema", "status", "engine_status", "target_engine", "sockets", "files")
    for key in required:
        if key not in asset:
            raise KeyError(f"asset.json missing required key: {key!r}")
    if asset["schema"] != INTENT_SCHEMA_V1:
        raise ValueError(f"Unsupported asset.json schema {asset['schema']!r}")
    if asset["status"] not in ASSET_STATUSES:
        raise ValueError(f"Invalid asset status {asset['status']!r}")
    if asset["engine_status"] not in ENGINE_STATUSES:
        raise ValueError(f"Invalid engine_status {asset['engine_status']!r}")
    if asset["target_engine"] not in TARGET_ENGINES:
        raise ValueError(f"Invalid target_engine {asset['target_engine']!r}")
    if asset["status"] == "verified" and asset["engine_status"] != "verified":
        raise ValueError("asset.json cannot be marked 'verified' while engine_status is not 'verified'.")


# ==============================================================================
# Compositional Dynamic & Promptable Typed-Slot Contract (total.head.compositional/1)
# ==============================================================================

COMPOSITIONAL_SCHEMA_V1 = "total.head.compositional/1"

DYNAMIC_PART_TYPES: Tuple[str, ...] = (
    "cranium",
    "eye_socket",
    "brow_card",
    "oral_nasal",
    "ear_appendage",
)
DYNAMIC_PART_TYPE_TO_ID: Dict[str, int] = {k: i for i, k in enumerate(DYNAMIC_PART_TYPES)}

MORPHOLOGY_SUBTYPES: Tuple[str, ...] = (
    "anime_sheet",
    "globe_anatomical",
    "furry_muzzle",
)
MORPHOLOGY_SUBTYPE_TO_ID: Dict[str, int] = {k: i for i, k in enumerate(MORPHOLOGY_SUBTYPES)}

MAX_INSTANCE_LOCAL_ACTIONS = 6
PART_LOCAL_ACTION_NAMES: Dict[str, Tuple[str, ...]] = {
    "cranium": ("NeckPitch", "NeckYaw", "CheekPuff", "TempleShift", "ChinShift", "BrowRidge"),
    "eye_socket": ("Blink", "Wide", "Squint", "LookX_Pos", "LookX_Neg", "LookY"),
    "brow_card": ("BrowUp", "BrowDown", "BrowAngry", "BrowSad", "BrowTilt", "BrowArch"),
    "oral_nasal": ("JawOpen", "Smile", "Funnel", "Snarl", "NoseWrinkle", "TongueOut"),
    "ear_appendage": ("PinBack", "PerkUp", "Flick", "Twist", "Fold", "Spread"),
}

SAME_FACE_IDENTITY_METRICS: Tuple[str, ...] = (
    "canthal_tilt_deg",
    "upper_arch_skew",
    "eye_aspect_ratio",
    "eye_to_face_width",
    "interocular_to_face_width",
    "eye_to_mouth_vertical",
)


def validate_compositional_slot_packet(
    meta: Mapping[str, Any],
    arrays: Mapping[str, np.ndarray],
) -> None:
    """Validate variable-slot / user-promptable compositional head prediction packet."""
    if meta.get("schema") != COMPOSITIONAL_SCHEMA_V1:
        raise ValueError(f"Expected schema {COMPOSITIONAL_SCHEMA_V1!r}, got {meta.get('schema')!r}")
    for key in ("run_id", "sample_id", "image_sha256", "camera", "num_max_slots"):
        if key not in meta:
            raise KeyError(f"compositional meta missing required key: {key!r}")
    q_max = int(meta["num_max_slots"])
    if q_max < 1 or q_max > 64:
        raise ValueError(f"num_max_slots out of range [1, 64]: {q_max}")

    exist_p = _require_array(arrays, "slot_exist_prob", 1, (np.float32,), (q_max,))
    if np.any(exist_p < 0.0) or np.any(exist_p > 1.0):
        raise ValueError("slot_exist_prob must lie in [0, 1].")
    part_t = _require_array(arrays, "slot_part_type", 1, (np.int32,), (q_max,))
    if np.any(part_t < 0) or np.any(part_t >= len(DYNAMIC_PART_TYPES)):
        raise ValueError("slot_part_type out of range.")
    sub_t = _require_array(arrays, "slot_subtype", 1, (np.int32,), (q_max,))
    if np.any(sub_t < 0) or np.any(sub_t >= len(MORPHOLOGY_SUBTYPES)):
        raise ValueError("slot_subtype out of range.")
    _require_array(arrays, "slot_sim3_pose", 2, (np.float32,), (q_max, 7))
    _require_array(arrays, "slot_box_2d", 2, (np.float32,), (q_max, 4))
    _require_array(arrays, "slot_contour_2d", 3, (np.float32,), (q_max, 16, 2))
    user_inj = _require_array(arrays, "slot_user_injected", 1, (np.uint8,), (q_max,))
    if np.any(user_inj > 1):
        raise ValueError("slot_user_injected must be binary {0, 1}.")


CONSTRUCTIVE_M5_SCHEMA_V1 = "total.head.constructive_m5/1"

CONSTRUCTIVE_EYE_MODES: Tuple[str, ...] = (
    "ellipsoid_uv_decal",
    "anime_25d_constructed",
    "spherical_globe_3d",
)
CONSTRUCTIVE_EYE_MODE_TO_ID: Dict[str, int] = {k: i for i, k in enumerate(CONSTRUCTIVE_EYE_MODES)}


def validate_constructive_m5_packet(
    meta: Mapping[str, Any],
    arrays: Mapping[str, np.ndarray],
) -> None:
    """Validate M5 smear-free direct constructive cranium-SDF + TotalEye (3-mode) + TotalBrow packet (mouth optional/excluded in Phase 1)."""
    if meta.get("schema") != CONSTRUCTIVE_M5_SCHEMA_V1:
        raise ValueError(f"Expected schema {CONSTRUCTIVE_M5_SCHEMA_V1!r}, got {meta.get('schema')!r}")
    for key in ("run_id", "sample_id", "image_sha256", "camera", "num_eyes", "num_brows", "mouth_enabled"):
        if key not in meta:
            raise KeyError(f"constructive_m5 meta missing required key: {key!r}")

    k_eye = int(meta["num_eyes"])
    k_brow = int(meta["num_brows"])
    if not (0 <= k_eye <= 12):
        raise ValueError(f"num_eyes out of range [0, 12]: {k_eye}")
    if not (0 <= k_brow <= 12):
        raise ValueError(f"num_brows out of range [0, 12]: {k_brow}")

    pts = _require_array(arrays, "cranium_pts_3d", 2, (np.float32,), (None, 3))
    n_p = pts.shape[0]
    if n_p < 64:
        raise ValueError(f"cranium_pts_3d must have >= 64 points, got {n_p}")
    _require_array(arrays, "cranium_normals_3d", 2, (np.float32,), (n_p, 3))
    _require_array(arrays, "cranium_weights", 1, (np.float32,), (n_p,))
    _require_array(arrays, "neck_ring_3d", 2, (np.float32,), (16, 3))
    _require_array(arrays, "skin_albedo_rgb", 1, (np.float32,), (3,))

    mode_ids = _require_array(arrays, "eye_mode_id", 1, (np.int32,), (k_eye,))
    if k_eye > 0 and (np.any(mode_ids < 0) or np.any(mode_ids >= len(CONSTRUCTIVE_EYE_MODES))):
        raise ValueError("eye_mode_id out of range.")
    _require_array(arrays, "eye_rot_rad", 1, (np.float32,), (k_eye,))
    _require_array(arrays, "eye_aperture_upper_2d", 3, (np.float32,), (k_eye, 32, 2))
    _require_array(arrays, "eye_aperture_lower_2d", 3, (np.float32,), (k_eye, 32, 2))
    _require_array(arrays, "eye_lash_outer_2d", 3, (np.float32,), (k_eye, 32, 2))
    _require_array(arrays, "eye_iris_ellipse_2d", 2, (np.float32,), (k_eye, 4))
    _require_array(arrays, "eye_pupil_params", 2, (np.float32,), (k_eye, 3))
    _require_array(arrays, "eye_palette_rgb", 3, (np.float32,), (k_eye, 4, 3))
    _require_array(arrays, "eye_rgba_atlas", 4, (np.uint8,), (k_eye, 128, 128, 4))
    _require_array(arrays, "eye_uv_box_2d", 2, (np.float32,), (k_eye, 4))

    _require_array(arrays, "brow_centerline_2d", 3, (np.float32,), (k_brow, 24, 2))
    _require_array(arrays, "brow_halfwidth_2d", 2, (np.float32,), (k_brow, 24))
    _require_array(arrays, "brow_color_rgb", 2, (np.float32,), (k_brow, 3))
    _require_array(arrays, "brow_amodal_completed", 1, (np.uint8,), (k_brow,))


# ==============================================================================
# Milestone 6 Two-Stage Bare-Head High-Poly -> Surface-Sliding Retopo Contract
# (total.head.stage1_highpoly_m6/1)
# ==============================================================================

STAGE1_HIGHPOLY_M6_SCHEMA_V1 = "total.head.stage1_highpoly_m6/1"


def validate_stage1_highpoly_m6_packet(
    meta: Mapping[str, Any],
    arrays: Mapping[str, np.ndarray],
) -> None:
    """Validate M6 Stage-1 bare-head high-poly surface, 3D semantic facial curves, parametric organ Bezier specs, and 4-view orthographic albedo packet."""
    if meta.get("schema") != STAGE1_HIGHPOLY_M6_SCHEMA_V1:
        raise ValueError(f"Expected schema {STAGE1_HIGHPOLY_M6_SCHEMA_V1!r}, got {meta.get('schema')!r}")
    required_meta = (
        "run_id",
        "sample_id",
        "image_sha256",
        "stage1_glb_sha256",
        "stage1_pipeline",
        "head_height_m",
        "scale_m_per_canon",
        "symmetric_x",
    )
    for key in required_meta:
        if key not in meta:
            raise KeyError(f"stage1_highpoly_m6 meta missing required key: {key!r}")
    if float(meta["head_height_m"]) <= 0.05 or float(meta["head_height_m"]) >= 1.0:
        raise ValueError(f"head_height_m out of plausible metric range (0.05, 1.0): {meta['head_height_m']}")
    if float(meta["scale_m_per_canon"]) <= 0.01 or float(meta["scale_m_per_canon"]) >= 1.0:
        raise ValueError(f"scale_m_per_canon out of plausible range (0.01, 1.0): {meta['scale_m_per_canon']}")

    # All 3D coordinates and radii in arrays are in TotalHead canonical space [-1, 1]^3 (+Z up, -Y front, +X anatomical left)
    # matching mint_v1 / TotalBody neck socket coordinates.
    hp_v = _require_array(arrays, "hp_vertices", 2, (np.float32,), (None, 3))
    n_hp_v = hp_v.shape[0]
    if n_hp_v < 2000:
        raise ValueError(f"hp_vertices must contain >= 2000 high-poly surface vertices, got {n_hp_v}")
    hp_f = _require_array(arrays, "hp_triangles", 2, (np.int32,), (None, 3))
    if hp_f.shape[0] < 4000:
        raise ValueError(f"hp_triangles must contain >= 4000 triangles, got {hp_f.shape[0]}")
    if np.any(hp_f < 0) or np.any(hp_f >= n_hp_v):
        raise ValueError("hp_triangles contains out-of-bounds vertex indices.")
    _require_array(arrays, "hp_normals", 2, (np.float32,), (n_hp_v, 3))
    dome_mask = _require_array(arrays, "hp_is_eyeball_dome", 1, (np.uint8,), (n_hp_v,))
    if np.any(dome_mask > 1):
        raise ValueError("hp_is_eyeball_dome must be binary {0, 1}.")

    # 3D semantic curves on the Stage-1 high-poly (Blender canonical: +Z up, -Y front, +X anatomical left)
    _require_array(arrays, "eyelid_upper_3d", 3, (np.float32,), (2, 24, 3))
    _require_array(arrays, "eyelid_lower_3d", 3, (np.float32,), (2, 24, 3))
    _require_array(arrays, "orbital_outer_3d", 3, (np.float32,), (2, 32, 3))
    _require_array(arrays, "mouth_upper_3d", 2, (np.float32,), (21, 3))
    _require_array(arrays, "mouth_lower_3d", 2, (np.float32,), (21, 3))
    _require_array(arrays, "nose_bridge_3d", 2, (np.float32,), (16, 3))
    _require_array(arrays, "nose_alar_3d", 2, (np.float32,), (17, 3))
    _require_array(arrays, "jawline_3d", 2, (np.float32,), (25, 3))
    _require_array(arrays, "ear_attach_loop_3d", 3, (np.float32,), (2, 24, 3))
    _require_array(arrays, "ear_helix_3d", 3, (np.float32,), (2, 24, 3))
    neck_ring = _require_array(arrays, "neck_socket_ring_3d", 2, (np.float32,), (None, 3))
    if neck_ring.shape[0] < 8 or (neck_ring.shape[0] % 2) != 0:
        raise ValueError(
            f"neck_socket_ring_3d must have even vertex count >= 8, got {neck_ring.shape}"
        )

    # Separated parametric organ specs in canonical space (Anime 3D Eyeballs + Smooth Cubic-Bezier Eyelashes & Eyebrows)
    _require_array(arrays, "eyeball_center_3d", 2, (np.float32,), (2, 3))
    eb_rad = _require_array(arrays, "eyeball_radius", 1, (np.float32,), (2,))
    if np.any(eb_rad <= 0.03) or np.any(eb_rad >= 0.48):
        raise ValueError(f"eyeball_radius out of plausible canonical range (0.03, 0.48): {eb_rad.tolist()}")
    _require_array(arrays, "iris_forward_dir_3d", 2, (np.float32,), (2, 3))
    _require_array(arrays, "iris_radius", 1, (np.float32,), (2,))
    _require_array(arrays, "pupil_radius", 1, (np.float32,), (2,))
    _require_array(arrays, "eye_texture_rgba", 4, (np.uint8,), (2, 512, 512, 4))

    _require_array(arrays, "lash_upper_bezier_3d", 3, (np.float32,), (2, 32, 3))
    _require_array(arrays, "lash_upper_width", 2, (np.float32,), (2, 32))
    _require_array(arrays, "lash_upper_normal_3d", 3, (np.float32,), (2, 32, 3))
    _require_array(arrays, "lash_lower_bezier_3d", 3, (np.float32,), (2, 20, 3))
    _require_array(arrays, "lash_lower_width", 2, (np.float32,), (2, 20))
    _require_array(arrays, "lash_color_rgb", 2, (np.float32,), (2, 3))

    _require_array(arrays, "brow_bezier_3d", 3, (np.float32,), (2, 24, 3))
    _require_array(arrays, "brow_halfwidth", 2, (np.float32,), (2, 24))
    _require_array(arrays, "brow_normal_3d", 3, (np.float32,), (2, 24, 3))
    _require_array(arrays, "brow_color_rgb", 2, (np.float32,), (2, 3))

    # 4-view orthographic delighted lineless skin albedo (front, left, back, right)
    _require_array(arrays, "ortho_views_rgb", 4, (np.uint8,), (4, 512, 512, 3))
    _require_array(arrays, "ortho_views_alpha", 3, (np.uint8,), (4, 512, 512))
    _require_array(arrays, "ortho_bounds_uv", 2, (np.float32,), (4, 4))



