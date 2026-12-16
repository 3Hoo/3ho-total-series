"""Build multi-topology legal Quad Head Corpus for TotalHead-AR:
Sources (all strictly CC0 / MIT / CC-BY-4.0):
  1. MPFB2 (CC0-1.0) parametric heads + separated eyes/lashes/oral
  2. Blender Human Base Meshes v1.4.1 (CC0-1.0)
  3. Blender Studio Film Rigs (CC-BY-4.0: ellie, jay, phil, rex, spring, victoria; excluding held-out rain/snow)
  4. Local CC0 Stylized/Anime (akane, tiby, tibyf, vitruvian)
  5. VIPE Heroes Genesis (CC-BY-4.0, quad-recovered VRMs)
  6. ICT-FaceKit Light (MIT, UNSUBDIV clean quad LOD + 300 PCA identities)
Held-out zero-shot evaluation (NEVER in train):
  - amarillo-blender-chan (CC0), rain-v4 (CC-BY), snow-v2 (CC-BY), including voxel-remeshed highpoly inputs.
"""

from __future__ import annotations

import argparse
import glob
import gzip
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.ar.symmetry import extract_half_head, mirror_half_to_full  # noqa: E402
from total_head.ar.tokenizer import QuadStripTokenizer  # noqa: E402
from total_head.contracts import fit_canonical_box, ict_to_blender  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
CHAR_TOPO_RAW = (Path(__file__).resolve().parents[3] / "research/character-topo/data/raw")
FACE_HEAD_RAW = (Path(__file__).resolve().parents[3] / "research/face-head/data/raw")
RIG_GRAPH_RAW = (Path(__file__).resolve().parents[3] / "research/rig-graph-head/data/raw")
MPFB_DIR = ROOT / "data/raw/mpfb2/src/mpfb/data"
VIPE_RAW = ROOT / "data/raw/vipe"
OUT_DIR = ROOT / "data/ar_corpus"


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
) -> np.ndarray:
    """Apply smooth symmetric 3D anatomical warp (skull ratio, jaw taper, cheek, nose, eye socket, brow)."""
    p = verts.copy().astype(np.float32)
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

    # Find eye centers if part 1 exists
    v_eye_l = set()
    v_eye_r = set()
    for f, fp in zip(faces, face_parts):
        if int(fp) == 1:
            v_eye_l.update(int(x) for x in f if x >= 0)
        elif int(fp) == 2:
            v_eye_r.update(int(x) for x in f if x >= 0)
    if v_eye_l:
        el_c = verts[sorted(v_eye_l)].mean(axis=0)
        eye_scale = float(1.0 + s * rng.uniform(-0.14, 0.16))
        eye_dx = float(s * rng.uniform(-0.04, 0.04))
        eye_dz = float(s * rng.uniform(-0.05, 0.05))
        for sign, c in ((+1.0, np.array([abs(el_c[0]), el_c[1], el_c[2]], np.float32)), (-1.0, np.array([-abs(el_c[0]), el_c[1], el_c[2]], np.float32))):
            rel = p - c[None, :]
            r = np.linalg.norm(rel, axis=1)
            w = np.exp(-(r * r) / (2.0 * 0.20 * 0.20)) * _smoothstep((sign * p[:, 0] - 0.04) / 0.10)
            target = c[None, :] + rel * eye_scale + np.array([sign * eye_dx, 0.0, eye_dz], np.float32)[None, :]
            p = p + w[:, None] * (target - p)

    # Jaw/chin lower half
    w_jaw = _smoothstep((-0.25 - p[:, 2]) / 0.45) * _smoothstep((-0.05 - p[:, 1]) / 0.40)
    p[:, 0] *= 1.0 + jaw_taper * w_jaw
    w_chin = np.exp(-((p[:, 0] / 0.26) ** 2 + ((p[:, 2] + 0.62) / 0.18) ** 2)) * _smoothstep((-0.15 - p[:, 1]) / 0.30)
    p[:, 2] += chin_dz * w_chin
    p[:, 1] += chin_dy * w_chin

    # Cheeks
    w_cheek = np.exp(-(((p[:, 2] + 0.22) / 0.20) ** 2)) * _smoothstep((np.abs(p[:, 0]) - 0.18) / 0.22)
    p[:, 0] *= 1.0 + cheek_dx * w_cheek

    # Nose
    w_nose = np.exp(-((p[:, 0] / 0.13) ** 2 + ((p[:, 1] + 0.55) / 0.18) ** 2 + ((p[:, 2] + 0.25) / 0.16) ** 2))
    p[:, 1] += nose_dy * w_nose
    p[:, 2] += nose_dz * w_nose

    p[:, 0] *= sx
    p[:, 1] *= sy
    p[:, 2] *= sz
    # Re-normalize cleanly to canonical [-1, 1]^3
    box = fit_canonical_box(p, margin=1.05)
    return box.to_canonical(p)


