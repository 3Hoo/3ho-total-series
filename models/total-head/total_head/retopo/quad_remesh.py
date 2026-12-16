"""Track 2B v2 Remeshing Backends: Stage 1B Skin Cleaning, QuadWild-BiMDF, Cavity-Clean QuadriFlow, and Multi-Part Assembly."""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import open3d as o3d
import torch
from scipy.spatial import cKDTree

from total_head.ar.stage1_bridge import triangulate_padded_faces
from total_head.contracts import PART_LABELS, PART_TO_ID, fit_canonical_box
from total_head.geometry import compute_vertex_normals, faces_to_padded_quads, load_obj_mesh
from total_head.retopo.loop_thinning import export_quadwild_sharp, thin_feature_loops
from total_head.retopo.part_seg_gnn import build_face_graph, predict_head_parts
from total_core.paths import resolve_blender_bin, resolve_refs_dir
from total_head.uv.edge_gnn import UVSeamEdgeGNN, build_edge_graph

BLENDER_EXE = resolve_blender_bin()
QUADWILD_DIR = resolve_refs_dir() / "auto-retopo-engines/quadwild-bimdf-v0.0.2/x"


def _save_obj(path: Path, verts: np.ndarray, faces: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    v = np.asarray(verts, dtype=np.float32)
    f = np.asarray(faces, dtype=np.int32)
    lines = ["# TotalHead Track 2B v2 mesh\n"]
    for x, y, z in v:
        lines.append(f"v {x:.6f} {y:.6f} {z:.6f}\n")
    for row in f:
        vs = [int(k) + 1 for k in row if int(k) >= 0]
        if len(vs) >= 3:
            lines.append("f " + " ".join(str(k) for k in vs) + "\n")
    path.write_text("".join(lines), encoding="utf-8")


def _load_obj(path: Path) -> Tuple[np.ndarray, np.ndarray]:
    v, rf, _, _ = load_obj_mesh(path)
    if len(v) == 0 or len(rf) == 0:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 4), dtype=np.int32)
    return v.astype(np.float32), faces_to_padded_quads(rf)


def _find_tri_components(n_verts: int, tris: np.ndarray) -> List[np.ndarray]:
    """Find vertex-connected triangle components sorted by descending face count."""
    v_tris: List[List[int]] = [[] for _ in range(n_verts)]
    for ti, (a, b, c) in enumerate(tris):
        v_tris[int(a)].append(ti)
        v_tris[int(b)].append(ti)
        v_tris[int(c)].append(ti)
    vis = np.zeros((len(tris),), dtype=bool)
    comps: List[np.ndarray] = []
    for ti in range(len(tris)):
        if vis[ti]:
            continue
        q = deque([ti])
        vis[ti] = True
        members: List[int] = []
        while q:
            cur = q.popleft()
            members.append(cur)
            for vtx in tris[cur]:
                for nb in v_tris[int(vtx)]:
                    if not vis[nb]:
                        vis[nb] = True
                        q.append(nb)
        comps.append(np.asarray(members, dtype=np.int32))
    comps.sort(key=len, reverse=True)
    return comps


