"""Build VIPE Heroes Genesis (CC-BY) anime VRM dataset: hair-on portrait renders + bare-head targets + DINOv2 tokens."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.contracts import (  # noqa: E402
    ARCHETYPE_TO_ID,
    EXPR_CHANNELS,
    PART_TO_ID,
    fit_canonical_box,
)
from total_head.geometry import (  # noqa: E402
    compute_vertex_normals,
    encode_dinov2_images,
    load_dinov2,
    resample_polyline,
)

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
RAW_VIPE_DIR = ROOT / "data/raw/vipe"
OUT_DIR = ROOT / "data/vipe"
VIPE_CATALOG_URL = "https://raw.githubusercontent.com/ToxSam/open-source-avatars/main/data/avatars/vipe-heroes-genesis.json"


def check_vrm_ccby(vrm_bytes: bytes) -> Tuple[bool, str]:
    """Verify binary glTF/VRM header and confirm embedded VRM meta.licenseName == CC_BY."""
    if len(vrm_bytes) < 28 or vrm_bytes[:4] != b"glTF":
        return False, "not_glb"
    clen, ctype = struct.unpack("<I4s", vrm_bytes[12:20])
    if ctype != b"JSON":
        return False, "no_json_chunk"
    j = json.loads(vrm_bytes[20 : 20 + clen])
    vrm = j.get("extensions", {}).get("VRM", {})
    lic = str(vrm.get("meta", {}).get("licenseName", ""))
    if lic != "CC_BY":
        return False, f"unexpected_license:{lic}"
    if len(j.get("meshes", [])) < 1:
        return False, "no_meshes"
    return True, lic


def download_one(item: Dict, out_dir: Path) -> Optional[Dict]:
    idx = item["idx"]
    cid = f"vipe_{idx:04d}"
    dst = out_dir / f"{cid}.vrm"
    url = item["model_file_url"].replace("https://dweb.link/ipfs/", "https://gateway.pinata.cloud/ipfs/")
    if dst.exists() and dst.stat().st_size > 100_000:
        b = dst.read_bytes()
        ok, lic = check_vrm_ccby(b)
        if ok:
            return {"id": cid, "idx": idx, "name": item.get("name"), "path": str(dst), "sha256": hashlib.sha256(b).hexdigest(), "license": lic}

    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TotalHeadResearch/1.0"})
            with urllib.request.urlopen(req, timeout=35) as r:
                b = r.read()
            ok, lic = check_vrm_ccby(b)
            if not ok:
                return None
            dst.write_bytes(b)
            return {"id": cid, "idx": idx, "name": item.get("name"), "path": str(dst), "sha256": hashlib.sha256(b).hexdigest(), "license": lic}
        except Exception:
            time.sleep(0.8 * (attempt + 1))
    return None


def download_vipe_batch(count: int, seed: int) -> List[Dict]:
    RAW_VIPE_DIR.mkdir(parents=True, exist_ok=True)
    catalog_path = RAW_VIPE_DIR / "catalog.json"
    if not catalog_path.exists():
        req = urllib.request.Request(VIPE_CATALOG_URL, headers={"User-Agent": "Mozilla/5.0"})
        catalog_path.write_bytes(urllib.request.urlopen(req, timeout=25).read())
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    for i, item in enumerate(catalog):
        item["idx"] = i

    rng = np.random.default_rng(seed)
    order = rng.permutation(len(catalog))
    selected = [catalog[int(i)] for i in order[: min(len(catalog), count + 40)]]

    records: List[Dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(download_one, it, RAW_VIPE_DIR) for it in selected]
        for fut in concurrent.futures.as_completed(futs):
            res = fut.result()
            if res is not None:
                records.append(res)
                if len(records) >= count:
                    break
    records.sort(key=lambda r: r["idx"])
    return records[:count]


def blender_process_vipe_batch(jobs_json: Path) -> None:
    script = f"""
