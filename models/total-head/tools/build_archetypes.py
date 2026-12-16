"""Build Gold Master Quad Archetypes:
  1. Archetype A: anime_akane (CC0-1.0) from PC_akane.blend (quad face + separated multi-layer eyes + verified morphs)
  2. Archetype B: ict_globe (MIT) from ICT-FaceKit Light (quad head + separated eyeballs + 53 ARKit morphs)
Renders Blender verification sheets (neutral, wireframe, blink closed, gaze, jaw open) for both.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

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
    extract_edges_from_faces,
    extract_ict_landmarks,
    padded_quads_to_tris,
    resample_polyline,
)

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
AKANE_BLEND = (Path(__file__).resolve().parents[3] / "research/character-topo/data/raw/akane/PC_akane.blend")
ICT_BASIS = ROOT / "data/ict/ict_basis.npz"
ARCH_DIR = ROOT / "data/archetypes"


def extract_akane_archetype() -> Path:
    out_npz = ARCH_DIR / "anime_akane.npz"
    out_blend = ARCH_DIR / "anime_akane.blend"
    out_png = ARCH_DIR / "akane_verify.png"
    ARCH_DIR.mkdir(parents=True, exist_ok=True)

    script = f"""
import bpy, bmesh, json, math, tempfile
import numpy as np
from pathlib import Path
from mathutils import Vector

bpy.ops.wm.open_mainfile(filepath={str(AKANE_BLEND)!r})
obj = bpy.data.objects["Body"]
me = obj.data
kbs = me.shape_keys.key_blocks
basis = kbs[0].data

# Identify connected components of Body
bm = bmesh.new()
bm.from_mesh(me)
bm.verts.ensure_lookup_table()
bm.faces.ensure_lookup_table()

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

pupil_kb = kbs["PUPIL_left"].data
blink_kb = kbs["blink"].data
smile_kb = kbs["smile"].data
brow_kb = kbs["eyebrows_downward"].data

keep_faces = {{}}
for vs, fl in comps:
    ys = [basis[i].co.y for i in vs]
    xs = [basis[i].co.x for i in vs]
    zs = [basis[i].co.z for i in vs]
    mats = set(me.materials[f.material_index].name for f in fl)
    # Exclude hidden backup eye cards tucked inside the head (all verts Y > -0.025 and small)
    if max(ys) > -0.025 and len(vs) < 120:
        continue
    # Exclude hair cap EX3_Hair if it covers full cranium (keep only brows if needed; wait: comp 4 is scalp/hair cap Z=[1.213..1.372] EX3_Hair)
    if mats == {{"EX3_Hair"}} and len(vs) > 100:
        continue

    p_mv = sum(1 for i in vs if (pupil_kb[i].co - basis[i].co).length > 1e-4)
    b_mv = sum(1 for i in vs if (blink_kb[i].co - basis[i].co).length > 1e-4)
    br_mv = sum(1 for i in vs if (brow_kb[i].co - basis[i].co).length > 1e-4)
    cx = sum(xs) / len(xs)
    cz = sum(zs) / len(zs)

    if len(vs) >= 150:
        pid = 0  # skin (face + ears)
    elif p_mv > 0:
        pid = 1 if cx >= 0 else 2  # eye_left (+X) / eye_right (-X)
    elif b_mv > 0 or br_mv > 0 or cz > 1.245:
        pid = 3  # brow_lash (eyelids/lashes/brows)
    elif cz < 1.225:
        pid = 4  # oral (mouth/lips/teeth)
    else:
        pid = 0

    for f in fl:
        keep_faces[f.index] = pid

kept_fis = sorted(keep_faces.keys())
old_to_new = {{}}
new_verts = []
new_faces = []
face_parts = []
vert_parts = []

uv_layer = bm.loops.layers.uv.active
vert_uv = {{}}

