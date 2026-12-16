"""Build TotalHead-AR v2 multi-style separated-part Quad Head Corpus (`data/ar_corpus_v2/`).

Improvements over v1 (`ar_corpus`):
  1. 0-hole centerline half-head extraction via Blender `bmesh.ops.bisect_plane(X=0)` on Skin/Brow/Oral.
  2. Dual symmetry modes: `<SYM_HALF>` (mirrored X>=0 half) AND `<SYM_FULL>` (full head + asymmetric facial warps).
  3. Target quad count conditioning: `<QUAD_LOW|MID|HIGH>` + continuous `full_quads` + multi-LOD pairs sharing identical high-res point clouds.
  4. Fixed held-out highpoly (`amarillo`, `rain`, `snow`) via inward `SOLIDIFY` before `REMESH(VOXEL)` so Skin never vanishes.
  5. Integrates 24 verified CC-BY rigged heads (anime, Mobian, furry, game), Blender Studio + Sprite, VIPE 159, Akane, Vitruvian, HumanBase (7 eye-separated), MPFB2, ICT-FaceKit Clean LOD, and 2 eye-separated standalone Objaverse heads, while preserving `uv_seam_edges` for Phase 2 UV Edge-GNN.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.ar.symmetry import mirror_half_to_full  # noqa: E402
from total_head.ar.tokenizer import QuadStripTokenizer  # noqa: E402
from total_head.contracts import fit_canonical_box, ict_to_blender  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
CHAR_TOPO_RAW = (Path(__file__).resolve().parents[3] / "research/character-topo/data/raw")
FACE_HEAD_RAW = (Path(__file__).resolve().parents[3] / "research/face-head/data/raw")
RIG_GRAPH_RAW = (Path(__file__).resolve().parents[3] / "research/rig-graph-head/data/raw")
MPFB_DIR = ROOT / "data/raw/mpfb2/src/mpfb/data"
OUT_DIR = ROOT / "data/ar_corpus_v2"

UNSEEN_RIGGED_SPLITS = {
    "bf4635e8d3c74fc9bd5061a69a954d1a": "val",   # Kite HxH (anime_rig)
    "832512f4ec8f4dd5b6f92f73b9bcaf27": "val",   # Nazo (mobian_rig)
    "2d0973f9e6514c0d93ec2230d4807dd2": "test",  # Dragon (furry_rig)
}


def sample_surface_points_np(
    verts: np.ndarray,
    faces: np.ndarray,
    n_pts: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """Uniform area-weighted surface sampling -> (n_pts, 6) [xyz, unit_normal] float32."""
    tris = []
    for f in faces:
        if f[3] < 0:
            tris.append([int(f[0]), int(f[1]), int(f[2])])
        else:
            tris.append([int(f[0]), int(f[1]), int(f[2])])
            tris.append([int(f[0]), int(f[2]), int(f[3])])
    if not tris:
        return np.zeros((n_pts, 6), dtype=np.float32)
    tri_arr = np.asarray(tris, dtype=np.int32)
    v0 = verts[tri_arr[:, 0]]
    v1 = verts[tri_arr[:, 1]]
    v2 = verts[tri_arr[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    norms = np.linalg.norm(fn, axis=1, keepdims=True)
    areas = 0.5 * norms[:, 0]
    total = float(areas.sum())
    if total < 1e-10:
        return np.zeros((n_pts, 6), dtype=np.float32)
    probs = areas / total
    idx = rng.choice(len(tri_arr), size=n_pts, replace=True, p=probs)
    r1 = np.sqrt(rng.random((n_pts, 1), dtype=np.float32))
    r2 = rng.random((n_pts, 1), dtype=np.float32)
    pts = (1.0 - r1) * v0[idx] + (r1 * (1.0 - r2)) * v1[idx] + (r1 * r2) * v2[idx]
    unit_n = fn[idx] / np.maximum(norms[idx], 1e-8)
    return np.concatenate([pts, unit_n], axis=1).astype(np.float32)


def _smoothstep(x: np.ndarray) -> np.ndarray:
    t = np.clip(x, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def symmetric_anatomical_warp(
    verts: np.ndarray,
    face_parts: np.ndarray,
    faces: np.ndarray,
    rng: np.random.Generator,
    strength: float = 1.0,
    is_half: bool = False,
) -> np.ndarray:
    """Smooth symmetric 3D warp preserving centerline seam X=0 identically."""
    p = verts.copy().astype(np.float32)
    seam_x0 = np.abs(p[:, 0]) < 1e-4 if is_half else None

    s = float(strength)
    sx = float(1.0 + s * rng.uniform(-0.14, 0.14))
    sy = float(1.0 + s * rng.uniform(-0.10, 0.10))
    sz = float(1.0 + s * rng.uniform(-0.10, 0.12))

    jaw_taper = float(s * rng.uniform(-0.20, 0.18))
    chin_dz = float(s * rng.uniform(-0.08, 0.08))
    chin_dy = float(s * rng.uniform(-0.06, 0.06))
    cheek_dx = float(s * rng.uniform(-0.14, 0.14))
    nose_dy = float(s * rng.uniform(-0.08, 0.08))
    nose_dz = float(s * rng.uniform(-0.04, 0.04))

    v_eye_l = set()
    for f, fp in zip(faces, face_parts):
        if int(fp) == 1:
            v_eye_l.update(int(x) for x in f if x >= 0)
    if v_eye_l:
        el_c = verts[sorted(v_eye_l)].mean(axis=0)
        eye_scale = float(1.0 + s * rng.uniform(-0.14, 0.16))
        eye_dx = float(s * rng.uniform(-0.04, 0.04))
        eye_dz = float(s * rng.uniform(-0.05, 0.05))
        signs = ((+1.0, np.array([abs(el_c[0]), el_c[1], el_c[2]], np.float32)),)
        if not is_half:
            signs = signs + ((-1.0, np.array([-abs(el_c[0]), el_c[1], el_c[2]], np.float32)),)
        for sign, c in signs:
            rel = p - c[None, :]
            r = np.linalg.norm(rel, axis=1)
            w = np.exp(-(r * r) / (2.0 * 0.20 * 0.20)) * _smoothstep((sign * p[:, 0] - 0.04) / 0.10)
            target = c[None, :] + rel * eye_scale + np.array([sign * eye_dx, 0.0, eye_dz], np.float32)[None, :]
            p = p + w[:, None] * (target - p)

    w_jaw = _smoothstep((-0.25 - p[:, 2]) / 0.45) * _smoothstep((-0.05 - p[:, 1]) / 0.40)
    p[:, 0] *= 1.0 + jaw_taper * w_jaw
    w_chin = np.exp(-((p[:, 0] / 0.26) ** 2 + ((p[:, 2] + 0.62) / 0.18) ** 2)) * _smoothstep((-0.15 - p[:, 1]) / 0.30)
    p[:, 2] += chin_dz * w_chin
    p[:, 1] += chin_dy * w_chin

    w_cheek = np.exp(-(((p[:, 2] + 0.22) / 0.20) ** 2)) * _smoothstep((np.abs(p[:, 0]) - 0.18) / 0.22)
    p[:, 0] *= 1.0 + cheek_dx * w_cheek

    w_nose = np.exp(-((p[:, 0] / 0.13) ** 2 + ((p[:, 1] + 0.55) / 0.18) ** 2 + ((p[:, 2] + 0.25) / 0.16) ** 2))
    p[:, 1] += nose_dy * w_nose
    p[:, 2] += nose_dz * w_nose

    p[:, 0] *= sx
    p[:, 1] *= sy
    p[:, 2] *= sz

    if is_half:
        assert seam_x0 is not None
        p[seam_x0, 0] = 0.0
        p[:, 0] = np.maximum(p[:, 0], 0.0)
        # Canonicalize mirrored bounding box cleanly while preserving X=0 seam!
        full_min_x = -float(p[:, 0].max())
        full_max_x = float(p[:, 0].max())
        lo = np.array([full_min_x, float(p[:, 1].min()), float(p[:, 2].min())], dtype=np.float32)
        hi = np.array([full_max_x, float(p[:, 1].max()), float(p[:, 2].max())], dtype=np.float32)
        cx = 0.0
        cy = 0.5 * (lo[1] + hi[1])
        cz = 0.5 * (lo[2] + hi[2])
        scale = max(float(np.max(hi - lo) * 0.5 * 1.05), 1e-6)
        p[:, 0] = (p[:, 0] - cx) / scale
        p[:, 1] = (p[:, 1] - cy) / scale
        p[:, 2] = (p[:, 2] - cz) / scale
        p[seam_x0, 0] = 0.0
        return p.astype(np.float32)

    box = fit_canonical_box(p, margin=1.05)
    return box.to_canonical(p)


def asymmetric_anatomical_warp(
    verts: np.ndarray,
    face_parts: np.ndarray,
    faces: np.ndarray,
    rng: np.random.Generator,
    strength: float = 1.0,
) -> np.ndarray:
    """Apply smooth full-head identity warp + localized left/right asymmetry (brow notch/raise, smirk, cheek/ear)."""
    p = symmetric_anatomical_warp(verts, face_parts, faces, rng, strength=0.75 * strength, is_half=False)
    side = 1.0 if float(rng.random()) < 0.5 else -1.0

    # 1. Single-side brow raise / damaged-brow notch indentation
    brow_c = np.array([side * 0.24, -0.52, 0.22], dtype=np.float32)
    r_brow = np.linalg.norm(p - brow_c[None, :], axis=1)
    w_brow = np.exp(-(r_brow * r_brow) / (2.0 * 0.14 * 0.14))
    brow_dz = float(strength * rng.uniform(-0.07, 0.08))
    notch_dy = float(strength * rng.uniform(0.0, 0.045))
    p[:, 2] += brow_dz * w_brow
    # Slight scar/notch indentation near outer brow arch
    r_notch = np.linalg.norm(p - np.array([side * 0.28, -0.52, 0.20], dtype=np.float32)[None, :], axis=1)
    w_notch = np.exp(-(r_notch * r_notch) / (2.0 * 0.055 * 0.055))
    is_skin = np.zeros(len(p), dtype=bool)
    for f, fp in zip(faces, face_parts):
        if int(fp) == 0:
            for vi in f:
                if vi >= 0:
                    is_skin[int(vi)] = True
    p[is_skin, 1] += notch_dy * w_notch[is_skin]

    # 2. Asymmetric smirk / mouth-corner lift & lateral shift
    smirk_side = -side if float(rng.random()) < 0.5 else side
    mouth_c = np.array([smirk_side * 0.16, -0.52, -0.34], dtype=np.float32)
    r_mouth = np.linalg.norm(p - mouth_c[None, :], axis=1)
    w_mouth = np.exp(-(r_mouth * r_mouth) / (2.0 * 0.13 * 0.13))
    p[:, 2] += float(strength * rng.uniform(-0.04, 0.07)) * w_mouth
    p[:, 0] += float(smirk_side * strength * rng.uniform(0.0, 0.04)) * w_mouth

    # 3. Single-side cheek / ear asymmetry
    cheek_c = np.array([side * 0.42, -0.25, -0.08], dtype=np.float32)
    r_cheek = np.linalg.norm(p - cheek_c[None, :], axis=1)
    w_cheek = np.exp(-(r_cheek * r_cheek) / (2.0 * 0.22 * 0.22))
    p[:, 0] += float(side * strength * rng.uniform(-0.05, 0.06)) * w_cheek
    p[:, 2] += float(strength * rng.uniform(-0.04, 0.04)) * w_cheek

    box = fit_canonical_box(p, margin=1.05)
    return box.to_canonical(p)


def prepare_mpfb2_base(out_path: Path) -> Dict[str, np.ndarray]:
    """Reuse or build MPFB2 CC0 head+neck UNSUBDIV cage + morph basis."""
    old_cache = ROOT / "data/ar_corpus/meshes/mpfb2_lod_basis.npz"
    if out_path.exists():
        return dict(np.load(out_path, allow_pickle=False))
    if old_cache.exists():
        out_path.parent.mkdir(parents=True, exist_ok=True)
        d = dict(np.load(old_cache, allow_pickle=False))
        np.savez_compressed(out_path, **d)
        return d
    from tools.build_ar_quad_corpus import prepare_mpfb2_base as _prep_v1
    return _prep_v1(out_path)


def extract_and_lod_all_bases(cache_dir: Path, force: bool = False) -> List[Dict]:
    """Single Blender pass to collect ALL unique legal topologies, produce 0-hole bisected halves,
    LOD-mid/low variants fitting <= 8192 tokens, and SOLIDIFY+VOXEL held-out highpoly inputs."""
    meta_json = cache_dir / "v2_bases_index.json"
    if meta_json.exists() and not force:
        return json.loads(meta_json.read_text(encoding="utf-8"))

    cache_dir.mkdir(parents=True, exist_ok=True)
    rigged_m = json.loads((ROOT / "data/raw/objaverse_rigged/curated_rigged_manifest.json").read_text(encoding="utf-8"))
    standalone_m = json.loads((ROOT / "data/raw/objaverse_cc/curated_manifest.json").read_text(encoding="utf-8"))
    vipe_m = json.loads((ROOT / "data/vipe/manifest.json").read_text(encoding="utf-8"))
    vipe_splits = {s["id"]: s["split"] for s in vipe_m["samples"]}

    standalone_eye_uids = {"6301b1b61226428db841b0efa822c7d5", "0173275666cc4ee3a274276bf3ac33c5"}
    standalone_items = [x for x in standalone_m["accepted"] if x["uid"] in standalone_eye_uids]

    cfg = {
        "out_dir": str(cache_dir.resolve()),
        "human_base": str(CHAR_TOPO_RAW / "human-base-meshes-v1.4.1/human_base_meshes_bundle.blend"),
        "blender_studio": [
            ("ellie", str(RIG_GRAPH_RAW / "native-head-sources/ellie-v1/ellie-v1.blend"), "GEO-ellie_head"),
            ("jay", str(RIG_GRAPH_RAW / "native-head-sources/jay-v1/jay-v1.blend"), "GEO-jay_head"),
            ("phil", str(RIG_GRAPH_RAW / "native-head-sources/phil-v1/phil-v1.blend"), "GEO-phil_head"),
            ("rex", str(RIG_GRAPH_RAW / "native-head-sources/rex-v1/rex-v1.blend"), "GEO-rex_head"),
            ("spring", str(RIG_GRAPH_RAW / "native-head-sources/spring-v1/spring.blend"), "GEO-spring_head"),
            ("victoria", str(RIG_GRAPH_RAW / "native-head-sources/victoria-v1/victoria-v1.blend"), "GEO-victoria_body_upper"),
        ],
        "held_out": [
            ("amarillo", str(RIG_GRAPH_RAW / "native-head-sources/amarillo-blender-chan/blender-chan-free.blend"), "heldout_cc0"),
            ("rain", str(RIG_GRAPH_RAW / "native-head-sources/rain-v4/rain-v4.blend"), "heldout_ccby"),
            ("snow", str(CHAR_TOPO_RAW / "snow-v2/snow_v02.blend"), "heldout_ccby"),
        ],
        "studio_sprite": str((ROOT / "data/raw/extra_cc/curated/studio_sprite.npz").resolve()),
        "ict_clean": str((ROOT / "data/raw/extra_cc/curated/ict_lod_clean.npz").resolve()),
        "akane_npz": str((ROOT / "data/archetypes/anime_akane.npz").resolve()),
        "vitruvian": str(FACE_HEAD_RAW / "vitruvian/native-char.blend"),
        "mpfb_npz": str((cache_dir / "mpfb2_lod_basis.npz").resolve()),
        "vipe_extract_dir": str((ROOT / "data/vipe/raw_extract").resolve()),
        "vipe_splits": vipe_splits,
        "rigged_items": rigged_m["accepted"],
        "standalone_items": standalone_items,
    }

    tmp = Path(tempfile.mkdtemp(prefix="ar_v2_extract_"))
    cfg_p = tmp / "cfg.json"
    cfg_p.write_text(json.dumps(cfg), encoding="utf-8")

    bscript = f"""
