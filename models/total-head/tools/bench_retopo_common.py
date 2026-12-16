"""Shared real-head benchmark inputs, geometry metrics, Blender post-processing, E2E UV v3, and contact sheet renderer."""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.compare_artist_vs_pred_uv import compute_uv_distortion_metrics  # noqa: E402
from total_head.ar.stage1_bridge import (  # noqa: E402
    sample_canonical_point_cloud,
    triangulate_padded_faces,
)
from total_head.contracts import fit_canonical_box  # noqa: E402
from total_head.geometry import faces_to_padded_quads, load_obj_mesh  # noqa: E402
from total_head.uv.unwrap_blender import (  # noqa: E402
    predict_skin_uv_seams,
    unwrap_mesh_with_blender,
)

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
UV_CKPT_V3 = ROOT / "runs/uv-seam-gnn/best.pt"
BENCH_DIR = ROOT / "runs/retopo_bench"
INPUTS_DIR = BENCH_DIR / "inputs"

BENCHMARK_SOURCES: List[Tuple[str, str, Path]] = [
    (
        "amarillo",
        "Held-out | Amarillo (Anime CC0)",
        ROOT / "data/ar_corpus_v2/samples/heldout_amarillo.npz",
    ),
    (
        "rain",
        "Held-out | Rain (Stylized Human CC-BY)",
        ROOT / "data/ar_corpus_v2/samples/heldout_rain.npz",
    ),
    (
        "raccoon",
        "Unseen | Anthro Raccoon (Furry CC-BY)",
        ROOT / "data/raw/objaverse_cc/curated/anthro_furry_head__ef8c34a9399c4d9fb484b297c00c1ba1.npz",
    ),
]


def save_obj_vf(path: Path, verts: np.ndarray, faces: np.ndarray) -> None:
    """Save (V, 3) vertices and (F, 3|4) -1-padded faces to OBJ without reordering."""
    path.parent.mkdir(parents=True, exist_ok=True)
    v = np.asarray(verts, dtype=np.float32)
    f = np.asarray(faces, dtype=np.int32)
    lines: List[str] = ["# TotalHead benchmark mesh\n"]
    for x, y, z in v:
        lines.append(f"v {x:.6f} {y:.6f} {z:.6f}\n")
    for row in f:
        vs = [int(idx) + 1 for idx in row if int(idx) >= 0]
        if len(vs) >= 3:
            lines.append("f " + " ".join(str(k) for k in vs) + "\n")
    path.write_text("".join(lines), encoding="utf-8")


def load_obj_vf(path: Path) -> Tuple[np.ndarray, np.ndarray]:
    """Load OBJ vertices (V, 3) float32 and -1-padded quad/tri faces (F, 4) int32."""
    v, rf, _, _ = load_obj_mesh(path)
    if len(v) == 0 or len(rf) == 0:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 4), dtype=np.int32)
    return v.astype(np.float32), faces_to_padded_quads(rf)


