"""Optional MIT SkinTokens hybrid weight transfer adapter for TotalBody (strictly masked & neck-locked)."""

from __future__ import annotations

import hashlib
import importlib
import inspect
from pathlib import Path
import sys
from typing import Any

import numpy as np

from total_body.contracts import UE5_HUMANOID_BONES_54, UE5_HUMANOID_PARENTS
from total_body.retopo_body import BodyRetopoResult
from total_core.paths import resolve_comfy_dir

DEFAULT_SKINTOKENS_DIR = resolve_comfy_dir() / "custom_nodes" / "ComfyUI-SkinTokens"


def _load_mit_voxel_skin(skintokens_dir: Path) -> tuple[Any, Path, str]:
    sk_resolved = Path(skintokens_dir).resolve()
    if not sk_resolved.is_dir():
        raise FileNotFoundError(f"ComfyUI-SkinTokens directory not found: {sk_resolved}")
    license_path = sk_resolved / "LICENSE"
    if not license_path.is_file():
        raise FileNotFoundError(f"Missing LICENSE file in SkinTokens directory: {license_path}")
    lic_text = license_path.read_text(encoding="utf-8", errors="ignore")
    if "MIT License" not in lic_text:
        raise ValueError(f"SkinTokens directory {sk_resolved} does not contain an MIT License")
    vg_resolved = (sk_resolved / "src" / "data" / "vertex_group.py").resolve()
    if not vg_resolved.is_file():
        raise FileNotFoundError(f"Missing SkinTokens vertex_group module: {vg_resolved}")

    # Evict any cached `src` / `src.*` modules originating outside the validated SkinTokens tree.
    for mod_name in [k for k in list(sys.modules.keys()) if k == "src" or k.startswith("src.")]:
        mod_obj = sys.modules.get(mod_name)
        mod_file = getattr(mod_obj, "__file__", None)
        mod_paths = list(getattr(mod_obj, "__path__", []) or [])
        inside = False
        try:
            if mod_file and Path(mod_file).resolve().is_relative_to(sk_resolved):
                inside = True
            elif mod_paths and all(Path(p).resolve().is_relative_to(sk_resolved) for p in mod_paths):
                inside = True
        except Exception:
            inside = False
        if not inside:
            sys.modules.pop(mod_name, None)

    sk_str = str(sk_resolved)
    added = False
    if sk_str not in sys.path:
        sys.path.insert(0, sk_str)
        added = True
    try:
        mod = importlib.import_module("src.data.vertex_group")
        mod_file = getattr(mod, "__file__", None)
        if not mod_file or Path(mod_file).resolve() != vg_resolved:
            raise ImportError(
                f"Resolved src.data.vertex_group ({mod_file!r}) does not match validated {vg_resolved}"
            )
        fn = getattr(mod, "voxel_skin", None)
        if fn is None:
            raise ImportError(f"voxel_skin not found in {vg_resolved}")
        fn_file = inspect.getsourcefile(fn)
        if not fn_file or Path(fn_file).resolve() != vg_resolved:
            raise ImportError(f"voxel_skin source ({fn_file!r}) does not match validated {vg_resolved}")
        vg_sha = hashlib.sha256(vg_resolved.read_bytes()).hexdigest()
        return fn, vg_resolved, vg_sha
    finally:
        if added and sk_str in sys.path:
            sys.path.remove(sk_str)


def _normalize_prune_top4(
    w: np.ndarray,
    neck_socket_ids: np.ndarray,
    bone_idx: dict[str, int],
    *,
    min_weight: float = 1.05e-3,
) -> np.ndarray:
    """Enforces UE5 constraints: weightless root, top-4 influences, post-normalized >= 1e-3, neck_01 = 1.0."""
    out = np.asarray(w, dtype=np.float64).copy()
    out[:, bone_idx["root"]] = 0.0
    out[:, bone_idx["neck_02"]] = 0.0
    out[:, bone_idx["head"]] = 0.0
    for i in range(len(out)):
        row = out[i]
        row[row < 0.0] = 0.0
        if np.count_nonzero(row) > 4:
            keep = np.argpartition(row, -4)[-4:]
            mask = np.zeros_like(row, dtype=bool)
            mask[keep] = True
            row[~mask] = 0.0
        s = float(row.sum())
        if s > 1.0e-12:
            row /= s
            # Prune AFTER normalizing and re-normalize so no positive weight ever drops below 1e-3 in GLB.
            row[row < min_weight] = 0.0
            s2 = float(row.sum())
            if s2 > 1.0e-12:
                row /= s2
            else:
                row[:] = 0.0
                row[bone_idx["pelvis"]] = 1.0
        else:
            row[:] = 0.0
            row[bone_idx["pelvis"]] = 1.0

    out[neck_socket_ids, :] = 0.0
    out[neck_socket_ids, bone_idx["neck_01"]] = 1.0
    return out