import bpy, bmesh, json, math
import numpy as np
from pathlib import Path

cfg = json.loads(open({str(cfg_p)!r}, "r", encoding="utf-8").read())
out_dir = Path(cfg["out_dir"])
results = []

def _is_widget_or_helper(name):
    nm = name.lower()
    return (
        nm.startswith("wgt-")
        or nm.startswith("cs_")
        or "helper" in nm
        or "groom" in nm
        or "viewport" in nm
        or "cornea" in nm
        or "highlight" in nm
        or "eye_dot" in nm
    )

def _rejoin_quads(mesh):
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
    bmesh.ops.join_triangles(
        bm, faces=bm.faces[:],
        cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False, cmp_materials=False,
        angle_face_threshold=1.05, angle_shape_threshold=1.05,
    )
    bm.to_mesh(mesh)
    bm.free()

def _decimate_obj_to_limit(obj, max_faces, max_iters=3):
    for _ in range(max_iters):
        if len(obj.data.polygons) <= max_faces:
            break
        bpy.context.view_layer.objects.active = obj
        mod = obj.modifiers.new("Dec", "DECIMATE")
        mod.decimate_type = "UNSUBDIV"
        mod.iterations = 2
        bpy.ops.object.modifier_apply(modifier="Dec")
        _rejoin_quads(obj.data)
        if len(obj.data.polygons) <= 12:
            break

def _arrays_to_part_objs(verts, faces, fparts, extra_decimate=False, skin_max=2200, eye_max=180, other_max=240):
    objs = []
    for pid in (0, 1, 2, 3, 4):
        pm = (fparts == pid)
        if not pm.any():
            continue
        sub_f = faces[pm]
        used = np.unique(sub_f[sub_f >= 0])
        rm = {{int(ov): i for i, ov in enumerate(used)}}
        polys = [[rm[int(x)] for x in row if x >= 0] for row in sub_f]
        me = bpy.data.meshes.new(f"p_{{pid}}")
        me.from_pydata(verts[used].tolist(), [], polys)
        _rejoin_quads(me)
        o = bpy.data.objects.new(f"p_{{pid}}", me)
        bpy.context.scene.collection.objects.link(o)
        if extra_decimate:
            lim = skin_max if pid == 0 else (eye_max if pid in (1, 2) else other_max)
            _decimate_obj_to_limit(o, lim, max_iters=3)
        objs.append((o, pid))
    return objs

def _canon_from_arrays(verts, faces, fparts):
    lo, hi = verts.min(0), verts.max(0)
    center = (lo + hi) * 0.5
    scale = max(float(np.max(hi - lo) * 0.5 * 1.05), 1e-6)
    v_c = ((verts - center[None, :]) / scale).astype(np.float32)
    return v_c, faces.astype(np.int32), fparts.astype(np.uint8)