import bpy, bmesh, json, math, shutil, tempfile
import numpy as np
from pathlib import Path
from mathutils import Vector, Matrix

jobs = json.loads(open({str(jobs_json)!r}, "r").read())
yaws = jobs["yaws"]
res = jobs["res"]
tmp_dir = Path(tempfile.mkdtemp(prefix="vipe_proc_"))

def setup_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x = res
    sc.render.resolution_y = res
    sc.render.image_settings.file_format = "PNG"
    sc.display.shading.light = "FLAT"
    sc.display.shading.color_type = "TEXTURE"
    sc.world = bpy.data.worlds.new("W")
    sc.world.color = (0.16, 0.18, 0.22)
    cam_d = bpy.data.cameras.new("Cam")
    cam_d.lens = 50.0
    cam_o = bpy.data.objects.new("Cam", cam_d)
    sc.collection.objects.link(cam_o)
    sc.camera = cam_o
    return sc, cam_o

def extract_bare_head(obj, head_z):
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    vgs = {{g.index: g.name for g in obj.vertex_groups}}
    basis = me.shape_keys.key_blocks[0].data
    kbs = me.shape_keys.key_blocks[1:]

    visited = set()
    comps = []
    for f in bm.faces:
        if f.index in visited:
            continue
        st = [f]; visited.add(f.index); fl = []; vs = set()
        while st:
            cf = st.pop(); fl.append(cf)
            for v in cf.verts:
                vs.add(v.index)
                for lf in v.link_faces:
                    if lf.index not in visited:
                        visited.add(lf.index); st.append(lf)
        comps.append((vs, fl))

    seen_sigs = set()
    keep_faces = {{}}  # face_index -> part_id (0=skin,1=eye_l,2=eye_r,3=brow_lash,4=oral)
    for vs, fl in sorted(comps, key=lambda x: -len(x[0])):
        pts = np.array([me.vertices[vi].co[:] for vi in vs], dtype=np.float32)
        if pts[:, 2].max() < head_z - 0.13:
            continue
        head_w = 0.0; tot_w = 0.0
        for vi in vs:
            for g in me.vertices[vi].groups:
                nm = vgs[g.group].lower()
                tot_w += g.weight
                if "head" in nm or "neck" in nm:
                    head_w += g.weight
        if tot_w > 0 and head_w / tot_w < 0.7:
            continue
        act = [ki for ki, kb in enumerate(kbs) if any((kb.data[vi].co - basis[vi].co).length > 1e-4 for vi in vs)]
        if not act:
            continue
        # Deduplicate exact overlay/outline shells by (len(vs), rounded centroid)
        sig = (len(vs), round(float(pts[:,0].mean()), 3), round(float(pts[:,1].mean()), 3), round(float(pts[:,2].mean()), 3))
        if sig in seen_sigs:
            continue
        seen_sigs.add(sig)

        # Classify semantic part based on active blendshape indices & position (note: pre-Z180, face points +Y)
        cx = float(pts[:, 0].mean())
        cz = float(pts[:, 2].mean())
        act_set = set(act)
        if len(vs) > 350 and (0 in act_set) and (5 in act_set or 6 in act_set):
            pid = 0  # head skin
        elif any(k in act_set for k in (8, 9, 10, 11)) or ((5 in act_set or 6 in act_set) and 0 not in act_set and cz < head_z + 0.07):
            # After Z-180 rotation, X_canon = -X_raw. So raw X < 0 -> canon +X (anatomical left) -> eye_left(1)
            if (5 in act_set or 6 in act_set) and len(vs) > 55 and 8 not in act_set:
                pid = 3  # eyelid/eyelash ring
            else:
                pid = 1 if cx < 0 else 2
        elif cz > head_z + 0.04 and all(k >= 12 for k in act_set):
            pid = 3  # eyebrow
        elif any(k in act_set for k in (0, 1, 2, 3, 4)) and cz < head_z - 0.01:
            pid = 4  # oral
        else:
            pid = 3 if cz >= head_z else 4

        for cf in fl:
            keep_faces[cf.index] = pid

    # Extract kept submesh in world coords, rotated 180 deg around Z so face points -Y, +Z up
    kept_fis = sorted(keep_faces.keys())
    old_to_new = {{}}
    new_verts = []
    new_tris = []
    face_parts = []
    for fi in kept_fis:
        f = bm.faces[fi]
        # Triangulate fan
        v_ids = []
        for v in f.verts:
            if v.index not in old_to_new:
                old_to_new[v.index] = len(new_verts)
                co = obj.matrix_world @ v.co
                # Rotate 180 around Z -> (-x, -y, z)
                new_verts.append([-co.x, -co.y, co.z])
            v_ids.append(old_to_new[v.index])
        pid = keep_faces[fi]
        for ti in range(1, len(v_ids) - 1):
            new_tris.append([v_ids[0], v_ids[ti], v_ids[ti + 1]])
            face_parts.append(pid)

    nv = np.asarray(new_verts, dtype=np.float32)
    nt = np.asarray(new_tris, dtype=np.int32)
    fp = np.asarray(face_parts, dtype=np.uint8)

    # Extract expression deltas for kept vertices (in rotated -Y front frame)
    # VRM targets order: 0..4 vowels (0=a), 5=blink_l?, 6=blink_r?, 8=lookup, 9=lookdown, 10=lookright, 11=lookleft, 12=joy
    # Note: verify L/R laterality directly by vertex X!
    deltas = np.zeros((10, len(nv), 3), dtype=np.float32)
    mask = np.zeros((10, len(nv)), dtype=bool)
    rev_map = {{old_i: new_i for old_i, new_i in old_to_new.items()}}

    def read_sk(sk_idx):
        arr = np.zeros((len(nv), 3), dtype=np.float32)
        m = np.ones(len(nv), dtype=bool)
        if sk_idx >= len(kbs):
            return arr, np.zeros(len(nv), dtype=bool)
        kb = kbs[sk_idx].data
        for old_i, new_i in rev_map.items():
            d = (obj.matrix_world @ kb[old_i].co) - (obj.matrix_world @ basis[old_i].co)
            dx, dy, dz = -d.x, -d.y, d.z
            if not (math.isfinite(dx) and math.isfinite(dy) and math.isfinite(dz)) or (dx*dx+dy*dy+dz*dz) > 0.25:
                m[new_i] = False
            else:
                arr[new_i] = (dx, dy, dz)
        return arr, m

    # Determine which of sk 5 vs 6 moves canon +X (eye_left) vs -X (eye_right)
    d5, m5 = read_sk(5)
    d6, m6 = read_sk(6)
    x5 = float((nv[m5 & (np.linalg.norm(d5, axis=1) > 1e-3), 0].mean())) if (np.linalg.norm(d5, axis=1) > 1e-3).any() else 1.0
    if x5 >= 0:
        deltas[0], mask[0] = d5, m5  # blink_l (+X)
        deltas[1], mask[1] = d6, m6  # blink_r (-X)
    else:
        deltas[0], mask[0] = d6, m6
        deltas[1], mask[1] = d5, m5
    deltas[2], mask[2] = read_sk(0)    # jaw_open (a)
    deltas[3], mask[3] = read_sk(12)   # smile_l/joy
    deltas[4], mask[4] = read_sk(12)   # smile_r/joy
    deltas[5], mask[5] = read_sk(15)   # brow_up/fun
    deltas[6], mask[6] = read_sk(11)   # look_left
    deltas[7], mask[7] = read_sk(10)   # look_right
    deltas[8], mask[8] = read_sk(8)    # look_up
    deltas[9], mask[9] = read_sk(9)    # look_down

    bm.free()
    return nv, nt, fp, deltas, mask

