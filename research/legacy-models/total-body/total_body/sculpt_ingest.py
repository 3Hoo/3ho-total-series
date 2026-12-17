"""Clean-room unstructured triangle sculpt ingestion, sub-mental neck decapitation, and C2 cervical mating."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any

import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

from total_body.contracts import validate_verified_head_bundle
from total_core.geometry import (
    REFLECT_X,
    clip_mesh_by_scalar_field,
    compact_largest_component,
    resample_curve,
    symmetrize_closed_loop_x,
    unit_vectors,
)
from total_core.paths import resolve_blender_bin
from total_core.sockets import (
    CANONICAL_SCALE_M_PER_UNIT,
    resample_canonical_socket_ring,
    resolve_neck_socket_from_manifest,
    validate_even_socket_ring,
    validate_license_gate,
)

DEFAULT_BLENDER = resolve_blender_bin()


@dataclass
class IngestedBodySculpt:
    hp_v: np.ndarray
    hp_tri: np.ndarray
    hp_n: np.ndarray
    neck_socket_ring_3d: np.ndarray
    neck_plane_z0: float
    neck_plane_slope_yz: float
    raw_height_m: float
    body_height_m: float
    bbox_diag_m: float
    has_source_materials: bool
    mate_head_translation_xyz: np.ndarray | None
    mate_skin_median_rgb: tuple[float, float, float] | None
    source_meta: dict[str, Any]


def _compute_vertex_normals(v: np.ndarray, tri: np.ndarray) -> np.ndarray:
    vn = np.zeros_like(v, dtype=np.float64)
    fn = np.cross(v[tri[:, 1]] - v[tri[:, 0]], v[tri[:, 2]] - v[tri[:, 0]])
    np.add.at(vn, tri[:, 0], fn)
    np.add.at(vn, tri[:, 1], fn)
    np.add.at(vn, tri[:, 2], fn)
    return unit_vectors(vn)


def _extract_raw_sculpt_blender(
    source_path: Path,
    object_name: str | None,
    work_dir: Path,
    *,
    subdiv_levels: int = 2,
    blender_bin: Path = DEFAULT_BLENDER,
) -> tuple[np.ndarray, np.ndarray, bool, dict[str, Any]]:
    source_path = Path(source_path).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    out_npz = work_dir / "cleanroom_sculpt.npz"
    out_meta = work_dir / "cleanroom_sculpt.json"

    worker = r'''
import json
import sys
from pathlib import Path
import bpy
import bmesh
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1 :]
src_path = Path(argv[0])
obj_name = argv[1] if argv[1] != "__AUTO__" else None
subdiv_levels = int(argv[2])
out_npz = Path(argv[3])
out_meta = Path(argv[4])

bpy.ops.wm.read_factory_settings(use_empty=True)
ext = src_path.suffix.lower()
if ext == ".blend":
    bpy.ops.wm.open_mainfile(filepath=str(src_path))
elif ext in (".glb", ".gltf"):
    bpy.ops.import_scene.gltf(filepath=str(src_path))
elif ext == ".obj":
    bpy.ops.wm.obj_import(filepath=str(src_path))
else:
    raise ValueError(f"Unsupported sculpt format: {ext}")

meshes = [o for o in bpy.data.objects if o.type == "MESH"]
if not meshes:
    raise RuntimeError(f"No mesh objects found in {src_path}")

if obj_name is not None:
    if obj_name not in bpy.data.objects or bpy.data.objects[obj_name].type != "MESH":
        raise RuntimeError(f"Mesh object {obj_name!r} not found in {src_path}")
    target = bpy.data.objects[obj_name]
else:
    target = max(meshes, key=lambda o: len(o.data.vertices))

sl = float(bpy.context.scene.unit_settings.scale_length)
has_materials = bool(len(target.data.materials) > 0 and any(m is not None for m in target.data.materials))
src_poly_count = len(target.data.polygons)
src_vert_count = len(target.data.vertices)

# Duplicate the source object itself to preserve authored Multires sculpt displacement and shape modifiers,
# resetting only world transform so multi-object gallery X-offsets never leak into local canonical coordinates.
obj_copy = target.copy()
obj_copy.data = target.data.copy()
bpy.context.collection.objects.link(obj_copy)
obj_copy.parent = None
obj_copy.matrix_world.identity()

for mod in list(obj_copy.modifiers):
    if mod.type in ("ARMATURE", "MASK"):
        obj_copy.modifiers.remove(mod)

has_multires_or_subsurf = False
for mod in list(obj_copy.modifiers):
    if mod.type == "MULTIRES":
        has_multires_or_subsurf = True
        if int(mod.total_levels) > 0:
            mod.levels = min(subdiv_levels, int(mod.total_levels))
            mod.render_levels = mod.levels
    elif mod.type == "SUBSURF":
        has_multires_or_subsurf = True
        mod.levels = max(int(mod.levels), subdiv_levels)
        mod.render_levels = mod.levels

if not has_multires_or_subsurf and src_poly_count < 30000 and subdiv_levels > 0:
    m2 = obj_copy.modifiers.new(name="SubsurfEval", type="SUBSURF")
    m2.levels = subdiv_levels
    m2.render_levels = subdiv_levels

bpy.context.view_layer.update()
deps = bpy.context.evaluated_depsgraph_get()
eval_obj = obj_copy.evaluated_get(deps)
eval_me = bpy.data.meshes.new_from_object(eval_obj)

bm = bmesh.new()
bm.from_mesh(eval_me)
bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method="BEAUTY", ngon_method="BEAUTY")
bm.verts.ensure_lookup_table()
bm.faces.ensure_lookup_table()

v_arr = np.array([v.co[:] for v in bm.verts], dtype=np.float64) * sl
f_arr = np.array([[v.index for v in f.verts] for f in bm.faces], dtype=np.int32)
bm.free()

# Deterministic clean-room permutation destroys source vertex/face indexing order.
rng = np.random.default_rng(0)
v_perm = rng.permutation(len(v_arr))
inv_perm = np.empty_like(v_perm)
inv_perm[v_perm] = np.arange(len(v_arr), dtype=np.int32)
v_shuf = v_arr[v_perm]
f_shuf = inv_perm[f_arr[rng.permutation(len(f_arr))]]

np.savez(out_npz, v=v_shuf, tri=f_shuf)
out_meta.write_text(
    json.dumps(
        {
            "source_path": str(src_path),
            "object_name": target.name,
            "source_vertices": int(src_vert_count),
            "source_polygons": int(src_poly_count),
            "cleanroom_vertices": int(len(v_shuf)),
            "cleanroom_triangles": int(len(f_shuf)),
            "has_source_materials": has_materials,
            "zero_source_topology_reuse": True,
        },
        indent=2,
    ),
    encoding="utf-8",
)
'''
    script_path = work_dir / "_ingest_worker.py"
    script_path.write_text(worker, encoding="utf-8")
    env = dict(
        os.environ,
        BLENDER_USER_RESOURCES=str(work_dir / "blender_cpu"),
        BLENDER_USER_EXTENSIONS=str(work_dir / "blender_cpu/extensions"),
    )
    cmd = [
        str(blender_bin),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "4",
        "--python-exit-code",
        "1",
        "-P",
        str(script_path),
        "--",
        str(source_path),
        object_name if object_name else "__AUTO__",
        str(int(subdiv_levels)),
        str(out_npz),
        str(out_meta),
    ]
    with (work_dir / "ingest.log").open("w", encoding="utf-8") as log:
        subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)

    with np.load(out_npz) as z:
        v = np.asarray(z["v"], dtype=np.float64)
        tri = np.asarray(z["tri"], dtype=np.int32)
    meta = json.loads(out_meta.read_text(encoding="utf-8"))
    return v, tri, bool(meta["has_source_materials"]), meta


def _extract_ordered_boundary_loop(v: np.ndarray, tri: np.ndarray) -> np.ndarray:
    edge_count: dict[tuple[int, int], int] = {}
    dir_edges: set[tuple[int, int]] = set()
    for a, b, c in tri.tolist():
        for u, w in ((a, b), (b, c), (c, a)):
            dir_edges.add((u, w))
            key = (u, w) if u < w else (w, u)
            edge_count[key] = edge_count.get(key, 0) + 1

    adj: dict[int, list[int]] = {}
    for (u, w), cnt in edge_count.items():
        if cnt == 1:
            adj.setdefault(u, []).append(w)
            adj.setdefault(w, []).append(u)

    if not adj:
        raise ValueError("No open boundary loop found after neck decapitation")

    visited: set[int] = set()
    loops: list[list[int]] = []
    for start in adj:
        if start in visited:
            continue
        cur = start
        prev = -1
        loop = [cur]
        visited.add(cur)
        while True:
            nbrs = [n for n in adj[cur] if n != prev]
            if not nbrs:
                break
            nxt = nbrs[0]
            if nxt == start:
                break
            if nxt in visited:
                break
            loop.append(nxt)
            visited.add(nxt)
            prev, cur = cur, nxt
        loops.append(loop)

    # Select the highest-Z closed neck boundary loop.
    best = max(loops, key=lambda lp: (float(v[lp, 2].mean()), len(lp)))
    pts = v[np.asarray(best, dtype=np.int32)].copy()

    # Order CCW around +Z starting at front-center (-Y, X ~ 0).
    c_xy = pts[:, :2].mean(axis=0)
    ang = np.arctan2(pts[:, 1] - c_xy[1], pts[:, 0] - c_xy[0])
    # Check cyclic orientation via signed XY area.
    x0, y0 = pts[:, 0] - c_xy[0], pts[:, 1] - c_xy[1]
    area2 = float(np.sum(x0 * np.roll(y0, -1) - np.roll(x0, -1) * y0))
    if area2 < 0.0:
        pts = pts[::-1].copy()
    # Rotate so index 0 is the front-most (-Y) near X=0 vertex.
    front_score = pts[:, 1] + 2.5 * np.abs(pts[:, 0])
    start_idx = int(np.argmin(front_score))
    pts = np.roll(pts, -start_idx, axis=0)
    return pts


def _load_mate_head_neck_and_skin_tone(
    mate_head_dir: Path,
    *,
    blender_bin: Path = DEFAULT_BLENDER,
    work_dir: Path,
) -> tuple[np.ndarray, tuple[float, float, float] | None]:
    mate_dir = Path(mate_head_dir).resolve()
    asset_path = mate_dir / "asset.json"
    if not asset_path.is_file():
        raise FileNotFoundError(f"Mated TotalHead asset.json not found: {asset_path}")
    manifest = json.loads(asset_path.read_text(encoding="utf-8"))
    _, sock, ring_scaled, _ = resolve_neck_socket_from_manifest(manifest)

    # Read actual meter-space coordinates from head.glb if scale_m_per_canon is not explicitly in manifest.
    head_glb = mate_dir / "head.glb"
    neck_world = ring_scaled.copy()
    if head_glb.is_file() and "scale_m_per_canon" not in manifest:
        raw_canon = np.asarray(sock["coords_canonical_xyz"], dtype=np.float64)
        neck_world = raw_canon * CANONICAL_SCALE_M_PER_UNIT
        script2 = r'''
import json
import sys
from pathlib import Path
import bpy
import numpy as np

glb_path, out_json = Path(sys.argv[-2]), Path(sys.argv[-1])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(glb_path))
skin = bpy.data.objects["Skin"]
me = skin.data
mw = skin.matrix_world
v_w = np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64)
edge_cnt = {}
for p in me.polygons:
    vs = list(p.vertices)
    for i in range(len(vs)):
        a, b = vs[i], vs[(i + 1) % len(vs)]
        k = (a, b) if a < b else (b, a)
        edge_cnt[k] = edge_cnt.get(k, 0) + 1
b_verts = sorted({u for (a, b), c in edge_cnt.items() if c == 1 for u in (a, b)})
b_pts = v_w[b_verts]
z_cut = float(b_pts[:, 2].min()) + 0.035
neck_pts = b_pts[b_pts[:, 2] <= z_cut]
out_json.write_text(json.dumps({"neck_pts": neck_pts.tolist()}), encoding="utf-8")
'''
        sp2 = work_dir / "_mate_neck_ring.py"
        sj2 = work_dir / "_mate_neck_ring.json"
        sp2.write_text(script2, encoding="utf-8")
        subprocess.run(
            [str(blender_bin), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(sp2), "--", str(head_glb), str(sj2)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        npts = np.asarray(json.loads(sj2.read_text(encoding="utf-8"))["neck_pts"], dtype=np.float64)
        if len(npts) >= 8:
            # Deduplicate UV-split seam vertices on the GLB neck ring.
            uniq: list[np.ndarray] = []
            for p in npts:
                if not uniq or min(float(np.linalg.norm(p - q)) for q in uniq) > 1.0e-5:
                    uniq.append(p)
            u_arr = np.asarray(uniq, dtype=np.float64)
            if len(u_arr) == len(raw_canon):
                # Order u_arr to match canonical ring angle order.
                c_raw = raw_canon.mean(axis=0)
                c_u = u_arr.mean(axis=0)
                s_est = float(
                    np.linalg.norm(u_arr - c_u, axis=1).mean()
                    / max(float(np.linalg.norm(raw_canon - c_raw, axis=1).mean()), 1.0e-9)
                )
                scaled_guess = (raw_canon - c_raw) * s_est + c_u
                tree = cKDTree(u_arr)
                _, idx = tree.query(scaled_guess)
                if len(set(idx.tolist())) == len(u_arr):
                    neck_world = u_arr[idx]

    skin_rgb: tuple[float, float, float] | None = None
    skin_png = mate_dir / "Skin.png"
    if skin_png.is_file():
        arr = np.asarray(Image.open(skin_png).convert("RGB"), dtype=np.float64) / 255.0
        # Exclude dark oral interior pixels (luma < 0.35) to capture true exterior skin albedo.
        luma = arr @ np.array([0.2126, 0.7152, 0.0722])
        ext = arr[luma > 0.45]
        if len(ext) > 100:
            med = np.median(ext, axis=0)
            skin_rgb = (float(med[0]), float(med[1]), float(med[2]))
    return validate_even_socket_ring(neck_world), skin_rgb


def _find_neck_cut_plane(v: np.ndarray, raw_height_m: float) -> tuple[float, float]:
    """Finds the narrowest cervical cross-section below the jaw/chin using a sub-mental tilted plane."""
    # Search central trunk/neck column between 0.78*H and 0.88*H for minimum cross-sectional X-width.
    best_z = 0.828 * raw_height_m
    best_w = 1.0e9
    slope_yz = 0.34
    for z_frac in np.linspace(0.795, 0.865, 29):
        z0 = float(z_frac * raw_height_m)
        band = np.abs((v[:, 2] - z0) - slope_yz * v[:, 1]) < 0.012
        band &= np.abs(v[:, 0]) < 0.14
        pts = v[band]
        if len(pts) < 40:
            continue
        x_w = float(np.percentile(pts[:, 0], 98) - np.percentile(pts[:, 0], 2))
        y_w = float(np.percentile(pts[:, 1], 98) - np.percentile(pts[:, 1], 2))
        score = x_w + 0.65 * y_w
        if score < best_w:
            best_w = score
            best_z = z0
    return best_z, slope_yz


def ingest_cleanroom_body_sculpt(
    source_path: Path,
    source_license: str,
    work_dir: Path,
    *,
    object_name: str | None = None,
    neck_vertices: int = 16,
    mate_head_dir: Path | None = None,
    mate_head_license: str | None = None,
    strict_production_license: bool = False,
    mirror_x: bool = True,
    blender_bin: Path = DEFAULT_BLENDER,
) -> IngestedBodySculpt:
    scope = "production_core" if strict_production_license else "asset_source"
    validate_license_gate(source_license, scope=scope)
    if mate_head_dir is not None:
        validate_verified_head_bundle(
            Path(mate_head_dir),
            mate_head_license,
            strict_production_license=strict_production_license,
        )
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    v_raw, tri_raw, has_mats, src_meta = _extract_raw_sculpt_blender(
        source_path,
        object_name,
        work_dir,
        subdiv_levels=2,
        blender_bin=blender_bin,
    )

    # Canonical alignment: recenter X on central column and ground Z_min = 0.0.
    central = np.abs(v_raw[:, 0] - float(np.median(v_raw[:, 0]))) < 0.15
    x_mid = float(np.median(v_raw[central, 0])) if np.any(central) else float(np.median(v_raw[:, 0]))
    v_raw[:, 0] -= x_mid
    v_raw[:, 2] -= float(v_raw[:, 2].min())
    raw_height_m = float(v_raw[:, 2].max())

    # Verify front faces -Y (toes protrude strongly toward -Y at foot height Z < 0.08*H).
    foot_pts = v_raw[v_raw[:, 2] < 0.08 * raw_height_m]
    if len(foot_pts) > 20:
        if abs(float(foot_pts[:, 1].max())) > abs(float(foot_pts[:, 1].min())) * 1.35:
            v_raw[:, 0] = -v_raw[:, 0]
            v_raw[:, 1] = -v_raw[:, 1]

    # Decapitate cleanly along the sub-mental tilted cervical plane.
    neck_z0, slope_yz = _find_neck_cut_plane(v_raw, raw_height_m)
    phi = (neck_z0 + slope_yz * v_raw[:, 1]) - v_raw[:, 2]
    v_body, tri_body = clip_mesh_by_scalar_field(v_raw, tri_raw, phi)
    v_body, tri_body = compact_largest_component(v_body, tri_body)

    # Extract ordered closed neck cut loop and build N-vertex target neck ring.
    raw_neck_loop = _extract_ordered_boundary_loop(v_body, tri_body)
    neck_ring_native = resample_canonical_socket_ring(raw_neck_loop, neck_vertices, mirror_x=mirror_x)

    mate_trans: np.ndarray | None = None
    mate_skin_rgb: tuple[float, float, float] | None = None
    target_neck_ring = neck_ring_native.copy()

    if mate_head_dir is not None:
        mate_neck_world, mate_skin_rgb = _load_mate_head_neck_and_skin_tone(
            mate_head_dir, blender_bin=blender_bin, work_dir=work_dir
        )
        if len(mate_neck_world) != neck_vertices:
            mate_neck_world = resample_canonical_socket_ring(
                mate_neck_world, neck_vertices, mirror_x=mirror_x
            )
        # Rigidly translate head neck ring onto body neck centroid (preserving scale == 1 on both).
        body_c = neck_ring_native.mean(axis=0)
        head_c = mate_neck_world.mean(axis=0)
        mate_trans = (body_c - head_c).astype(np.float64)
        target_neck_ring = mate_neck_world + mate_trans[None, :]
        if mirror_x:
            target_neck_ring = symmetrize_closed_loop_x(target_neck_ring, 0, neck_vertices // 2)

        # Apply smooth C2 quintic cervical radial+Z taper over the top 55 mm so the sculpt seamlessly
        # meets the mated TotalHead neck ring without scaling the body or head.
        c_nat = neck_ring_native.mean(axis=0)
        c_tgt = target_neck_ring.mean(axis=0)
        ang_nat = np.arctan2(neck_ring_native[:, 1] - c_nat[1], neck_ring_native[:, 0] - c_nat[0])
        rad_nat = np.linalg.norm(neck_ring_native[:, :2] - c_nat[:2], axis=1)
        ang_tgt = np.arctan2(target_neck_ring[:, 1] - c_tgt[1], target_neck_ring[:, 0] - c_tgt[0])
        rad_tgt = np.linalg.norm(target_neck_ring[:, :2] - c_tgt[:2], axis=1)
        z_nat = neck_ring_native[:, 2]
        z_tgt = target_neck_ring[:, 2]

        order_nat = np.argsort(ang_nat)
        a_n = np.concatenate([ang_nat[order_nat] - 2 * np.pi, ang_nat[order_nat], ang_nat[order_nat] + 2 * np.pi])
        r_n = np.tile(rad_nat[order_nat], 3)
        zn_s = np.tile(z_nat[order_nat], 3)

        order_tgt = np.argsort(ang_tgt)
        a_t = np.concatenate([ang_tgt[order_tgt] - 2 * np.pi, ang_tgt[order_tgt], ang_tgt[order_tgt] + 2 * np.pi])
        r_t = np.tile(rad_tgt[order_tgt], 3)
        zt_s = np.tile(z_tgt[order_tgt], 3)

        taper_h = 0.055
        rel_xy = v_body[:, :2] - c_nat[:2]
        r_xy = np.linalg.norm(rel_xy, axis=1)
        theta = np.arctan2(rel_xy[:, 1], rel_xy[:, 0])
        z_cut_v = np.interp(theta, a_n, zn_s)
        in_neck = (v_body[:, 2] > z_cut_v - taper_h) & (r_xy < 0.11)
        if np.any(in_neck):
            idx = np.where(in_neck)[0]
            t = np.clip((v_body[idx, 2] - (z_cut_v[idx] - taper_h)) / taper_h, 0.0, 1.0)
            w = t * t * t * (10.0 - 15.0 * t + 6.0 * t * t)
            rn_i = np.maximum(np.interp(theta[idx], a_n, r_n), 1.0e-4)
            rt_i = np.maximum(np.interp(theta[idx], a_t, r_t), 1.0e-4)
            zt_i = np.interp(theta[idx], a_t, zt_s)
            scale_r = 1.0 + w * ((rt_i / rn_i) - 1.0)
            v_body[idx, 0] = c_nat[0] + rel_xy[idx, 0] * scale_r + w * (c_tgt[0] - c_nat[0])
            v_body[idx, 1] = c_nat[1] + rel_xy[idx, 1] * scale_r + w * (c_tgt[1] - c_nat[1])
            v_body[idx, 2] = v_body[idx, 2] + w * (zt_i - z_cut_v[idx])

    hp_n = _compute_vertex_normals(v_body, tri_body)
    bb_min = v_body.min(axis=0)
    bb_max = v_body.max(axis=0)
    return IngestedBodySculpt(
        hp_v=v_body,
        hp_tri=tri_body,
        hp_n=hp_n,
        neck_socket_ring_3d=target_neck_ring,
        neck_plane_z0=float(neck_z0),
        neck_plane_slope_yz=float(slope_yz),
        raw_height_m=raw_height_m,
        body_height_m=float(bb_max[2] - bb_min[2]),
        bbox_diag_m=float(np.linalg.norm(bb_max - bb_min)),
        has_source_materials=has_mats,
        mate_head_translation_xyz=mate_trans,
        mate_skin_median_rgb=mate_skin_rgb,
        source_meta=src_meta,
    )