for fi in kept_fis:
    f = bm.faces[fi]
    pid = keep_faces[fi]
    f_idx = []
    for l in f.loops:
        vi = l.vert.index
        if vi not in old_to_new:
            old_to_new[vi] = len(new_verts)
            co = obj.matrix_world @ basis[vi].co
            new_verts.append([co.x, co.y, co.z])
            vert_parts.append(pid)
            if uv_layer is not None:
                vert_uv[old_to_new[vi]] = [l[uv_layer].uv.x, l[uv_layer].uv.y]
        f_idx.append(old_to_new[vi])
    if len(f_idx) <= 4:
        padded = f_idx + [-1] * (4 - len(f_idx))
        new_faces.append(padded)
        face_parts.append(pid)
    else:
        for ti in range(1, len(f_idx) - 1):
            new_faces.append([f_idx[0], f_idx[ti], f_idx[ti + 1], -1])
            face_parts.append(pid)

nv = np.asarray(new_verts, dtype=np.float32)
nf = np.asarray(new_faces, dtype=np.int32)
fp = np.asarray(face_parts, dtype=np.uint8)
vp = np.asarray(vert_parts, dtype=np.uint8)
uv_arr = np.zeros((len(nv), 2), dtype=np.float32)
for vi, uv in vert_uv.items():
    uv_arr[vi] = uv

# Extract 10 standard expression deltas
# ('blink_l', 'blink_r', 'jaw_open', 'smile_l', 'smile_r', 'brow_up', 'look_left', 'look_right', 'look_up', 'look_down')
sk_map = [
    ("EYE_close.L", 1.0),
    ("EYE_close.R", 1.0),
    ("A", 1.0),
    ("smile", 1.0),
    ("smile", 1.0),
    ("eyebrows_downward", -1.0),
    ("PUPIL_left", 1.0),
    ("PUPIL_right", 1.0),
    ("PUPIL_top", 1.0),
    ("PUPIL_under", 1.0),
]
rev = {{oi: ni for oi, ni in old_to_new.items()}}
expr_deltas = np.zeros((10, len(nv), 3), dtype=np.float32)
for ci, (sk_name, sign) in enumerate(sk_map):
    kb = kbs[sk_name].data
    for oi, ni in rev.items():
        d = (obj.matrix_world @ kb[oi].co) - (obj.matrix_world @ basis[oi].co)
        expr_deltas[ci, ni] = [sign * d.x, sign * d.y, sign * d.z]
    # Split smile_l (+X) and smile_r (-X) cleanly
    if ci == 3:
        expr_deltas[ci, nv[:, 0] < -0.002] = 0.0
    elif ci == 4:
        expr_deltas[ci, nv[:, 0] > 0.002] = 0.0

bm.free()