def compute_mesh_metrics(
    pred_verts: np.ndarray,
    pred_faces: np.ndarray,
    ref_verts: np.ndarray,
    ref_faces: np.ndarray,
    n_pts: int = 8192,
) -> Dict:
    """Compute topology invariants (quad ratio, manifoldness, components) + 8192-pt Chamfer L1 & X-symmetry error."""
    v = np.asarray(pred_verts, dtype=np.float32)
    f = np.asarray(pred_faces, dtype=np.int32)
    if f.ndim == 2 and f.shape[1] == 3:
        pad = np.full((len(f), 4), -1, dtype=np.int32)
        pad[:, :3] = f
        f = pad

    if len(v) == 0 or len(f) == 0:
        return {
            "verts": 0,
            "faces": 0,
            "quads": 0,
            "tris": 0,
            "quad_ratio": 0.0,
            "non_manifold_edges": 0,
            "boundary_edges": 0,
            "components": 0,
            "chamfer_l1": 999.0,
            "sym_error": 999.0,
        }

    is_quad = f[:, 3] >= 0
    quads = int(is_quad.sum())
    tris = int(len(f) - quads)

    # Edge incidence & directed half-edge conflict check matching Blender bmesh manifoldness
    edge_count: Dict[Tuple[int, int], int] = {}
    dir_edges: Dict[Tuple[int, int], int] = {}
    edge_faces: Dict[Tuple[int, int], List[int]] = {}
    for fi, row in enumerate(f):
        vs = [int(x) for x in row if int(x) >= 0]
        k = len(vs)
        if k < 3:
            continue
        for i in range(k):
            a, b = vs[i], vs[(i + 1) % k]
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            edge_count[key] = edge_count.get(key, 0) + 1
            dir_edges[(a, b)] = dir_edges.get((a, b), 0) + 1
            edge_faces.setdefault(key, []).append(fi)

    nm_edges = 0
    bnd_edges = 0
    for (a, b), cnt in edge_count.items():
        if cnt == 1:
            bnd_edges += 1
        elif cnt > 2:
            nm_edges += 1
        else:
            # cnt == 2: non-manifold / non-orientable if both half-edges share direction
            if dir_edges.get((a, b), 0) == 2 or dir_edges.get((b, a), 0) == 2:
                nm_edges += 1

    # Connected face components across shared edges
    adj: List[List[int]] = [[] for _ in range(len(f))]
    for flist in edge_faces.values():
        if len(flist) >= 2:
            f0 = flist[0]
            for f1 in flist[1:]:
                adj[f0].append(f1)
                adj[f1].append(f0)
    visited = np.zeros(len(f), dtype=bool)
    comps = 0
    for fi in range(len(f)):
        if visited[fi]:
            continue
        comps += 1
        q = deque([fi])
        visited[fi] = True
        while q:
            cur = q.popleft()
            for nb in adj[cur]:
                if not visited[nb]:
                    visited[nb] = True
                    q.append(nb)

    p_tris = triangulate_padded_faces(f)
    r_tris = triangulate_padded_faces(ref_faces)
    p_pts = sample_canonical_point_cloud(v, p_tris, n_pts=n_pts, seed=0)[:, :3]
    r_pts = sample_canonical_point_cloud(ref_verts, r_tris, n_pts=n_pts, seed=1)[:, :3]
    with torch.no_grad():
        tp = torch.from_numpy(p_pts)
        tr = torch.from_numpy(r_pts)
        dm = torch.cdist(tp, tr)
        chamfer = float(dm.min(dim=1).values.mean().item() + dm.min(dim=0).values.mean().item())
        tp_mir = tp.clone()
        tp_mir[:, 0] = -tp_mir[:, 0]
        sym_err = float(torch.cdist(tp, tp_mir).min(dim=1).values.mean().item())

    return {
        "verts": int(len(v)),
        "faces": int(len(f)),
        "quads": quads,
        "tris": tris,
        "quad_ratio": round(quads / max(len(f), 1), 4),
        "non_manifold_edges": int(nm_edges),
        "boundary_edges": int(bnd_edges),
        "components": int(comps),
        "chamfer_l1": round(chamfer, 5),
        "sym_error": round(sym_err, 5),
    }


def postprocess_tris_to_quads_blender(
    in_obj: Path,
    out_obj: Path,
    merge_dist: float = 0.001,
    face_thresh: float = 0.70,
    shape_thresh: float = 0.70,
) -> None:
    """Clean doubles, fix normals, and run Blender Tris-to-Quads conversion cleanly."""
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="t2q_"))
    bscript = f"""
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath={str(in_obj.resolve())!r}, up_axis="Z", forward_axis="NEGATIVE_Y")
objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
obj = objs[0]
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.remove_doubles(threshold={float(merge_dist)})
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.mesh.tris_convert_to_quads(face_threshold={float(face_thresh)}, shape_threshold={float(shape_thresh)}, uvs=False, vcols=False, seam=False, sharp=False, materials=False)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.wm.obj_export(filepath={str(out_obj.resolve())!r}, export_selected_objects=True, up_axis="Z", forward_axis="NEGATIVE_Y", export_materials=False, export_uv=False, export_normals=False)
"""
    spy = tmp / "t2q.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)