def _collect_arrays_from_objs(objs):
    comb_v, comb_f, comb_p = [], [], []
    for o, pid in objs:
        me = o.data
        base_off = len(comb_v)
        for v in me.vertices:
            comb_v.append([float(v.co.x), float(v.co.y), float(v.co.z)])
        for p in me.polygons:
            vs = [base_off + int(vi) for vi in p.vertices]
            cur_pid = pid
            if pid == -1:
                cx = sum(comb_v[vi][0] for vi in vs) / len(vs)
                cur_pid = 1 if cx >= 0 else 2
            if len(vs) == 3:
                comb_f.append([vs[0], vs[1], vs[2], -1]); comb_p.append(cur_pid)
            elif len(vs) == 4:
                comb_f.append(vs); comb_p.append(cur_pid)
            else:
                for ti in range(1, len(vs) - 1):
                    comb_f.append([vs[0], vs[ti], vs[ti+1], -1]); comb_p.append(cur_pid)
    return np.asarray(comb_v, dtype=np.float32), np.asarray(comb_f, dtype=np.int32), np.asarray(comb_p, dtype=np.uint8)

def _free_objs(objs):
    for o, _ in objs:
        me = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.meshes.remove(me)

def _bisect_half_canon(v_canon, faces, fparts, seam_tol=0.004):
    \"\"\"Extract exact 0-hole left half-head (X >= 0) using Blender bmesh.ops.bisect_plane(X=0).\"\"\"
    hv_list, hf_list, hp_list = [], [], []
    for pid in (0, 1, 3, 4):
        pm = (fparts == pid)
        if not pm.any():
            continue
        sub_f = faces[pm]
        used = np.unique(sub_f[sub_f >= 0])
        rm = {{int(ov): i for i, ov in enumerate(used)}}
        polys = [[rm[int(x)] for x in row if x >= 0] for row in sub_f]
        me = bpy.data.meshes.new(f"b_{{pid}}")
        me.from_pydata(v_canon[used].tolist(), [], polys)
        bm = bmesh.new()
        bm.from_mesh(me)
        if pid in (0, 3, 4):
            for v in bm.verts:
                if abs(v.co.x) <= seam_tol:
                    v.co.x = 0.0
            geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
            bmesh.ops.bisect_plane(
                bm, geom=geom,
                plane_co=(0.0, 0.0, 0.0), plane_no=(1.0, 0.0, 0.0),
                clear_inner=True, clear_outer=False, dist=1e-4,
            )
            del_f = [f for f in bm.faces if f.calc_center_median().x < -1e-4]
            if del_f:
                bmesh.ops.delete(bm, geom=del_f, context="FACES")
            for v in bm.verts:
                if abs(v.co.x) <= seam_tol or v.co.x < 0.0:
                    v.co.x = 0.0
            bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
            bmesh.ops.join_triangles(
                bm, faces=bm.faces[:],
                cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False, cmp_materials=False,
                angle_face_threshold=1.05, angle_shape_threshold=1.05,
            )
        else:
            # Eye_L: keep strictly X >= -0.01
            del_f = [f for f in bm.faces if f.calc_center_median().x < -0.01]
            if del_f:
                bmesh.ops.delete(bm, geom=del_f, context="FACES")

        bm.verts.index_update()
        # Filter unused verts cleanly
        kept_verts = sorted({{v.index for f in bm.faces for v in f.verts}})
        vmap = {{oi: ni for ni, oi in enumerate(kept_verts)}}
        v_by_idx = {{v.index: v for v in bm.verts}}
        base_off = len(hv_list)
        for oi in kept_verts:
            co = v_by_idx[oi].co
            hv_list.append([max(float(co.x), 0.0), float(co.y), float(co.z)])
        for f in bm.faces:
            vs = [base_off + vmap[v.index] for v in f.verts]
            if len(vs) == 3:
                hf_list.append([vs[0], vs[1], vs[2], -1]); hp_list.append(pid)
            elif len(vs) == 4:
                hf_list.append(vs); hp_list.append(pid)
            else:
                for ti in range(1, len(vs) - 1):
                    hf_list.append([vs[0], vs[ti], vs[ti+1], -1]); hp_list.append(pid)
        bm.free()
        bpy.data.meshes.remove(me)

    if not hf_list:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 4), dtype=np.int32), np.zeros((0,), dtype=np.uint8)
    return np.asarray(hv_list, dtype=np.float32), np.asarray(hf_list, dtype=np.int32), np.asarray(hp_list, dtype=np.uint8)

def _build_lod_low(v_canon, faces, fparts):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs = _arrays_to_part_objs(v_canon, faces, fparts, extra_decimate=False)
    for o, pid in objs:
        if pid == 0 and len(o.data.polygons) >= 900:
            _decimate_obj_to_limit(o, 780, max_iters=2)
        elif pid in (1, 2) and len(o.data.polygons) >= 120:
            _decimate_obj_to_limit(o, 96, max_iters=2)
        elif pid in (3, 4) and len(o.data.polygons) >= 160:
            _decimate_obj_to_limit(o, 120, max_iters=2)
    lv, lf, lfp = _collect_arrays_from_objs(objs)
    _free_objs(objs)
    lv, lf, lfp = _canon_from_arrays(lv, lf, lfp)
    lhv, lhf, lhp = _bisect_half_canon(lv, lf, lfp)
    return lv, lf, lfp, lhv, lhf, lhp

def _process_and_save_base(bid, family, lic, split, v_raw, f_raw, fp_raw, extra_arrays=None, max_half_faces=1800, max_full_faces=1900):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    v_c, f_c, fp_c = _canon_from_arrays(v_raw, f_raw, fp_raw)
    hv, hf, hp = _bisect_half_canon(v_c, f_c, fp_c)
    # If base half exceeds budget (e.g. dense rigged Eyes/Oral), run per-part UNSUBDIV LOD cleanly!
    if len(hf) > max_half_faces or (f_c[:, 3] >= 0).sum() < 0.72 * len(f_c):
        objs = _arrays_to_part_objs(v_c, f_c, fp_c, extra_decimate=True, skin_max=2200, eye_max=160, other_max=220)
        v_c, f_c, fp_c = _collect_arrays_from_objs(objs)
        _free_objs(objs)
        v_c, f_c, fp_c = _canon_from_arrays(v_c, f_c, fp_c)
        hv, hf, hp = _bisect_half_canon(v_c, f_c, fp_c)
        # Drop stale uv_seam_edges if topology changed
        if extra_arrays and "uv_seam_edges" in extra_arrays:
            extra_arrays = {{k: val for k, val in extra_arrays.items() if k != "uv_seam_edges"}}

    # Build low-poly variant for multi-LOD + full-head <= 8192 training when dense!
    has_lod = len(f_c) >= 1350
    kw = dict(
        vertices=v_c, faces=f_c, face_parts=fp_c,
        half_verts=hv, half_faces=hf, half_parts=hp,
    )
    if has_lod or len(f_c) > max_full_faces:
        lv, lf, lfp, lhv, lhf, lhp = _build_lod_low(v_c, f_c, fp_c)
        kw.update(
            lod_vertices=lv, lod_faces=lf, lod_face_parts=lfp,
            lod_half_verts=lhv, lod_half_faces=lhf, lod_half_parts=lhp,
        )
    if extra_arrays:
        kw.update(extra_arrays)

    out_p = out_dir / f"{{bid}}.npz"
    np.savez_compressed(out_p, **kw)
    q_cnt = int((f_c[:, 3] >= 0).sum())
    hq_cnt = int((hf[:, 3] >= 0).sum())
    results.append({{
        "id": bid, "family": family, "license": lic, "split": split, "npz": str(out_p),
        "full_V": int(len(v_c)), "full_F": int(len(f_c)), "full_quads": q_cnt,
        "half_F": int(len(hf)), "half_quads": hq_cnt,
        "quad_ratio": round(q_cnt / max(len(f_c), 1), 4),
        "has_lod": bool("lod_faces" in kw),
        "has_uv_seams": bool("uv_seam_edges" in kw),
    }})

def extract_from_blender_objs(objs_with_parts, unsubdiv_max_half=780, max_eye_half=160):
    comb_v, comb_f, comb_p = [], [], []
    for obj, pid in objs_with_parts:
        me = obj.data
        mw = obj.matrix_world
        tme = bpy.data.meshes.new("tmp_m")
        verts_w = [list(mw @ v.co) for v in me.vertices]
        polys = [list(p.vertices) for p in me.polygons]
        tme.from_pydata(verts_w, [], polys)
        tobj = bpy.data.objects.new("tmp_o", tme)
        bpy.context.scene.collection.objects.link(tobj)
        _rejoin_quads(tme)
        lim = max_eye_half if pid in (1, 2, -1) else unsubdiv_max_half
        half_est = sum(1 for p in tme.polygons if sum(tme.vertices[vi].co.x for vi in p.vertices)/max(len(p.vertices),1) >= -1e-4)
        if half_est > lim:
            _decimate_obj_to_limit(tobj, lim * 2, max_iters=2)
        base_off = len(comb_v)
        for v in tme.vertices:
            comb_v.append([v.co.x, v.co.y, v.co.z])
        for p in tme.polygons:
            vs = [base_off + int(vi) for vi in p.vertices]
            cur_pid = pid
            if pid == -1:
                cx = sum(comb_v[vi][0] for vi in vs) / len(vs)
                cur_pid = 1 if cx >= 0 else 2
            if len(vs) == 3:
                comb_f.append([vs[0], vs[1], vs[2], -1]); comb_p.append(cur_pid)
            elif len(vs) == 4:
                comb_f.append(vs); comb_p.append(cur_pid)
            else:
                for ti in range(1, len(vs) - 1):
                    comb_f.append([vs[0], vs[ti], vs[ti+1], -1]); comb_p.append(cur_pid)
        bpy.data.objects.remove(tobj, do_unlink=True); bpy.data.meshes.remove(tme)
    return _canon_from_arrays(np.asarray(comb_v, dtype=np.float32), np.asarray(comb_f, dtype=np.int32), np.asarray(comb_p, dtype=np.uint8))

