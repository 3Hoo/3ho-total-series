"""Geometry utilities for TotalHead: OBJ/mesh loading, quad/edge graph extraction, normals, and DINOv2 encoding."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import torch
from PIL import Image, ImageOps

from total_core.paths import resolve_refs_dir
from .contracts import PART_TO_ID, ict_to_blender

DINO_ROOT = Path(
    os.environ.get(
        "TOTALHEAD_DINO_ROOT",
        str(resolve_refs_dir() / "auto-retopo-engines/lato2-models/dinov2"),
    )
)
DINO_SHA256 = "36e4deffbaef061a2576705b0c36f93621e2ae20bf6274694821b0b492551b51"


def load_obj_mesh(path: Path) -> Tuple[np.ndarray, List[List[int]], List[str], np.ndarray]:
    """Load vertices, variable-length faces, per-face material names, and UV coords (per-vertex averaged if present)."""
    verts: List[List[float]] = []
    faces: List[List[int]] = []
    face_mats: List[str] = []
    uvs: List[List[float]] = []
    cur_mat = "default"
    vert_uv_sum: Dict[int, np.ndarray] = {}
    vert_uv_cnt: Dict[int, int] = {}

    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("v "):
            parts = line.split()
            verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
        elif line.startswith("vt "):
            parts = line.split()
            uvs.append([float(parts[1]), float(parts[2])])
        elif line.startswith("usemtl "):
            cur_mat = line.split(None, 1)[1].strip()
        elif line.startswith("f "):
            f_idx: List[int] = []
            for tok in line.split()[1:]:
                segs = tok.split("/")
                vi = int(segs[0]) - 1
                f_idx.append(vi)
                if len(segs) >= 2 and segs[1] and uvs:
                    ti = int(segs[1]) - 1
                    if 0 <= ti < len(uvs):
                        u = np.array(uvs[ti], dtype=np.float32)
                        vert_uv_sum[vi] = vert_uv_sum.get(vi, np.zeros(2, np.float32)) + u
                        vert_uv_cnt[vi] = vert_uv_cnt.get(vi, 0) + 1
            faces.append(f_idx)
            face_mats.append(cur_mat)

    v_arr = np.asarray(verts, dtype=np.float32)
    uv_arr = np.zeros((len(v_arr), 2), dtype=np.float32)
    for vi, s in vert_uv_sum.items():
        uv_arr[vi] = s / float(vert_uv_cnt[vi])
    return v_arr, faces, face_mats, uv_arr


def faces_to_padded_quads(faces: List[List[int]]) -> np.ndarray:
    """Convert list of tri/quad faces to (F, 4) int32 array (-1 padded on triangles)."""
    out = np.full((len(faces), 4), -1, dtype=np.int32)
    for i, f in enumerate(faces):
        k = min(len(f), 4)
        out[i, :k] = f[:k]
    return out


def padded_quads_to_tris(faces: np.ndarray) -> np.ndarray:
    """Triangulate (F, 4) -1-padded faces into (T, 3) int32."""
    tris: List[List[int]] = []
    for f in faces:
        if f[3] < 0:
            tris.append([int(f[0]), int(f[1]), int(f[2])])
        else:
            tris.append([int(f[0]), int(f[1]), int(f[2])])
            tris.append([int(f[0]), int(f[2]), int(f[3])])
    return np.asarray(tris, dtype=np.int32)


def extract_edges_from_faces(faces: np.ndarray) -> np.ndarray:
    """Extract unique undirected edges (E, 2) int64 from (F, 4) -1-padded faces."""
    edge_pairs: List[Tuple[int, int]] = []
    for f in faces:
        valid = [int(x) for x in f if x >= 0]
        k = len(valid)
        for i in range(k):
            a, b = valid[i], valid[(i + 1) % k]
            if a > b:
                a, b = b, a
            edge_pairs.append((a, b))
    if not edge_pairs:
        return np.zeros((0, 2), dtype=np.int64)
    arr = np.unique(np.asarray(edge_pairs, dtype=np.int64), axis=0)
    return arr


def compute_vertex_normals(verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Area-weighted vertex normals (V, 3) float32."""
    v0 = verts[tris[:, 0]]
    v1 = verts[tris[:, 1]]
    v2 = verts[tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    vn = np.zeros_like(verts, dtype=np.float32)
    np.add.at(vn, tris[:, 0], fn)
    np.add.at(vn, tris[:, 1], fn)
    np.add.at(vn, tris[:, 2], fn)
    norms = np.linalg.norm(vn, axis=1, keepdims=True).clip(min=1e-8)
    return (vn / norms).astype(np.float32)


def resample_polyline(pts: np.ndarray, n_out: int) -> np.ndarray:
    """Arc-length resample a 3D polyline (M, 3) to (n_out, 3)."""
    if len(pts) == n_out:
        return pts.astype(np.float32)
    segs = np.linalg.norm(pts[1:] - pts[:-1], axis=1)
    s = np.concatenate([[0.0], np.cumsum(segs)])
    total = float(s[-1])
    if total < 1e-8:
        return np.repeat(pts[:1], n_out, axis=0).astype(np.float32)
    t_query = np.linspace(0.0, total, n_out)
    out = np.empty((n_out, 3), dtype=np.float32)
    for d in range(3):
        out[:, d] = np.interp(t_query, s, pts[:, d])
    return out


def ict_material_to_part(mat_name: str) -> int:
    """Map ICT-FaceKit material name to TotalHead semantic part ID."""
    m = mat_name.lower()
    if "scleral" in m or "irisleft" in m or "scleraleft" in m:
        return PART_TO_ID["eye_left"]
    if "scleraright" in m or "irisright" in m:
        return PART_TO_ID["eye_right"]
    if "eyelash" in m:
        return PART_TO_ID["brow_lash"]
    if "gums" in m or "teeth" in m or "tongue" in m:
        return PART_TO_ID["oral"]
    if "lacrimal" in m or "eyeblend" in m or "eyeocclusion" in m:
        return PART_TO_ID["other"]
    return PART_TO_ID["skin"]


def extract_ict_landmarks(verts_blender: np.ndarray, lm_indices: List[int]) -> np.ndarray:
    """Extract (58, 3) canonical landmarks from ICT-FaceKit 68-landmark vertex indices."""
    lm = np.asarray(lm_indices, dtype=np.int64)
    # Anatomical left (+X): eye indices 42..47 (42=inner, 43,44=upper, 45=outer, 46,47=lower)
    ul_l = resample_polyline(verts_blender[lm[[42, 43, 44, 45]]], 9)
    ll_l = resample_polyline(verts_blender[lm[[42, 47, 46, 45]]], 9)
    # Anatomical right (-X): eye indices 36..41 (39=inner, 38,37=upper, 36=outer, 41,40=lower)
    ul_r = resample_polyline(verts_blender[lm[[39, 38, 37, 36]]], 9)
    ll_r = resample_polyline(verts_blender[lm[[39, 40, 41, 36]]], 9)
    # Brows medial -> lateral
    brow_l = verts_blender[lm[22:27]]
    brow_r = verts_blender[lm[21:16:-1]]
    # Mouth outer (12)
    mouth = verts_blender[lm[48:60]]
    return np.concatenate([ul_l, ll_l, ul_r, ll_r, brow_l, brow_r, mouth], axis=0).astype(np.float32)


def load_dinov2(device: str = "cuda"):
    """Load frozen local DINOv2 ViT-L/14 reg4 encoder."""
    import hashlib

    os.environ["XFORMERS_DISABLED"] = "1"
    src = DINO_ROOT / "facebookresearch_dinov2_main"
    weights = DINO_ROOT / "checkpoints/dinov2_vitl14_reg4_pretrain.pth"
    h = hashlib.sha256(weights.read_bytes()).hexdigest()
    if h != DINO_SHA256:
        raise ValueError(f"Unexpected DINOv2 weights sha256: {h}")
    net = torch.hub.load(str(src.resolve()), "dinov2_vitl14_reg", source="local", pretrained=False)
    net.load_state_dict(torch.load(weights, map_location="cpu", mmap=True, weights_only=True))
    return net.eval().to(device)


@torch.inference_mode()
def encode_dinov2_images(net, image_paths: List[Path], batch_size: int = 32) -> Tuple[np.ndarray, np.ndarray]:
    """Encode images into full 16x16=256 patch tokens (N, 256, 1024) fp16 and CLS tokens (N, 1024) fp16."""
    dev = next(net.parameters()).device
    mean = torch.tensor([0.485, 0.456, 0.406], device=dev)[None, :, None, None]
    std = torch.tensor([0.229, 0.224, 0.225], device=dev)[None, :, None, None]
    all_patches, all_cls = [], []
    for start in range(0, len(image_paths), batch_size):
        batch = []
        for p in image_paths[start : start + batch_size]:
            with Image.open(p) as im:
                im = ImageOps.pad(im.convert("RGB"), (224, 224), method=Image.Resampling.LANCZOS, color=(56, 62, 72))
                batch.append(np.asarray(im, dtype=np.float32) / 255.0)
        x = torch.from_numpy(np.stack(batch)).permute(0, 3, 1, 2).to(dev)
        x = (x - mean) / std
        feats = net.forward_features(x)
        all_patches.append(feats["x_norm_patchtokens"].cpu().half().numpy())
        all_cls.append(feats["x_norm_clstoken"].cpu().half().numpy())
    return np.concatenate(all_patches, axis=0), np.concatenate(all_cls, axis=0)