def compute_skintokens_hybrid_weights(
    retopo: BodyRetopoResult,
    base_weights: np.ndarray,
    *,
    skintokens_dir: Path = DEFAULT_SKINTOKENS_DIR,
    grid_res: int = 48,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Executes MIT SkinTokens `voxel_skin` over torso/limbs while locking digits & `neck_01 = 1.0`."""
    voxel_skin_fn, vg_resolved, vg_sha = _load_mit_voxel_skin(skintokens_dir)

    w_base = np.asarray(base_weights, dtype=np.float64).copy()
    v = retopo.v
    f = retopo.f
    n_v = len(v)
    bone_idx = {b: i for i, b in enumerate(UE5_HUMANOID_BONES_54)}

    heads = retopo.landmarks.bone_heads
    tails = retopo.landmarks.bone_tails
    joints_world = np.array([heads[b] for b in UE5_HUMANOID_BONES_54], dtype=np.float64)
    parents = np.array(
        [-1 if UE5_HUMANOID_PARENTS[b] is None else bone_idx[UE5_HUMANOID_PARENTS[b]] for b in UE5_HUMANOID_BONES_54],
        dtype=np.int32,
    )

    vmin = v.min(axis=0)
    vmax = v.max(axis=0)
    center = 0.5 * (vmin + vmax)
    scale = max(float(np.max(vmax - vmin)) * 0.5, 1.0e-6)
    norm_v = (v - center[None, :]) / scale
    norm_j = (joints_world - center[None, :]) / scale
    tris = np.vstack([f[:, [0, 1, 2]], f[:, [0, 2, 3]]]).astype(np.int32)

    # Build occupied voxel centers from mesh vertices + bone segment samples for SkinTokens voxel_skin.
    bone_pts = [norm_v]
    for b in UE5_HUMANOID_BONES_54:
        if b == "root":
            continue
        p0 = (heads[b] - center) / scale
        p1 = (tails[b] - center) / scale
        ts = np.linspace(0.0, 1.0, 8)[:, None]
        bone_pts.append((1.0 - ts) * p0[None, :] + ts * p1[None, :])
    sample_pts = np.vstack(bone_pts)
    cell_size = 2.0 / float(grid_res)
    ijk = np.floor((sample_pts + 1.0) / cell_size).astype(np.int32)
    ijk = np.unique(np.clip(ijk, 0, grid_res - 1), axis=0)
    grid_coords = -1.0 + (ijk.astype(np.float64) + 0.5) * cell_size

    vs_raw = voxel_skin_fn(
        grid=int(grid_res),
        grid_coords=grid_coords,
        joints=norm_j,
        vertices=norm_v,
        faces=tris,
        alpha=0.5,
        mode="exp",
        parents=parents,
    )
    vs_raw = np.nan_to_num(np.asarray(vs_raw, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    if vs_raw.shape != w_base.shape:
        raise RuntimeError(f"SkinTokens voxel_skin shape mismatch: {vs_raw.shape} vs {w_base.shape}")

    digit_faces = np.isin(retopo.part_labels, (2, 4, 6, 8))
    digit_verts = np.zeros(n_v, dtype=bool)
    digit_verts[f[digit_faces].ravel()] = True
    neck_mask = np.zeros(n_v, dtype=bool)
    neck_mask[retopo.neck_socket_ids] = True
    free = ~(digit_verts | neck_mask)

    # Mask SkinTokens voxel weights strictly onto bones already permitted on each vertex's neighborhood
    # so voxel diffusion enriches smooth trunk/limb falloffs without leaking across limbs or digits.
    allowed_mask = w_base > 0.0
    vs_masked = vs_raw * allowed_mask
    rs = vs_masked.sum(axis=1, keepdims=True)
    valid_vs = free & (rs[:, 0] > 1.0e-9)
    vs_norm = np.zeros_like(w_base)
    vs_norm[valid_vs] = vs_masked[valid_vs] / rs[valid_vs]

    w = w_base.copy()
    w[valid_vs] = 0.55 * w_base[valid_vs] + 0.45 * vs_norm[valid_vs]
    w = _normalize_prune_top4(w, retopo.neck_socket_ids, bone_idx)

    max_delta = float(np.max(np.abs(w - w_base)))
    return w, {
        "backend": "skintokens_hybrid",
        "skintokens_mit_verified": True,
        "voxel_skin_executed": True,
        "voxel_grid_res": int(grid_res),
        "voxel_count": int(len(grid_coords)),
        "max_weight_delta_vs_base": round(max_delta, 5),
        "skintokens_dir": str(Path(skintokens_dir).resolve()),
        "voxel_skin_module_path": str(vg_resolved),
        "voxel_skin_sha256": vg_sha,
        "digit_bleed_protected": True,
        "neck_01_pinned": True,
    }