# 1. MPFB2 CC0 bisect half + morph mapping!
mpfb = dict(np.load(cfg["mpfb_npz"], allow_pickle=False))
_process_and_save_base("mpfb2_base", "mpfb2", "CC0-1.0", "train", mpfb["base_verts"].astype(np.float32), mpfb["faces"], mpfb["face_parts"])

# 2. Human Base Meshes v1.4.1 (7 eye-separated topologies, excluding eyeless generic)
bpy.ops.wm.open_mainfile(filepath=cfg["human_base"])
hb_specs = [
    ("hb_head_anim_real", [("GEO-head_animation_realistic", 0), ("GEO-head_animation_realistic.sclera.L", 1), ("GEO-head_animation_realistic.sclera.R", 2)], None),
    ("hb_head_sculpt_real", [("GEO-head_sculpting_realistic", 0), ("GEO-head_sculpting_realistic.sclera.L", 1), ("GEO-head_sculpting_realistic.sclera.R", 2)], None),
    ("hb_head_stylized", [("GEO-head_stylized", 0), ("GEO-head_stylized.eye.L", 1), ("GEO-head_stylized.eye.R", 2)], None),
    ("hb_body_female_styl", [("GEO-body_female_stylized", 0), ("GEO-body_female_stylized.eye.L", 1), ("GEO-body_female_stylized.eye.R", 2)], 0.14),
    ("hb_body_male_styl", [("GEO-body_male_stylized", 0), ("GEO-body_male_stylized.eye.L", 1), ("GEO-body_male_stylized.eye.R", 2)], 0.14),
    ("hb_body_female_real", [("GEO-body_female_realistic", 0), ("GEO-body_female_realistic.eye.L", 1), ("GEO-body_female_realistic.eye.R", 2)], 0.14),
    ("hb_body_male_real", [("GEO-body_male_realistic", 0), ("GEO-body_male_realistic.eye.L", 1), ("GEO-body_male_realistic.eye.R", 2)], 0.14),
]
hb_extracted = []
for bid, parts_list, crop in hb_specs:
    objs = [(bpy.data.objects[nm], pid) for nm, pid in parts_list if nm in bpy.data.objects]
    if not objs: continue
    if crop is not None:
        bm = bmesh.new(); bm.from_mesh(objs[0][0].data)
        bmesh.ops.transform(bm, matrix=objs[0][0].matrix_world, verts=bm.verts)
        zs = [vv.co.z for vv in bm.verts]; z_cut = max(zs) - crop * (max(zs) - min(zs))
        bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < z_cut], context="FACES")
        me0 = bpy.data.meshes.new("crop_s"); bm.to_mesh(me0); bm.free()
        so = bpy.data.objects.new("crop_so", me0); bpy.context.scene.collection.objects.link(so)
        v, f, fp = extract_from_blender_objs([(so, 0)] + objs[1:])
        bpy.data.objects.remove(so, do_unlink=True); bpy.data.meshes.remove(me0)
    else:
        v, f, fp = extract_from_blender_objs(objs)
    hb_extracted.append((bid, v, f, fp))
for bid, v, f, fp in hb_extracted:
    _process_and_save_base(bid, "human_base", "CC0-1.0", "train", v, f, fp)

# 3. Blender Studio Film Rigs (6 + studio_sprite)
st_extracted = []
for bid, fpath, head_name in cfg["blender_studio"]:
    bpy.ops.wm.open_mainfile(filepath=fpath)
    objs = []
    if head_name in bpy.data.objects:
        head_o = bpy.data.objects[head_name]
        if "victoria" in bid:
            bm = bmesh.new(); bm.from_mesh(head_o.data)
            bmesh.ops.transform(bm, matrix=head_o.matrix_world, verts=bm.verts)
            zs = [vv.co.z for vv in bm.verts]; z_cut = max(zs) - 0.36 * (max(zs) - min(zs))
            bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < z_cut], context="FACES")
            cme = bpy.data.meshes.new("vic_h"); bm.to_mesh(cme); bm.free()
            head_o = bpy.data.objects.new("vic_ho", cme); bpy.context.scene.collection.objects.link(head_o)
        objs.append((head_o, 0))
    for o in bpy.data.objects:
        if o.type != "MESH" or _is_widget_or_helper(o.name) or not o.name.startswith("GEO-"):
            continue
        nm = o.name.lower()
        if any(k in nm for k in ("eyebrow", "eyelash")): objs.append((o, 3))
        elif "eye" in nm: objs.append((o, -1))
    if objs:
        v, f, fp = extract_from_blender_objs(objs)
        st_extracted.append((f"studio_{{bid}}", v, f, fp))
for bid, v, f, fp in st_extracted:
    _process_and_save_base(bid, "blender_studio", "CC-BY-4.0", "train", v, f, fp)

sp_d = dict(np.load(cfg["studio_sprite"], allow_pickle=False))
_process_and_save_base("studio_sprite", "blender_studio", "CC-BY-4.0", "train", sp_d["vertices"].astype(np.float32), sp_d["faces"].astype(np.int32), sp_d["face_parts"].astype(np.uint8))

# 4. CC0 Stylized/Anime Characters (akane, vitruvian)
ak = dict(np.load(cfg["akane_npz"], allow_pickle=False))
ak_m = ak["face_parts"] <= 3
_process_and_save_base("cc0_akane_lod", "cc0_anime_char", "CC0-1.0", "train", ak["vertices"].astype(np.float32), ak["faces"][ak_m].astype(np.int32), ak["face_parts"][ak_m].astype(np.uint8))

bpy.ops.wm.open_mainfile(filepath=cfg["vitruvian"])
if "cm_vitruvian" in bpy.data.objects:
    vo = bpy.data.objects["cm_vitruvian"]
    bm = bmesh.new(); bm.from_mesh(vo.data)
    bmesh.ops.transform(bm, matrix=vo.matrix_world, verts=bm.verts)
    zs = [vv.co.z for vv in bm.verts]; z_cut = max(zs) - 0.16 * (max(zs) - min(zs))
    bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < z_cut], context="FACES")
    vme = bpy.data.meshes.new("vit_h"); bm.to_mesh(vme); bm.free()
    vho = bpy.data.objects.new("vit_ho", vme); bpy.context.scene.collection.objects.link(vho)
    _decimate_obj_to_limit(vho, 1500, max_iters=3)
    v, f, fp = extract_from_blender_objs([(vho, 0)])
    _process_and_save_base("cc0_vitruvian_lod", "cc0_anime_char", "CC0-1.0", "train", v, f, fp)

# 5. ICT-FaceKit Clean LOD (MIT)
ict_d = dict(np.load(cfg["ict_clean"], allow_pickle=False))
_process_and_save_base(
    "ict_lod_clean", "ict_lod", "MIT", "template_only",
    ict_d["vertices"].astype(np.float32), ict_d["faces"].astype(np.int32), ict_d["face_parts"].astype(np.uint8),
    extra_arrays={{"orig_idx": ict_d["orig_idx"].astype(np.int32)}},
    max_half_faces=1850, max_full_faces=1900,
)

# 6. 24 Verified CC-BY Rigged Heads (anime, mobian, furry, game_stylized) + 2 eye-separated standalone heads!
for item in cfg["rigged_items"]:
    d = dict(np.load(item["npz"], allow_pickle=False))
    uid = item["uid"]
    cat = item["category"]
    lic = "CC0-1.0" if str(item.get("license", "by")).lower() == "cc0" else "CC-BY-4.0"
    sp = "val" if uid in {UNSEEN_RIGGED_SPLITS!r} and {UNSEEN_RIGGED_SPLITS!r}[uid] == "val" else ("test" if uid in {UNSEEN_RIGGED_SPLITS!r} and {UNSEEN_RIGGED_SPLITS!r}[uid] == "test" else "train")
    extra = {{"uv_seam_edges": d["uv_seam_edges"].astype(np.int32)}} if "uv_seam_edges" in d else {{}}
    _process_and_save_base(f"rig_{{cat}}_{{uid[:8]}}", f"objaverse_{{cat}}", lic, sp, d["vertices"].astype(np.float32), d["faces"].astype(np.int32), d["face_parts"].astype(np.uint8), extra_arrays=extra)

for item in cfg["standalone_items"]:
    d = dict(np.load(item["npz"], allow_pickle=False))
    uid = item["uid"]
    cat = item["category"]
    lic = "CC0-1.0" if str(item.get("license", "by")).lower() == "cc0" else "CC-BY-4.0"
    _process_and_save_base(f"sa_{{cat}}_{{uid[:8]}}", f"objaverse_standalone_eyes", lic, "train", d["vertices"].astype(np.float32), d["faces"].astype(np.int32), d["face_parts"].astype(np.uint8))