def run_e2e_uv_v3(
    in_obj: Path,
    out_dir: Path,
    stem: str,
    ckpt_path: Path = UV_CKPT_V3,
) -> Dict:
    """Run UVSeamEdgeGNN v3 + Blender LSCM unwrap + distortion audit on a single Skin mesh OBJ."""
    v, f = load_obj_vf(in_obj)
    if len(v) == 0 or len(f) == 0:
        return {"uv_ok": False}
    v = fit_canonical_box(v, margin=1.05).to_canonical(v).astype(np.float32)
    fp = np.zeros((len(f),), dtype=np.uint8)
    seams, probs = predict_skin_uv_seams(ckpt_path, v, f, fp, thresh=None)
    stats = unwrap_mesh_with_blender(v, f, fp, seams, out_dir, stem, render_checker=True)

    # Compute conformal stretch + area distortion using the saved _uv.blend via a tiny inspection script
    blend_p = out_dir / f"{stem}_uv.blend"
    tmp = Path(tempfile.mkdtemp(prefix="uv_dist_"))
    dist_json = tmp / "dist.json"
    bscript = f"""
import bpy, bmesh, json
from pathlib import Path
from collections import deque
bpy.ops.wm.open_mainfile(filepath={str(blend_p.resolve())!r})
skin_obj = bpy.data.objects.get("Skin")
out = {{"uv_polys": [], "pts_polys": [], "uv_islands": 0, "flipped_uv_faces": 0, "zero_uv_faces": 0, "front_seam_ratio": 0.0}}
if skin_obj is not None:
    bm = bmesh.new(); bm.from_mesh(skin_obj.data); bm.faces.ensure_lookup_table()
    uv_lay = bm.loops.layers.uv.active
    seams_total, seams_front = 0, 0
    for e in bm.edges:
        if e.seam:
            seams_total += 1
            m = 0.5 * (e.verts[0].co + e.verts[1].co)
            if m.y < -0.35 and abs(m.x) < 0.35 and m.z > -0.35:
                seams_front += 1
    out["front_seam_ratio"] = round(seams_front / max(seams_total, 1), 4)
    face_uv_keys = []; uv_to_faces = {{}}
    for fi, f in enumerate(bm.faces):
        pu = [[float(l[uv_lay].uv.x), float(l[uv_lay].uv.y)] for l in f.loops]
        p3 = [[float(l.vert.co.x), float(l.vert.co.y), float(l.vert.co.z)] for l in f.loops]
        a2 = sum(pu[i][0]*pu[(i+1)%len(pu)][1] - pu[(i+1)%len(pu)][0]*pu[i][1] for i in range(len(pu)))
        if abs(a2) < 1e-8: out["zero_uv_faces"] += 1
        elif a2 < 0.0: out["flipped_uv_faces"] += 1
        out["uv_polys"].append(pu); out["pts_polys"].append(p3)
        keys = [(round(px, 4), round(py, 4)) for px, py in pu]
        face_uv_keys.append(keys)
        for k in keys: uv_to_faces.setdefault(k, []).append(fi)
    vis = set(); isl = 0
    for fi in range(len(bm.faces)):
        if fi in vis: continue
        isl += 1; q = deque([fi]); vis.add(fi)
        while q:
            c = q.popleft()
            for k in face_uv_keys[c]:
                for nb in uv_to_faces.get(k, ()):
                    if nb not in vis: vis.add(nb); q.append(nb)
    out["uv_islands"] = isl
    bm.free()
Path({str(dist_json)!r}).write_text(json.dumps(out), encoding="utf-8")
"""
    spy = tmp / "dist.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    raw_uv = json.loads(dist_json.read_text(encoding="utf-8"))
    dist = compute_uv_distortion_metrics(raw_uv)
    return {
        "uv_ok": True,
        "uv_islands": int(stats["skin_uv_islands"]),
        "uv_flipped": int(stats["skin_flipped_uv_faces"]),
        "uv_zero_faces": int(stats["skin_zero_uv_faces"]),
        "uv_seams": int(stats["skin_seams_marked"]),
        "uv_front_seam": float(raw_uv["front_seam_ratio"]),
        "uv_coverage": float(dist["uv_coverage"]),
        "uv_area_std": float(dist["area_distortion_std"]),
        "uv_stretch_med": float(dist["conformal_stretch_median"]),
        "uv_face_texel_ratio": float(stats.get("face_texel_ratio", 1.0)),
        "checker_png": stats.get("checker_png"),
    }


