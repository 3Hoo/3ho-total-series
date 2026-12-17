"""Package strictly held-out zero-shot eval cases (amarillo-blender-chan CC0, rain-v4 CC-BY)
and Western style LoRA adaptation cases (ellie, rex, victoria, phil, jay, spring CC-BY)
from existing read-only paired-native-film-anime data into TotalHead canonical contracts.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.contracts import ARCHETYPE_TO_ID, PART_TO_ID, fit_canonical_box  # noqa: E402
from total_head.geometry import (  # noqa: E402
    compute_vertex_normals,
    encode_dinov2_images,
    load_dinov2,
    padded_quads_to_tris,
    resample_polyline,
)

SRC_CORPUS = (Path(__file__).resolve().parents[3] / "research/rig-graph-head/data/paired-native-film-anime")
OUT_DIR = ROOT / "data/eval"

# Mapping from paired-native-film-anime roles:
#   0=skin, 1=eye_L, 2=eye_R, 3=brow, 4=lash, 5=oral, 6=other
# to TotalHead PART_TO_ID:
#   0=skin, 1=eye_left, 2=eye_right, 3=brow_lash, 4=oral, 5=other
ROLE_MAP = np.array([0, 1, 2, 3, 3, 4, 5], dtype=np.uint8)

WESTERN_LORA_IDS = ("ellie-v1", "rex-v1", "victoria-v1", "phil-v1", "jay-v1", "spring-v1")
HELD_OUT_EVAL_IDS = ("amarillo-blender-chan", "rain-v4")


def quads_to_tris_with_parts(faces: np.ndarray, face_parts: np.ndarray):
    tris, tri_parts = [], []
    for f, p in zip(faces, face_parts):
        if f[3] < 0:
            tris.append([int(f[0]), int(f[1]), int(f[2])])
            tri_parts.append(int(p))
        else:
            tris.append([int(f[0]), int(f[1]), int(f[2])])
            tri_parts.append(int(p))
            tris.append([int(f[0]), int(f[2]), int(f[3])])
            tri_parts.append(int(p))
    return np.asarray(tris, dtype=np.int32), np.asarray(tri_parts, dtype=np.uint8)


def extract_landmarks_from_paired(verts_c: np.ndarray, tris: np.ndarray, face_parts: np.ndarray, deltas_c: np.ndarray) -> np.ndarray:
    """Derive 58 canonical facial landmarks from paired native target geometry + blink/jaw deltas."""
    lm = np.zeros((58, 3), dtype=np.float32)

    def arc(pts: np.ndarray, n: int, upper: bool) -> np.ndarray:
        if len(pts) < 3:
            return np.zeros((n, 3), dtype=np.float32)
        xs = np.linspace(pts[:, 0].min(), pts[:, 0].max(), n)
        step = (pts[:, 0].max() - pts[:, 0].min()) / max(n - 1, 1)
        out = []
        for xq in xs:
            near = pts[np.abs(pts[:, 0] - xq) <= max(step * 1.15, 0.025)]
            if len(near) == 0:
                near = pts[np.argsort(np.abs(pts[:, 0] - xq))[:2]]
            out.append(near[int(np.argmax(near[:, 2]) if upper else np.argmin(near[:, 2]))])
        return np.asarray(out, dtype=np.float32)

    # Eyelid vertices from skin/lash moved by blink_l (0) & blink_r (1) or eye bounds
    el_v = np.unique(tris[face_parts == PART_TO_ID["eye_left"]].ravel())
    er_v = np.unique(tris[face_parts == PART_TO_ID["eye_right"]].ravel())
    bl_pts = verts_c[np.linalg.norm(deltas_c[0], axis=1) > 0.008]
    br_pts = verts_c[np.linalg.norm(deltas_c[1], axis=1) > 0.008]
    if len(bl_pts) < 8:
        bl_pts = verts_c[el_v]
    if len(br_pts) < 8:
        br_pts = verts_c[er_v]

    lm[0:9] = arc(bl_pts, 9, True)
    lm[9:18] = arc(verts_c[el_v] if len(el_v) >= 6 else bl_pts, 9, False)
    lm[18:27] = arc(br_pts, 9, True)[::-1]
    lm[27:36] = arc(verts_c[er_v] if len(er_v) >= 6 else br_pts, 9, False)[::-1]

    brow_v = np.unique(tris[face_parts == PART_TO_ID["brow_lash"]].ravel())
    eye_z = max(float(lm[0:9, 2].max()), float(lm[18:27, 2].max()), 0.0)
    bpts = verts_c[brow_v]
    bpts = bpts[bpts[:, 2] > eye_z + 0.01]
    bl = bpts[bpts[:, 0] > 0.03]
    br = bpts[bpts[:, 0] < -0.03]
    if len(bl) >= 3:
        lm[36:41] = resample_polyline(bl[np.argsort(bl[:, 0])], 5)
    if len(br) >= 3:
        lm[41:46] = resample_polyline(br[np.argsort(-br[:, 0])], 5)

    oral_v = np.unique(tris[face_parts == PART_TO_ID["oral"]].ravel())
    mpts = verts_c[oral_v] if len(oral_v) >= 12 else verts_c[np.linalg.norm(deltas_c[2], axis=1) > 0.005]
    if len(mpts) >= 12:
        front = mpts[np.argsort(mpts[:, 1])[: min(24, len(mpts))]]
        c_xz = front[:, [0, 2]].mean(axis=0)
        ang = np.arctan2(front[:, 2] - c_xz[1], front[:, 0] - c_xz[0])
        ordered = front[np.argsort(ang)]
        lm[46:58] = resample_polyline(np.vstack([ordered, ordered[:1]]), 13)[:12]
    return lm


def sample_surface(verts: np.ndarray, tris: np.ndarray, face_parts: np.ndarray, n_pts: int, rng: np.random.Generator):
    v0, v1, v2 = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    areas = 0.5 * np.linalg.norm(np.cross(v1 - v0, v2 - v0), axis=1)
    probs = np.where(areas > 1e-10, areas, 0.0)
    probs /= probs.sum()
    idx = rng.choice(len(tris), size=n_pts, replace=True, p=probs)
    r1 = np.sqrt(rng.random(n_pts, dtype=np.float32))
    r2 = rng.random(n_pts, dtype=np.float32)
    b0, b1, b2 = 1.0 - r1, r1 * (1.0 - r2), r1 * r2
    pts = b0[:, None] * v0[idx] + b1[:, None] * v1[idx] + b2[:, None] * v2[idx]
    vn = compute_vertex_normals(verts, tris)
    nrms = b0[:, None] * vn[tris[idx, 0]] + b1[:, None] * vn[tris[idx, 1]] + b2[:, None] * vn[tris[idx, 2]]
    nrms /= np.linalg.norm(nrms, axis=1, keepdims=True).clip(min=1e-8)
    return pts.astype(np.float16), nrms.astype(np.float16), face_parts[idx].astype(np.uint8)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    samples_dir = OUT_DIR / "samples"
    tokens_dir = OUT_DIR / "tokens"
    samples_dir.mkdir(exist_ok=True)
    tokens_dir.mkdir(exist_ok=True)

    index_data = json.loads((SRC_CORPUS / "index.json").read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in index_data}
    rng = np.random.default_rng(4242)

    dinov2 = load_dinov2("cuda")
    records: List[Dict] = []

    for cid in WESTERN_LORA_IDS + HELD_OUT_EVAL_IDS:
        cdir = SRC_CORPUS / cid
        cmeta = json.loads((cdir / "case.json").read_text(encoding="utf-8"))
        t = dict(np.load(cdir / "target.npz", allow_pickle=False))
        ex_path = cdir / "target_extra.npz"
        ex = dict(np.load(ex_path, allow_pickle=False)) if ex_path.exists() else None

        verts = t["vertices"].astype(np.float32)
        faces = t["faces"].astype(np.int32)
        fp = ROLE_MAP[t["role"].astype(np.int64)]
        tris, tri_fp = quads_to_tris_with_parts(faces, fp)

        # Combine 4 base deltas (blink_l, blink_r, jaw_open, smile) + 6 extra if present
        d4 = t["delta"].astype(np.float32)
        m4 = t["mask"].astype(bool)
        deltas = np.zeros((10, len(verts), 3), dtype=np.float32)
        mask = np.zeros((10, len(verts)), dtype=bool)
        deltas[0], mask[0] = d4[:, 0], m4[:, 0]
        deltas[1], mask[1] = d4[:, 1], m4[:, 1]
        deltas[2], mask[2] = d4[:, 2], m4[:, 2]
        deltas[3], mask[3] = d4[:, 3], m4[:, 3]
        deltas[4], mask[4] = d4[:, 3], m4[:, 3]
        if ex is not None:
            ed = ex["delta"].astype(np.float32)  # (V, 6, 3): look_l, look_r, look_u, look_d, brow_up?
            em = ex["mask"].astype(bool)
            for j in range(min(5, ed.shape[1])):
                deltas[5 + j] = ed[:, j]
                mask[5 + j] = em[:, j]

        box = fit_canonical_box(verts, margin=1.06)
        verts_c = box.to_canonical(verts)
        deltas_c = deltas / np.float32(box.scale)
        landmarks = extract_landmarks_from_paired(verts_c, tris, tri_fp, deltas_c)
        surf_pts, surf_nrms, surf_parts = sample_surface(verts_c, tris, tri_fp, 4096, rng)

        archetype = "anime_sheet" if cid == "amarillo-blender-chan" else "stylized_globe"
        split = "lora_train" if cid in WESTERN_LORA_IDS else "held_out_test"

        # Collect front/left/right views
        view_files = []
        yaws = []
        for fname, yaw in [("view-front.png", 0.0), ("view-left.png", -35.0), ("view-right.png", 35.0)]:
            vp = cdir / fname
            if vp.exists():
                view_files.append(vp)
                yaws.append(yaw)

        patches, cls_tok = encode_dinov2_images(dinov2, view_files, batch_size=8)
        np.savez_compressed(
            tokens_dir / f"{cid}.npz",
            patches=patches,
            cls=cls_tok,
            yaws=np.asarray(yaws, dtype=np.float32),
        )
        np.savez_compressed(
            samples_dir / f"{cid}.npz",
            vertices=verts_c.astype(np.float32),
            faces=faces,
            tris=tris,
            face_parts=fp,
            deltas=deltas_c.astype(np.float16),
            mask=mask,
            surf_pts=surf_pts,
            surf_nrms=surf_nrms,
            surf_parts=surf_parts,
            landmarks=landmarks,
            box_center=box.center,
            box_scale=np.float32(box.scale),
            archetype_id=np.int64(ARCHETYPE_TO_ID[archetype]),
        )
        records.append(
            {
                "id": cid,
                "split": split,
                "archetype": archetype,
                "license": by_id.get(cid, {}).get("license", cmeta.get("license")),
                "views": [str(vf) for vf in view_files],
                "yaws": yaws,
                "npz": f"data/eval/samples/{cid}.npz",
                "tokens": f"data/eval/tokens/{cid}.npz",
            }
        )
        print(f"Packaged {cid} ({split}, {archetype}): V={len(verts_c)} views={len(view_files)}")

    (OUT_DIR / "manifest.json").write_text(json.dumps({"schema": 1, "samples": records}, indent=2), encoding="utf-8")
    del dinov2


if __name__ == "__main__":
    main()