def prepare_mpfb2_base(out_path: Path) -> Dict[str, np.ndarray]:
    """Extract clean MPFB2 CC0 head+neck + morph targets in Blender UNSUBDIV quad cage (~550 half quads)."""
    if out_path.exists():
        return dict(np.load(out_path, allow_pickle=False))

    base_obj = MPFB_DIR / "3dobjs/base.obj"
    verts = []
    part_polys: Dict[int, List[List[int]]] = {0: [], 1: [], 2: [], 3: [], 4: []}
    cur_g = "none"
    for line in base_obj.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("v "):
            p = line.split()
            verts.append((float(p[1]), float(p[2]), float(p[3])))
        elif line.startswith("g "):
            cur_g = line[2:].strip()
        elif line.startswith("f "):
            idx = [int(tok.split("/")[0]) - 1 for tok in line.split()[1:]]
            if cur_g == "body":
                part_polys[0].append(idx)
            elif cur_g == "helper-l-eye":
                part_polys[1].append(idx)
            elif cur_g == "helper-r-eye":
                part_polys[2].append(idx)
            elif "eyelashes" in cur_g:
                part_polys[3].append(idx)
            elif "teeth" in cur_g or "tongue" in cur_g:
                part_polys[4].append(idx)

    v_raw = np.asarray(verts, dtype=np.float32)
    v_bl = ict_to_blender(v_raw)

    # Filter body to head+neck (raw Y_up >= 6.0 avoids wide collarbones/shoulders)
    skin_polys = [f for f in part_polys[0] if v_raw[f, 1].min() >= 6.0]
    part_polys[0] = skin_polys

    # Write combined pre-UNSUBDIV OBJ/JSON and use Blender Decimate(UNSUBDIV) on skin only so eyes/oral stay intact!
    all_v = v_bl
    tmp_dir = Path(tempfile.mkdtemp(prefix="mpfb_prep_"))
    in_json = tmp_dir / "mpfb_in.json"
    out_npz = tmp_dir / "mpfb_lod.npz"
    in_json.write_text(json.dumps({"verts": all_v.tolist(), "part_polys": {str(k): v for k, v in part_polys.items()}}), encoding="utf-8")

    bscript = f"""
import bpy, bmesh, json
import numpy as np

data = json.loads(open({str(in_json)!r}, "r", encoding="utf-8").read())
v_all = np.asarray(data["verts"], dtype=np.float32)

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene

comb_v = []
comb_f = []
comb_p = []
comb_orig_idx = []

for k_str, polys in data["part_polys"].items():
    pid = int(k_str)
    if not polys:
        continue
    used = sorted({{vi for f in polys for vi in f}})
    rmap = {{ov: i for i, ov in enumerate(used)}}
    sub_v = v_all[used]
    sub_f = [[rmap[vi] for vi in f] for f in polys]
    me = bpy.data.meshes.new(f"part_{{pid}}")
    me.from_pydata(sub_v.tolist(), [], sub_f)
    obj = bpy.data.objects.new(f"part_{{pid}}", me)
    sc.collection.objects.link(obj)
    if pid == 0:
        bpy.context.view_layer.objects.active = obj
        mod = obj.modifiers.new("Dec", "DECIMATE")
        mod.decimate_type = "UNSUBDIV"
        mod.iterations = 2
        bpy.ops.object.modifier_apply(modifier="Dec")
    # Map every surviving vertex back to nearest original MPFB2 global vertex index so morph targets apply directly!
    orig_global = np.asarray(used, dtype=np.int32)
    sub_pts = np.asarray([list(v.co) for v in obj.data.vertices], dtype=np.float32)
    orig_pts = v_all[orig_global]
    dmat = np.linalg.norm(sub_pts[:, None, :] - orig_pts[None, :, :], axis=-1)
    nearest_global = orig_global[dmat.argmin(axis=1)]

    base_off = len(comb_v)
    for co in sub_pts:
        comb_v.append([float(co[0]), float(co[1]), float(co[2])])
    for gidx in nearest_global:
        comb_orig_idx.append(int(gidx))
    for poly in obj.data.polygons:
        vs = [base_off + int(vi) for vi in poly.vertices]
        if len(vs) == 3:
            comb_f.append([vs[0], vs[1], vs[2], -1])
            comb_p.append(pid)
        elif len(vs) == 4:
            comb_f.append(vs)
            comb_p.append(pid)
        else:
            for ti in range(1, len(vs) - 1):
                comb_f.append([vs[0], vs[ti], vs[ti+1], -1])
                comb_p.append(pid)

np.savez_compressed(
    {str(out_npz)!r},
    orig_idx=np.asarray(comb_orig_idx, dtype=np.int32),
    faces=np.asarray(comb_f, dtype=np.int32),
    face_parts=np.asarray(comb_p, dtype=np.uint8),
)
"""
    spy = tmp_dir / "prep.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True)
    lod = dict(np.load(out_npz, allow_pickle=False))

    # Load facial & macro morph targets restricted to orig_idx (making them tiny and fast!)
    orig_idx = lod["orig_idx"]
    g_to_local: Dict[int, List[int]] = {}
    for li, gi in enumerate(orig_idx.tolist()):
        g_to_local.setdefault(int(gi), []).append(li)

    target_files = []
    # Use facial morph targets only (exclude macrodetails full-body/extreme age warps that invert thin features)
    for sub in ("head", "cheek", "chin", "ears", "eyebrows", "eyes", "forehead", "mouth", "nose"):
        d = MPFB_DIR / "targets" / sub
        if d.exists():
            target_files.extend(sorted(d.rglob("*.target.gz")))

    basis_list = []
    n_v = len(orig_idx)
    for tf in target_files:
        delta = np.zeros((n_v, 3), dtype=np.float32)
        non_zero = False
        with gzip.open(tf, "rt", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                parts = s.split()
                gi = int(parts[0])
                if gi in g_to_local:
                    dv = ict_to_blender(np.array([[float(parts[1]), float(parts[2]), float(parts[3])]], dtype=np.float32))[0]
                    for li in g_to_local[gi]:
                        delta[li] = dv
                    non_zero = True
        if non_zero:
            basis_list.append(delta)

    # Keep top-128 highest-norm morph targets (clean compact basis)
    basis_arr = np.stack(basis_list, axis=0)
    norms = np.linalg.norm(basis_arr, axis=(1, 2))
    top_idx = np.argsort(-norms)[: min(128, len(basis_arr))]
    basis_top = basis_arr[top_idx].astype(np.float16)

    base_verts = v_bl[orig_idx].astype(np.float32)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        base_verts=base_verts,
        faces=lod["faces"],
        face_parts=lod["face_parts"],
        morph_basis=basis_top,
    )
    print(f"Prepared MPFB2 base cage: V={len(base_verts)}, F={len(lod['faces'])}, morphs={len(basis_top)}")
    return dict(np.load(out_path, allow_pickle=False))