# 7. VIPE Heroes (CC-BY-4.0)
for npz_p in sorted(Path(cfg["vipe_extract_dir"]).glob("*.npz")):
    vid = npz_p.stem
    sp = cfg["vipe_splits"].get(vid, "train")
    vd = np.load(npz_p)
    vv = vd["vertices"].astype(np.float32)
    tt = vd["tris"].astype(np.int32)
    tfp = vd["face_parts"].astype(np.uint8)
    pad_f = np.full((len(tt), 4), -1, dtype=np.int32)
    pad_f[:, :3] = tt
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs = _arrays_to_part_objs(vv, pad_f, tfp, extra_decimate=False)
    if not objs: continue
    v_c, f_c, fp_c = extract_from_blender_objs(objs, unsubdiv_max_half=780, max_eye_half=160)
    _free_objs(objs)
    if (f_c[:, 3] >= 0).sum() < 0.72 * len(f_c):
        continue
    _process_and_save_base(vid, "vipe", "CC-BY-4.0", sp, v_c, f_c, fp_c)

# 8. Strictly Held-Out Zero-Shot Evaluation (amarillo, rain, snow) with FIXED SOLIDIFY + VOXEL Highpoly!
for bid, fpath, lic in cfg["held_out"]:
    bpy.ops.wm.open_mainfile(filepath=fpath)
    objs = []
    if bid == "amarillo":
        if "Body Top" in bpy.data.objects:
            bt = bpy.data.objects["Body Top"]
            bm = bmesh.new(); bm.from_mesh(bt.data)
            bmesh.ops.transform(bm, matrix=bt.matrix_world, verts=bm.verts)
            bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < 1.38], context="FACES")
            cme = bpy.data.meshes.new("am_h"); bm.to_mesh(cme); bm.free()
            ho = bpy.data.objects.new("am_ho", cme); bpy.context.scene.collection.objects.link(ho)
            objs.append((ho, 0))
        for nm, pid in [("Eyes_Rigged", -1), ("Eyebrows", 3), ("Eyelashes", 3)]:
            if nm in bpy.data.objects: objs.append((bpy.data.objects[nm], pid))
    elif bid == "rain":
        for o in bpy.data.objects:
            if o.type != "MESH" or _is_widget_or_helper(o.name) or not o.name.startswith("GEO-"): continue
            nm = o.name.lower()
            if nm == "geo-rain-head": objs.append((o, 0))
            elif "eyebrow" in nm or "eyelash" in nm: objs.append((o, 3))
            elif nm == "geo-rain-eyes": objs.append((o, -1))
    elif bid == "snow":
        for o in bpy.data.objects:
            if o.type != "MESH" or _is_widget_or_helper(o.name) or not o.name.startswith("GEO-"): continue
            nm = o.name.lower()
            if nm == "geo-snow_head": objs.append((o, 0))
            elif nm == "geo-snow_eyebrows": objs.append((o, 3))
            elif nm == "geo-snow_eyes": objs.append((o, -1))

    v_gt, f_gt, fp_gt = extract_from_blender_objs(objs)

    # Build watertight highpoly by applying inward SOLIDIFY before VOXEL REMESH per part!
    bpy.ops.wm.read_factory_settings(use_empty=True)
    hp_v_all, hp_f_all = [], []
    # Skin (part 0) & secondary features (parts 1..4 grouped cleanly)
    for grp_name, part_mask, thick, vox in [("skin", fp_gt == 0, 0.045, 0.016), ("feat", fp_gt > 0, 0.016, 0.014)]:
        if not part_mask.any(): continue
        sub_f = f_gt[part_mask]
        used = np.unique(sub_f[sub_f >= 0])
        rm = {{int(ov): i for i, ov in enumerate(used)}}
        polys = [[rm[int(x)] for x in row if x >= 0] for row in sub_f]
        tme = bpy.data.meshes.new(f"hp_{{grp_name}}")
        tme.from_pydata(v_gt[used].tolist(), [], polys)
        hpo = bpy.data.objects.new(f"hp_{{grp_name}}", tme)
        bpy.context.scene.collection.objects.link(hpo)
        bpy.context.view_layer.objects.active = hpo

        smod = hpo.modifiers.new("Sub", "SUBSURF"); smod.levels = 1; smod.render_levels = 1
        bpy.ops.object.modifier_apply(modifier="Sub")

        sol = hpo.modifiers.new("Sol", "SOLIDIFY")
        sol.thickness = thick; sol.offset = -1.0; sol.use_even_offset = True
        bpy.ops.object.modifier_apply(modifier="Sol")

        rmod = hpo.modifiers.new("Vox", "REMESH")
        rmod.mode = "VOXEL"; rmod.voxel_size = vox; rmod.use_smooth_shade = True
        bpy.ops.object.modifier_apply(modifier="Vox")

        off = len(hp_v_all)
        hp_v_all.extend([list(vv.co) for vv in hpo.data.vertices])
        for p in hpo.data.polygons:
            vs = [off + int(vi) for vi in p.vertices]
            if len(vs) == 3: hp_f_all.append([vs[0], vs[1], vs[2], -1])
            elif len(vs) == 4: hp_f_all.append(vs)
            else:
                for ti in range(1, len(vs) - 1): hp_f_all.append([vs[0], vs[ti], vs[ti+1], -1])
        bpy.data.objects.remove(hpo, do_unlink=True); bpy.data.meshes.remove(tme)

    hp_v = np.asarray(hp_v_all, dtype=np.float32)
    hp_f = np.asarray(hp_f_all, dtype=np.int32)
    gt_ext = v_gt.max(0) - v_gt.min(0)
    hp_ext = hp_v.max(0) - hp_v.min(0)
    assert len(hp_v) >= 10000, f"{{bid}} HP verts too low: {{len(hp_v)}}"
    for ax in range(3):
        assert hp_ext[ax] >= 0.85 * gt_ext[ax], f"{{bid}} HP lost Skin extent on axis {{ax}}: {{hp_ext[ax]:.3f}} vs {{gt_ext[ax]:.3f}}"
    _process_and_save_base(f"heldout_{{bid}}", "held_out_eval", lic, "held_out_eval", v_gt, f_gt, fp_gt, extra_arrays={{"hp_verts": hp_v, "hp_faces": hp_f}})

meta_p = out_dir / "v2_bases_index.json"
meta_p.write_text(json.dumps(results, indent=2), encoding="utf-8")
print(f"Extracted {{len(results)}} unique v2 base heads -> {{meta_p}}")
"""
    spy = tmp / "extract_v2.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True)
    return json.loads(meta_json.read_text(encoding="utf-8"))


def render_sanity_sheet(items: List[Dict], out_png: Path) -> None:
    if not items:
        return
    tmp = Path(tempfile.mkdtemp(prefix="ar_v2_sanity_"))
    in_paths = []
    for idx, it in enumerate(items[:20]):
        p = tmp / f"{idx:02d}.npz"
        np.savez_compressed(p, vertices=it["verts"], faces=it["faces"])
        in_paths.append({"label": it["label"], "npz": str(p), "png": str(tmp / f"{idx:02d}.png"), "is_hp": it.get("is_hp", False)})

    cfg_p = tmp / "render.json"
    cfg_p.write_text(json.dumps(in_paths), encoding="utf-8")
    bscript = f"""
import bpy, json, math
import numpy as np
from mathutils import Vector

items = json.loads(open({str(cfg_p)!r}, "r", encoding="utf-8").read())
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 8
sc.render.resolution_x = 256
sc.render.resolution_y = 256
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 85.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 55.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o
rad = math.radians(22.0)
cam_o.location = (3.0 * math.sin(rad), -3.0 * math.cos(rad), 0.05)
cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

mat_base = bpy.data.materials.new("Base"); mat_base.use_nodes = True
mat_base.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.86, 0.80, 0.74, 1.0)
mat_hp = bpy.data.materials.new("HP"); mat_hp.use_nodes = True
mat_hp.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.68, 0.78, 0.88, 1.0)
mat_wire = bpy.data.materials.new("Wire"); mat_wire.use_nodes = True
mat_wire.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.04, 0.05, 0.08, 1.0)

for it in items:
    d = np.load(it["npz"])
    v = d["vertices"].astype(np.float32)
    polys = [[int(x) for x in f if x >= 0] for f in d["faces"]]
    me = bpy.data.meshes.new("m"); me.from_pydata(v.tolist(), [], polys)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    if it["is_hp"]:
        me.materials.append(mat_hp)
    else:
        me.materials.append(mat_base); me.materials.append(mat_wire)
    o = bpy.data.objects.new("o", me); sc.collection.objects.link(o)
    if not it["is_hp"]:
        m = o.modifiers.new("Wire", "WIREFRAME"); m.thickness = 0.0028; m.use_replace = False; m.material_offset = 1
    sc.render.filepath = it["png"]
    bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(o, do_unlink=True); bpy.data.meshes.remove(me)