# Save raw pre-canonical arrays for Python post-processing & canonicalization
np.savez_compressed(
    {str(ARCH_DIR / "akane_raw_tmp.npz")!r},
    vertices=nv,
    faces=nf,
    face_parts=fp,
    vert_parts=vp,
    uv=uv_arr,
    expr_deltas=expr_deltas,
)
"""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(script)
        py_path = Path(f.name)
    try:
        subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(py_path)], check=True)
    finally:
        py_path.unlink(missing_ok=True)

    raw = dict(np.load(ARCH_DIR / "akane_raw_tmp.npz", allow_pickle=False))
    (ARCH_DIR / "akane_raw_tmp.npz").unlink(missing_ok=True)

    nv = raw["vertices"].astype(np.float32)
    faces = raw["faces"].astype(np.int32)
    fp = raw["face_parts"].astype(np.uint8)
    vp = raw["vert_parts"].astype(np.uint8)
    uv = raw["uv"].astype(np.float32)
    expr_deltas = raw["expr_deltas"].astype(np.float32)

    box = fit_canonical_box(nv, margin=1.06)
    nv_c = box.to_canonical(nv)
    expr_c = expr_deltas / np.float32(box.scale)
    tris = padded_quads_to_tris(faces)
    normals = compute_vertex_normals(nv_c, tris)
    edges = extract_edges_from_faces(faces)

    # Extract 58 canonical landmarks from Akane's eyelid/brow/mouth curves
    lm = extract_landmarks_from_archetype(nv_c, vp, expr_c)

    np.savez_compressed(
        out_npz,
        archetype_id=np.int64(ARCHETYPE_TO_ID["anime_sheet"]),
        vertices=nv_c.astype(np.float32),
        normals=normals.astype(np.float32),
        faces=faces,
        tris=tris,
        edges=edges,
        uv=uv,
        face_parts=fp,
        vert_parts=vp,
        expr_deltas=expr_c.astype(np.float32),
        landmarks=lm.astype(np.float32),
        box_center=box.center,
        box_scale=np.float32(box.scale),
    )
    print(f"Saved Archetype A: {out_npz} (V={len(nv_c)}, F={len(faces)}, quads={(faces[:,3]>=0).sum()}, tris={(faces[:,3]<0).sum()})")
    render_archetype_verify(out_npz, out_png, out_blend)
    return out_npz


def extract_landmarks_from_archetype(verts: np.ndarray, vert_parts: np.ndarray, expr_deltas: np.ndarray) -> np.ndarray:
    """Derive 58 canonical landmarks on Akane from blink-active eyelid rims, brows, and mouth."""
    lm = np.zeros((58, 3), dtype=np.float32)

    def arc_from_pts(pts: np.ndarray, n: int, upper: bool) -> np.ndarray:
        xs = np.linspace(pts[:, 0].min(), pts[:, 0].max(), n)
        step = (pts[:, 0].max() - pts[:, 0].min()) / max(n - 1, 1)
        out = []
        for xq in xs:
            near = pts[np.abs(pts[:, 0] - xq) <= max(step * 1.15, 0.025)]
            if len(near) == 0:
                near = pts[np.argsort(np.abs(pts[:, 0] - xq))[:2]]
            idx = int(np.argmax(near[:, 2]) if upper else np.argmin(near[:, 2]))
            out.append(near[idx])
        return np.asarray(out, dtype=np.float32)

    # Blink_L moves left eyelids (+X) and eye_left cards; take brow_lash vertices moved by blink_l
    bl_mask = (np.linalg.norm(expr_deltas[0], axis=1) > 0.01) & (vert_parts == PART_TO_ID["brow_lash"])
    if bl_mask.sum() < 12:
        bl_mask = np.linalg.norm(expr_deltas[0], axis=1) > 0.01
    el_pts = verts[bl_mask]
    lm[0:9] = arc_from_pts(el_pts, 9, upper=True)
    lm[9:18] = arc_from_pts(verts[vert_parts == PART_TO_ID["eye_left"]], 9, upper=False)

    br_mask = (np.linalg.norm(expr_deltas[1], axis=1) > 0.01) & (vert_parts == PART_TO_ID["brow_lash"])
    if br_mask.sum() < 12:
        br_mask = np.linalg.norm(expr_deltas[1], axis=1) > 0.01
    er_pts = verts[br_mask]
    lm[18:27] = arc_from_pts(er_pts, 9, upper=True)[::-1]
    lm[27:36] = arc_from_pts(verts[vert_parts == PART_TO_ID["eye_right"]], 9, upper=False)[::-1]

    # Brows: brow_lash vertices with Z above upper lid
    eye_z = max(float(lm[0:9, 2].max()), float(lm[18:27, 2].max()))
    bpts = verts[(vert_parts == PART_TO_ID["brow_lash"]) & (verts[:, 2] > eye_z + 0.02)]
    bl = bpts[bpts[:, 0] > 0.05]
    br = bpts[bpts[:, 0] < -0.05]
    if len(bl) >= 3:
        lm[36:41] = resample_polyline(bl[np.argsort(bl[:, 0])], 5)
    if len(br) >= 3:
        lm[41:46] = resample_polyline(br[np.argsort(-br[:, 0])], 5)

    # Mouth outer (12) from jaw_open skin/oral vertices
    m_mask = (np.linalg.norm(expr_deltas[2], axis=1) > 0.005) & (verts[:, 2] < 0.0)
    mpts = verts[m_mask]
    if len(mpts) >= 12:
        front = mpts[np.argsort(mpts[:, 1])[: min(24, len(mpts))]]
        c_xz = front[:, [0, 2]].mean(axis=0)
        ang = np.arctan2(front[:, 2] - c_xz[1], front[:, 0] - c_xz[0])
        ordered = front[np.argsort(ang)]
        lm[46:58] = resample_polyline(np.vstack([ordered, ordered[:1]]), 13)[:12]
    return lm


def build_ict_archetype() -> Path:
    out_npz = ARCH_DIR / "ict_globe.npz"
    out_blend = ARCH_DIR / "ict_globe.blend"
    out_png = ARCH_DIR / "ict_verify.png"
    ARCH_DIR.mkdir(parents=True, exist_ok=True)

    b = dict(np.load(ICT_BASIS, allow_pickle=False))
    neutral = b["neutral"].astype(np.float32)
    faces = b["faces"].astype(np.int32)
    tris = b["tris"].astype(np.int32)
    uv = b["uv"].astype(np.float32)
    fp = b["face_parts"].astype(np.uint8)
    vp = b["vert_parts"].astype(np.uint8)
    expr_deltas = b["expr_deltas"].astype(np.float32)
    lm68 = b["lm68"].tolist()

    box = fit_canonical_box(neutral, margin=1.06)
    nv_c = box.to_canonical(neutral)
    expr_c = expr_deltas / np.float32(box.scale)
    normals = compute_vertex_normals(nv_c, tris)
    edges = extract_edges_from_faces(faces)
    lm = extract_ict_landmarks(nv_c, lm68)

    np.savez_compressed(
        out_npz,
        archetype_id=np.int64(ARCHETYPE_TO_ID["stylized_globe"]),
        vertices=nv_c.astype(np.float32),
        normals=normals.astype(np.float32),
        faces=faces,
        tris=tris,
        edges=edges,
        uv=uv,
        face_parts=fp,
        vert_parts=vp,
        expr_deltas=expr_c.astype(np.float32),
        landmarks=lm.astype(np.float32),
        box_center=box.center,
        box_scale=np.float32(box.scale),
    )
    print(f"Saved Archetype B: {out_npz} (V={len(nv_c)}, F={len(faces)}, quads={(faces[:,3]>=0).sum()}, tris={(faces[:,3]<0).sum()})")
    render_archetype_verify(out_npz, out_png, out_blend)
    return out_npz


def render_archetype_verify(npz_path: Path, out_png: Path, out_blend: Path) -> None:
    """Create separated Blender parts + shape keys and render verification sheet (neutral, wire, blink, gaze, jaw)."""
    script = f"""