def _compact_tri_mesh(verts: np.ndarray, tris: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Compact vertices referenced by tris into dense 0-based indexing."""
    if len(tris) == 0:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0, 3), dtype=np.int32)
    uniq = np.unique(tris)
    rm = np.full((len(verts),), -1, dtype=np.int32)
    rm[uniq] = np.arange(len(uniq), dtype=np.int32)
    return verts[uniq].astype(np.float32), rm[tris].astype(np.int32)


def _decimate_mesh_component_aware(
    verts: np.ndarray,
    faces: np.ndarray,
    target_tris: int = 9500,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Decimate a potentially multi-component mesh to ~target_tris without merging separate eyeballs/brows."""
    tris = triangulate_padded_faces(faces)
    comps = _find_tri_components(len(verts), tris)
    if len(tris) <= target_tris:
        pad = np.full((len(tris), 4), -1, dtype=np.int32)
        pad[:, :3] = tris
        comp_ids = np.zeros((len(tris),), dtype=np.int32)
        for ci, c_idx in enumerate(comps):
            comp_ids[c_idx] = ci
        return verts.astype(np.float32), pad, comp_ids

    total_t = float(len(tris))
    out_v: List[np.ndarray] = []
    out_t: List[np.ndarray] = []
    out_c: List[np.ndarray] = []
    v_off = 0
    for ci, c_idx in enumerate(comps):
        lv, lt = _compact_tri_mesh(verts, tris[c_idx])
        tgt = max(120, int(round(target_tris * (len(lt) / total_t))))
        if len(lt) > tgt:
            m = o3d.geometry.TriangleMesh()
            m.vertices = o3d.utility.Vector3dVector(lv.astype(np.float64))
            m.triangles = o3d.utility.Vector3iVector(lt.astype(np.int32))
            m.remove_duplicated_vertices()
            m.remove_degenerate_triangles()
            if len(m.triangles) > tgt:
                m = m.simplify_quadric_decimation(target_number_of_triangles=int(tgt))
            lv = np.asarray(m.vertices, dtype=np.float32)
            lt = np.asarray(m.triangles, dtype=np.int32)
        if len(lv) > 0 and len(lt) > 0:
            out_v.append(lv)
            out_t.append(lt + v_off)
            out_c.append(np.full((len(lt),), ci, dtype=np.int32))
            v_off += len(lv)

    mv = np.concatenate(out_v, axis=0).astype(np.float32)
    mt = np.concatenate(out_t, axis=0).astype(np.int32)
    mc = np.concatenate(out_c, axis=0).astype(np.int32)
    pad = np.full((len(mt), 4), -1, dtype=np.int32)
    pad[:, :3] = mt
    return mv, pad, mc


def compute_adaptive_scale_fact(
    current_scale: float,
    current_faces: int,
    target_faces: int,
    min_scale: float = 0.85,
    max_scale: float = 9.0,
) -> float:
    """Adjust QuadWild scaleFact inversely with sqrt(target_faces / current_faces) to hit target density."""
    if current_faces <= 0 or target_faces <= 0:
        return float(current_scale)
    adj = float(current_scale) * math.sqrt(float(current_faces) / float(target_faces))
    return float(np.clip(adj, min_scale, max_scale))


def prepare_stage1b_skin_and_parts(
    hp_verts: np.ndarray,
    hp_faces: np.ndarray,
    part_ckpt: Path,
    work_dir: Path,
    voxel_size: float = 0.022,
    skin_target_tris: int = 9000,
    detect_fused_parts: bool = True,
) -> Dict:
    """Run Stage 1B PartSegGNN at component level (with non-destructive fused overlay option), keeping Skin comp 0 watertight."""
    work_dir.mkdir(parents=True, exist_ok=True)
    hp_tris = triangulate_padded_faces(hp_faces)
    hp_comps = _find_tri_components(len(hp_verts), hp_tris)

    pv, pf, p_cids = _decimate_mesh_component_aware(hp_verts, hp_faces, target_tris=9500)
    pred = predict_head_parts(part_ckpt, pv, pf)
    probs = pred["probs"]

    hp_canon_v = fit_canonical_box(hp_verts, margin=1.05).to_canonical(hp_verts)
    proxy_parts = np.zeros((len(pf),), dtype=np.uint8)
    part_hp_tris: Dict[str, List[np.ndarray]] = {}
    present_set = {"skin"}

    # Comp 0 is ALWAYS kept 100% intact as Skin (never punch holes into the main head shell).
    if len(hp_comps) > 1:
        for ci in range(1, len(hp_comps)):
            c_tris = hp_comps[ci]
            if len(c_tris) < 60:
                continue
            pmask = p_cids == ci
            if not np.any(pmask):
                continue
            mp = probs[pmask].mean(axis=0)
            sec_p = mp[1:5]
            best_sec = 1 + int(np.argmax(sec_p))
            best_p = float(sec_p.max())
            if best_p < 0.10:
                continue
            if best_sec in (1, 2):
                cx = float(hp_canon_v[np.unique(hp_tris[c_tris]), 0].mean())
                best_sec = 1 if cx >= 0.0 else 2
            proxy_parts[pmask] = best_sec
            pname = PART_LABELS[best_sec]
            part_hp_tris.setdefault(pname, []).append(hp_tris[c_tris])
            present_set.add(pname)
    elif detect_fused_parts and len(hp_comps) == 1:
        # Single-shell fused humanoid head: extract high-relief secondary overlay parts without deleting Skin triangles
        mn, mx = hp_canon_v.min(axis=0), hp_canon_v.max(axis=0)
        span = np.maximum(mx - mn, 1e-4)
        y_aspect = float(span[1]) / float(span[2])
        if y_aspect < 1.15:
            p_tris = triangulate_padded_faces(pf)
            pv_canon = fit_canonical_box(pv, margin=1.05).to_canonical(pv)
            g_f = build_face_graph(pv_canon, pf, compute_sym=False)
            max_dih = g_f["face_feats"][:, 12]
            n_pf = len(pf)
            f_adj: List[List[int]] = [[] for _ in range(n_pf)]
            for s_i, d_i in zip(g_f["adj_src"].tolist(), g_f["adj_dst"].tolist()):
                f_adj[s_i].append(d_i)
            face_p = pred["face_parts"]
            accepted_mask = np.zeros((n_pf,), dtype=bool)
            for cid in (1, 2, 3):
                cmask = face_p == cid
                if int(cmask.sum()) < 25:
                    continue
                vis = np.zeros((n_pf,), dtype=bool)
                for fi in np.flatnonzero(cmask):
                    if vis[fi]:
                        continue
                    comp: List[int] = []
                    q = deque([int(fi)])
                    vis[fi] = True
                    while q:
                        u = q.popleft()
                        comp.append(u)
                        for nb in f_adj[u]:
                            if cmask[nb] and not vis[nb]:
                                vis[nb] = True
                                q.append(nb)
                    if len(comp) < 25:
                        continue
                    comp_arr = np.asarray(comp, dtype=np.int32)
                    mean_p = float(probs[comp_arr, cid].mean())
                    bnd_faces = [u for u in comp if any(not cmask[nb] for nb in f_adj[u])]
                    bnd_dih = float(max_dih[bnd_faces].mean()) if bnd_faces else float(max_dih[comp_arr].mean())
                    if mean_p >= 0.78 and bnd_dih >= 0.14:
                        proxy_parts[comp_arr] = cid
                        accepted_mask[comp_arr] = True
            if np.any(accepted_mask):
                p_c = pv[p_tris].mean(axis=1)
                h_c = hp_verts[hp_tris].mean(axis=1)
                dists, nn = cKDTree(p_c).query(h_c, k=1)
                matched_cid = proxy_parts[nn]
                for cid in (1, 2, 3):
                    hm = (matched_cid == cid) & (dists <= 0.08)
                    if int(hm.sum()) >= 20:
                        pname = PART_LABELS[cid]
                        part_hp_tris.setdefault(pname, []).append(hp_tris[hm])
                        present_set.add(pname)

    present_parts = [p for p in PART_LABELS[:5] if p in present_set]

    seg_npz = work_dir / "stage1b_seg_proxy.npz"
    np.savez_compressed(seg_npz, vertices=pv.astype(np.float32), faces=pf.astype(np.int32), face_parts=proxy_parts.astype(np.uint8))

    # Save intact Skin component 0 directly as clean_skin_target.obj
    clean_skin_target_obj = work_dir / "skin_clean_target.obj"
    skin_v, skin_t = _compact_tri_mesh(hp_verts, hp_tris[hp_comps[0]])
    _save_obj(clean_skin_target_obj, skin_v, skin_t)

    skin_tri_manifold_obj = work_dir / "skin_manifold_tri.obj"
    bscript = f"""
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath={str(clean_skin_target_obj.resolve())!r}, up_axis="Z", forward_axis="Y")
o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
bpy.context.view_layer.objects.active = o
o.select_set(True)

# Create closed 2-manifold smoothed voxel shell + triangulate + decimate to ~9k tris
o.data.remesh_voxel_size = {float(voxel_size)}
bpy.ops.object.voxel_remesh()
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.separate(type="LOOSE")
bpy.ops.object.mode_set(mode="OBJECT")
parts = sorted([x for x in bpy.context.scene.objects if x.type == "MESH"], key=lambda x: len(x.data.polygons), reverse=True)
for x in parts[1:]:
    bpy.data.objects.remove(x, do_unlink=True)
vox = parts[0]
vox.select_set(True)
bpy.context.view_layer.objects.active = vox
sm = vox.modifiers.new("Smooth", "SMOOTH")
sm.factor = 0.40
sm.iterations = 3
bpy.ops.object.modifier_apply(modifier="Smooth")
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.mesh.quads_convert_to_tris()
bpy.ops.object.mode_set(mode="OBJECT")
n_t = len(vox.data.polygons)
if n_t > {int(skin_target_tris * 1.15)}:
    dec = vox.modifiers.new("Dec", "DECIMATE")
    dec.ratio = float({int(skin_target_tris)}) / float(n_t)
    bpy.ops.object.modifier_apply(modifier="Dec")
bpy.ops.wm.obj_export(filepath={str(skin_tri_manifold_obj.resolve())!r}, export_selected_objects=True, up_axis="Z", forward_axis="Y", export_materials=False, export_uv=False, export_normals=False)
"""
    spy = work_dir / "clean_skin.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)

    # Extract clean secondary part OBJ targets
    part_objs: Dict[str, Path] = {}
    for pname in ("eye_left", "eye_right", "brow_lash", "oral"):
        tri_list = part_hp_tris.get(pname)
        if not tri_list:
            continue
        ptris = np.concatenate(tri_list, axis=0)
        if len(ptris) < 12:
            continue
        pv_c, pt_c = _compact_tri_mesh(hp_verts, ptris)
        p_obj = work_dir / f"part_{pname}_hp.obj"
        _save_obj(p_obj, pv_c, pt_c)
        part_objs[pname] = p_obj

    return {
        "present_parts": present_parts,
        "seg_proxy_npz": seg_npz,
        "clean_skin_target_obj": clean_skin_target_obj,
        "skin_manifold_tri_obj": skin_tri_manifold_obj,
        "part_hp_objs": part_objs,
    }


def predict_thinned_loops_for_skin(
    loop_ckpt: Path,
    skin_tri_obj: Path,
    overlay_obj: Optional[Path] = None,
    sharp_path: Optional[Path] = None,
) -> Dict:
    """Predict FeatureLoopGNN probabilities on Skin manifold tri mesh, skeletonize 1-edge loops, and export .sharp."""
    v, f = _load_obj(skin_tri_obj)
    tris = triangulate_padded_faces(f)
    box = fit_canonical_box(v, margin=1.05)
    v_canon = box.to_canonical(v).astype(np.float32)
    g = build_edge_graph(v_canon, f, compute_sym=True)
    edges = g["edges"]

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(loop_ckpt, map_location="cpu", weights_only=True)
    net = UVSeamEdgeGNN(**ck["config"]).to(dev).eval()
    net.load_state_dict(ck["model"])
    th = float(ck.get("thresh", 0.55))

    with torch.no_grad():
        logits = net(
            torch.from_numpy(g["edge_feats"]).to(dev),
            torch.from_numpy(g["adj_src"]).to(dev),
            torch.from_numpy(g["adj_dst"]).to(dev),
        )
        probs = torch.sigmoid(logits).cpu().numpy()

    sel, blended = thin_feature_loops(
        v_canon,
        edges,
        probs,
        sym_edge_idx=g["sym_edge_idx"],
        is_interior_vert=g["is_interior_vert"],
        quantile=0.88,
        min_prob=max(0.48, th * 0.85),
        max_edges=460,
        min_comp_edges=3,
    )

    if overlay_obj is not None:
        vn = compute_vertex_normals(v, tris)
        ov_v: List[np.ndarray] = []
        ov_f: List[List[int]] = []
        half_w = 0.0065
        for a_i, b_i in edges[sel]:
            pa, pb = v[a_i], v[b_i]
            n_avg = vn[a_i] + vn[b_i]
            nn = float(np.linalg.norm(n_avg))
            n_avg = (n_avg / nn) if nn > 1e-6 else np.array([0.0, -1.0, 0.0], dtype=np.float32)
            de = pb - pa
            dn = float(np.linalg.norm(de))
            if dn < 1e-6:
                continue
            tan = np.cross(de / dn, n_avg)
            tn = float(np.linalg.norm(tan))
            if tn < 1e-6:
                continue
            tan = (tan / tn) * half_w
            lift = n_avg * 0.007
            b0 = len(ov_v)
            ov_v.extend([pa + lift - tan, pb + lift - tan, pb + lift + tan, pa + lift + tan])
            ov_f.append([b0, b0 + 1, b0 + 2, b0 + 3])
        if ov_v:
            _save_obj(overlay_obj, np.asarray(ov_v, dtype=np.float32), np.asarray(ov_f, dtype=np.int32))
        else:
            _save_obj(overlay_obj, np.zeros((0, 3), dtype=np.float32), np.zeros((0, 4), dtype=np.int32))

    sharp_records = 0
    if sharp_path is not None:
        sharp_records = export_quadwild_sharp(tris, edges, sel, sharp_path)

    return {
        "verts": v,
        "tris": tris,
        "edges": edges,
        "sel_mask": sel,
        "selected_edges": edges[sel],
        "num_sharp_edges": int(sel.sum()),
        "sharp_records": sharp_records,
    }


def _shrinkwrap_and_export_blender(
    remeshed_obj: Path,
    clean_skin_target_obj: Path,
    out_obj: Path,
    max_disp: float = 0.035,
    smooth_iters: int = 2,
    smooth_factor: float = 0.25,
) -> None:
    """Clamped Shrinkwrap onto Skin target + gentle relax smooth + consistent outward normals."""
    tmp = Path(tempfile.mkdtemp(prefix="sw_v2_"))
    bscript = f"""
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath={str(clean_skin_target_obj.resolve())!r}, up_axis="Z", forward_axis="Y")
tgt = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
tgt.name = "CleanSkinTarget"

bpy.ops.wm.obj_import(filepath={str(remeshed_obj.resolve())!r}, up_axis="Z", forward_axis="Y")
o = [x for x in bpy.context.scene.objects if x.type == "MESH" and x is not tgt][0]
tgt.select_set(False)
o.select_set(True)
bpy.context.view_layer.objects.active = o

p0 = [v.co.copy() for v in o.data.vertices]
sw = o.modifiers.new("SW", "SHRINKWRAP")
sw.target = tgt
sw.wrap_method = "NEAREST_SURFACEPOINT"
sw.wrap_mode = "ON_SURFACE"
bpy.ops.object.modifier_apply(modifier="SW")

max_d = float({float(max_disp)})
for v, orig in zip(o.data.vertices, p0):
    d = v.co - orig
    if d.length > max_d:
        v.co = orig + d.normalized() * max_d

if int({int(smooth_iters)}) > 0:
    sm = o.modifiers.new("Smooth", "SMOOTH")
    sm.factor = float({float(smooth_factor)})
    sm.iterations = int({int(smooth_iters)})
    bpy.ops.object.modifier_apply(modifier="Smooth")

bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.wm.obj_export(filepath={str(out_obj.resolve())!r}, export_selected_objects=True, up_axis="Z", forward_axis="Y", export_materials=False, export_uv=False, export_normals=False)
"""
    spy = tmp / "sw.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)


def remesh_skin_quadwild(
    skin_tri_obj: Path,
    sharp_path: Path,
    clean_skin_target_obj: Path,
    out_quad_obj: Path,
    work_dir: Path,
    scale_fact: float = 2.8,
    target_faces: Optional[int] = 2400,
    do_remesh: int = 1,
    use_sharp: bool = False,
) -> Dict:
    """Run QuadWild-BiMDF organic cross-field tracing + quadrangulation + adaptive scaleFact + clamped Shrinkwrap."""
    qw_dir = work_dir / "qw_work"
    qw_dir.mkdir(parents=True, exist_ok=True)
    for stale in list(qw_dir.glob("*_p0*")) + list(qw_dir.glob("*_quadrangulation*")):
        stale.unlink(missing_ok=True)
    mesh_in = qw_dir / "skin.obj"
    v, f = _load_obj(skin_tri_obj)
    tris = triangulate_padded_faces(f)
    _save_obj(mesh_in, v, tris)

    sharp_copy = qw_dir / "skin.sharp"
    if use_sharp:
        sharp_copy.write_text(sharp_path.read_text(encoding="utf-8"), encoding="utf-8")
    else:
        sharp_copy.write_text("0\n", encoding="utf-8")

    prep_txt = qw_dir / "prep.txt"
    prep_txt.write_text(
        f"do_remesh {int(do_remesh)}\n"
        f"sharp_feature_thr -1\n"
        f"alpha 0.02\n"
        f"scaleFact 1\n",
        encoding="utf-8",
    )

    base_flow = (QUADWILD_DIR / "config/main_config/flow.txt").read_text(encoding="utf-8").splitlines()
    main_txt = qw_dir / "flow_custom.txt"

    def _write_flow(sf: float) -> None:
        lines = [
            f"scaleFact {float(sf):.4f}" if ln.strip().startswith("scaleFact ") else ln
            for ln in base_flow
        ]
        main_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

    t0 = time.perf_counter()
    subprocess.run(
        [str(QUADWILD_DIR / "quadwild.exe"), str(mesh_in.resolve()), "2", str(sharp_copy.resolve()), str(prep_txt.resolve())],
        cwd=str(QUADWILD_DIR),
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        timeout=90,
    )
    p0_cands = sorted(qw_dir.glob("*_p0.obj"))
    if not p0_cands:
        raise FileNotFoundError(f"QuadWild step 2 did not produce *_p0.obj in {qw_dir}")
    p0_obj = p0_cands[0]

    cur_scale = float(scale_fact)
    raw_quad: Optional[Path] = None
    max_iters = 3 if (target_faces is not None and target_faces > 0) else 1
    for _it in range(max_iters):
        for stale in qw_dir.glob("*_quadrangulation*"):
            stale.unlink(missing_ok=True)
        _write_flow(cur_scale)
        # Note: Windows binary quad_from_patches.exe often raises CRT teardown code 2147483651 AFTER saving *_quadrangulation*.obj
        subprocess.run(
            [str(QUADWILD_DIR / "quad_from_patches.exe"), str(p0_obj.resolve()), "1", str(main_txt.resolve())],
            cwd=str(QUADWILD_DIR),
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
            timeout=90,
        )
        quad_cands = sorted(qw_dir.glob("*_quadrangulation_smooth.obj")) or sorted(qw_dir.glob("*_quadrangulation.obj"))
        quad_cands = [p for p in quad_cands if p.stat().st_size > 200]
        if not quad_cands:
            raise FileNotFoundError(f"quad_from_patches did not produce quadrangulation OBJ in {qw_dir}")
        raw_quad = quad_cands[0]
        if target_faces is None or target_faces <= 0:
            break
        _, qf_raw = _load_obj(raw_quad)
        n_f = len(qf_raw)
        if 0.65 * target_faces <= n_f <= 1.45 * target_faces:
            break
        new_scale = compute_adaptive_scale_fact(cur_scale, n_f, int(target_faces))
        if abs(new_scale - cur_scale) < 0.05:
            break
        cur_scale = new_scale

    assert raw_quad is not None
    _shrinkwrap_and_export_blender(raw_quad, clean_skin_target_obj, out_quad_obj)
    return {"runtime_s": round(time.perf_counter() - t0, 2), "scale_fact_used": round(cur_scale, 3), "raw_quad_obj": str(raw_quad)}


def remesh_skin_quadriflow(
    skin_tri_obj: Path,
    sharp_edges: np.ndarray,
    clean_skin_target_obj: Path,
    out_quad_obj: Path,
    target_faces: int = 2400,
) -> Dict:
    """Run cavity-clean Guided QuadriFlow on clean outer Skin manifold mesh + Shrinkwrap onto Skin-only target."""
    v, _ = _load_obj(skin_tri_obj)
    mids = 0.5 * (v[sharp_edges[:, 0]] + v[sharp_edges[:, 1]]) if len(sharp_edges) else np.zeros((0, 3), dtype=np.float32)
    tmp = Path(tempfile.mkdtemp(prefix="qf_v2_"))
    mids_npy = tmp / "sharp_mids.npy"
    np.save(mids_npy, mids.astype(np.float32))
    raw_qf = tmp / "qf_raw.obj"

    bscript = f"""
import bpy, bmesh
import numpy as np
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath={str(skin_tri_obj.resolve())!r}, up_axis="Z", forward_axis="Y")
o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
o.select_set(True)
bpy.context.view_layer.objects.active = o

smids = np.load({str(mids_npy)!r})
sharp_keys = {{(round(float(x), 3), round(float(y), 3), round(float(z), 3)) for x, y, z in smids}}
bm = bmesh.new(); bm.from_mesh(o.data)
in_bnd = sum(1 for e in bm.edges if e.is_boundary)
cnt = 0
for e in bm.edges:
    m = 0.5 * (e.verts[0].co + e.verts[1].co)
    if (round(float(m.x), 3), round(float(m.y), 3), round(float(m.z), 3)) in sharp_keys:
        e.smooth = False
        cnt += 1
    else:
        e.smooth = True
bm.to_mesh(o.data); bm.free()

bpy.ops.object.quadriflow_remesh(
    use_mesh_symmetry=True,
    use_preserve_sharp=(cnt > 0),
    use_preserve_boundary=True,
    mode="FACES",
    target_faces={int(target_faces)},
    seed=0,
)
bm_out = bmesh.new(); bm_out.from_mesh(o.data)
out_bnd = sum(1 for e in bm_out.edges if e.is_boundary)
bm_out.free()
if in_bnd == 0 and out_bnd > 0 and cnt > 0:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath={str(skin_tri_obj.resolve())!r}, up_axis="Z", forward_axis="Y")
    o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.quadriflow_remesh(
        use_mesh_symmetry=True,
        use_preserve_sharp=False,
        use_preserve_boundary=True,
        mode="FACES",
        target_faces={int(target_faces)},
        seed=0,
    )
bpy.ops.wm.obj_export(filepath={str(raw_qf.resolve())!r}, export_selected_objects=True, up_axis="Z", forward_axis="Y", export_materials=False, export_uv=False, export_normals=False)
"""
    spy = tmp / "qf.py"
    spy.write_text(bscript, encoding="utf-8")
    t0 = time.perf_counter()
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    _shrinkwrap_and_export_blender(raw_qf, clean_skin_target_obj, out_quad_obj)
    return {"runtime_s": round(time.perf_counter() - t0, 2)}


def remesh_secondary_part_blender(
    in_hp_obj: Path,
    out_obj: Path,
    target_faces: int = 180,
) -> None:
    """Cleanly decimate + convert secondary part (Eye_L/R, Brow_Lash, Oral) to manifold quad-dominant midpoly."""
    tmp = Path(tempfile.mkdtemp(prefix="part_rem_"))
    bscript = f"""
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath={str(in_hp_obj.resolve())!r}, up_axis="Z", forward_axis="Y")
o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
o.select_set(True)
bpy.context.view_layer.objects.active = o
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.remove_doubles(threshold=0.001)
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.object.mode_set(mode="OBJECT")
n_f = len(o.data.polygons)
if n_f > {int(target_faces * 2)}:
    dec = o.modifiers.new("Dec", "DECIMATE")
    dec.ratio = float({int(target_faces * 2)}) / float(max(n_f, 1))
    bpy.ops.object.modifier_apply(modifier="Dec")
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.tris_convert_to_quads(face_threshold=0.72, shape_threshold=0.72, uvs=False, vcols=False, seam=False, sharp=False, materials=False)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.wm.obj_export(filepath={str(out_obj.resolve())!r}, export_selected_objects=True, up_axis="Z", forward_axis="Y", export_materials=False, export_uv=False, export_normals=False)
"""
    spy = tmp / "part.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)


def assemble_multipart_head(
    skin_obj: Path,
    part_mid_objs: Dict[str, Path],
    out_npz: Path,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Assemble Skin + present secondary parts into unified canonical (vertices, faces, face_parts) .npz."""
    all_v: List[np.ndarray] = []
    all_f: List[np.ndarray] = []
    all_p: List[np.ndarray] = []
    v_off = 0

    sv, sf = _load_obj(skin_obj)
    all_v.append(sv)
    all_f.append(sf)
    all_p.append(np.zeros((len(sf),), dtype=np.uint8))
    v_off += len(sv)

    for pname in PART_LABELS[1:5]:
        p_obj = part_mid_objs.get(pname)
        if p_obj is None or not p_obj.exists():
            continue
        pv, pf = _load_obj(p_obj)
        if len(pv) == 0 or len(pf) == 0:
            continue
        pid = PART_TO_ID[pname]
        pf_off = np.where(pf >= 0, pf + v_off, -1).astype(np.int32)
        all_v.append(pv)
        all_f.append(pf_off)
        all_p.append(np.full((len(pf),), pid, dtype=np.uint8))
        v_off += len(pv)

    mv = np.concatenate(all_v, axis=0).astype(np.float32)
    mf = np.concatenate(all_f, axis=0).astype(np.int32)
    mp = np.concatenate(all_p, axis=0).astype(np.uint8)
    out_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out_npz, vertices=mv, faces=mf, face_parts=mp)
    return mv, mf, mp