def extract_blender_bases(cache_dir: Path) -> List[Dict]:
    """Run one Blender batch script to extract canonical head topologies from HumanBase, BlenderStudio, CC0 chars, HeldOut & ICT-LOD."""
    meta_json = cache_dir / "extracted_index.json"
    if meta_json.exists():
        return json.loads(meta_json.read_text(encoding="utf-8"))

    cache_dir.mkdir(parents=True, exist_ok=True)
    jobs = {
        "human_base": str(CHAR_TOPO_RAW / "human-base-meshes-v1.4.1/human_base_meshes_bundle.blend"),
        "blender_studio": [
            ("ellie", str(RIG_GRAPH_RAW / "native-head-sources/ellie-v1/ellie-v1.blend"), "GEO-ellie_head", ["eye", "eyebrow", "eyelash"], ["teeth", "tongue"]),
            ("jay", str(RIG_GRAPH_RAW / "native-head-sources/jay-v1/jay-v1.blend"), "GEO-jay_head", ["eye", "eyebrow", "eyelash"], ["teeth", "tongue"]),
            ("phil", str(RIG_GRAPH_RAW / "native-head-sources/phil-v1/phil-v1.blend"), "GEO-phil_head", ["eye", "eyebrow", "eyelash"], ["teeth", "tongue"]),
            ("rex", str(RIG_GRAPH_RAW / "native-head-sources/rex-v1/rex-v1.blend"), "GEO-rex_head", ["eye", "eyebrow", "eyelash"], ["teeth", "tongue"]),
            ("spring", str(RIG_GRAPH_RAW / "native-head-sources/spring-v1/spring.blend"), "GEO-spring_head", ["eye", "eyebrow", "eyelash"], ["teeth", "tongue"]),
            ("victoria", str(RIG_GRAPH_RAW / "native-head-sources/victoria-v1/victoria-v1.blend"), "GEO-victoria_body_upper", ["eye", "eyebrow", "eyelash"], ["teeth", "tongue"]),
        ],
        "held_out": [
            ("amarillo", str(RIG_GRAPH_RAW / "native-head-sources/amarillo-blender-chan/blender-chan-free.blend"), "heldout_cc0"),
            ("rain", str(RIG_GRAPH_RAW / "native-head-sources/rain-v4/rain-v4.blend"), "heldout_ccby"),
            ("snow", str(CHAR_TOPO_RAW / "snow-v2/snow_v02.blend"), "heldout_ccby"),
        ],
        "tiby": [
            ("tiby", str(CHAR_TOPO_RAW / "stylized-probe/TIBY.blend")),
            ("tibyf", str(CHAR_TOPO_RAW / "stylized-probe/TIBYF.blend")),
        ],
        "vitruvian": str(FACE_HEAD_RAW / "vitruvian/native-char.blend"),
        "akane_npz": str(ROOT / "data/archetypes/anime_akane.npz"),
        "ict_npz": str(ROOT / "data/ict/ict_basis.npz"),
        "vipe_extract_dir": str((ROOT / "data/vipe/raw_extract").resolve()),
        "vipe_manifest": str((ROOT / "data/vipe/manifest.json").resolve()),
        "out_dir": str(cache_dir.resolve()),
    }

    tmp = Path(tempfile.mkdtemp(prefix="ar_extract_"))
    cfg_p = tmp / "cfg.json"
    cfg_p.write_text(json.dumps(jobs), encoding="utf-8")

    bscript = f"""
import bpy, bmesh, glob, json, math
import numpy as np
from pathlib import Path
from mathutils import Vector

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
    bmesh.ops.join_triangles(
        bm, faces=bm.faces[:],
        cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False, cmp_materials=False,
        angle_face_threshold=1.05, angle_shape_threshold=1.05,
    )
    bm.to_mesh(mesh)
    bm.free()

def extract_mesh_arrays(objs_with_parts, crop_head_ratio=None, unsubdiv_max_half=780, max_eye_half=160):
    comb_v = []
    comb_f = []
    comb_p = []
    for obj, pid in objs_with_parts:
        me = obj.data
        mw = obj.matrix_world
        tme = bpy.data.meshes.new("tmp_m")
        verts_w = [list(mw @ v.co) for v in me.vertices]
        polys = [list(p.vertices) for p in me.polygons]
        tme.from_pydata(verts_w, [], polys)
        tobj = bpy.data.objects.new("tmp_o", tme)
        bpy.context.scene.collection.objects.link(tobj)

        if crop_head_ratio is not None:
            bm = bmesh.new(); bm.from_mesh(tme)
            zs = [v.co.z for v in bm.verts]
            z_lo, z_hi = min(zs), max(zs)
            z_cut = z_hi - crop_head_ratio * (z_hi - z_lo)
            del_f = [f for f in bm.faces if min(v.co.z for v in f.verts) < z_cut]
            if del_f:
                bmesh.ops.delete(bm, geom=del_f, context="FACES")
            bm.to_mesh(tme); bm.free()

        lim = max_eye_half if pid in (1, 2, -1) else unsubdiv_max_half
        half_est = sum(1 for p in tme.polygons if sum(tme.vertices[vi].co.x for vi in p.vertices)/max(len(p.vertices),1) >= -1e-4)
        if half_est > lim:
            bpy.context.view_layer.objects.active = tobj
            mod = tobj.modifiers.new("Dec", "DECIMATE")
            mod.decimate_type = "UNSUBDIV"
            mod.iterations = 2
            bpy.ops.object.modifier_apply(modifier="Dec")
            _rejoin_quads(tme)
            half_est2 = sum(1 for p in tme.polygons if sum(tme.vertices[vi].co.x for vi in p.vertices)/max(len(p.vertices),1) >= -1e-4)
            if half_est2 > lim * 1.25:
                mod2 = tobj.modifiers.new("Dec2", "DECIMATE")
                mod2.decimate_type = "UNSUBDIV"
                mod2.iterations = 2
                bpy.ops.object.modifier_apply(modifier="Dec2")
                _rejoin_quads(tme)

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
        bpy.data.objects.remove(tobj, do_unlink=True)
        bpy.data.meshes.remove(tme)

    v_arr = np.asarray(comb_v, dtype=np.float32)
    f_arr = np.asarray(comb_f, dtype=np.int32)
    p_arr = np.asarray(comb_p, dtype=np.uint8)
    lo, hi = v_arr.min(0), v_arr.max(0)
    center = (lo + hi) * 0.5
    scale = max(float(np.max(hi - lo) * 0.5 * 1.05), 1e-6)
    v_canon = ((v_arr - center[None, :]) / scale).astype(np.float32)
    return v_canon, f_arr, p_arr

def save_base(bid, family, lic, split, verts, faces, fparts, extra=None):
    p = out_dir / f"{{bid}}.npz"
    kw = dict(vertices=verts, faces=faces, face_parts=fparts)
    if extra:
        kw.update(extra)
    np.savez_compressed(p, **kw)
    q_cnt = int((faces[:, 3] >= 0).sum())
    results.append({{"id": bid, "family": family, "license": lic, "split": split, "npz": str(p), "full_V": len(verts), "full_F": len(faces), "quad_ratio": q_cnt / max(len(faces), 1)}})

# 1. Human Base Meshes v1.4.1 (CC0)
bpy.ops.wm.open_mainfile(filepath=cfg["human_base"])
hb_specs = [
    ("hb_head_anim_real", [("GEO-head_animation_realistic", 0), ("GEO-head_animation_realistic.sclera.L", 1), ("GEO-head_animation_realistic.sclera.R", 2)], None),
    ("hb_head_sculpt_real", [("GEO-head_sculpting_realistic", 0), ("GEO-head_sculpting_realistic.sclera.L", 1), ("GEO-head_sculpting_realistic.sclera.R", 2)], None),
    ("hb_head_stylized", [("GEO-head_stylized", 0), ("GEO-head_stylized.eye.L", 1), ("GEO-head_stylized.eye.R", 2)], None),
    ("hb_head_generic", [("Head - Generic Topology", 0)], None),
    ("hb_body_female_styl", [("GEO-body_female_stylized", 0), ("GEO-body_female_stylized.eye.L", 1), ("GEO-body_female_stylized.eye.R", 2)], 0.14),
    ("hb_body_male_styl", [("GEO-body_male_stylized", 0), ("GEO-body_male_stylized.eye.L", 1), ("GEO-body_male_stylized.eye.R", 2)], 0.14),
    ("hb_body_female_real", [("GEO-body_female_realistic", 0), ("GEO-body_female_realistic.eye.L", 1), ("GEO-body_female_realistic.eye.R", 2)], 0.14),
    ("hb_body_male_real", [("GEO-body_male_realistic", 0), ("GEO-body_male_realistic.eye.L", 1), ("GEO-body_male_realistic.eye.R", 2)], 0.14),
]
for bid, parts_list, crop in hb_specs:
    objs = [(bpy.data.objects[nm], pid) for nm, pid in parts_list if nm in bpy.data.objects]
    if not objs:
        continue
    if crop is not None:
        bm = bmesh.new(); bm.from_mesh(objs[0][0].data)
        bmesh.ops.transform(bm, matrix=objs[0][0].matrix_world, verts=bm.verts)
        zs = [vv.co.z for vv in bm.verts]; z_cut = max(zs) - crop * (max(zs) - min(zs))
        bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < z_cut], context="FACES")
        me0 = bpy.data.meshes.new("crop_skin"); bm.to_mesh(me0); bm.free()
        skin_o = bpy.data.objects.new("crop_skin_o", me0); bpy.context.scene.collection.objects.link(skin_o)
        v, f, fp = extract_mesh_arrays([(skin_o, 0)] + objs[1:], crop_head_ratio=None, unsubdiv_max_half=780)
        bpy.data.objects.remove(skin_o, do_unlink=True); bpy.data.meshes.remove(me0)
    else:
        v, f, fp = extract_mesh_arrays(objs, crop_head_ratio=None, unsubdiv_max_half=780)
    save_base(bid, "human_base", "CC0-1.0", "train", v, f, fp)

# 2. Blender Studio (CC-BY-4.0, training characters only - strict GEO- filter!)
for bid, fpath, head_name, _, _ in cfg["blender_studio"]:
    bpy.ops.wm.open_mainfile(filepath=fpath)
    objs = []
    if head_name in bpy.data.objects:
        head_o = bpy.data.objects[head_name]
        if "victoria" in bid:
            bm = bmesh.new(); bm.from_mesh(head_o.data)
            bmesh.ops.transform(bm, matrix=head_o.matrix_world, verts=bm.verts)
            zs = [vv.co.z for vv in bm.verts]; z_cut = max(zs) - 0.36 * (max(zs) - min(zs))
            bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < z_cut], context="FACES")
            cme = bpy.data.meshes.new("vic_head"); bm.to_mesh(cme); bm.free()
            head_o = bpy.data.objects.new("vic_head_o", cme); bpy.context.scene.collection.objects.link(head_o)
        objs.append((head_o, 0))
    for o in bpy.data.objects:
        if o.type != "MESH" or _is_widget_or_helper(o.name) or not o.name.startswith("GEO-"):
            continue
        nm = o.name.lower()
        if any(k in nm for k in ("eyebrow", "eyelash")):
            objs.append((o, 3))
        elif "eye" in nm:
            objs.append((o, -1))
    if objs:
        v, f, fp = extract_mesh_arrays(objs, crop_head_ratio=None, unsubdiv_max_half=780)
        save_base(f"studio_{{bid}}", "blender_studio", "CC-BY-4.0", "train", v, f, fp)

# 3. Akane CC0 LOD + Vitruvian CC0 LOD
ak = dict(np.load(cfg["akane_npz"], allow_pickle=False))
bpy.ops.wm.read_factory_settings(use_empty=True)
ak_objs = []
for pid in (0, 1, 2, 3):
    m = ak["face_parts"] == pid
    if not m.any(): continue
    sub_f = ak["faces"][m]
    used = np.unique(sub_f[sub_f >= 0])
    rm = {{int(ov): i for i, ov in enumerate(used)}}
    polys = [[rm[int(x)] for x in row if x >= 0] for row in sub_f]
    me = bpy.data.meshes.new(f"ak_{{pid}}"); me.from_pydata(ak["vertices"][used].tolist(), [], polys)
    o = bpy.data.objects.new(f"ak_{{pid}}", me); bpy.context.scene.collection.objects.link(o)
    ak_objs.append((o, pid))
v, f, fp = extract_mesh_arrays(ak_objs, crop_head_ratio=None, unsubdiv_max_half=780)
save_base("cc0_akane_lod", "cc0_anime_char", "CC0-1.0", "train", v, f, fp)

bpy.ops.wm.open_mainfile(filepath=cfg["vitruvian"])
if "cm_vitruvian" in bpy.data.objects:
    vo = bpy.data.objects["cm_vitruvian"]
    bm = bmesh.new(); bm.from_mesh(vo.data)
    bmesh.ops.transform(bm, matrix=vo.matrix_world, verts=bm.verts)
    zs = [vv.co.z for vv in bm.verts]; z_cut = max(zs) - 0.16 * (max(zs) - min(zs))
    bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < z_cut], context="FACES")
    vme = bpy.data.meshes.new("vit_head"); bm.to_mesh(vme); bm.free()
    vho = bpy.data.objects.new("vit_head_o", vme); bpy.context.scene.collection.objects.link(vho)
    bpy.context.view_layer.objects.active = vho
    mod = vho.modifiers.new("Dec", "DECIMATE"); mod.decimate_type = "UNSUBDIV"; mod.iterations = 4
    bpy.ops.object.modifier_apply(modifier="Dec")
    _rejoin_quads(vme)
    v, f, fp = extract_mesh_arrays([(vho, 0)], crop_head_ratio=None, unsubdiv_max_half=780)
    save_base("cc0_vitruvian_lod", "cc0_anime_char", "CC0-1.0", "train", v, f, fp)

# 4. ICT-FaceKit Light (MIT) UNSUBDIV cage + exact vertex mapping
ict = dict(np.load(cfg["ict_npz"], allow_pickle=False))
bpy.ops.wm.read_factory_settings(use_empty=True)
keep_m = (ict["face_parts"] == 0) | (ict["face_parts"] == 1) | (ict["face_parts"] == 2) | (ict["face_parts"] == 3)
ict_neut = ict["neutral"].astype(np.float32)
ict_f = ict["faces"][keep_m]
ict_fp = ict["face_parts"][keep_m]
ict_lod_objs = []
for pid in (0, 1, 2, 3):
    pm = ict_fp == pid
    if not pm.any(): continue
    sub_f = ict_f[pm]
    used = np.unique(sub_f[sub_f >= 0])
    rm = {{int(ov): i for i, ov in enumerate(used)}}
    polys = [[rm[int(x)] for x in row if x >= 0] for row in sub_f]
    me = bpy.data.meshes.new(f"ict_{{pid}}"); me.from_pydata(ict_neut[used].tolist(), [], polys)
    o = bpy.data.objects.new(f"ict_{{pid}}", me); bpy.context.scene.collection.objects.link(o)
    if pid in (0, 1, 2):
        bpy.context.view_layer.objects.active = o
        mod = o.modifiers.new("Dec", "DECIMATE"); mod.decimate_type = "UNSUBDIV"; mod.iterations = 6 if pid == 0 else 4
        bpy.ops.object.modifier_apply(modifier="Dec")
        _rejoin_quads(me)
    ict_lod_objs.append((o, pid, used))

comb_f, comb_p, comb_orig, comb_v = [], [], [], []
for o, pid, used in ict_lod_objs:
    orig_global = np.asarray(used, dtype=np.int32)
    sub_pts = np.asarray([list(vv.co) for vv in o.data.vertices], dtype=np.float32)
    orig_pts = ict_neut[orig_global]
    dmat = np.linalg.norm(sub_pts[:, None, :] - orig_pts[None, :, :], axis=-1)
    nn_idx = orig_global[dmat.argmin(axis=1)]
    base_off = len(comb_v)
    comb_v.extend(sub_pts.tolist())
    comb_orig.extend(nn_idx.tolist())
    for p in o.data.polygons:
        vs = [base_off + int(vi) for vi in p.vertices]
        if len(vs) == 3: comb_f.append([vs[0], vs[1], vs[2], -1]); comb_p.append(pid)
        elif len(vs) == 4: comb_f.append(vs); comb_p.append(pid)
v_arr = np.asarray(comb_v, dtype=np.float32)
lo, hi = v_arr.min(0), v_arr.max(0); center = (lo + hi) * 0.5; scale = float(np.max(hi - lo) * 0.5 * 1.05)
v_canon = ((v_arr - center) / scale).astype(np.float32)
save_base("ict_lod_cage", "ict_lod", "MIT", "template_only", v_canon, np.asarray(comb_f, dtype=np.int32), np.asarray(comb_p, dtype=np.uint8), extra={{"orig_idx": np.asarray(comb_orig, dtype=np.int32)}})

# 5. Strictly Held-Out Zero-Shot Evaluation (amarillo, rain, snow) + Voxel-Remeshed Highpoly Inputs!
for bid, fpath, lic in cfg["held_out"]:
    bpy.ops.wm.open_mainfile(filepath=fpath)
    objs = []
    if bid == "amarillo":
        if "Body Top" in bpy.data.objects:
            bt = bpy.data.objects["Body Top"]
            bm = bmesh.new(); bm.from_mesh(bt.data)
            bmesh.ops.transform(bm, matrix=bt.matrix_world, verts=bm.verts)
            bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < 1.38], context="FACES")
            cme = bpy.data.meshes.new("am_head"); bm.to_mesh(cme); bm.free()
            ho = bpy.data.objects.new("am_head_o", cme); bpy.context.scene.collection.objects.link(ho)
            objs.append((ho, 0))
        for nm, pid in [("Eyes_Rigged", -1), ("Eyebrows", 3), ("Eyelashes", 3)]:
            if nm in bpy.data.objects:
                objs.append((bpy.data.objects[nm], pid))
    elif bid == "rain":
        for o in bpy.data.objects:
            if o.type != "MESH" or _is_widget_or_helper(o.name) or not o.name.startswith("GEO-"):
                continue
            nm = o.name.lower()
            if nm == "geo-rain-head": objs.append((o, 0))
            elif "eyebrow" in nm or "eyelash" in nm: objs.append((o, 3))
            elif nm == "geo-rain-eyes": objs.append((o, -1))
    elif bid == "snow":
        for o in bpy.data.objects:
            if o.type != "MESH" or _is_widget_or_helper(o.name) or not o.name.startswith("GEO-"):
                continue
            nm = o.name.lower()
            if nm == "geo-snow_head": objs.append((o, 0))
            elif nm == "geo-snow_eyebrows": objs.append((o, 3))
            elif nm == "geo-snow_eyes": objs.append((o, -1))
    v_gt, f_gt, fp_gt = extract_mesh_arrays(objs, crop_head_ratio=None, unsubdiv_max_half=780)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    tme = bpy.data.meshes.new("hp_src")
    tme.from_pydata(v_gt.tolist(), [], [[int(x) for x in row if x >= 0] for row in f_gt])
    hpo = bpy.data.objects.new("hp_src", tme); bpy.context.scene.collection.objects.link(hpo)
    bpy.context.view_layer.objects.active = hpo
    smod = hpo.modifiers.new("Sub", "SUBSURF"); smod.levels = 1; smod.render_levels = 1
    bpy.ops.object.modifier_apply(modifier="Sub")
    rmod = hpo.modifiers.new("Vox", "REMESH"); rmod.mode = "VOXEL"; rmod.voxel_size = 0.018; rmod.use_smooth_shade = True
    bpy.ops.object.modifier_apply(modifier="Vox")
    hp_v = np.asarray([list(vv.co) for vv in hpo.data.vertices], dtype=np.float32)
    hp_f = []
    for p in hpo.data.polygons:
        vs = list(p.vertices)
        if len(vs) == 3: hp_f.append([vs[0], vs[1], vs[2], -1])
        elif len(vs) == 4: hp_f.append(vs)
        else:
            for ti in range(1, len(vs)-1): hp_f.append([vs[0], vs[ti], vs[ti+1], -1])
    save_base(f"heldout_{{bid}}", "held_out_eval", lic, "held_out_eval", v_gt, f_gt, fp_gt, extra={{"hp_verts": hp_v, "hp_faces": np.asarray(hp_f, dtype=np.int32)}})

# 6. VIPE Heroes (CC-BY-4.0) quad-recovered from clean raw_extract bare heads!
vipe_m = json.loads(Path(cfg["vipe_manifest"]).read_text(encoding="utf-8"))
split_by_id = {{s["id"]: s["split"] for s in vipe_m["samples"]}}
bpy.ops.wm.read_factory_settings(use_empty=True)
for npz_p in sorted(Path(cfg["vipe_extract_dir"]).glob("*.npz")):
    vid = npz_p.stem
    sp = split_by_id.get(vid, "train")
    vd = np.load(npz_p)
    vv = vd["vertices"].astype(np.float32)
    tt = vd["tris"].astype(np.int32)
    tfp = vd["face_parts"].astype(np.uint8)
    objs = []
    for pid in (0, 1, 2, 3, 4):
        pm = tfp == pid
        if not pm.any(): continue
        sub_t = tt[pm]
        used = np.unique(sub_t)
        rm = {{int(ov): i for i, ov in enumerate(used)}}
        polys = [[rm[int(x)] for x in tri] for tri in sub_t]
        me = bpy.data.meshes.new(f"vp_{{pid}}"); me.from_pydata(vv[used].tolist(), [], polys)
        bm = bmesh.new(); bm.from_mesh(me)
        bmesh.ops.join_triangles(
            bm, faces=bm.faces[:],
            cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False, cmp_materials=False,
            angle_face_threshold=1.05, angle_shape_threshold=1.05,
        )
        bm.to_mesh(me); bm.free()
        o = bpy.data.objects.new(f"vp_{{pid}}", me); bpy.context.scene.collection.objects.link(o)
        objs.append((o, pid))
    if not objs:
        continue
    v_c, f_c, fp_c = extract_mesh_arrays(objs, crop_head_ratio=None, unsubdiv_max_half=780)
    for o, _ in objs:
        me = o.data
        bpy.data.objects.remove(o, do_unlink=True); bpy.data.meshes.remove(me)
    q_ratio = float((f_c[:, 3] >= 0).sum()) / max(len(f_c), 1)
    if q_ratio < 0.72:
        continue
    save_base(vid, "vipe", "CC-BY-4.0", sp, v_c, f_c, fp_c)

meta_p = out_dir / "extracted_index.json"
meta_p.write_text(json.dumps(results, indent=2), encoding="utf-8")
print(f"Extracted {{len(results)}} base heads -> {{meta_p}}")
"""
    spy = tmp / "extract.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True)
    return json.loads(meta_json.read_text(encoding="utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=202612)
    ap.add_argument("--max-seq-len", type=int, default=6144)
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    samples_dir = OUT_DIR / "samples"
    samples_dir.mkdir(exist_ok=True)
    cache_dir = OUT_DIR / "meshes"

    mpfb = prepare_mpfb2_base(cache_dir / "mpfb2_lod_basis.npz")
    extracted = extract_blender_bases(cache_dir)

    tok = QuadStripTokenizer(resolution=128, block_size=8, offset_size=16, half_mode=True)
    rng = np.random.default_rng(args.seed)
    manifest: Dict = {
        "schema": 1,
        "tokenizer": {"resolution": 128, "block_size": 8, "offset_size": 16, "half_mode": True, "vocab_size": tok.vocab_size},
        "max_seq_len": args.max_seq_len,
        "samples": [],
    }
    accepted_counts: Dict[str, int] = {}
    skipped_too_long = 0
    preview_items: List[Dict] = []

    def try_add_sample(
        sid: str,
        family: str,
        topo_id: str,
        lic: str,
        split: str,
        verts: np.ndarray,
        faces: np.ndarray,
        fparts: np.ndarray,
        hp_verts: np.ndarray | None = None,
        hp_faces: np.ndarray | None = None,
    ) -> bool:
        nonlocal skipped_too_long
        box = fit_canonical_box(verts, margin=1.05)
        v_c = box.to_canonical(verts)
        hv, hf, hp = extract_half_head(v_c, faces, fparts, seam_tol=0.004)
        if len(hf) < 80:
            return False
        codes = tok.encode(hv, hf, hp)
        if len(codes) > args.max_seq_len:
            skipped_too_long += 1
            return False

        # Mirror back to canonical symmetric full mesh for exact 8,192-point sampling
        fv, ff, fp = mirror_half_to_full(hv, hf, hp, seam_tol=0.004)
        pts_nrms = sample_surface_points_np(fv, ff, 8192, rng).astype(np.float16)

        out_npz = samples_dir / f"{sid}.npz"
        save_kw = dict(
            tokens=codes,
            pts_nrms=pts_nrms,
            half_verts=hv.astype(np.float32),
            half_faces=hf.astype(np.int32),
            half_parts=hp.astype(np.uint8),
        )
        if hp_verts is not None and hp_faces is not None:
            hp_c = box.to_canonical(hp_verts)
            save_kw["hp_pts_nrms"] = sample_surface_points_np(hp_c, hp_faces, 8192, rng).astype(np.float16)
            save_kw["hp_verts"] = hp_c.astype(np.float32)
            save_kw["hp_faces"] = hp_faces.astype(np.int32)
        np.savez_compressed(out_npz, **save_kw)

        q_ratio = float((hf[:, 3] >= 0).sum()) / len(hf)
        entry = {
            "id": sid,
            "family": family,
            "topology_id": topo_id,
            "license": lic,
            "split": split,
            "npz": f"data/ar_corpus/samples/{sid}.npz",
            "seq_len": int(len(codes)),
            "half_faces": int(len(hf)),
            "quad_ratio": round(q_ratio, 4),
        }
        manifest["samples"].append(entry)
        accepted_counts[family] = accepted_counts.get(family, 0) + 1
        if len([x for x in preview_items if x["family"] == family]) < 2 and split in ("train", "held_out_eval"):
            preview_items.append({"id": sid, "family": family, "verts": fv, "faces": ff, "parts": fp})
        return True

    # 1) MPFB2 CC0: 400 diverse parametric identities (360 train / 20 val / 20 test)
    m_base = mpfb["base_verts"].astype(np.float32)
    m_f = mpfb["faces"]
    m_fp = mpfb["face_parts"]
    m_basis = mpfb["morph_basis"].astype(np.float32)
    # Lock centerline seam X=0 so MPFB2 morphs never drift seam vertices across X=0
    mpfb_seam = np.abs(m_base[:, 0]) < 1e-3
    m_basis[:, mpfb_seam, 0] = 0.0
    n_morphs = len(m_basis)
    for i in range(400):
        split = "train" if i < 360 else ("val" if i < 380 else "test")
        # Sparse combination of 8..16 clean facial morphs with bounded amplitude (0 for i==0 to verify neutral)
        if i == 0:
            v_id = m_base.copy()
        else:
            k_act = int(rng.integers(8, min(17, n_morphs)))
            sel = rng.choice(n_morphs, size=k_act, replace=False)
            w = rng.uniform(-0.55, 0.55, size=k_act).astype(np.float32)
            v_id = m_base + np.tensordot(w, m_basis[sel], axes=(0, 0))
            if float(rng.random()) < 0.5:
                v_id = symmetric_anatomical_warp(v_id, m_fp, m_f, rng, strength=0.65)
        try_add_sample(f"mpfb_{i:04d}", "mpfb2", "mpfb2_base", "CC0-1.0", split, v_id, m_f, m_fp)

    # 2) Human Base Meshes (8 topologies x 25 warps = 200)
    hb_items = [e for e in extracted if e["family"] == "human_base"]
    for item in hb_items:
        d = dict(np.load(item["npz"], allow_pickle=False))
        bv, bf, bfp = d["vertices"], d["faces"], d["face_parts"]
        for i in range(25):
            sp = "train" if i < 22 else ("val" if i == 22 else "test")
            wv = bv if i == 0 else symmetric_anatomical_warp(bv, bfp, bf, rng, strength=0.9)
            try_add_sample(f"{item['id']}_{i:02d}", "human_base", item["id"], item["license"], sp, wv, bf, bfp)

    # 3) Blender Studio Film Characters (6 train topologies x 35 = 210)
    st_items = [e for e in extracted if e["family"] == "blender_studio"]
    for item in st_items:
        d = dict(np.load(item["npz"], allow_pickle=False))
        bv, bf, bfp = d["vertices"], d["faces"], d["face_parts"]
        for i in range(35):
            sp = "train" if i < 31 else ("val" if i < 33 else "test")
            wv = bv if i == 0 else symmetric_anatomical_warp(bv, bfp, bf, rng, strength=0.85)
            try_add_sample(f"{item['id']}_{i:02d}", "blender_studio", item["id"], item["license"], sp, wv, bf, bfp)

    # 4) CC0 Stylized/Anime Characters (akane, tiby, tibyf, vitruvian x 40 = 160)
    cc0_items = [e for e in extracted if e["family"] == "cc0_anime_char"]
    for item in cc0_items:
        d = dict(np.load(item["npz"], allow_pickle=False))
        bv, bf, bfp = d["vertices"], d["faces"], d["face_parts"]
        for i in range(40):
            sp = "train" if i < 34 else ("val" if i < 37 else "test")
            wv = bv if i == 0 else symmetric_anatomical_warp(bv, bfp, bf, rng, strength=1.0)
            try_add_sample(f"{item['id']}_{i:02d}", "cc0_anime_char", item["id"], item["license"], sp, wv, bf, bfp)

    # 5) ICT-FaceKit Light (MIT) UNSUBDIV LOD + 300 PCA identities
    ict_items = [e for e in extracted if e["family"] == "ict_lod"]
    if ict_items:
        ict_cage = dict(np.load(ict_items[0]["npz"], allow_pickle=False))
        ict_basis = dict(np.load(ROOT / "data/ict/ict_basis.npz", allow_pickle=False))
        orig_idx = ict_cage["orig_idx"]
        cf, cfp = ict_cage["faces"], ict_cage["face_parts"]
        neut_sub = ict_basis["neutral"].astype(np.float32)[orig_idx]
        basis_sub = ict_basis["id_basis"].astype(np.float32)[:, orig_idx, :]
        for i in range(300):
            sp = "train" if i < 270 else ("val" if i < 285 else "test")
            sigma = np.linspace(1.2, 0.55, 100, dtype=np.float32)
            w_id = np.clip(rng.normal(0.0, sigma), -2.5, 2.5).astype(np.float32)
            v_id = neut_sub + np.tensordot(w_id, basis_sub, axes=(0, 0))
            try_add_sample(f"ict_lod_{i:04d}", "ict_lod", "ict_lod_cage", "MIT", sp, v_id, cf, cfp)

    # 6) VIPE Heroes (CC-BY-4.0) quad-recovered VRM heads
    vipe_items = [e for e in extracted if e["family"] == "vipe"]
    for item in vipe_items:
        d = dict(np.load(item["npz"], allow_pickle=False))
        try_add_sample(item["id"], "vipe", item["id"], item["license"], item["split"], d["vertices"], d["faces"], d["face_parts"])

    # 7) Strictly Held-Out Zero-Shot Evaluation (amarillo, rain, snow)
    ho_items = [e for e in extracted if e["family"] == "held_out_eval"]
    for item in ho_items:
        d = dict(np.load(item["npz"], allow_pickle=False))
        try_add_sample(
            item["id"], "held_out_eval", item["id"], item["license"], "held_out_eval",
            d["vertices"], d["faces"], d["face_parts"],
            hp_verts=d.get("hp_verts"), hp_faces=d.get("hp_faces"),
        )

    seq_lens = [s["seq_len"] for s in manifest["samples"]]
    manifest["summary"] = {
        "total_samples": len(manifest["samples"]),
        "by_family": accepted_counts,
        "skipped_too_long": skipped_too_long,
        "unique_topologies": len({s["topology_id"] for s in manifest["samples"] if s["split"] != "held_out_eval"}),
        "seq_len_min": int(min(seq_lens)) if seq_lens else 0,
        "seq_len_median": int(np.median(seq_lens)) if seq_lens else 0,
        "seq_len_max": int(max(seq_lens)) if seq_lens else 0,
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("AR Corpus Summary:", json.dumps(manifest["summary"], indent=2))

    # Render Blender wireframe sanity sheet across all families!
    render_sanity_sheet(preview_items, OUT_DIR / "sanity_sheet.png")


def render_sanity_sheet(items: List[Dict], out_png: Path) -> None:
    if not items:
        return
    tmp = Path(tempfile.mkdtemp(prefix="ar_sanity_"))
    in_paths = []
    for idx, it in enumerate(items[:14]):
        p = tmp / f"{idx:02d}.npz"
        np.savez_compressed(p, vertices=it["verts"], faces=it["faces"], parts=it["parts"])
        in_paths.append({"id": it["id"], "family": it["family"], "npz": str(p), "png": str(tmp / f"{idx:02d}.png")})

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
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.15, 0.17, 0.21, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 160.0), ("Fill", (2.0, -2.0, 0.5), 80.0)]:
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
mat_wire = bpy.data.materials.new("Wire"); mat_wire.use_nodes = True
mat_wire.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.04, 0.05, 0.08, 1.0)

for it in items:
    d = np.load(it["npz"])
    v = d["vertices"].astype(np.float32)
    polys = [[int(x) for x in f if x >= 0] for f in d["faces"]]
    me = bpy.data.meshes.new("m"); me.from_pydata(v.tolist(), [], polys)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.materials.append(mat_base); me.materials.append(mat_wire)
    o = bpy.data.objects.new("o", me); sc.collection.objects.link(o)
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
    sheet = Image.new("RGB", (cols * sz, rows * sz), (20, 22, 26))
    draw = ImageDraw.Draw(sheet)
    for i, it in enumerate(in_paths):
        im = Image.open(it["png"]).convert("RGB")
        r, c = divmod(i, cols)
        sheet.paste(im, (c * sz, r * sz))
        draw.rectangle([c * sz + 4, r * sz + 4, c * sz + 220, r * sz + 22], fill=(0, 0, 0))
        draw.text((c * sz + 8, r * sz + 6), f"{it['family']} | {it['id']}", fill=(240, 240, 240))
    sheet.save(out_png)
    print(f"Saved AR corpus sanity sheet: {out_png}")


if __name__ == "__main__":
    main()