import bpy, math, json, tempfile
from pathlib import Path
import numpy as np
from mathutils import Vector

d = np.load({str(npz_path)!r})
verts = d["vertices"].astype(np.float32)
faces = d["faces"]
fp = d["face_parts"]
expr = d["expr_deltas"].astype(np.float32)
ch_names = ["Blink_L", "Blink_R", "JawOpen", "Smile_L", "Smile_R", "BrowUp", "LookLeft", "LookRight", "LookUp", "LookDown"]

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 16
sc.render.resolution_x = 320
sc.render.resolution_y = 320
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.15, 0.17, 0.21, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 160.0), ("Fill", (2.0, -2.0, 0.5), 80.0), ("Rim", (0.0, 2.2, 1.6), 90.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()

cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 55.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

part_defs = [
    (0, "Skin", (0.88, 0.72, 0.64, 1.0)),
    (1, "Eye_L", (0.20, 0.42, 0.78, 1.0)),
    (2, "Eye_R", (0.20, 0.42, 0.78, 1.0)),
    (3, "Brow_Lash", (0.07, 0.05, 0.05, 1.0)),
    (4, "Oral", (0.55, 0.22, 0.22, 1.0)),
]

objs = []
for pid, pname, col in part_defs:
    mask = fp == pid
    if not mask.any():
        continue
    sub_faces = faces[mask]
    used_v = np.unique(sub_faces[sub_faces >= 0])
    remap = {{int(ov): i for i, ov in enumerate(used_v)}}
    sub_verts = verts[used_v]
    polys = [[remap[int(x)] for x in f if x >= 0] for f in sub_faces]

    me = bpy.data.meshes.new(pname)
    me.from_pydata(sub_verts.tolist(), [], polys)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    m = bpy.data.materials.new(pname + "_Mat")
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = col
    me.materials.append(m)

    obj = bpy.data.objects.new(pname, me)
    sc.collection.objects.link(obj)
    obj.shape_key_add(name="Basis")
    for ci, cname in enumerate(ch_names):
        delta_sub = expr[ci, used_v]
        if np.abs(delta_sub).max() > 1e-6:
            kb = obj.shape_key_add(name=cname)
            kb.data.foreach_set("co", (sub_verts + delta_sub).reshape(-1).tolist())
    objs.append(obj)

bpy.ops.wm.save_as_mainfile(filepath={str(out_blend)!r})

# Render 5 diagnostic views: Front Neutral, 3/4 Neutral, Blink Closed, Gaze Left, Jaw Open
def set_cam(yaw_deg):
    rad = math.radians(yaw_deg)
    cam_o.location = (3.1 * math.sin(rad), -3.1 * math.cos(rad), 0.05)
    cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

def set_expr(vals):
    for o in objs:
        if not o.data.shape_keys: continue
        for k in o.data.shape_keys.key_blocks[1:]:
            k.value = vals.get(k.name, 0.0)

tmp = Path(tempfile.mkdtemp(prefix="arch_ver_"))
shots = [
    ("Neutral", 0.0, {{}}),
    ("3Q", 35.0, {{}}),
    ("Blink", 0.0, {{"Blink_L": 1.0, "Blink_R": 1.0}}),
    ("GazeL", 0.0, {{"LookLeft": 1.0}}),
    ("JawOpen", 0.0, {{"JawOpen": 1.0}}),
]
paths = []
for sname, yaw, ev in shots:
    set_cam(yaw)
    set_expr(ev)
    p = tmp / f"{{sname}}.png"
    sc.render.filepath = str(p)
    bpy.ops.render.render(write_still=True)
    paths.append((sname, str(p)))
(tmp / "list.json").write_text(json.dumps(paths))
"""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(script)
        py_path = Path(f.name)
    try:
        subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(py_path)], check=True)
    finally:
        py_path.unlink(missing_ok=True)

    # Find the saved temp renders and stitch them
    from PIL import Image, ImageDraw
    import shutil

    cands = sorted(Path(tempfile.gettempdir()).glob("arch_ver_*"), key=lambda p: p.stat().st_mtime)
    latest = cands[-1]
    shots = json.loads((latest / "list.json").read_text())
    tile = 320
    sheet = Image.new("RGB", (tile * len(shots), tile), (20, 22, 26))
    draw = ImageDraw.Draw(sheet)
    for i, (nm, ip) in enumerate(shots):
        sheet.paste(Image.open(ip).convert("RGB"), (i * tile, 0))
        draw.text((i * tile + 10, 10), nm, fill=(255, 255, 255))
    sheet.save(out_png)
    shutil.rmtree(latest, ignore_errors=True)
    print("Saved verify sheet:", out_png)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--only", choices=["all", "akane", "ict"], default="all")
    args = p.parse_args()
    if args.only in ("all", "akane"):
        extract_akane_archetype()
    if args.only in ("all", "ict"):
        build_ict_archetype()


if __name__ == "__main__":
    main()
