"""Phase 2 Post-AR UV Seam Prediction + Blender LSCM Unwrap + UV Checkerboard Audit."""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import torch
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from total_head.ar.symmetry import mirror_half_to_full  # noqa: E402
from total_head.contracts import fit_canonical_box  # noqa: E402
from total_head.geometry import faces_to_padded_quads, load_obj_mesh  # noqa: E402
from total_head.uv.edge_gnn import UVSeamEdgeGNN, build_edge_graph  # noqa: E402

BLENDER_EXE = Path("C:/Program Files/Blender Foundation/Blender 5.2/blender.exe")


def load_head_mesh_for_uv(mesh_path: Path) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Load (vertices, faces, face_parts) from TotalHead-AR .npz, ar_corpus .npz, or .obj."""
    suf = mesh_path.suffix.lower()
    if suf == ".obj":
        v, rf, fp, _ = load_obj_mesh(mesh_path)
        box = fit_canonical_box(v, margin=1.05)
        return box.to_canonical(v).astype(np.float32), faces_to_padded_quads(rf), fp.astype(np.uint8)

    d = dict(np.load(mesh_path, allow_pickle=False))
    if "vertices" in d and "faces" in d and "face_parts" in d:
        return d["vertices"].astype(np.float32), d["faces"].astype(np.int32), d["face_parts"].astype(np.uint8)
    if "half_verts" in d and "half_faces" in d and "half_parts" in d:
        return mirror_half_to_full(d["half_verts"], d["half_faces"], d["half_parts"], seam_tol=0.004)
    raise KeyError(f"Expected vertices/faces/face_parts or half_* keys in {mesh_path}")


def predict_skin_uv_seams(
    ckpt_path: Path,
    verts: np.ndarray,
    faces: np.ndarray,
    face_parts: np.ndarray,
    thresh: Optional[float] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """Predict Skin (part == 0) binary seam edges `(S, 2)` indexing into global `verts`."""
    skin_mask = face_parts == 0
    if not np.any(skin_mask):
        return np.zeros((0, 2), dtype=np.int32), np.zeros((0,), dtype=np.float32)

    sub_f = faces[skin_mask]
    used = np.unique(sub_f[sub_f >= 0])
    rm = {int(ov): i for i, ov in enumerate(used)}
    skin_v = verts[used]
    skin_f = np.full_like(sub_f, -1)
    for ri, row in enumerate(sub_f):
        for ci, x in enumerate(row):
            if x >= 0:
                skin_f[ri, ci] = rm[int(x)]

    box = fit_canonical_box(skin_v, margin=1.05)
    g = build_edge_graph(box.to_canonical(skin_v), skin_f)
    if len(g["edges"]) == 0:
        return np.zeros((0, 2), dtype=np.int32), np.zeros((0,), dtype=np.float32)

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    net = UVSeamEdgeGNN(**ck["config"]).to(dev).eval()
    net.load_state_dict(ck["model"])
    th = float(ck.get("thresh", 0.55)) if thresh is None else float(thresh)

    with torch.no_grad():
        logits = net(
            torch.from_numpy(g["edge_feats"]).to(dev),
            torch.from_numpy(g["adj_src"]).to(dev),
            torch.from_numpy(g["adj_dst"]).to(dev),
        )
        probs = torch.sigmoid(logits).cpu().numpy()

    sel = probs >= th
    # Light 1-hop bridge closing between degree-1 seam endpoints when prob >= 0.45 * th
    edges_local = g["edges"]
    deg = np.zeros(len(skin_v), dtype=np.int32)
    for a, b in edges_local[sel]:
        deg[a] += 1
        deg[b] += 1
    bridge = (~sel) & (probs >= 0.45 * th) & (deg[edges_local[:, 0]] == 1) & (deg[edges_local[:, 1]] == 1)
    sel = sel | bridge

    # Guarantee minimum cut seams when a difficult geometry yields too few above-threshold edges
    min_seams = min(max(12, int(0.03 * len(probs))), len(probs))
    if int(sel.sum()) < min_seams:
        mid_y = g["edge_feats"][:, 1]
        # Prefer back/neck-of-head edges where seams naturally hide (Y > -0.15)
        score = probs + 0.15 * (mid_y > -0.15).astype(np.float32)
        top_idx = np.argsort(-score)[:min_seams]
        sel[top_idx] = True

    seam_local = edges_local[sel]
    seam_global = np.stack([used[seam_local[:, 0]], used[seam_local[:, 1]]], axis=1).astype(np.int32) if len(seam_local) else np.zeros((0, 2), dtype=np.int32)
    return seam_global, probs


def unwrap_mesh_with_blender(
    verts: np.ndarray,
    faces: np.ndarray,
    face_parts: np.ndarray,
    seam_edges: np.ndarray,
    out_dir: Path,
    stem: str,
    render_checker: bool = True,
) -> Dict:
    """Apply predicted seams to Skin in Blender 5.2, run LSCM unwrap, pack islands, project secondary parts, and audit."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="uv_unwrap_"))
    in_npz = tmp / "mesh.npz"
    np.savez_compressed(
        in_npz,
        vertices=verts.astype(np.float32),
        faces=faces.astype(np.int32),
        face_parts=face_parts.astype(np.uint8),
        seam_edges=seam_edges.astype(np.int32),
    )
    out_blend = (out_dir / f"{stem}_uv.blend").resolve()
    out_glb = (out_dir / f"{stem}_uv.glb").resolve()
    stats_json = (out_dir / f"{stem}_uv_stats.json").resolve()
    shots_dir = (tmp / "shots").resolve()
    shots_dir.mkdir(exist_ok=True)

    bscript = f"""
import bpy, bmesh, json, math
import numpy as np
from pathlib import Path
from mathutils import Vector
from collections import deque

d = np.load({str(in_npz)!r})
verts = d["vertices"].astype(np.float32)
faces = d["faces"]
fp = d["face_parts"]
seams = d["seam_edges"]
seam_set = {{(min(int(a), int(b)), max(int(a), int(b))) for a, b in seams}}

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
part_names = [(0, "Skin"), (1, "Eye_L"), (2, "Eye_R"), (3, "Brow_Lash"), (4, "Oral")]
objs = []
skin_obj = None

for pid, pname in part_names:
    mask = fp == pid
    if not mask.any(): continue
    sub_f = faces[mask]
    used = np.unique(sub_f[sub_f >= 0])
    rm = {{int(ov): i for i, ov in enumerate(used)}}
    polys = [[rm[int(x)] for x in row if x >= 0] for row in sub_f]
    me = bpy.data.meshes.new(pname)
    me.from_pydata(verts[used].tolist(), [], polys)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    if not me.uv_layers:
        me.uv_layers.new(name="UVMap")
    o = bpy.data.objects.new(pname, me)
    sc.collection.objects.link(o)
    objs.append((pid, o))

    if pid == 0:
        skin_obj = o
        bm = bmesh.new(); bm.from_mesh(me)
        bm.verts.index_update()
        local_to_global = [int(x) for x in used]
        marked = 0
        for e in bm.edges:
            ga = local_to_global[int(e.verts[0].index)]
            gb = local_to_global[int(e.verts[1].index)]
            k = (min(ga, gb), max(ga, gb))
            if k in seam_set:
                e.seam = True
                marked += 1
        bm.to_mesh(me); bm.free()

        bpy.context.view_layer.objects.active = o
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.unwrap(method="CONFORMAL", margin=0.02)
        bpy.ops.uv.pack_islands(margin=0.02)
        bpy.ops.object.mode_set(mode="OBJECT")
    else:
        # Clean deterministic orthographic XZ UV projection into [0.05, 0.95] per secondary part
        bm = bmesh.new(); bm.from_mesh(me)
        uv_lay = bm.loops.layers.uv.verify()
        xs = [v.co.x for v in bm.verts]; zs = [v.co.z for v in bm.verts]
        x0, x1 = min(xs), max(xs); z0, z1 = min(zs), max(zs)
        dx = max(x1 - x0, 1e-5); dz = max(z1 - z0, 1e-5)
        for f in bm.faces:
            for l in f.loops:
                u = 0.05 + 0.90 * ((l.vert.co.x - x0) / dx)
                v_uv = 0.05 + 0.90 * ((l.vert.co.z - z0) / dz)
                l[uv_lay].uv = (u, v_uv)
        bm.to_mesh(me); bm.free()

stats = {{"skin_seams_marked": 0, "skin_uv_islands": 0, "skin_flipped_uv_faces": 0, "skin_zero_uv_faces": 0, "skin_faces": 0}}
if skin_obj is not None:
    bm = bmesh.new(); bm.from_mesh(skin_obj.data)
    uv_lay = bm.loops.layers.uv.active
    stats["skin_seams_marked"] = sum(1 for e in bm.edges if e.seam)
    stats["skin_faces"] = len(bm.faces)
    # Signed 2D UV shoelace area per face + island connected component count via shared UV coordinates
    face_uv_keys = []
    uv_to_faces = {{}}
    for fi, f in enumerate(bm.faces):
        pts = [(l[uv_lay].uv.x, l[uv_lay].uv.y) for l in f.loops]
        area2 = sum(pts[i][0]*pts[(i+1)%len(pts)][1] - pts[(i+1)%len(pts)][0]*pts[i][1] for i in range(len(pts)))
        if abs(area2) < 1e-8:
            stats["skin_zero_uv_faces"] += 1
        elif area2 < 0.0:
            stats["skin_flipped_uv_faces"] += 1
        keys = [(round(px, 4), round(py, 4)) for px, py in pts]
        face_uv_keys.append(keys)
        for k in keys:
            uv_to_faces.setdefault(k, []).append(fi)
    visited = set()
    islands = 0
    for fi in range(len(bm.faces)):
        if fi in visited: continue
        islands += 1
        q = deque([fi]); visited.add(fi)
        while q:
            cur = q.popleft()
            for k in face_uv_keys[cur]:
                for nb in uv_to_faces.get(k, ()):
                    if nb not in visited:
                        visited.add(nb); q.append(nb)
    stats["skin_uv_islands"] = islands
    bm.free()

Path({str(stats_json)!r}).write_text(json.dumps(stats, indent=2), encoding="utf-8")
bpy.ops.wm.save_as_mainfile(filepath={str(out_blend)!r})
bpy.ops.export_scene.gltf(filepath={str(out_glb)!r}, export_format="GLB", export_apply=False)

if {bool(render_checker)!r}:
    sc.render.engine = "BLENDER_EEVEE"
    sc.eevee.taa_render_samples = 12
    sc.render.resolution_x = 256
    sc.render.resolution_y = 256
    sc.render.image_settings.file_format = "PNG"
    w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
    w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
    for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 85.0), ("Back", (0.0, 2.5, 1.5), 140.0)]:
        ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
        lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
        lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
    cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 55.0
    cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

    chk = bpy.data.materials.new("UV_Checker"); chk.use_nodes = True
    nt = chk.node_tree; nt.nodes.clear()
    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    tex_chk = nt.nodes.new("ShaderNodeTexChecker")
    tex_chk.inputs["Scale"].default_value = 24.0
    tex_chk.inputs["Color1"].default_value = (0.90, 0.88, 0.84, 1.0)
    tex_chk.inputs["Color2"].default_value = (0.22, 0.36, 0.62, 1.0)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    nt.links.new(tc.outputs["UV"], tex_chk.inputs["Vector"])
    nt.links.new(tex_chk.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])

    if skin_obj is not None:
        skin_obj.data.materials.clear()
        skin_obj.data.materials.append(chk)

    for sname, yaw in [("Front", 0.0), ("3Q", 36.0), ("Side", 90.0), ("Back", 175.0)]:
        rad = math.radians(yaw)
        cam_o.location = (3.0 * math.sin(rad), -3.0 * math.cos(rad), 0.05)
        cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = str(Path({str(shots_dir)!r}) / f"{{sname}}.png")
        bpy.ops.render.render(write_still=True)
"""
    spy = tmp / "unwrap.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True)

    stats = json.loads(stats_json.read_text(encoding="utf-8"))
    if render_checker:
        views = ["Front", "3Q", "Side", "Back"]
        sz = 256
        strip = Image.new("RGB", (len(views) * sz, sz), (18, 20, 24))
        draw = ImageDraw.Draw(strip)
        for c, vname in enumerate(views):
            im = Image.open(shots_dir / f"{vname}.png").convert("RGB")
            strip.paste(im, (c * sz, 0))
            draw.rectangle([c * sz + 4, 4, c * sz + 220, 22], fill=(0, 0, 0))
            lbl = f"{stem} | {vname}" if c == 0 else f"{vname} | isl={stats['skin_uv_islands']} flip={stats['skin_flipped_uv_faces']}"
            draw.text((c * sz + 8, 6), lbl[:34], fill=(240, 240, 240))
        stats["checker_png"] = str((out_dir / f"{stem}_uv_checker.png").resolve())
        strip.save(stats["checker_png"])
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", type=Path, required=True)
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--thresh", type=float, default=None)
    ap.add_argument("--no-render", action="store_true")
    args = ap.parse_args()

    v, f, fp = load_head_mesh_for_uv(args.input)
    seams, _ = predict_skin_uv_seams(args.ckpt, v, f, fp, thresh=args.thresh)
    stats = unwrap_mesh_with_blender(
        v, f, fp, seams, args.out_dir, args.input.stem, render_checker=not args.no_render
    )
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