for item in jobs["items"]:
    sc, cam = setup_scene()
    glb = tmp_dir / (item["id"] + ".glb")
    shutil.copy2(item["vrm_path"], glb)
    bpy.ops.import_scene.gltf(filepath=str(glb))

    head_z = 1.38
    for o in bpy.data.objects:
        if o.type == "ARMATURE":
            for b in o.data.bones:
                if b.name.lower() == "head":
                    head_z = (o.matrix_world @ b.head_local).z
    center = Vector((0.0, 0.0, head_z + 0.09))

    # Render full-color hair-on portrait views (before stripping; VIPE faces +Y so camera yaw around +Y)
    dist = 0.65
    for vi, yaw in enumerate(yaws):
        rad = math.radians(yaw)
        # Facing +Y, yaw +35 deg views anatomical left (+X after Z-180, i.e. -X before Z-180)
        cam.location = center + Vector((-dist * math.sin(rad), dist * math.cos(rad), 0.0))
        cam.rotation_euler = (center - cam.location).normalized().to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = item["render_paths"][vi]
        bpy.ops.render.render(write_still=True)

    # Extract bare head from shape-key mesh
    target_obj = None
    for o in bpy.data.objects:
        if o.type == "MESH" and o.data.shape_keys and len(o.data.shape_keys.key_blocks) > 1:
            target_obj = o
            break
    nv, nt, fp, deltas, mask = extract_bare_head(target_obj, head_z)

    # Optional sanity bare render (already rotated to -Y front in world)
    if item.get("bare_render_path"):
        for o in list(bpy.data.objects):
            if o != cam:
                bpy.data.objects.remove(o, do_unlink=True)
        bme = bpy.data.meshes.new("Bare")
        bme.from_pydata(nv.tolist(), [], nt.tolist())
        bme.polygons.foreach_set("use_smooth", [True] * len(bme.polygons))
        bo = bpy.data.objects.new("Bare", bme)
        sc.collection.objects.link(bo)
        sc.display.shading.light = "STUDIO"
        sc.display.shading.color_type = "MATERIAL"
        bcenter = Vector(nv.mean(axis=0).tolist())
        cam.location = bcenter + Vector((0.0, -0.65, 0.0))
        cam.rotation_euler = (bcenter - cam.location).normalized().to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = item["bare_render_path"]
        bpy.ops.render.render(write_still=True)

    np.savez_compressed(
        item["raw_extract_path"],
        vertices=nv,
        tris=nt,
        face_parts=fp,
        deltas=deltas.astype(np.float16),
        mask=mask,
    )
    glb.unlink(missing_ok=True)