def prepare_benchmark_inputs(force: bool = False) -> Dict[str, Dict]:
    """Export canonicalized highpoly benchmark OBJs for amarillo, rain, and voxelized raccoon."""
    INPUTS_DIR.mkdir(parents=True, exist_ok=True)
    summary_p = INPUTS_DIR / "inputs_summary.json"
    if summary_p.exists() and not force:
        data = json.loads(summary_p.read_text(encoding="utf-8"))
        if all(Path(v["obj"]).exists() for v in data.values()):
            return data

    out: Dict[str, Dict] = {}
    for cid, label, src_p in BENCHMARK_SOURCES:
        dst_obj = INPUTS_DIR / f"{cid}_hp.obj"
        d = np.load(src_p, allow_pickle=False)
        if "hp_verts" in d and "hp_faces" in d:
            v = d["hp_verts"].astype(np.float32)
            tris = triangulate_padded_faces(d["hp_faces"])
            v = fit_canonical_box(v, margin=1.05).to_canonical(v).astype(np.float32)
            save_obj_vf(dst_obj, v, tris)
        else:
            # Furry/Anthro base mesh -> watertight voxelized highpoly via Blender 5.2
            raw_v = d["vertices"].astype(np.float32)
            raw_f = d["faces"].astype(np.int32)
            raw_v = fit_canonical_box(raw_v, margin=1.05).to_canonical(raw_v).astype(np.float32)
            tmp = Path(tempfile.mkdtemp(prefix="hp_vox_"))
            raw_obj = tmp / "raw.obj"
            save_obj_vf(raw_obj, raw_v, raw_f)
            bscript = f"""
import bpy, bmesh
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath={str(raw_obj.resolve())!r}, up_axis="Z", forward_axis="NEGATIVE_Y")
obj = [o for o in bpy.context.scene.objects if o.type == "MESH"][0]
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
bm = bmesh.new(); bm.from_mesh(obj.data)
has_bnd = any(e.is_boundary for e in bm.edges)
bm.free()
if has_bnd:
    sol = obj.modifiers.new("Sol", "SOLIDIFY")
    sol.thickness = 0.032
    sol.offset = -1.0
    bpy.ops.object.modifier_apply(modifier="Sol")
obj.data.remesh_voxel_size = 0.0145
bpy.ops.object.voxel_remesh()
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.separate(type="LOOSE")
bpy.ops.object.mode_set(mode="OBJECT")
parts = sorted([o for o in bpy.context.scene.objects if o.type == "MESH"], key=lambda o: len(o.data.polygons), reverse=True)
for o in parts[1:]:
    bpy.data.objects.remove(o, do_unlink=True)
best = parts[0]
best.select_set(True)
bpy.context.view_layer.objects.active = best
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.wm.obj_export(filepath={str(dst_obj.resolve())!r}, export_selected_objects=True, up_axis="Z", forward_axis="NEGATIVE_Y", export_materials=False, export_uv=False, export_normals=False)
"""
            spy = tmp / "vox.py"
            spy.write_text(bscript, encoding="utf-8")
            subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
            v, pf = load_obj_vf(dst_obj)
            v[:, 0] -= float(np.median(v[:, 0]))
            v = fit_canonical_box(v, margin=1.05).to_canonical(v).astype(np.float32)
            save_obj_vf(dst_obj, v, triangulate_padded_faces(pf))

        v, f = load_obj_vf(dst_obj)
        m = compute_mesh_metrics(v, f, v, f, n_pts=2048)
        m["obj"] = str(dst_obj)
        m["label"] = label
        out[cid] = m

    summary_p.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def render_retopo_grid(
    rows: List[Dict],
    out_png: Path,
    cell_size: int = 256,
) -> None:
    """Render standardized contact sheet where each row has labeled panels (mesh OBJ or pre-rendered PNG)."""
    tmp = Path(tempfile.mkdtemp(prefix="render_grid_"))
    mesh_jobs: List[Dict] = []
    for r_idx, row in enumerate(rows):
        for c_idx, cell in enumerate(row["cells"]):
            if cell.get("type", "mesh") == "mesh" and cell.get("path") and Path(cell["path"]).exists():
                mesh_jobs.append(
                    {
                        "key": f"r{r_idx}_c{c_idx}",
                        "obj": str(Path(cell["path"]).resolve()),
                        "yaw": float(cell.get("yaw", 26.0)),
                        "wire": bool(cell.get("wire", True)),
                        "smooth": bool(cell.get("smooth", False)),
                        "sharp_overlay": str(Path(cell["sharp_obj"]).resolve()) if cell.get("sharp_obj") else None,
                        "out_png": str((tmp / f"r{r_idx}_c{c_idx}.png").resolve()),
                    }
                )

    if mesh_jobs:
        cfg_p = tmp / "render_jobs.json"
        cfg_p.write_text(json.dumps(mesh_jobs), encoding="utf-8")
        bscript = f"""
import bpy, bmesh, json, math
from mathutils import Vector

jobs = json.loads(open({str(cfg_p)!r}, "r", encoding="utf-8").read())
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 12
sc.render.resolution_x = {int(cell_size)}
sc.render.resolution_y = {int(cell_size)}
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.12, 0.14, 0.18, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 95.0), ("Rim", (0.0, 2.2, 1.6), 95.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 54.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

base_mat = bpy.data.materials.new("Clay"); base_mat.use_nodes = True
base_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.78, 0.74, 0.71, 1.0)
base_mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.65

wire_mat = bpy.data.materials.new("Wire"); wire_mat.use_nodes = True
wire_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.03, 0.04, 0.07, 1.0)
wire_mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.9

sharp_mat = bpy.data.materials.new("SharpGuide"); sharp_mat.use_nodes = True
bs = sharp_mat.node_tree.nodes["Principled BSDF"]
bs.inputs["Base Color"].default_value = (0.08, 0.92, 0.98, 1.0)
bs.inputs["Emission Color"].default_value = (0.08, 0.92, 0.98, 1.0)
bs.inputs["Emission Strength"].default_value = 1.8

for job in jobs:
    bpy.ops.wm.obj_import(filepath=job["obj"], up_axis="Z", forward_axis="NEGATIVE_Y")
    objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    obj = objs[0]
    obj.rotation_euler = (0.0, 0.0, 0.0)
    obj.data.polygons.foreach_set("use_smooth", [job["smooth"]] * len(obj.data.polygons))
    obj.data.materials.clear()
    obj.data.materials.append(base_mat)
    if job["wire"]:
        obj.data.materials.append(wire_mat)
        wm = obj.modifiers.new("Wire", "WIREFRAME")
        wm.thickness = 0.0022
        wm.use_replace = False
        wm.material_offset = 1

    extra_objs = []
    if job["sharp_overlay"]:
        bpy.ops.wm.obj_import(filepath=job["sharp_overlay"], up_axis="Z", forward_axis="NEGATIVE_Y")
        so = [o for o in bpy.context.scene.objects if o.type == "MESH" and o is not obj][0]
        so.rotation_euler = (0.0, 0.0, 0.0)
        so.data.materials.clear(); so.data.materials.append(sharp_mat)
        extra_objs.append(so)

    rad = math.radians(job["yaw"])
    cam_o.location = (3.0 * math.sin(rad), -3.0 * math.cos(rad), 0.04)
    cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = job["out_png"]
    bpy.ops.render.render(write_still=True)

    for o in [obj] + extra_objs:
        me = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.meshes.remove(me)
"""
        spy = tmp / "render.py"
        spy.write_text(bscript, encoding="utf-8")
        subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)

    n_rows = len(rows)
    n_cols = max((len(r["cells"]) for r in rows), default=1)
    sheet = Image.new("RGB", (n_cols * cell_size, n_rows * cell_size), (16, 18, 22))
    draw = ImageDraw.Draw(sheet)
    mesh_map = {j["key"]: j["out_png"] for j in mesh_jobs}
    for r_idx, row in enumerate(rows):
        for c_idx, cell in enumerate(row["cells"]):
            x0, y0 = c_idx * cell_size, r_idx * cell_size
            ctype = cell.get("type", "mesh")
            im: Optional[Image.Image] = None
            if ctype == "mesh":
                p = mesh_map.get(f"r{r_idx}_c{c_idx}")
                if p and Path(p).exists():
                    im = Image.open(p).convert("RGB")
            elif ctype == "image" and cell.get("path") and Path(cell["path"]).exists():
                src_im = Image.open(cell["path"]).convert("RGB")
                # Checker strips are (1024, 256); crop Front tile if wide
                if src_im.width > src_im.height * 2:
                    tile = src_im.crop((0, 0, src_im.height, src_im.height))
                    im = tile.resize((cell_size, cell_size), Image.Resampling.LANCZOS)
                else:
                    im = src_im.resize((cell_size, cell_size), Image.Resampling.LANCZOS)
            if im is not None:
                sheet.paste(im, (x0, y0))
            lbl = cell.get("label", "")
            if lbl:
                draw.rectangle([x0 + 4, y0 + 4, x0 + cell_size - 4, y0 + 22], fill=(0, 0, 0))
                draw.text((x0 + 8, y0 + 6), lbl[:38], fill=(242, 242, 242))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)


if __name__ == "__main__":
    res = prepare_benchmark_inputs(force=True)
    print(json.dumps(res, indent=2))