"""
    spy = tmp / "r.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True)

    cols = 4
    rows = math.ceil(len(in_paths) / cols)
    sz = 256
    sheet = Image.new("RGB", (cols * sz, rows * sz), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    for i, it in enumerate(in_paths):
        im = Image.open(it["png"]).convert("RGB")
        r, c = divmod(i, cols)
        sheet.paste(im, (c * sz, r * sz))
        draw.rectangle([c * sz + 4, r * sz + 4, c * sz + 248, r * sz + 22], fill=(0, 0, 0))
        draw.text((c * sz + 8, r * sz + 6), it["label"][:36], fill=(240, 240, 240))
    sheet.save(out_png)
    print(f"Saved AR v2 corpus sanity sheet: {out_png}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=202612)
    ap.add_argument("--max-seq-len", type=int, default=8192)
    ap.add_argument("--force-extract", action="store_true")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    samples_dir = OUT_DIR / "samples"
    samples_dir.mkdir(exist_ok=True)
    cache_dir = OUT_DIR / "meshes"

    mpfb_basis = prepare_mpfb2_base(cache_dir / "mpfb2_lod_basis.npz")
    extracted = extract_and_lod_all_bases(cache_dir, force=args.force_extract)

    tok = QuadStripTokenizer(resolution=128, block_size=8, offset_size=16, half_mode=True)
    rng = np.random.default_rng(args.seed)
    manifest: Dict = {
        "schema": 2,
        "tokenizer": {
            "resolution": 128,
            "block_size": 8,
            "offset_size": 16,
            "half_mode": True,
            "vocab_size": tok.vocab_size,
            "sym_tokens": {"half": tok.SYM_HALF, "full": tok.SYM_FULL},
            "quad_tokens": {
                "auto": tok.QUAD_AUTO,
                "low": tok.QUAD_LOW,
                "mid": tok.QUAD_MID,
                "high": tok.QUAD_HIGH,
            },
        },
        "max_seq_len": args.max_seq_len,
        "samples": [],
    }

    by_family: Dict[str, int] = {}
    by_sym: Dict[str, int] = {"half": 0, "full": 0}
    by_bucket: Dict[str, int] = {"low": 0, "mid": 0, "high": 0}
    skipped_too_long = 0
    preview_items: List[Dict] = []

    def add_sample(
        sid: str,
        family: str,
        topo_id: str,
        lic: str,
        split: str,
        sym_mode: str,
        t_verts: np.ndarray,
        t_faces: np.ndarray,
        t_parts: np.ndarray,
        surface_verts: np.ndarray,
        surface_faces: np.ndarray,
        surface_parts: np.ndarray,
        uv_seam_edges: Optional[np.ndarray] = None,
        hp_verts: Optional[np.ndarray] = None,
        hp_faces: Optional[np.ndarray] = None,
    ) -> bool:
        nonlocal skipped_too_long
        if len(t_faces) < 60:
            return False

        if sym_mode == "half":
            fv, ff, fp = mirror_half_to_full(t_verts, t_faces, t_parts, seam_tol=0.004)
            full_quads = int((ff[:, 3] >= 0).sum())
            full_faces = int(len(ff))
        else:
            full_quads = int((t_faces[:, 3] >= 0).sum())
            full_faces = int(len(t_faces))
            fv, ff, fp = t_verts, t_faces, t_parts

        bucket = tok.quad_count_to_bucket(full_quads)
        codes = tok.encode(t_verts, t_faces, t_parts, sym_mode=sym_mode, quad_bucket=bucket)
        if len(codes) > args.max_seq_len:
            skipped_too_long += 1
            return False

        # Sample dense 8,192 points from the paired high-res surface mesh!
        pts_nrms = sample_surface_points_np(surface_verts, surface_faces, 8192, rng).astype(np.float16)

        out_npz = samples_dir / f"{sid}.npz"
        save_kw = dict(
            tokens=codes,
            pts_nrms=pts_nrms,
            sym_mode=np.asarray(sym_mode),
            quad_bucket=np.asarray(bucket),
            full_quads=np.asarray(full_quads, dtype=np.int32),
            full_faces=np.asarray(full_faces, dtype=np.int32),
        )
        if sym_mode == "half":
            save_kw["half_verts"] = t_verts.astype(np.float32)
            save_kw["half_faces"] = t_faces.astype(np.int32)
            save_kw["half_parts"] = t_parts.astype(np.uint8)
        else:
            save_kw["vertices"] = t_verts.astype(np.float32)
            save_kw["faces"] = t_faces.astype(np.int32)
            save_kw["face_parts"] = t_parts.astype(np.uint8)
        if uv_seam_edges is not None and len(uv_seam_edges) > 0:
            save_kw["uv_seam_edges"] = uv_seam_edges.astype(np.int32)
        if hp_verts is not None and hp_faces is not None:
            save_kw["hp_pts_nrms"] = sample_surface_points_np(hp_verts, hp_faces, 8192, rng).astype(np.float16)
            save_kw["hp_verts"] = hp_verts.astype(np.float32)
            save_kw["hp_faces"] = hp_faces.astype(np.int32)

        np.savez_compressed(out_npz, **save_kw)
        q_ratio = float((t_faces[:, 3] >= 0).sum()) / len(t_faces)
        manifest["samples"].append({
            "id": sid,
            "family": family,
            "topology_id": topo_id,
            "license": lic,
            "split": split,
            "sym_mode": sym_mode,
            "quad_bucket": bucket,
            "full_quads": full_quads,
            "full_faces": full_faces,
            "seq_len": int(len(codes)),
            "quad_ratio": round(q_ratio, 4),
            "has_uv_seams": bool(uv_seam_edges is not None and len(uv_seam_edges) > 0),
            "npz": f"data/ar_corpus_v2/samples/{sid}.npz",
        })
        by_family[family] = by_family.get(family, 0) + 1
        by_sym[sym_mode] += 1
        by_bucket[bucket] += 1
        return True

    by_id = {e["id"]: e for e in extracted}

    # --- 1. Objaverse Rigged 24 Heads (9 anime, 8 Mobian, 4 furry, 3 game) ---
    rig_items = [e for e in extracted if e["family"].startswith("objaverse_") and e["family"] != "objaverse_standalone_eyes"]
    for item in rig_items:
        d = dict(np.load(item["npz"], allow_pickle=False))
        fv0, ff0, fp0 = d["vertices"], d["faces"], d["face_parts"]
        hv0, hf0, hp0 = d["half_verts"], d["half_faces"], d["half_parts"]
        uv_seams = d.get("uv_seam_edges")
        has_lod = "lod_faces" in d
        lf, lfp = d.get("lod_faces"), d.get("lod_face_parts")
        lv0, lhf, lhp = d.get("lod_vertices"), d.get("lod_half_faces"), d.get("lod_half_parts")
        lhv0 = d.get("lod_half_verts")
        # Map base verts -> lod verts if has_lod for consistent symmetric warping
        if has_lod:
            dmat_f = np.linalg.norm(lv0[:, None, :] - fv0[None, :, :], axis=-1)
            nn_f = dmat_f.argmin(axis=1)
            dmat_h = np.linalg.norm(lhv0[:, None, :] - hv0[None, :, :], axis=-1)
            nn_h = dmat_h.argmin(axis=1)

        base_sp = item["split"]
        # 14 half-mode samples (neutral + 12 sym warps + 1-2 multi-LOD low pairs)
        for i in range(14):
            sp = base_sp if base_sp != "train" else ("train" if i < 12 else ("val" if i == 12 else "test"))
            if i == 0:
                wh = hv0
            else:
                wh = symmetric_anatomical_warp(hv0, hp0, hf0, rng, strength=0.95, is_half=True)
            sf, sff, sfp = mirror_half_to_full(wh, hf0, hp0, seam_tol=0.004)
            ok = add_sample(f"{item['id']}_h{i:02d}", item["family"], item["id"], item["license"], sp, "half", wh, hf0, hp0, sf, sff, sfp)
            if ok and len([x for x in preview_items if x["tag"] == item["family"]]) < 1:
                preview_items.append({"tag": item["family"], "label": f"HALF|{item['id'][:18]}", "verts": sf, "faces": sff})
            if has_lod and i in (0, 2, 5):
                # Multi-LOD low-poly cage paired with the EXACT SAME high-res surface `sf`!
                if i == 0:
                    w_lh = lhv0
                else:
                    delta_h = wh[nn_h] - hv0[nn_h]
                    w_lh = lhv0 + delta_h
                    w_lh[:, 0] = np.where(np.abs(lhv0[:, 0]) < 1e-4, 0.0, np.maximum(w_lh[:, 0], 0.0))
                ok_l = add_sample(f"{item['id']}_lod{i:02d}", item["family"], item["id"], item["license"], sp, "half", w_lh, lhf, lhp, sf, sff, sfp)
                if ok_l and i == 0 and len([x for x in preview_items if x["tag"] == "multi_lod"]) < 2:
                    lf_v, lf_f, _ = mirror_half_to_full(w_lh, lhf, lhp, seam_tol=0.004)
                    preview_items.append({"tag": "multi_lod", "label": f"LOD_LOW|{item['id'][:15]}", "verts": lf_v, "faces": lf_f})

        # 6 full asymmetric samples (use lod_full if base full exceeds max_seq_len)
        for i in range(6):
            sp = base_sp if base_sp != "train" else ("train" if i < 5 else "val")
            base_full_toks = len(tok.encode(fv0, ff0, fp0, sym_mode="full", quad_bucket="mid"))
            use_lod_full = (base_full_toks > args.max_seq_len) and has_lod
            tf_v0 = lv0 if use_lod_full else fv0
            tf_f = lf if use_lod_full else ff0
            tf_p = lfp if use_lod_full else fp0
            w_full = asymmetric_anatomical_warp(tf_v0, tf_p, tf_f, rng, strength=0.95)
            # High-res surface follows full warp closely
            surf_full = w_full if not use_lod_full else asymmetric_anatomical_warp(fv0, fp0, ff0, rng, strength=0.95)
            uv_arg = uv_seams if not use_lod_full else None
            if use_lod_full:
                # Recompute surface on w_full directly so point cloud & target align 1:1!
                surf_full = w_full
            ok = add_sample(
                f"{item['id']}_f{i:02d}", item["family"], item["id"], item["license"], sp, "full",
                w_full, tf_f, tf_p, surf_full, tf_f, tf_p, uv_seam_edges=uv_arg,
            )
            if ok and i == 0 and len([x for x in preview_items if x["tag"] == "sym_full"]) < 2:
                preview_items.append({"tag": "sym_full", "label": f"FULL|{item['id'][:18]}", "verts": w_full, "faces": tf_f})

    # --- 2. Objaverse Standalone Eye-Separated (6301b1b6 F3head + 01732756 Goblin ONLY) ---
    for item in [e for e in extracted if e["family"] == "objaverse_standalone_eyes"]:
        d = dict(np.load(item["npz"], allow_pickle=False))
        fv0, ff0, fp0 = d["vertices"], d["faces"], d["face_parts"]
        hv0, hf0, hp0 = d["half_verts"], d["half_faces"], d["half_parts"]
        for i in range(14):
            sp = "train" if i < 12 else ("val" if i == 12 else "test")
            wh = hv0 if i == 0 else symmetric_anatomical_warp(hv0, hp0, hf0, rng, strength=0.9, is_half=True)
            sf, sff, sfp = mirror_half_to_full(wh, hf0, hp0)
            add_sample(f"{item['id']}_h{i:02d}", "objaverse_standalone_eyes", item["id"], item["license"], sp, "half", wh, hf0, hp0, sf, sff, sfp)
        for i in range(6):
            sp = "train" if i < 5 else "val"
            base_full_toks = len(tok.encode(fv0, ff0, fp0, sym_mode="full", quad_bucket="mid"))
            use_lod = (base_full_toks > args.max_seq_len) and ("lod_faces" in d)
            tv, tf, tp = (d["lod_vertices"], d["lod_faces"], d["lod_face_parts"]) if use_lod else (fv0, ff0, fp0)
            wf = asymmetric_anatomical_warp(tv, tp, tf, rng, strength=0.9)
            add_sample(f"{item['id']}_f{i:02d}", "objaverse_standalone_eyes", item["id"], item["license"], sp, "full", wf, tf, tp, wf, tf, tp)

    # --- 3. VIPE Heroes (CC-BY-4.0) 159 anime VRMs ---
    vipe_items = [e for e in extracted if e["family"] == "vipe"]
    for idx_v, item in enumerate(vipe_items):
        d = dict(np.load(item["npz"], allow_pickle=False))
        fv0, ff0, fp0 = d["vertices"], d["faces"], d["face_parts"]
        hv0, hf0, hp0 = d["half_verts"], d["half_faces"], d["half_parts"]
        sp = item["split"]
        sf0, sff0, sfp0 = mirror_half_to_full(hv0, hf0, hp0)
        ok = add_sample(item["id"], "vipe", item["id"], item["license"], sp, "half", hv0, hf0, hp0, sf0, sff0, sfp0)
        if ok and len([x for x in preview_items if x["tag"] == "vipe"]) < 1:
            preview_items.append({"tag": "vipe", "label": f"VIPE|{item['id']}", "verts": sf0, "faces": sff0})
        if "lod_half_faces" in d and idx_v % 2 == 0:
            add_sample(f"{item['id']}_lod", "vipe", item["id"], item["license"], sp, "half", d["lod_half_verts"], d["lod_half_faces"], d["lod_half_parts"], sf0, sff0, sfp0)
        if idx_v % 2 == 0:
            use_lod = len(tok.encode(fv0, ff0, fp0, sym_mode="full", quad_bucket="mid")) > args.max_seq_len and ("lod_faces" in d)
            tv, tf, tp = (d["lod_vertices"], d["lod_faces"], d["lod_face_parts"]) if use_lod else (fv0, ff0, fp0)
            wf = asymmetric_anatomical_warp(tv, tp, tf, rng, strength=0.85)
            add_sample(f"{item['id']}_full", "vipe", item["id"], item["license"], sp, "full", wf, tf, tp, wf, tf, tp)

    # --- 4. Blender Studio (7 rigs incl. sprite) ---
    for item in [e for e in extracted if e["family"] == "blender_studio"]:
        d = dict(np.load(item["npz"], allow_pickle=False))
        fv0, ff0, fp0 = d["vertices"], d["faces"], d["face_parts"]
        hv0, hf0, hp0 = d["half_verts"], d["half_faces"], d["half_parts"]
        has_lod = "lod_half_faces" in d
        if has_lod:
            nn_h = np.linalg.norm(d["lod_half_verts"][:, None, :] - hv0[None, :, :], axis=-1).argmin(axis=1)
        for i in range(22):
            sp = "train" if i < 19 else ("val" if i == 19 else "test")
            wh = hv0 if i == 0 else symmetric_anatomical_warp(hv0, hp0, hf0, rng, strength=0.85, is_half=True)
            sf, sff, sfp = mirror_half_to_full(wh, hf0, hp0)
            add_sample(f"{item['id']}_h{i:02d}", "blender_studio", item["id"], item["license"], sp, "half", wh, hf0, hp0, sf, sff, sfp)
            if has_lod and i in (0, 5):
                w_lh = d["lod_half_verts"] if i == 0 else (d["lod_half_verts"] + (wh[nn_h] - hv0[nn_h]))
                w_lh[:, 0] = np.where(np.abs(d["lod_half_verts"][:, 0]) < 1e-4, 0.0, np.maximum(w_lh[:, 0], 0.0))
                add_sample(f"{item['id']}_lod{i:02d}", "blender_studio", item["id"], item["license"], sp, "half", w_lh, d["lod_half_faces"], d["lod_half_parts"], sf, sff, sfp)
        for i in range(10):
            sp = "train" if i < 8 else ("val" if i == 8 else "test")
            use_lod = len(tok.encode(fv0, ff0, fp0, sym_mode="full", quad_bucket="mid")) > args.max_seq_len and ("lod_faces" in d)
            tv, tf, tp = (d["lod_vertices"], d["lod_faces"], d["lod_face_parts"]) if use_lod else (fv0, ff0, fp0)
            wf = asymmetric_anatomical_warp(tv, tp, tf, rng, strength=0.85)
            add_sample(f"{item['id']}_f{i:02d}", "blender_studio", item["id"], item["license"], sp, "full", wf, tf, tp, wf, tf, tp)

    # --- 5. CC0 Anime / Char (akane, vitruvian) ---
    for item in [e for e in extracted if e["family"] == "cc0_anime_char"]:
        d = dict(np.load(item["npz"], allow_pickle=False))
        fv0, ff0, fp0 = d["vertices"], d["faces"], d["face_parts"]
        hv0, hf0, hp0 = d["half_verts"], d["half_faces"], d["half_parts"]
        for i in range(30):
            sp = "train" if i < 26 else ("val" if i < 28 else "test")
            wh = hv0 if i == 0 else symmetric_anatomical_warp(hv0, hp0, hf0, rng, strength=1.0, is_half=True)
            sf, sff, sfp = mirror_half_to_full(wh, hf0, hp0)
            add_sample(f"{item['id']}_h{i:02d}", "cc0_anime_char", item["id"], item["license"], sp, "half", wh, hf0, hp0, sf, sff, sfp)
        for i in range(10):
            sp = "train" if i < 8 else ("val" if i == 8 else "test")
            use_lod = len(tok.encode(fv0, ff0, fp0, sym_mode="full", quad_bucket="mid")) > args.max_seq_len and ("lod_faces" in d)
            tv, tf, tp = (d["lod_vertices"], d["lod_faces"], d["lod_face_parts"]) if use_lod else (fv0, ff0, fp0)
            wf = asymmetric_anatomical_warp(tv, tp, tf, rng, strength=0.95)
            add_sample(f"{item['id']}_f{i:02d}", "cc0_anime_char", item["id"], item["license"], sp, "full", wf, tf, tp, wf, tf, tp)

    # --- 6. Human Base Meshes (7 eye-separated CC0) ---
    for item in [e for e in extracted if e["family"] == "human_base"]:
        d = dict(np.load(item["npz"], allow_pickle=False))
        fv0, ff0, fp0 = d["vertices"], d["faces"], d["face_parts"]
        hv0, hf0, hp0 = d["half_verts"], d["half_faces"], d["half_parts"]
        for i in range(18):
            sp = "train" if i < 16 else ("val" if i == 16 else "test")
            wh = hv0 if i == 0 else symmetric_anatomical_warp(hv0, hp0, hf0, rng, strength=0.9, is_half=True)
            sf, sff, sfp = mirror_half_to_full(wh, hf0, hp0)
            add_sample(f"{item['id']}_h{i:02d}", "human_base", item["id"], item["license"], sp, "half", wh, hf0, hp0, sf, sff, sfp)
        for i in range(6):
            sp = "train" if i < 5 else "val"
            use_lod = len(tok.encode(fv0, ff0, fp0, sym_mode="full", quad_bucket="mid")) > args.max_seq_len and ("lod_faces" in d)
            tv, tf, tp = (d["lod_vertices"], d["lod_faces"], d["lod_face_parts"]) if use_lod else (fv0, ff0, fp0)
            wf = asymmetric_anatomical_warp(tv, tp, tf, rng, strength=0.9)
            add_sample(f"{item['id']}_f{i:02d}", "human_base", item["id"], item["license"], sp, "full", wf, tf, tp, wf, tf, tp)

    # --- 7. MPFB2 CC0 (300 total: 220 half incl. 40 multi-LOD low + 80 full asymmetric) ---
    m_base = mpfb_basis["base_verts"].astype(np.float32)
    m_f, m_fp = mpfb_basis["faces"], mpfb_basis["face_parts"]
    m_basis = mpfb_basis["morph_basis"].astype(np.float32)
    m_seam = np.abs(m_base[:, 0]) < 1e-3
    m_basis[:, m_seam, 0] = 0.0
    mpfb_item = by_id["mpfb2_base"]
    md = dict(np.load(mpfb_item["npz"], allow_pickle=False))
    mhv0, mhf, mhp = md["half_verts"], md["half_faces"], md["half_parts"]
    mfv0, mff, mfp = md["vertices"], md["faces"], md["face_parts"]
    # Map bisect half & canonical full vertices onto raw mpfb basis cleanly via nearest neighbor
    box_mpfb = fit_canonical_box(m_base, margin=1.05)
    m_base_c = box_mpfb.to_canonical(m_base)
    m_basis_c = m_basis / box_mpfb.scale
    nn_half = np.linalg.norm(mhv0[:, None, :] - m_base_c[None, :, :], axis=-1).argmin(axis=1)
    nn_full = np.linalg.norm(mfv0[:, None, :] - m_base_c[None, :, :], axis=-1).argmin(axis=1)
    n_morphs = len(m_basis)
    has_mpfb_lod = "lod_half_faces" in md
    if has_mpfb_lod:
        nn_mlod = np.linalg.norm(md["lod_half_verts"][:, None, :] - m_base_c[None, :, :], axis=-1).argmin(axis=1)
        nn_mlod_f = np.linalg.norm(md["lod_vertices"][:, None, :] - m_base_c[None, :, :], axis=-1).argmin(axis=1)
    mpfb_use_lod_full = len(tok.encode(mfv0, mff, mfp, sym_mode="full", quad_bucket="mid")) > args.max_seq_len and ("lod_faces" in md)

    def _sample_mpfb_delta() -> np.ndarray:
        k_act = int(rng.integers(8, min(17, n_morphs)))
        sel = rng.choice(n_morphs, size=k_act, replace=False)
        w = rng.uniform(-0.55, 0.55, size=k_act).astype(np.float32)
        return np.tensordot(w, m_basis_c[sel], axes=(0, 0))

    for i in range(180):
        sp = "train" if i < 150 else ("val" if i < 165 else "test")
        delta_orig = np.zeros_like(m_base_c) if i == 0 else _sample_mpfb_delta()
        wh = mhv0 + delta_orig[nn_half]
        wh[:, 0] = np.where(np.abs(mhv0[:, 0]) < 1e-4, 0.0, np.maximum(wh[:, 0], 0.0))
        if i > 0 and float(rng.random()) < 0.5:
            wh = symmetric_anatomical_warp(wh, mhp, mhf, rng, strength=0.60, is_half=True)
        else:
            wh = symmetric_anatomical_warp(wh, mhp, mhf, rng, strength=0.0, is_half=True)
        sf, sff, sfp = mirror_half_to_full(wh, mhf, mhp)
        add_sample(f"mpfb_h{i:04d}", "mpfb2", "mpfb2_base", "CC0-1.0", sp, "half", wh, mhf, mhp, sf, sff, sfp)
        if has_mpfb_lod and (i < 32 or i >= 150 and i < 156 or i >= 165 and i < 171):
            wl = md["lod_half_verts"] + delta_orig[nn_mlod]
            wl[:, 0] = np.where(np.abs(md["lod_half_verts"][:, 0]) < 1e-4, 0.0, np.maximum(wl[:, 0], 0.0))
            add_sample(f"mpfb_lod{i:04d}", "mpfb2", "mpfb2_base", "CC0-1.0", sp, "half", wl, md["lod_half_faces"], md["lod_half_parts"], sf, sff, sfp)

    for j in range(80):
        sp = "train" if j < 64 else ("val" if j < 72 else "test")
        delta_orig = np.zeros_like(m_base_c) if j == 0 else _sample_mpfb_delta()
        if mpfb_use_lod_full:
            tv, tf, tp, nni = md["lod_vertices"], md["lod_faces"], md["lod_face_parts"], nn_mlod_f
        else:
            tv, tf, tp, nni = mfv0, mff, mfp, nn_full
        wf = tv + delta_orig[nni]
        wf = asymmetric_anatomical_warp(wf, tp, tf, rng, strength=0.80)
        add_sample(f"mpfb_f{j:04d}", "mpfb2", "mpfb2_base", "CC0-1.0", sp, "full", wf, tf, tp, wf, tf, tp)

    # --- 8. ICT-FaceKit Clean LOD (MIT, 200 samples: 160 half + 40 full, balanced train/val/test) ---
    if "ict_lod_clean" in by_id:
        id_d = dict(np.load(by_id["ict_lod_clean"]["npz"], allow_pickle=False))
        ict_basis = dict(np.load(ROOT / "data/ict/ict_basis.npz", allow_pickle=False))
        orig_idx = id_d["orig_idx"]
        ihv0, ihf, ihp = id_d["half_verts"], id_d["half_faces"], id_d["half_parts"]
        ifv0, iff, ifp = id_d["vertices"], id_d["faces"], id_d["face_parts"]
        neut_c = ict_basis["neutral"].astype(np.float32)[orig_idx]
        box_ict = fit_canonical_box(neut_c, margin=1.05)
        neut_cn = box_ict.to_canonical(neut_c)
        basis_cn = (ict_basis["id_basis"].astype(np.float32)[:, orig_idx, :]) / box_ict.scale
        nn_ih = np.linalg.norm(ihv0[:, None, :] - neut_cn[None, :, :], axis=-1).argmin(axis=1)
        nn_if = np.linalg.norm(ifv0[:, None, :] - neut_cn[None, :, :], axis=-1).argmin(axis=1)
        has_ilod = "lod_faces" in id_d
        if has_ilod:
            nn_ilf = np.linalg.norm(id_d["lod_vertices"][:, None, :] - neut_cn[None, :, :], axis=-1).argmin(axis=1)
        ict_use_l = len(tok.encode(ifv0, iff, ifp, sym_mode="full", quad_bucket="mid")) > args.max_seq_len and has_ilod
        sigma = np.linspace(1.2, 0.55, 100, dtype=np.float32)

        for i in range(160):
            sp = "train" if i < 136 else ("val" if i < 148 else "test")
            w_id = np.clip(rng.normal(0.0, sigma), -2.5, 2.5).astype(np.float32) if i > 0 else np.zeros(100, dtype=np.float32)
            delta = np.tensordot(w_id, basis_cn, axes=(0, 0))
            wh = ihv0 + delta[nn_ih]
            wh[:, 0] = np.where(np.abs(ihv0[:, 0]) < 1e-4, 0.0, np.maximum(wh[:, 0], 0.0))
            wh = symmetric_anatomical_warp(wh, ihp, ihf, rng, strength=0.0, is_half=True)
            sf, sff, sfp = mirror_half_to_full(wh, ihf, ihp)
            ok = add_sample(f"ict_h{i:04d}", "ict_lod", "ict_lod_clean", "MIT", sp, "half", wh, ihf, ihp, sf, sff, sfp)
            if ok and i == 0:
                preview_items.append({"tag": "ict_lod", "label": "HALF|ict_lod_clean", "verts": sf, "faces": sff})

        for j in range(40):
            sp = "train" if j < 32 else ("val" if j < 36 else "test")
            w_id = np.clip(rng.normal(0.0, sigma), -2.5, 2.5).astype(np.float32) if j > 0 else np.zeros(100, dtype=np.float32)
            delta = np.tensordot(w_id, basis_cn, axes=(0, 0))
            tv, tf, tp, nni = (id_d["lod_vertices"], id_d["lod_faces"], id_d["lod_face_parts"], nn_ilf) if ict_use_l else (ifv0, iff, ifp, nn_if)
            wf = tv + delta[nni]
            wf = asymmetric_anatomical_warp(wf, tp, tf, rng, strength=0.65)
            add_sample(f"ict_f{j:04d}", "ict_lod", "ict_lod_clean", "MIT", sp, "full", wf, tf, tp, wf, tf, tp)

    # --- 9. Held-Out Zero-Shot Evaluation (amarillo, rain, snow) with FIXED HP! ---
    for item in [e for e in extracted if e["family"] == "held_out_eval"]:
        d = dict(np.load(item["npz"], allow_pickle=False))
        add_sample(
            item["id"], "held_out_eval", item["id"], item["license"], "held_out_eval", "half",
            d["half_verts"], d["half_faces"], d["half_parts"],
            d["vertices"], d["faces"], d["face_parts"],
            hp_verts=d["hp_verts"], hp_faces=d["hp_faces"],
        )
        preview_items.append({"tag": "held_out_hp", "label": f"HP|{item['id']}", "verts": d["hp_verts"], "faces": d["hp_faces"], "is_hp": True})

    seq_lens = [s["seq_len"] for s in manifest["samples"]]
    manifest["summary"] = {
        "total_samples": len(manifest["samples"]),
        "by_family": by_family,
        "by_sym_mode": by_sym,
        "by_quad_bucket": by_bucket,
        "skipped_too_long": skipped_too_long,
        "unique_topologies": len({s["topology_id"] for s in manifest["samples"] if s["split"] != "held_out_eval"}),
        "with_uv_seams_samples": sum(1 for s in manifest["samples"] if s["has_uv_seams"]),
        "seq_len_min": int(min(seq_lens)) if seq_lens else 0,
        "seq_len_median": int(np.median(seq_lens)) if seq_lens else 0,
        "seq_len_max": int(max(seq_lens)) if seq_lens else 0,
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("AR v2 Corpus Summary:", json.dumps(manifest["summary"], indent=2))

    render_sanity_sheet(preview_items, OUT_DIR / "sanity_sheet.png")


if __name__ == "__main__":
    main()