shutil.rmtree(tmp_dir, ignore_errors=True)
"""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(script)
        py_path = Path(f.name)
    try:
        subprocess.run(
            [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(py_path)],
            check=True,
        )
    finally:
        py_path.unlink(missing_ok=True)


def extract_vipe_landmarks(verts_canon: np.ndarray, tris: np.ndarray, face_parts: np.ndarray, deltas_canon: np.ndarray) -> np.ndarray:
    """Derive 58 canonical facial boundary landmarks from VIPE bare head + blink/jaw/brow parts."""
    lm = np.zeros((58, 3), dtype=np.float32)

    def fit_arc_from_pts(pts: np.ndarray, n_pts: int, upper: bool) -> np.ndarray:
        if len(pts) < 3:
            return np.zeros((n_pts, 3), dtype=np.float32)
        xs = np.linspace(pts[:, 0].min(), pts[:, 0].max(), n_pts)
        # Bin by X and take upper (max Z) or lower (min Z) ridge
        out = []
        step = (pts[:, 0].max() - pts[:, 0].min()) / max(n_pts - 1, 1)
        for xq in xs:
            near = pts[np.abs(pts[:, 0] - xq) <= max(step * 1.1, 0.02)]
            if len(near) == 0:
                near = pts[np.argsort(np.abs(pts[:, 0] - xq))[:2]]
            idx = int(np.argmax(near[:, 2]) if upper else np.argmin(near[:, 2]))
            out.append(near[idx])
        return np.asarray(out, dtype=np.float32)

    # Left eye (+X): blink_l = deltas_canon[0]
    blink_l_mag = np.linalg.norm(deltas_canon[0], axis=1)
    el_pts = verts_canon[blink_l_mag > 0.008]
    if len(el_pts) < 8:
        el_v = np.unique(tris[face_parts == PART_TO_ID["eye_left"]].ravel())
        el_pts = verts_canon[el_v]
    lm[0:9] = fit_arc_from_pts(el_pts, 9, upper=True)
    # Lower lid of left eye: use eye_left bottom boundary (blink_l mostly moves upper lid)
    el_eye_v = np.unique(tris[face_parts == PART_TO_ID["eye_left"]].ravel())
    el_base = verts_canon[el_eye_v] if len(el_eye_v) >= 6 else el_pts
    lm[9:18] = fit_arc_from_pts(el_base, 9, upper=False)

    # Right eye (-X): blink_r = deltas_canon[1], medial-to-lateral (decreasing X)
    blink_r_mag = np.linalg.norm(deltas_canon[1], axis=1)
    er_pts = verts_canon[blink_r_mag > 0.008]
    if len(er_pts) < 8:
        er_v = np.unique(tris[face_parts == PART_TO_ID["eye_right"]].ravel())
        er_pts = verts_canon[er_v]
    lm[18:27] = fit_arc_from_pts(er_pts, 9, upper=True)[::-1]
    er_eye_v = np.unique(tris[face_parts == PART_TO_ID["eye_right"]].ravel())
    er_base = verts_canon[er_eye_v] if len(er_eye_v) >= 6 else er_pts
    lm[27:36] = fit_arc_from_pts(er_base, 9, upper=False)[::-1]

    # Brows: brow_lash vertices with Z above eye height
    brow_v = np.unique(tris[face_parts == PART_TO_ID["brow_lash"]].ravel())
    eye_z_max = max(float(lm[0:9, 2].max()), float(lm[18:27, 2].max()), 0.0)
    bpts = verts_canon[brow_v]
    bpts = bpts[bpts[:, 2] > eye_z_max + 0.02]
    bl = bpts[bpts[:, 0] > 0.02]
    br = bpts[bpts[:, 0] < -0.02]
    if len(bl) >= 3:
        lm[36:41] = resample_polyline(bl[np.argsort(bl[:, 0])], 5)
    if len(br) >= 3:
        lm[41:46] = resample_polyline(br[np.argsort(-br[:, 0])], 5)

    # Mouth outer (12): oral vertices or jaw-open active skin rim
    oral_v = np.unique(tris[face_parts == PART_TO_ID["oral"]].ravel())
    if len(oral_v) >= 12:
        mpts = verts_canon[oral_v]
        # Take front-most 16 vertices around lip contour ordered by angle in XZ plane
        front = mpts[np.argsort(mpts[:, 1])[: min(24, len(mpts))]]
        c_xz = front[:, [0, 2]].mean(axis=0)
        ang = np.arctan2(front[:, 2] - c_xz[1], front[:, 0] - c_xz[0])
        ordered = front[np.argsort(ang)]
        lm[46:58] = resample_polyline(np.vstack([ordered, ordered[:1]]), 13)[:12]
    return lm


def sample_surface_points(verts: np.ndarray, tris: np.ndarray, face_parts: np.ndarray, n_pts: int, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Uniform area-weighted surface point sampling (N, 3) + vertex normals (N, 3) + part IDs (N,)."""
    v0 = verts[tris[:, 0]]
    v1 = verts[tris[:, 1]]
    v2 = verts[tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    areas = 0.5 * np.linalg.norm(fn, axis=1)
    valid = areas > 1e-10
    probs = np.where(valid, areas, 0.0)
    probs = probs / probs.sum()
    idx = rng.choice(len(tris), size=n_pts, replace=True, p=probs)
    r1 = np.sqrt(rng.random(n_pts, dtype=np.float32))
    r2 = rng.random(n_pts, dtype=np.float32)
    b0 = 1.0 - r1
    b1 = r1 * (1.0 - r2)
    b2 = r1 * r2
    pts = b0[:, None] * v0[idx] + b1[:, None] * v1[idx] + b2[:, None] * v2[idx]
    vnorms = compute_vertex_normals(verts, tris)
    nrms = b0[:, None] * vnorms[tris[idx, 0]] + b1[:, None] * vnorms[tris[idx, 1]] + b2[:, None] * vnorms[tris[idx, 2]]
    nrms = nrms / np.linalg.norm(nrms, axis=1, keepdims=True).clip(min=1e-8)
    parts = face_parts[idx]
    return pts.astype(np.float32), nrms.astype(np.float32), parts.astype(np.uint8)


def load_existing_vipe() -> List[Dict]:
    """Load and verify all already-downloaded CC-BY VIPE VRMs under data/raw/vipe/*.vrm."""
    records: List[Dict] = []
    for p in sorted(RAW_VIPE_DIR.glob("vipe_*.vrm")):
        if p.stat().st_size < 100_000:
            continue
        b = p.read_bytes()
        ok, lic = check_vrm_ccby(b)
        if not ok:
            continue
        idx = int(p.stem.split("_")[1])
        records.append(
            {
                "id": p.stem,
                "idx": idx,
                "name": p.stem,
                "path": str(p),
                "sha256": hashlib.sha256(b).hexdigest(),
                "license": lic,
            }
        )
    records.sort(key=lambda r: r["idx"])
    return records


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--count", type=int, default=240)
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--res", type=int, default=256)
    p.add_argument("--sanity", action="store_true")
    p.add_argument("--skip-tokens", action="store_true")
    p.add_argument("--use-existing", action="store_true")
    args = p.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    records = load_existing_vipe() if args.use_existing else download_vipe_batch(args.count, args.seed)
    print(f"Verified CC-BY VIPE VRMs ready: {len(records)}")

    yaws = [0.0, -35.0, 35.0]
    renders_dir = OUT_DIR / "renders"
    samples_dir = OUT_DIR / "samples"
    raw_ext_dir = OUT_DIR / "raw_extract"
    renders_dir.mkdir(exist_ok=True)
    samples_dir.mkdir(exist_ok=True)
    raw_ext_dir.mkdir(exist_ok=True)

    jobs = []
    manifest_samples = []
    n_total = len(records)
    for rank, rec in enumerate(records):
        cid = rec["id"]
        if rank < int(n_total * 0.833):
            split = "train"
        elif rank < int(n_total * 0.916):
            split = "val"
        else:
            split = "test"

        r_paths = [str((renders_dir / f"{cid}_v{vi}.png").resolve()) for vi in range(len(yaws))]
        raw_ext = raw_ext_dir / f"{cid}.npz"
        bare_r = str((renders_dir / f"{cid}_bare.png").resolve()) if (args.sanity and rank < 4) else None
        if not raw_ext.exists() or any(not Path(rp).exists() for rp in r_paths) or (bare_r and not Path(bare_r).exists()):
            jobs.append(
                {
                    "id": cid,
                    "vrm_path": str(Path(rec["path"]).resolve()),
                    "render_paths": r_paths,
                    "raw_extract_path": str(raw_ext.resolve()),
                    "bare_render_path": bare_r,
                }
            )
        manifest_samples.append(
            {
                "id": cid,
                "split": split,
                "archetype": "anime_sheet",
                "sha256": rec["sha256"],
                "license": rec["license"],
                "renders": [str(Path(rp).relative_to(ROOT)) for rp in r_paths],
                "npz": f"data/vipe/samples/{cid}.npz",
                "raw_extract": str(raw_ext.relative_to(ROOT)),
            }
        )

    if jobs:
        print(f"Processing {len(jobs)} VIPE VRMs in Blender...")
        batch_sz = 30
        for b0 in range(0, len(jobs), batch_sz):
            payload = {"res": args.res, "yaws": yaws, "items": jobs[b0 : b0 + batch_sz]}
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as jf:
                json.dump(payload, jf)
                jpath = Path(jf.name)
            try:
                blender_process_vipe_batch(jpath)
            finally:
                jpath.unlink(missing_ok=True)

    # Canonicalize & sample 4096 surface points + 58 landmarks per VIPE character
    rng = np.random.default_rng(args.seed + 77)
    for s in manifest_samples:
        npz_path = ROOT / s["npz"]
        if npz_path.exists():
            continue
        raw = dict(np.load(ROOT / s["raw_extract"], allow_pickle=False))
        verts = raw["vertices"].astype(np.float32)
        tris = raw["tris"].astype(np.int32)
        fp = raw["face_parts"].astype(np.uint8)
        deltas = raw["deltas"].astype(np.float32)
        mask = raw["mask"].astype(bool)

        box = fit_canonical_box(verts, margin=1.06)
        verts_c = box.to_canonical(verts)
        deltas_c = deltas / np.float32(box.scale)
        landmarks = extract_vipe_landmarks(verts_c, tris, fp, deltas_c)
        surf_pts, surf_nrms, surf_parts = sample_surface_points(verts_c, tris, fp, 4096, rng)

        np.savez_compressed(
            npz_path,
            surf_pts=surf_pts.astype(np.float16),
            surf_nrms=surf_nrms.astype(np.float16),
            surf_parts=surf_parts,
            landmarks=landmarks.astype(np.float32),
            box_center=box.center,
            box_scale=np.float32(box.scale),
            archetype_id=np.int64(ARCHETYPE_TO_ID["anime_sheet"]),
        )

    manifest = {"schema": 1, "source": "ToxSam/open-source-avatars (VIPE Heroes Genesis)", "license": "CC-BY-4.0", "yaws": yaws, "samples": manifest_samples}
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if args.sanity:
        from PIL import Image, ImageDraw

        n_show = min(4, len(manifest_samples))
        tile = args.res
        sheet = Image.new("RGB", (tile * 4, tile * n_show), (20, 22, 26))
        draw = ImageDraw.Draw(sheet)
        for ri in range(n_show):
            s = manifest_samples[ri]
            for ci, rp in enumerate(s["renders"]):
                sheet.paste(Image.open(ROOT / rp).convert("RGB"), (ci * tile, ri * tile))
            bare_p = renders_dir / f"{s['id']}_bare.png"
            if bare_p.exists():
                sheet.paste(Image.open(bare_p).convert("RGB"), (3 * tile, ri * tile))
            draw.text((8, ri * tile + 8), s["id"], fill=(255, 255, 255))
        sheet_path = OUT_DIR / "sanity_sheet.png"
        sheet.save(sheet_path)
        print("Saved sanity sheet:", sheet_path)

    if not args.skip_tokens:
        tok_dir = OUT_DIR / "tokens"
        tok_dir.mkdir(exist_ok=True)
        pending = [s for s in manifest_samples if not (tok_dir / f"{s['id']}.npz").exists()]
        if pending:
            print(f"Encoding {len(pending)} VIPE samples with DINOv2 ViT-L/14...")
            net = load_dinov2("cuda")
            img_paths = [ROOT / rp for s in pending for rp in s["renders"]]
            patches, cls_tok = encode_dinov2_images(net, img_paths, batch_size=32)
            k = len(yaws)
            for si, s in enumerate(pending):
                np.savez_compressed(
                    tok_dir / f"{s['id']}.npz",
                    patches=patches[si * k : (si + 1) * k],
                    cls=cls_tok[si * k : (si + 1) * k],
                    yaws=np.asarray(yaws, dtype=np.float32),
                )
            del net


if __name__ == "__main__":
    main()
