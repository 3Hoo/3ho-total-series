from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import binary_dilation, binary_erosion, gaussian_filter1d, label
from scipy.spatial import cKDTree
import trimesh

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from total_head.contracts import (
    STAGE1_HIGHPOLY_M6_SCHEMA_V1,
    validate_stage1_highpoly_m6_packet,
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _bernstein_fit(t_obs: np.ndarray, y_obs: np.ndarray, degree: int, n_out: int, pin_ends: bool = True) -> np.ndarray:
    """Fit smooth degree-D Bernstein-Bezier curve to noisy 1D/ND samples without staircase artifacts."""
    t_obs = np.clip(np.asarray(t_obs, dtype=np.float64), 0.0, 1.0)
    y_obs = np.asarray(y_obs, dtype=np.float64)
    if y_obs.ndim == 1:
        y_obs_2d = y_obs[:, None]
    else:
        y_obs_2d = y_obs

    def basis(t: np.ndarray) -> np.ndarray:
        cols = []
        for k in range(degree + 1):
            c = math.comb(degree, k)
            cols.append(c * (t ** k) * ((1.0 - t) ** (degree - k)))
        return np.stack(cols, axis=-1)

    B = basis(t_obs)
    reg = 1e-4 * np.eye(degree + 1, dtype=np.float64)
    ctrl = np.linalg.solve(B.T @ B + reg, B.T @ y_obs_2d)
    if pin_ends and len(t_obs) >= 2:
        ctrl[0] = y_obs_2d[np.argmin(t_obs)]
        ctrl[-1] = y_obs_2d[np.argmax(t_obs)]
    t_out = np.linspace(0.0, 1.0, n_out, dtype=np.float64)
    out = basis(t_out) @ ctrl
    return (out[:, 0] if y_obs.ndim == 1 else out).astype(np.float32)


def _compute_vertex_normals(v: np.ndarray, f: np.ndarray) -> np.ndarray:
    v0, v1, v2 = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    vn = np.zeros_like(v, dtype=np.float64)
    np.add.at(vn, f[:, 0], fn)
    np.add.at(vn, f[:, 1], fn)
    np.add.at(vn, f[:, 2], fn)
    nrm = np.linalg.norm(vn, axis=1, keepdims=True)
    return (vn / np.maximum(nrm, 1e-12)).astype(np.float32)


def _find_view_image(view_dir: Path, slot_name: str, preferred_prefix: str) -> Path:
    patterns = (
        f"{preferred_prefix}_{slot_name}_*.png",
        f"{preferred_prefix}_{slot_name}.png",
        f"*_{slot_name}_*.png",
        f"*_{slot_name}.png",
        f"{slot_name}_*.png",
        f"{slot_name}.png",
        f"*{slot_name}*.png",
    )
    hits = {p for pat in patterns for p in view_dir.glob(pat) if p.is_file()}
    if hits:
        return max(hits, key=lambda p: p.stat().st_mtime)
    raise FileNotFoundError(f"Could not find {slot_name!r} view PNG in {view_dir}")


def _blender_clean_and_decimate(
    v_bl: np.ndarray,
    f_bl: np.ndarray,
    target_faces: int,
    blender_bin: Path = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin()),
) -> tuple[np.ndarray, np.ndarray]:
    import os
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory(prefix="th_stage1_dec_") as tmp:
        tmp_dir = Path(tmp)
        in_npz = tmp_dir / "in.npz"
        out_npz = tmp_dir / "out.npz"
        script = tmp_dir / "clean_decimate.py"
        np.savez(in_npz, v=v_bl.astype(np.float32), f=f_bl.astype(np.int32))
        script.write_text(
            "\n".join(
                [
                    "import sys, bpy, bmesh",
                    "import numpy as np",
                    "in_p, out_p, target_s = sys.argv[sys.argv.index('--') + 1:]",
                    "target_f = int(target_s)",
                    "with np.load(in_p) as d:",
                    "    v = d['v']; f = d['f']",
                    "bpy.ops.wm.read_factory_settings(use_empty=True)",
                    "me = bpy.data.meshes.new('hp')",
                    "me.from_pydata(v.tolist(), [], f.tolist())",
                    "me.update()",
                    "bm = bmesh.new()",
                    "bm.from_mesh(me)",
                    "bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)",
                    "bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary], sides=80)",
                    "bmesh.ops.triangulate(bm, faces=bm.faces)",
                    "bm.to_mesh(me)",
                    "bm.free()",
                    "obj = bpy.data.objects.new('hp', me)",
                    "bpy.context.collection.objects.link(obj)",
                    "cur_f = len(me.polygons)",
                    "if cur_f > target_f:",
                    "    mod = obj.modifiers.new('Dec', 'DECIMATE')",
                    "    mod.decimate_type = 'COLLAPSE'",
                    "    mod.ratio = max(0.01, float(target_f) / float(cur_f))",
                    "    mod.use_collapse_triangulate = True",
                    "    deps = bpy.context.evaluated_depsgraph_get()",
                    "    ev = obj.evaluated_get(deps)",
                    "    me_out = ev.to_mesh()",
                    "else:",
                    "    me_out = me",
                    "me_out.calc_loop_triangles()",
                    "vo = np.empty(len(me_out.vertices) * 3, dtype=np.float32)",
                    "me_out.vertices.foreach_get('co', vo)",
                    "vo = vo.reshape(-1, 3)",
                    "fo = np.array([t.vertices[:] for t in me_out.loop_triangles], dtype=np.int32)",
                    "np.savez(out_p, v=vo, f=fo)",
                ]
            ),
            encoding="utf-8",
        )
        env = dict(
            os.environ,
            BLENDER_USER_RESOURCES=str(tmp_dir / "bl_user"),
            BLENDER_USER_EXTENSIONS=str(tmp_dir / "bl_user/extensions"),
        )
        subprocess.run(
            [
                str(blender_bin),
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "-P",
                str(script),
                "--",
                str(in_npz),
                str(out_npz),
                str(int(target_faces)),
            ],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        with np.load(out_npz) as out_d:
            v_out = np.array(out_d["v"], dtype=np.float32)
            f_out = np.array(out_d["f"], dtype=np.int32)
    return v_out, f_out


def _clean_and_decimate_highpoly(
    glb_path: Path,
    target_faces: int = 120000,
    *,
    allow_meshlib: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    """Keep main shell, seal micro pinholes, and decimate cleanly via process-isolated Blender (MeshLib opt-in)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    tm = trimesh.load(glb_path, force="mesh", process=True)
    v = np.asarray(tm.vertices, dtype=np.float32)
    f = np.asarray(tm.faces, dtype=np.int32)

    rows = np.concatenate([f[:, 0], f[:, 1], f[:, 2]])
    cols = np.concatenate([f[:, 1], f[:, 2], f[:, 0]])
    adj = coo_matrix((np.ones(len(rows), dtype=np.uint8), (rows, cols)), shape=(len(v), len(v)))
    _, labels = connected_components(adj, directed=False)
    main_lbl = int(np.argmax(np.bincount(labels)))
    keep_v_mask = labels == main_lbl
    keep_f = keep_v_mask[f[:, 0]] & keep_v_mask[f[:, 1]] & keep_v_mask[f[:, 2]]
    sub = trimesh.Trimesh(vertices=v, faces=f[keep_f], process=True)

    # glTF (+Y up, +Z front, +X left) -> Blender canonical (+Z up, -Y front, +X anatomical left)
    vb = np.asarray(sub.vertices, dtype=np.float32)
    v_bl = np.stack([vb[:, 0], -vb[:, 2], vb[:, 1]], axis=1).astype(np.float32)
    f_bl = np.asarray(sub.faces, dtype=np.int32)

    if not allow_meshlib:
        v_out, f_out = _blender_clean_and_decimate(v_bl, f_bl, target_faces=target_faces)
        print(f"[M6-Extract] Blender clean+decimate: V={len(v_out):,}, F={len(f_out):,}")
        return v_out, f_out

    from meshlib import mrmeshpy as mm
    from meshlib import mrmeshnumpy as mn

    mesh = mn.meshFromFacesVerts(f_bl, v_bl)
    holes = mesh.topology.findHoleRepresentiveEdges()
    filled = 0
    for e in holes:
        fill_params = mm.FillHoleParams()
        fill_params.metric = mm.getUniversalMetric(mesh)
        loop_len = 0
        cur = e
        while loop_len < 120:
            loop_len += 1
            cur = mesh.topology.next(cur)
            if cur == e:
                break
        if loop_len < 80:
            mm.fillHole(mesh, e, fill_params)
            filled += 1

    cur_faces = mesh.topology.numValidFaces()
    if cur_faces > target_faces:
        dec = mm.DecimateSettings()
        dec.maxDeletedFaces = int(cur_faces - target_faces)
        dec.maxError = 0.0008
        dec.packMesh = True
        mm.decimateMesh(mesh, dec)
    else:
        mesh.packOptimally()

    v_out = mn.getNumpyVerts(mesh).astype(np.float32)
    f_out = mn.getNumpyFaces(mesh.topology).astype(np.int32)
    print(f"[M6-Extract] MeshLib clean+decimate: holes_filled={filled}, V={len(v_out):,}, F={len(f_out):,}")
    return v_out, f_out


def _normalize_to_mint_canonical(
    v_raw: np.ndarray,
    f_raw: np.ndarray,
    mint_dir: Path | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Normalize Stage-1 high-poly into TotalHead canonical [-1, 1]^3 aligned to the 16-vertex neck ring."""
    if mint_dir is not None and (Path(mint_dir) / "catalog.json").is_file() and (Path(mint_dir) / "master.npz").is_file():
        cat = json.loads((Path(mint_dir) / "catalog.json").read_text(encoding="utf-8"))
        with np.load(Path(mint_dir) / "master.npz") as master:
            V0 = np.array(master["V0"])
        ring_order = np.array(cat["sockets"][0]["ring_order"], dtype=np.int32)
        neck_ring_target = V0[ring_order].astype(np.float32)
    else:
        from total_core.sockets import CANONICAL_NECK_SOCKET_16V

        neck_ring_target = np.asarray(CANONICAL_NECK_SOCKET_16V, dtype=np.float32)

    v = v_raw.copy()
    # Center X symmetry on upper head
    upper = v[:, 2] > np.percentile(v[:, 2], 35)
    cx = 0.5 * (float(np.percentile(v[upper, 0], 1)) + float(np.percentile(v[upper, 0], 99)))
    v[:, 0] -= cx

    z_max_raw = float(v[:, 2].max())
    z_min_raw = float(v[:, 2].min())
    # Slice bottom 1.5% ragged rim so neck cut is clean
    z_cut_raw = z_min_raw + 0.018 * (z_max_raw - z_min_raw)

    target_z_top = 0.9524
    target_z_bot = float(neck_ring_target[:, 2].mean())  # -0.9376
    scale = (target_z_top - target_z_bot) / max(z_max_raw - z_cut_raw, 1e-6)

    v[:, 0] *= scale
    v[:, 1] *= scale
    v[:, 2] = target_z_bot + (v[:, 2] - z_cut_raw) * scale

    # Align Y depth so neck cylinder center at z ∈ [-0.90, -0.78] aligns smoothly above TotalBody neck center
    neck_band = (v[:, 2] >= target_z_bot) & (v[:, 2] <= target_z_bot + 0.14)
    if np.any(neck_band):
        neck_cy = 0.5 * (float(np.percentile(v[neck_band, 1], 5)) + float(np.percentile(v[neck_band, 1], 95)))
        target_cy = float(neck_ring_target[:, 1].mean())
        v[:, 1] += (target_cy - neck_cy)

    # Drop triangles strictly below target_z_bot - 0.015
    keep_v = v[:, 2] >= (target_z_bot - 0.015)
    old_to_new = np.full(len(v), -1, dtype=np.int32)
    old_to_new[keep_v] = np.arange(int(keep_v.sum()), dtype=np.int32)
    v = v[keep_v]
    keep_f = keep_v[f_raw[:, 0]] & keep_v[f_raw[:, 1]] & keep_v[f_raw[:, 2]]
    f = old_to_new[f_raw[keep_f]]

    # Smoothly blend lowest collar z ∈ [target_z_bot - 0.02, target_z_bot + 0.16] radially toward TotalBody neck ring cylinder
    ring_cx = float(neck_ring_target[:, 0].mean())
    ring_cy = float(neck_ring_target[:, 1].mean())
    ring_ang = np.arctan2(neck_ring_target[:, 1] - ring_cy, neck_ring_target[:, 0] - ring_cx)
    ring_rad = np.hypot(neck_ring_target[:, 0] - ring_cx, neck_ring_target[:, 1] - ring_cy)
    order_ang = np.argsort(ring_ang)
    ang_ext = np.concatenate([ring_ang[order_ang] - 2 * np.pi, ring_ang[order_ang], ring_ang[order_ang] + 2 * np.pi])
    rad_ext = np.concatenate([ring_rad[order_ang], ring_rad[order_ang], ring_rad[order_ang]])

    collar_mask = v[:, 2] < (target_z_bot + 0.18)
    if np.any(collar_mask):
        vc = v[collar_mask]
        t_blend = np.clip(((target_z_bot + 0.18) - vc[:, 2]) / 0.18, 0.0, 1.0)
        w = t_blend * t_blend * (3.0 - 2.0 * t_blend) * 0.85
        ang_v = np.arctan2(vc[:, 1] - ring_cy, vc[:, 0] - ring_cx)
        rad_v = np.hypot(vc[:, 0] - ring_cx, vc[:, 1] - ring_cy)
        rad_tgt = np.interp(ang_v, ang_ext, rad_ext)
        rad_new = (1.0 - w) * rad_v + w * rad_tgt
        vc[:, 0] = ring_cx + rad_new * np.cos(ang_v)
        vc[:, 1] = ring_cy + rad_new * np.sin(ang_v)
        v[collar_mask] = vc

    scale_m_per_canon = 0.22 / 1.9048
    return v.astype(np.float32), f.astype(np.int32), neck_ring_target, float(scale_m_per_canon)


def _project_front_xz_to_surface(
    xz_pts: np.ndarray,
    front_tree_xz: cKDTree,
    front_verts: np.ndarray,
    front_normals: np.ndarray,
    k: int = 8,
) -> tuple[np.ndarray, np.ndarray]:
    """Project (x, z) points onto the front-most (-Y) skin surface with inverse-distance weighting."""
    dists, idxs = front_tree_xz.query(xz_pts, k=min(k, len(front_verts)))
    if idxs.ndim == 1:
        idxs = idxs[:, None]
        dists = dists[:, None]
    w = 1.0 / np.maximum(dists, 1e-4) ** 2
    w /= w.sum(axis=1, keepdims=True)
    pts3d = (front_verts[idxs] * w[..., None]).sum(axis=1)
    nrms = (front_normals[idxs] * w[..., None]).sum(axis=1)
    nrms /= np.maximum(np.linalg.norm(nrms, axis=1, keepdims=True), 1e-8)
    return pts3d.astype(np.float32), nrms.astype(np.float32)


def _fit_sphere_lsq(pts: np.ndarray) -> tuple[np.ndarray, float]:
    """Algebraic least-squares 3D sphere fit (center, radius) to convex eyeball dome vertices."""
    A = np.column_stack([2.0 * pts, np.ones(len(pts), dtype=np.float64)])
    b = (pts ** 2).sum(axis=1)
    sol, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
    center = sol[:3]
    rad_sq = float(sol[3] + np.dot(center, center))
    rad = math.sqrt(max(rad_sq, 1e-4))
    return center.astype(np.float32), float(rad)


def _synthesize_anime_eye_texture(
    v2_front_rgb: np.ndarray,
    px_box_l: tuple[int, int, int, int],
    size: int = 512,
) -> np.ndarray:
    """Synthesize a crisp 512x512 multi-layer ZZZ-style anime eyeball RGBA texture using colors sampled from Pass-1 anime view."""
    x0, y0, x1, y1 = px_box_l
    crop = v2_front_rgb[max(0, y0):min(v2_front_rgb.shape[0], y1), max(0, x0):min(v2_front_rgb.shape[1], x1)].astype(np.float32) / 255.0
    if crop.size > 0:
        # Find chromatic iris pixels (excluding pale skin, white sclera/catchlight, and near-black lash ink)
        ch, cw = crop.shape[:2]
        inner = crop[int(ch * 0.18):int(ch * 0.88), int(cw * 0.18):int(cw * 0.82)].reshape(-1, 3)
        lum = inner.mean(axis=1)
        sat = inner.max(axis=1) - inner.min(axis=1)
        # Prefer saturated non-skin hues (or any non-skin iris pixels where R is not dominant warm beige, or high saturation)
        not_warm_skin = ~((inner[:, 0] > 0.78) & (inner[:, 1] > 0.65) & (inner[:, 0] > inner[:, 1] + 0.05))
        iris_cand = inner[(lum > 0.10) & (lum < 0.80) & (sat > 0.08) & not_warm_skin]
        if len(iris_cand) < 20:
            iris_cand = inner[(lum > 0.10) & (lum < 0.72) & not_warm_skin]
        if len(iris_cand) >= 8:
            order = np.argsort(iris_cand.mean(axis=1))
            pupil_col = np.clip(iris_cand[order[:max(2, len(order)//5)]].mean(axis=0) * 0.42, 0.02, 0.22)
            upper_col = iris_cand[order[len(order)//4:len(order)//2]].mean(axis=0)
            lower_col = np.clip(iris_cand[order[int(len(order)*0.70):]].mean(axis=0) * 1.20, 0.15, 0.96)
        else:
            pupil_col = np.array([0.05, 0.12, 0.08], dtype=np.float32)
            upper_col = np.array([0.12, 0.38, 0.22], dtype=np.float32)
            lower_col = np.array([0.34, 0.76, 0.46], dtype=np.float32)
    else:
        pupil_col = np.array([0.05, 0.12, 0.08], dtype=np.float32)
        upper_col = np.array([0.12, 0.38, 0.22], dtype=np.float32)
        lower_col = np.array([0.34, 0.76, 0.46], dtype=np.float32)

    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    u = (xx - 0.5 * size) / (0.5 * size)
    v = (yy - 0.5 * size) / (0.5 * size)
    # UV layout: center (0,0) = iris center, r <= 0.52 = iris disc, r > 0.52 = clean anime sclera with subtle upper ciliary AO
    r_ell = np.sqrt((u / 0.94) ** 2 + (v / 1.02) ** 2)
    ang = np.arctan2(v, u)

    sclera = np.array([0.965, 0.962, 0.975], dtype=np.float32)[None, None, :]
    # Subtle soft upper eyelid shadow on top of sclera
    top_ao = np.clip((-v - 0.18) / 0.65, 0.0, 1.0)[..., None]
    img = sclera * (1.0 - 0.13 * top_ao)

    r_iris = 0.52
    in_iris = np.clip((r_iris - r_ell) * (size * 0.45), 0.0, 1.0)[..., None]

    # Vertical anime gradient (dark upper iris -> glowing lower crescent)
    t_vert = np.clip((v / r_iris + 0.85) / 1.75, 0.0, 1.0)[..., None]
    iris_rgb = upper_col[None, None, :] * (1.0 - t_vert) + lower_col[None, None, :] * t_vert

    # Radial crystalline anime striation facets
    striations = 0.5 + 0.5 * np.cos(ang * 28.0 + 0.35 * np.sin(ang * 5.0))
    ring_band = np.exp(-((r_ell - 0.33) / 0.11) ** 2)
    iris_rgb = np.clip(iris_rgb + 0.11 * (striations * ring_band)[..., None] * lower_col[None, None, :], 0.0, 1.0)

    # Lower luminous U-crescent bounce
    crescent = np.exp(-((r_ell - 0.37) / 0.075) ** 2) * np.clip((v / r_iris - 0.05) / 0.65, 0.0, 1.0) ** 1.4
    iris_rgb = np.clip(iris_rgb + 0.28 * crescent[..., None], 0.0, 1.0)

    # Crisp dark limbal outer ring
    limbal = np.exp(-((r_ell - (r_iris - 0.032)) / 0.036) ** 2)[..., None]
    limbal_col = np.clip(pupil_col * 0.78, 0.02, 0.22)[None, None, :]
    iris_rgb = iris_rgb * (1.0 - 0.82 * limbal) + limbal_col * (0.82 * limbal)

    # Central anime vertical-oval pupil + soft outer halo
    r_pup = np.sqrt((u / 0.175) ** 2 + ((v + 0.015) / 0.215) ** 2)
    in_pup = np.clip((1.0 - r_pup) * 18.0, 0.0, 1.0)[..., None]
    pup_halo = np.exp(-((r_pup - 1.08) / 0.28) ** 2)[..., None]
    iris_rgb = np.clip(iris_rgb + 0.14 * pup_halo * lower_col[None, None, :], 0.0, 1.0)
    iris_rgb = iris_rgb * (1.0 - in_pup) + pupil_col[None, None, :] * in_pup

    # Main upper-left anime catchlight + secondary lower-right micro sparkle
    hl1 = np.clip((1.0 - np.sqrt(((u + 0.18) / 0.105) ** 2 + ((v + 0.20) / 0.085) ** 2)) * 16.0, 0.0, 1.0)[..., None]
    hl2 = np.clip((1.0 - np.sqrt(((u - 0.19) / 0.045) ** 2 + ((v - 0.21) / 0.045) ** 2)) * 14.0, 0.0, 1.0)[..., None]
    iris_rgb = np.clip(iris_rgb * (1.0 - hl1) + hl1 + 0.92 * hl2, 0.0, 1.0)

    out_rgb = img * (1.0 - in_iris) + iris_rgb * in_iris
    rgba = np.dstack([
        (np.clip(out_rgb, 0.0, 1.0) * 255.0).round().astype(np.uint8),
        np.full((size, size), 255, dtype=np.uint8),
    ])
    return rgba


def extract_stage1_packet(
    stage1_glb: Path,
    views_v2_dir: Path,
    views_v3_dir: Path,
    mint_dir: Path | None = None,
    out_dir: Path | None = None,
    sample_id: str = "styleb_anime_v3",
    pipeline_tag: str | None = None,
    vlm_landmarks_path: Path | None = None,
    *,
    allow_meshlib: bool = False,
) -> Path:
    if out_dir is None:
        raise ValueError("out_dir is required")
    if pipeline_tag is None:
        pipeline_tag = (
            "ph3_2pass->trellis2_mv->meshlib_explicit->direct3d_v3_1.1_mv"
            if allow_meshlib
            else "ph3_2pass->trellis2_mv->blender_voxel_cleanroom->direct3d_v3_1.1_mv"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    if vlm_landmarks_path is None and (out_dir / "vlm_landmarks.json").is_file():
        vlm_landmarks_path = out_dir / "vlm_landmarks.json"
    vlm_cfg = (
        json.loads(vlm_landmarks_path.read_text(encoding="utf-8"))
        if vlm_landmarks_path is not None and vlm_landmarks_path.is_file()
        else None
    )
    v_dec, f_dec = _clean_and_decimate_highpoly(stage1_glb, target_faces=120000, allow_meshlib=allow_meshlib)
    hp_v, hp_f, neck_ring_3d, scale_m = _normalize_to_mint_canonical(v_dec, f_dec, mint_dir)
    hp_n = _compute_vertex_normals(hp_v, hp_f)

    # Front-facing (-Y) vertices for fast 2D (X, Z) -> 3D projection
    nose_idx = int(np.argmin(hp_v[:, 1]))
    nose_tip = hp_v[nose_idx]
    front_mask = (hp_v[:, 1] < 0.08) & (hp_n[:, 1] < -0.05)
    front_verts = hp_v[front_mask]
    front_normals = hp_n[front_mask]
    front_tree_xz = cKDTree(front_verts[:, [0, 2]])

    # 1. Extract Left (+X) Upper & Lower Eyelid Rims: VLM-grounded canonical curves (preferred) or 3D shelf fallback
    if vlm_cfg is not None and "upper_lid_l_xz" in vlm_cfg and "lower_lid_l_xz" in vlm_cfg:
        up_ctrl = np.asarray(vlm_cfg["upper_lid_l_xz"], dtype=np.float64)
        lo_ctrl = np.asarray(vlm_cfg["lower_lid_l_xz"], dtype=np.float64)
        x_med = float(up_ctrl[0, 0])
        x_lat = float(up_ctrl[-1, 0])
        lid_x_l = np.linspace(x_med, x_lat, 24, dtype=np.float32)
        lid_uz_l = np.interp(lid_x_l, up_ctrl[:, 0], up_ctrl[:, 1]).astype(np.float32)
        lid_lz_l = np.interp(lid_x_l, lo_ctrl[:, 0], lo_ctrl[:, 1]).astype(np.float32)
        t24 = np.linspace(0.0, 1.0, 24, dtype=np.float64)
        lid_uz_l = _bernstein_fit(t24, lid_uz_l, degree=4, n_out=24, pin_ends=True)
        lid_lz_l = _bernstein_fit(t24, lid_lz_l, degree=4, n_out=24, pin_ends=True)
        lid_uz_l[0] = lid_lz_l[0] = float(up_ctrl[0, 1])
        lid_uz_l[-1] = lid_lz_l[-1] = float(up_ctrl[-1, 1])
    else:
        eye_roi_l = (
            (hp_v[:, 0] > 0.08)
            & (hp_v[:, 0] < 0.54)
            & (hp_v[:, 2] > nose_tip[2] + 0.00)
            & (hp_v[:, 2] < nose_tip[2] + 0.38)
            & (hp_v[:, 1] < nose_tip[1] + 0.42)
        )
        down_shelf = hp_v[eye_roi_l & (hp_n[:, 2] < -0.38)]
        if len(down_shelf) < 30:
            raise RuntimeError(f"Insufficient 3D upper eyelid downward-shelf vertices detected: {len(down_shelf)}")

        x_med = float(np.percentile(down_shelf[:, 0], 2.5))
        x_lat = float(np.percentile(down_shelf[:, 0], 97.5))
        upper_z_med = float(np.median(down_shelf[:, 2]))

        up_facing_lower = hp_v[
            eye_roi_l
            & (hp_v[:, 0] >= x_med - 0.01)
            & (hp_v[:, 0] <= x_lat + 0.01)
            & (hp_v[:, 2] < upper_z_med - 0.065)
            & (hp_v[:, 2] > nose_tip[2] - 0.01)
            & (hp_n[:, 2] > 0.18)
        ]

        bins = np.linspace(x_med, x_lat, 17)
        ux_list, uz_list, lx_list, lz_list = [], [], [], []
        for bi in range(len(bins) - 1):
            b0, b1 = bins[bi], bins[bi + 1]
            xc = 0.5 * (b0 + b1)
            mu = (down_shelf[:, 0] >= b0) & (down_shelf[:, 0] <= b1)
            if np.any(mu):
                ux_list.append(xc)
                uz_list.append(float(np.percentile(down_shelf[mu, 2], 18)))
            ml = (up_facing_lower[:, 0] >= b0) & (up_facing_lower[:, 0] <= b1)
            if np.any(ml):
                lx_list.append(xc)
                lz_list.append(float(np.percentile(up_facing_lower[ml, 2], 62)))

        if len(lx_list) >= 4:
            z_lo_mid = float(np.median(lz_list))
        else:
            z_lo_mid = upper_z_med - 0.155
            lx_list = ux_list
            lz_list = [z_lo_mid + 0.025 * (((x - 0.5*(x_med+x_lat)) / max(0.5*(x_lat-x_med), 1e-4)) ** 2) for x in ux_list]

        z_med = float(0.42 * uz_list[0] + 0.58 * lz_list[0])
        z_lat = float(0.45 * uz_list[-1] + 0.55 * lz_list[-1])
        ux_arr = np.array([x_med] + ux_list + [x_lat], dtype=np.float64)
        uz_arr = np.array([z_med] + uz_list + [z_lat], dtype=np.float64)
        lx_arr = np.array([x_med] + lx_list + [x_lat], dtype=np.float64)
        lz_arr = np.array([z_med] + lz_list + [z_lat], dtype=np.float64)

        tu = (ux_arr - x_med) / max(x_lat - x_med, 1e-5)
        tl = (lx_arr - x_med) / max(x_lat - x_med, 1e-5)
        lid_x_l = np.linspace(x_med, x_lat, 24, dtype=np.float32)
        lid_uz_l = _bernstein_fit(tu, uz_arr, degree=4, n_out=24, pin_ends=True)
        lid_lz_l = _bernstein_fit(tl, lz_arr, degree=4, n_out=24, pin_ends=True)
        lid_uz_l[0] = lid_lz_l[0] = float(z_med)
        lid_uz_l[-1] = lid_lz_l[-1] = float(z_lat)
    lid_uz_l[1:-1] = np.maximum(lid_uz_l[1:-1], lid_lz_l[1:-1] + 0.025)

    up_l_3d, _ = _project_front_xz_to_surface(np.column_stack([lid_x_l, lid_uz_l]), front_tree_xz, front_verts, front_normals)
    lo_l_3d, _ = _project_front_xz_to_surface(np.column_stack([lid_x_l, lid_lz_l]), front_tree_xz, front_verts, front_normals)
    # Exact shared medial/lateral canthus 3D endpoints
    med_3d = 0.5 * (up_l_3d[0] + lo_l_3d[0])
    lat_3d = 0.5 * (up_l_3d[-1] + lo_l_3d[-1])
    up_l_3d[0] = lo_l_3d[0] = med_3d
    up_l_3d[-1] = lo_l_3d[-1] = lat_3d

    # Mirror for Right (-X) eye (ordered medial -> lateral, so x goes from -x_med to -x_lat)
    up_r_3d = up_l_3d.copy(); up_r_3d[:, 0] *= -1.0
    lo_r_3d = lo_l_3d.copy(); lo_r_3d[:, 0] *= -1.0
    eyelid_upper_3d = np.stack([up_l_3d, up_r_3d], axis=0).astype(np.float32)
    eyelid_lower_3d = np.stack([lo_l_3d, lo_r_3d], axis=0).astype(np.float32)

    # Outer orbital bone / double-eyelid loop (32 pts around eye center)
    if vlm_cfg is not None and "orbital_outer_center_xz" in vlm_cfg:
        eye_cx, eye_cz = map(float, vlm_cfg["orbital_outer_center_xz"])
        eye_rx, eye_rz = map(float, vlm_cfg["orbital_outer_radii_xz"])
    else:
        eye_cx = 0.5 * (x_med + x_lat)
        eye_cz = 0.5 * float(lid_uz_l.max() + lid_lz_l.min())
        eye_rx = 0.5 * (x_lat - x_med) * 1.28
        eye_rz = 0.5 * float(lid_uz_l.max() - lid_lz_l.min()) * 1.42
    th32 = np.linspace(0.0, 2.0 * np.pi, 32, endpoint=False, dtype=np.float32)
    orb_xz_l = np.column_stack([eye_cx + eye_rx * np.cos(th32), eye_cz + eye_rz * np.sin(th32)])
    orb_l_3d, _ = _project_front_xz_to_surface(orb_xz_l, front_tree_xz, front_verts, front_normals)
    orb_r_3d = orb_l_3d.copy(); orb_r_3d[:, 0] *= -1.0
    orbital_outer_3d = np.stack([orb_l_3d, orb_r_3d], axis=0).astype(np.float32)

    # 2. Mark eyeball dome interior vertices (hp_is_eyeball_dome) across the full sculpted Pass-2 clay dome & fit flush 3D anime eyeball spheres!
    hp_is_dome = np.zeros(len(hp_v), dtype=np.uint8)
    dome_pts_l = []
    dome_pad_x = 0.022 if vlm_cfg is not None else -0.003
    dome_pad_z = 0.020 if vlm_cfg is not None else -0.004
    for idx_v in np.where((hp_v[:, 1] < nose_tip[1] + 0.42) & (np.abs(hp_v[:, 0]) > x_med - dome_pad_x) & (np.abs(hp_v[:, 0]) < x_lat + dome_pad_x))[0]:
        ax = abs(float(hp_v[idx_v, 0]))
        zz = float(hp_v[idx_v, 2])
        zu = float(np.interp(np.clip(ax, x_med, x_lat), lid_x_l, lid_uz_l))
        zl = float(np.interp(np.clip(ax, x_med, x_lat), lid_x_l, lid_lz_l))
        # Taper vertical padding near medial/lateral corners so skin outside canthus stays intact
        u_span = np.clip((ax - (x_med - dome_pad_x)) / max((x_lat - x_med) + 2.0 * dome_pad_x, 1e-4), 0.0, 1.0)
        z_pad = dome_pad_z * math.sin(math.pi * u_span)
        if (zl - z_pad) < zz < (zu + 0.45 * z_pad):
            hp_is_dome[idx_v] = 1
            if hp_v[idx_v, 0] > 0:
                dome_pts_l.append(hp_v[idx_v])

    eye_w = float(x_lat - x_med)
    if vlm_cfg is not None and "eyeball_radius" in vlm_cfg:
        icx, icz = map(float, vlm_cfg.get("iris_center_l_xz", [0.5 * (x_med + x_lat), 0.5 * float(lid_uz_l.max() + lid_lz_l.min())]))
        eb_r_l = float(vlm_cfg["eyeball_radius"])
        ir_r_l = float(vlm_cfg["iris_radius"])
        pu_r_l = float(vlm_cfg["pupil_radius"])
        setback = float(vlm_cfg.get("eyeball_flush_setback", 0.015))
        # Place sphere center along the 3D perpendicular bisector of the medial-to-lateral eyelid chord
        # so the eyeball dome sits flush behind BOTH medial and lateral corners simultaneously!
        med_xy = up_l_3d[0, :2].astype(np.float64)
        lat_xy = up_l_3d[-1, :2].astype(np.float64)
        chord = lat_xy - med_xy
        inward_n = np.array([-chord[1], chord[0]], dtype=np.float64)
        inward_n /= max(np.linalg.norm(inward_n), 1e-8)
        if inward_n[1] < 0:
            inward_n = -inward_n
        mid_xy = 0.5 * (med_xy + lat_xy)
        half_c = 0.5 * np.linalg.norm(chord)
        base_d = math.sqrt(max(eb_r_l ** 2 - half_c ** 2, 1e-4))
        # Advance along inward_n just enough that all rim & closed-blink points stay >= (0.006 + setback) outside sphere eb_r_l
        rim_l = np.vstack([up_l_3d, lo_l_3d]).astype(np.float64)
        # Closed-blink curve bulges forward (-0.045 * 4t(1-t) in Y, -0.039 * 4t(1-t) in Z) from straight med->lat chord
        tb_cl = np.linspace(0.0, 1.0, 24, dtype=np.float64)
        prof_cl = 4.0 * tb_cl * (1.0 - tb_cl)
        shut_l = up_l_3d[0].astype(np.float64)[None, :] + tb_cl[:, None] * (up_l_3d[-1] - up_l_3d[0]).astype(np.float64)[None, :]
        shut_l[:, 1] -= 0.045 * prof_cl
        shut_l[:, 2] -= 0.039 * prof_cl
        guard_pts = np.vstack([rim_l, shut_l])
        # Blend X between perpendicular bisector and iris center icx so iris sits naturally centered while staying flush
        best_c = None
        for s_try in np.linspace(base_d - 0.04, base_d + 0.14, 361):
            cx_try = 0.32 * (mid_xy[0] + s_try * inward_n[0]) + 0.68 * icx
            cy_try = mid_xy[1] + s_try * inward_n[1]
            c_try = np.array([cx_try, cy_try, icz], dtype=np.float64)
            # Check clearance against open rim, recessed waterline (+0.006 in Y), and closed blink curve
            water_l = rim_l.copy(); water_l[:, 1] += 0.006
            all_g = np.vstack([guard_pts, water_l])
            if np.linalg.norm(all_g - c_try[None, :], axis=1).min() >= eb_r_l + setback and cx_try > eb_r_l + 0.015:
                # Ensure front apex of sphere never protrudes forward (-Y) past upper eyelid front peak
                if (cy_try - eb_r_l * 0.965) >= float(up_l_3d[:, 1].min()) + 0.006:
                    best_c = c_try
                    break
        if best_c is None:
            best_c = np.array([icx, float(up_l_3d[:, 1].min()) + eb_r_l + 0.012, icz], dtype=np.float64)
        eb_c_l = best_c.astype(np.float32)
        iris_forward_dir_3d = np.array([[0.0, -1.0, 0.0], [0.0, -1.0, 0.0]], dtype=np.float32)
    else:
        dome_arr_l = np.asarray(dome_pts_l, dtype=np.float64)
        ir_r_l = 0.35 * eye_w
        pu_r_l = 0.15 * eye_w
        if len(dome_arr_l) >= 32:
            eb_c_l, eb_r_l = _fit_sphere_lsq(dome_arr_l)
            eb_r_l = float(np.clip(eb_r_l, 0.58 * eye_w, 0.76 * eye_w))
            front_apex_y = float(np.percentile(dome_arr_l[:, 1], 8))
            eb_c_l = np.array([eye_cx, front_apex_y + eb_r_l + 0.008, eye_cz], dtype=np.float32)
        else:
            eb_r_l = 0.68 * eye_w
            eb_c_l = np.array([eye_cx, float(up_l_3d[:, 1].mean()) + eb_r_l + 0.008, eye_cz], dtype=np.float32)
    eb_c_r = eb_c_l.copy(); eb_c_r[0] *= -1.0
    eyeball_center_3d = np.stack([eb_c_l, eb_c_r], axis=0).astype(np.float32)
    eyeball_radius = np.array([eb_r_l, eb_r_l], dtype=np.float32)
    if not (vlm_cfg is not None and "eyeball_radius" in vlm_cfg):
        iris_forward_dir_3d = np.array([[0.0, -1.0, 0.0], [0.0, -1.0, 0.0]], dtype=np.float32)
    iris_radius = np.array([ir_r_l, ir_r_l], dtype=np.float32)
    pupil_radius = np.array([pu_r_l, pu_r_l], dtype=np.float32)

    # 3. Mouth 3D curves (right -X -> left +X, 21 pts) from VLM-grounded lip groove or high-poly normal ridge
    if vlm_cfg is not None and "mouth_center_z" in vlm_cfg:
        m_cz = float(vlm_cfg["mouth_center_z"])
        m_rx = float(vlm_cfg["mouth_half_width_x"])
    else:
        mouth_roi = (
            (np.abs(hp_v[:, 0]) < 0.24)
            & (hp_v[:, 2] < nose_tip[2] - 0.06)
            & (np.abs(hp_v[:, 2]) > 0)
            & (hp_v[:, 2] > nose_tip[2] - 0.34)
            & (hp_v[:, 1] < nose_tip[1] + 0.25)
        )
        lip_groove = hp_v[mouth_roi & (np.abs(hp_n[:, 2]) > 0.42)]
        if len(lip_groove) >= 20:
            m_cz = float(np.median(lip_groove[:, 2]))
            m_rx = float(np.percentile(np.abs(lip_groove[:, 0]), 94))
        else:
            m_cz = float(nose_tip[2] - 0.19)
            m_rx = 0.135
        m_rx = float(np.clip(m_rx, 0.09, 0.22))
    mx = np.linspace(-m_rx, m_rx, 21, dtype=np.float32)
    # Subtle anime M-arch on upper lip and soft U-curve on lower lip, meeting at corners
    u_norm = mx / max(m_rx, 1e-5)
    mz_up = m_cz + 0.012 * (1.0 - u_norm ** 2) * (1.0 - 0.25 * np.exp(-((u_norm) / 0.22) ** 2))
    mz_lo = m_cz - 0.010 * (1.0 - u_norm ** 2)
    mz_up[0] = mz_lo[0] = m_cz
    mz_up[-1] = mz_lo[-1] = m_cz
    mouth_upper_3d, _ = _project_front_xz_to_surface(np.column_stack([mx, mz_up]), front_tree_xz, front_verts, front_normals)
    mouth_lower_3d, _ = _project_front_xz_to_surface(np.column_stack([mx, mz_lo]), front_tree_xz, front_verts, front_normals)
    mouth_upper_3d[0] = mouth_lower_3d[0] = 0.5 * (mouth_upper_3d[0] + mouth_lower_3d[0])
    mouth_upper_3d[-1] = mouth_lower_3d[-1] = 0.5 * (mouth_upper_3d[-1] + mouth_lower_3d[-1])

    # 4. Nose bridge (16 pts: nasion -> pronasale -> subnasale) & Nose alar (17 pts: right -> tip/columella -> left)
    z_nasion = float(eye_cz + 0.04)
    z_subnasale = float(nose_tip[2] - 0.055)
    nb_z = np.linspace(z_nasion, z_subnasale, 16, dtype=np.float32)
    nose_bridge_3d, _ = _project_front_xz_to_surface(np.column_stack([np.zeros_like(nb_z), nb_z]), front_tree_xz, front_verts, front_normals)
    na_x = np.linspace(-0.085, 0.085, 17, dtype=np.float32)
    na_z = z_subnasale + 0.025 * np.exp(-((na_x / 0.045) ** 2))
    nose_alar_3d, _ = _project_front_xz_to_surface(np.column_stack([na_x, na_z]), front_tree_xz, front_verts, front_normals)

    # 5. Jawline 3D ridge (25 pts: right ear attach -X -> chin menton -> left ear attach +X)
    chin_band = (np.abs(hp_v[:, 0]) < 0.05) & (hp_v[:, 1] < 0.0) & (hp_v[:, 2] < m_cz - 0.06) & (hp_v[:, 2] > -0.82)
    # Chin tip has minimum (y + 0.65 * z) in front lower face
    chin_cand = hp_v[chin_band]
    chin_pt = chin_cand[np.argmin(chin_cand[:, 1] + 0.65 * chin_cand[:, 2])]

    # Ear region: strictly isolate protruding ear pinna (z bounded below temple, y near ear plane)
    cheek_max_x = float(np.percentile(hp_v[(hp_v[:, 2] > chin_pt[2] + 0.05) & (hp_v[:, 2] < nose_tip[2] + 0.05) & (hp_v[:, 1] < 0.05), 0], 98))
    ear_pts_l = hp_v[
        (hp_v[:, 0] > 0.94 * cheek_max_x)
        & (hp_v[:, 2] > nose_tip[2] - 0.14)
        & (hp_v[:, 2] < float(lid_uz_l.max()) + 0.08)
        & (hp_v[:, 1] > -0.18)
        & (hp_v[:, 1] < 0.36)
    ]
    if len(ear_pts_l) >= 32:
        ear_cy = float(np.median(ear_pts_l[:, 1]))
        ear_cz = float(np.median(ear_pts_l[:, 2]))
        ear_ry = float(np.percentile(ear_pts_l[:, 1], 92) - np.percentile(ear_pts_l[:, 1], 8)) * 0.46
        ear_rz = float(np.percentile(ear_pts_l[:, 2], 95) - np.percentile(ear_pts_l[:, 2], 5)) * 0.46
        ear_base_x = float(np.percentile(ear_pts_l[:, 0], 14))
        ear_outer_x = float(np.percentile(ear_pts_l[:, 0], 94))
    else:
        ear_cy, ear_cz, ear_ry, ear_rz = 0.06, eye_cz - 0.05, 0.10, 0.15
        ear_base_x, ear_outer_x = cheek_max_x * 0.96, cheek_max_x * 1.08

    ear_tree_l = cKDTree(ear_pts_l if len(ear_pts_l) >= 32 else hp_v[hp_v[:, 0] > 0])
    ear_src_l = ear_pts_l if len(ear_pts_l) >= 32 else hp_v[hp_v[:, 0] > 0]
    th24 = np.linspace(0.0, 2.0 * np.pi, 24, endpoint=False, dtype=np.float32)
    ear_att_q = np.column_stack([np.full(24, ear_base_x), ear_cy + 0.72 * ear_ry * np.cos(th24), ear_cz + 0.82 * ear_rz * np.sin(th24)])
    _, idx_ea = ear_tree_l.query(ear_att_q)
    ear_att_l = ear_src_l[idx_ea]
    ear_att_r = ear_att_l.copy(); ear_att_r[:, 0] *= -1.0
    ear_attach_loop_3d = np.stack([ear_att_l, ear_att_r], axis=0).astype(np.float32)

    th_hel = np.linspace(-0.45 * np.pi, 1.15 * np.pi, 24, dtype=np.float32)
    ear_hel_q = np.column_stack([np.full(24, ear_outer_x), ear_cy + ear_ry * np.cos(th_hel), ear_cz + ear_rz * np.sin(th_hel)])
    _, idx_eh = ear_tree_l.query(ear_hel_q)
    ear_hel_l = ear_src_l[idx_eh]
    ear_hel_r = ear_hel_l.copy(); ear_hel_r[:, 0] *= -1.0
    ear_helix_3d = np.stack([ear_hel_l, ear_hel_r], axis=0).astype(np.float32)

    # Trace 13-point left jawline from chin_pt (0) -> gonion -> lower ear attach, then mirror to 25 points!
    hp_tree_3d = cKDTree(hp_v)
    s_jaw = np.linspace(0.0, 1.0, 13, dtype=np.float32)
    jaw_l_guess = np.column_stack([
        ear_base_x * np.sin(0.5 * np.pi * s_jaw),
        chin_pt[1] + (ear_cy - 0.04 - chin_pt[1]) * (s_jaw ** 1.45),
        chin_pt[2] + (ear_cz - ear_rz * 0.65 - chin_pt[2]) * (s_jaw ** 1.65),
    ])
    _, idx_jl = hp_tree_3d.query(jaw_l_guess)
    jaw_l = gaussian_filter1d(hp_v[idx_jl], sigma=0.8, axis=0).astype(np.float32)
    jaw_l[0] = chin_pt; jaw_l[0, 0] = 0.0
    jaw_r = jaw_l[:0:-1].copy(); jaw_r[:, 0] *= -1.0
    jawline_3d = np.concatenate([jaw_r, jaw_l], axis=0).astype(np.float32)  # [25, 3]

    v2_front_path = _find_view_image(views_v2_dir, "front", "anime_v2")
    v2_front = np.asarray(Image.open(v2_front_path).convert("RGB"))
    h_im, w_im = v2_front.shape[:2]

    ortho_rgb_list, ortho_alpha_list, ortho_bounds_list = [], [], []
    v3_view_paths: dict[str, Path] = {}
    slot_axes = [
        ("front", 0, +1.0, 2),  # u -> +X, v_up -> +Z
        ("left",  1, +1.0, 2),  # camera at +X looking -X: right on image (+u) is +Y (back), up is +Z
        ("back",  0, -1.0, 2),  # camera at +Y looking -Y: right on image (+u) is -X, up is +Z
        ("right", 1, -1.0, 2),  # camera at -X looking +X: right on image (+u) is -Y (front), up is +Z
    ]
    front_px_map = None
    for s_name, ax_u, sign_u, ax_v in slot_axes:
        v3_path = _find_view_image(views_v3_dir, s_name, "anime_v3")
        v3_view_paths[s_name] = v3_path
        im3 = Image.open(v3_path).convert("RGB")
        arr3 = np.asarray(im3, dtype=np.float32)
        fg = arr3.max(axis=-1) > 38.0
        ys_fg, xs_fg = np.where(fg)
        u_px0, u_px1 = int(xs_fg.min()), int(xs_fg.max())
        v_px0, v_px1 = int(ys_fg.min()), int(ys_fg.max())

        coord_u = sign_u * hp_v[:, ax_u]
        coord_v = hp_v[:, ax_v]
        cu0, cu1 = float(coord_u.min()), float(coord_u.max())
        # Note: bottom of image v_px1 may include slightly more neck than sliced target_z_bot; anchor top crown v_px0 <-> cv1 and horizontal width (cu1-cu0)/(u_px1-u_px0)!
        cv1 = float(coord_v.max())
        canon_per_px = (cu1 - cu0) / max(float(u_px1 - u_px0), 1.0)
        # Map full image [0, W] x [0, H] bounds in canonical (u_canon_left, u_canon_right, v_canon_bottom, v_canon_top)
        u_left = cu0 - u_px0 * canon_per_px
        u_right = u_left + w_im * canon_per_px
        v_top = cv1 + v_px0 * canon_per_px
        v_bottom = v_top - h_im * canon_per_px
        ortho_bounds_list.append([u_left, u_right, v_bottom, v_top])
        if s_name == "front":
            front_px_map = (u_left, u_right, v_bottom, v_top)

        im512 = im3.resize((512, 512), Image.Resampling.LANCZOS)
        arr512 = np.asarray(im512, dtype=np.uint8)
        al512 = np.clip((arr512.max(axis=-1).astype(np.float32) - 36.0) / 22.0, 0.0, 1.0)
        ortho_rgb_list.append(arr512)
        ortho_alpha_list.append((al512 * 255.0).round().astype(np.uint8))

    # Separate Pass-1 (v2 white-bg 2D anime) pixel framing from Pass-2 (v3 dark-bg 3D-aligned NPR) pixel framing!
    fg_v2 = v2_front.min(axis=-1) < 242
    ys_v2, xs_v2 = np.where(fg_v2)
    v2_x0, v2_x1 = int(xs_v2.min()), int(xs_v2.max())
    v2_y0 = int(ys_v2.min())
    cu0_f, cu1_f = float(hp_v[:, 0].min()), float(hp_v[:, 0].max())
    cv1_f = float(hp_v[:, 2].max())
    cpp_v2 = (cu1_f - cu0_f) / max(float(v2_x1 - v2_x0), 1.0)
    u_l2 = cu0_f - v2_x0 * cpp_v2
    u_r2 = u_l2 + w_im * cpp_v2
    v_t2 = cv1_f + v2_y0 * cpp_v2
    v_b2 = v_t2 - h_im * cpp_v2
    v2_px_map = (u_l2, u_r2, v_b2, v_t2)

    def canon_xz_to_v2_px(x_c: float, z_c: float) -> tuple[int, int]:
        px = int(round((x_c - u_l2) / (u_r2 - u_l2) * w_im))
        py = int(round((v_t2 - z_c) / (v_t2 - v_b2) * h_im))
        return px, py

    # Map Left (+X) eye box onto Pass-1 1024x1024 anime front view to sample true eye/lash/brow colors & widths!
    px_x0, py_y1 = canon_xz_to_v2_px(x_med - 0.02, float(lid_lz_l.min()) - 0.02)
    px_x1, py_y0 = canon_xz_to_v2_px(x_lat + 0.04, float(lid_uz_l.max()) + 0.04)
    eye_tex_l = _synthesize_anime_eye_texture(v2_front, (min(px_x0, px_x1), min(py_y0, py_y1), max(px_x0, px_x1), max(py_y0, py_y1)), size=512)
    eye_texture_rgba = np.stack([eye_tex_l, eye_tex_l[:, ::-1, :].copy()], axis=0).astype(np.uint8)

    # Smooth Cubic-Bezier 3D Upper Eyelash (32 pts, hugging upper eyelid rim + graceful lateral anime wing taper!)
    t32 = np.linspace(0.0, 1.0, 32, dtype=np.float32)
    if vlm_cfg is not None and "lash_upper_l_xz" in vlm_cfg:
        lu_ctrl = np.asarray(vlm_cfg["lash_upper_l_xz"], dtype=np.float64)
        tu_c = np.linspace(0.0, 1.0, len(lu_ctrl), dtype=np.float64)
        lash_xz_smooth = _bernstein_fit(tu_c, lu_ctrl, degree=4, n_out=32, pin_ends=True)
        peak_w = float(vlm_cfg.get("lash_upper_peak_width", 0.032))
        wing_tail = np.clip((lash_xz_smooth[:, 0] - x_lat) / max(float(lu_ctrl[-1, 0]) - x_lat, 1e-3), 0.0, 1.0)
        lash_w_l = (0.011 + peak_w * (np.maximum(np.sin(np.pi * (t32 ** 0.78)), 0.0) ** 1.15) * (1.0 - 0.68 * wing_tail)).astype(np.float32)
    else:
        lash_x_l = x_med - 0.008 + (x_lat - x_med + 0.042) * t32
        lash_z_base = np.interp(np.clip(lash_x_l, x_med, x_lat), lid_x_l, lid_uz_l).astype(np.float32)
        wing_tail = np.clip((lash_x_l - x_lat) / 0.036, 0.0, 1.0)
        lash_z_l = lash_z_base + 0.006 * np.sin(np.pi * np.clip(t32 / 0.88, 0.0, 1.0)) - 0.008 * (wing_tail ** 1.3)
        lash_xz_smooth = _bernstein_fit(t32, np.column_stack([lash_x_l, lash_z_l]), degree=4, n_out=32, pin_ends=True)
        lash_w_l = (0.010 + 0.026 * (np.maximum(np.sin(np.pi * (t32 ** 0.78)), 0.0) ** 1.25) * (1.0 - 0.75 * wing_tail)).astype(np.float32)
    lash_3d_l, lash_n_l = _project_front_xz_to_surface(lash_xz_smooth, front_tree_xz, front_verts, front_normals)
    lash_3d_l = lash_3d_l + 0.0055 * lash_n_l
    lash_3d_r = lash_3d_l.copy(); lash_3d_r[:, 0] *= -1.0
    lash_n_r = lash_n_l.copy(); lash_n_r[:, 0] *= -1.0

    # Smooth Cubic-Bezier 3D Lower Lash accent (20 pts along outer 65% of lower eyelid)
    if vlm_cfg is not None and "lash_lower_l_xz" in vlm_cfg:
        ll_ctrl = np.asarray(vlm_cfg["lash_lower_l_xz"], dtype=np.float64)
        tl_c = np.linspace(0.0, 1.0, len(ll_ctrl), dtype=np.float64)
        ll_xz = _bernstein_fit(tl_c, ll_ctrl, degree=3, n_out=20, pin_ends=True)
    else:
        t20 = np.linspace(0.25, 0.96, 20, dtype=np.float32)
        ll_x_l = x_med + (x_lat - x_med) * t20
        ll_z_l = np.interp(ll_x_l, lid_x_l, lid_lz_l).astype(np.float32) - 0.005
        ll_xz = np.column_stack([ll_x_l, ll_z_l])
    ll_3d_l, ll_n_l = _project_front_xz_to_surface(ll_xz, front_tree_xz, front_verts, front_normals)
    ll_3d_l = ll_3d_l + 0.0045 * ll_n_l
    ll_w_l = (0.004 + 0.007 * np.sin(np.pi * np.linspace(0.0, 1.0, 20, dtype=np.float32))).astype(np.float32)
    ll_3d_r = ll_3d_l.copy(); ll_3d_r[:, 0] *= -1.0

    # Smooth Cubic-Bezier 3D Eyebrow (24 pts detected from dark brow stroke in Pass-1 1024x1024 view above upper eyelid!)
    brow_z_min = float(lid_uz_l.max()) + 0.055
    brow_z_max = float(lid_uz_l.max()) + 0.240
    bx0, by1 = canon_xz_to_v2_px(x_med - 0.03, brow_z_min)
    bx1, by0 = canon_xz_to_v2_px(x_lat + 0.05, brow_z_max)
    bx0, bx1 = max(0, min(bx0, bx1)), min(w_im, max(bx0, bx1))
    by0, by1 = max(0, min(by0, by1)), min(h_im, max(by0, by1))
    brow_crop = v2_front[by0:by1, bx0:bx1].astype(np.float32) / 255.0
    brow_color = np.array([0.16, 0.14, 0.17], dtype=np.float32)
    lash_color = np.array([0.09, 0.08, 0.10], dtype=np.float32)

    brow_xs_c, brow_zs_c, brow_hw_c = [], [], []
    if brow_crop.size > 0 and brow_crop.shape[1] >= 16:
        skin_ref = np.percentile(brow_crop.reshape(-1, 3), 82, axis=0)
        diff = np.linalg.norm(skin_ref[None, None, :] - brow_crop, axis=-1)
        b_mask = diff > max(0.14, float(np.percentile(diff, 78)))
        b_mask = binary_dilation(binary_erosion(b_mask, iterations=1), iterations=1)
        lbl, n_cc = label(b_mask)
        if n_cc > 0:
            sizes = [(int((lbl == ci).sum()), ci) for ci in range(1, n_cc + 1)]
            sizes.sort(reverse=True)
            b_mask = lbl == sizes[0][1]
            dark_px = brow_crop[b_mask]
            if len(dark_px) >= 8:
                brow_color = np.clip(np.percentile(dark_px, 35, axis=0), 0.06, 0.65).astype(np.float32)
            canon_per_px = (u_r2 - u_l2) / float(w_im)
            for col in range(0, brow_crop.shape[1], max(1, brow_crop.shape[1] // 24)):
                ys_col = np.where(b_mask[:, col])[0]
                if len(ys_col) >= 2:
                    px_c = bx0 + col
                    py_c = by0 + 0.5 * float(ys_col.min() + ys_col.max())
                    xc = u_l2 + (px_c / float(w_im)) * (u_r2 - u_l2)
                    zc = v_t2 - (py_c / float(h_im)) * (v_t2 - v_b2)
                    hw = 0.5 * float(ys_col.max() - ys_col.min() + 1.0) * canon_per_px
                    brow_xs_c.append(xc)
                    brow_zs_c.append(zc)
                    brow_hw_c.append(np.clip(hw, 0.008, 0.032))

    if vlm_cfg is not None and "brow_l_xz" in vlm_cfg:
        bc_ctrl = np.asarray(vlm_cfg["brow_l_xz"], dtype=np.float64)
        tb_c = np.linspace(0.0, 1.0, len(bc_ctrl), dtype=np.float64)
        brow_xz_l = _bernstein_fit(tb_c, bc_ctrl, degree=3, n_out=24, pin_ends=True)
        tb24 = np.linspace(0.0, 1.0, 24, dtype=np.float32)
        brow_hw_l = (0.017 * (0.65 + 0.35 * np.sin(np.pi * (tb24 ** 0.8))) * (1.0 - 0.55 * (tb24 ** 2.2)) + 0.004).astype(np.float32)
    elif len(brow_xs_c) >= 6:
        tb = np.linspace(0.0, 1.0, len(brow_xs_c), dtype=np.float64)
        brow_xz_l = _bernstein_fit(tb, np.column_stack([brow_xs_c, brow_zs_c]), degree=3, n_out=24, pin_ends=True)
        brow_hw_l = np.clip(_bernstein_fit(tb, np.asarray(brow_hw_c), degree=3, n_out=24, pin_ends=False), 0.007, 0.030)
    else:
        tb24 = np.linspace(0.0, 1.0, 24, dtype=np.float32)
        bx_f = x_med - 0.015 + (x_lat - x_med + 0.045) * tb24
        bz_f = float(lid_uz_l.max()) + 0.095 + 0.032 * np.sin(np.pi * (tb24 ** 0.85))
        brow_xz_l = np.column_stack([bx_f, bz_f]).astype(np.float32)
        brow_hw_l = (0.018 * (1.0 - 0.65 * (tb24 ** 1.6)) + 0.005).astype(np.float32)

    brow_3d_l, brow_n_l = _project_front_xz_to_surface(brow_xz_l, front_tree_xz, front_verts, front_normals)
    brow_3d_l = brow_3d_l + 0.006 * brow_n_l
    brow_3d_r = brow_3d_l.copy(); brow_3d_r[:, 0] *= -1.0
    brow_n_r = brow_n_l.copy(); brow_n_r[:, 0] *= -1.0

    arrays = {
        "hp_vertices": hp_v.astype(np.float32),
        "hp_triangles": hp_f.astype(np.int32),
        "hp_normals": hp_n.astype(np.float32),
        "hp_is_eyeball_dome": hp_is_dome.astype(np.uint8),
        "eyelid_upper_3d": eyelid_upper_3d,
        "eyelid_lower_3d": eyelid_lower_3d,
        "orbital_outer_3d": orbital_outer_3d,
        "mouth_upper_3d": mouth_upper_3d.astype(np.float32),
        "mouth_lower_3d": mouth_lower_3d.astype(np.float32),
        "nose_bridge_3d": nose_bridge_3d.astype(np.float32),
        "nose_alar_3d": nose_alar_3d.astype(np.float32),
        "jawline_3d": jawline_3d.astype(np.float32),
        "ear_attach_loop_3d": ear_attach_loop_3d,
        "ear_helix_3d": ear_helix_3d,
        "neck_socket_ring_3d": neck_ring_3d.astype(np.float32),
        "eyeball_center_3d": eyeball_center_3d,
        "eyeball_radius": eyeball_radius,
        "iris_forward_dir_3d": iris_forward_dir_3d,
        "iris_radius": iris_radius,
        "pupil_radius": pupil_radius,
        "eye_texture_rgba": eye_texture_rgba,
        "lash_upper_bezier_3d": np.stack([lash_3d_l, lash_3d_r], axis=0).astype(np.float32),
        "lash_upper_width": np.stack([lash_w_l, lash_w_l], axis=0).astype(np.float32),
        "lash_upper_normal_3d": np.stack([lash_n_l, lash_n_r], axis=0).astype(np.float32),
        "lash_lower_bezier_3d": np.stack([ll_3d_l, ll_3d_r], axis=0).astype(np.float32),
        "lash_lower_width": np.stack([ll_w_l, ll_w_l], axis=0).astype(np.float32),
        "lash_color_rgb": np.stack([lash_color, lash_color], axis=0).astype(np.float32),
        "brow_bezier_3d": np.stack([brow_3d_l, brow_3d_r], axis=0).astype(np.float32),
        "brow_halfwidth": np.stack([brow_hw_l, brow_hw_l], axis=0).astype(np.float32),
        "brow_normal_3d": np.stack([brow_n_l, brow_n_r], axis=0).astype(np.float32),
        "brow_color_rgb": np.stack([brow_color, brow_color], axis=0).astype(np.float32),
        "ortho_views_rgb": np.stack(ortho_rgb_list, axis=0).astype(np.uint8),
        "ortho_views_alpha": np.stack(ortho_alpha_list, axis=0).astype(np.uint8),
        "ortho_bounds_uv": np.asarray(ortho_bounds_list, dtype=np.float32),
    }

    meta = {
        "schema": STAGE1_HIGHPOLY_M6_SCHEMA_V1,
        "run_id": f"m6_{sample_id}",
        "sample_id": sample_id,
        "image_sha256": _sha256_file(v2_front_path),
        "stage1_glb_sha256": _sha256_file(stage1_glb),
        "stage1_glb_path": str(stage1_glb),
        "stage1_pipeline": pipeline_tag,
        "head_height_m": 0.22,
        "scale_m_per_canon": scale_m,
        "symmetric_x": True,
        "ortho_view_order": ["front", "left", "back", "right"],
        "ortho_view_files_1024": {
            s: str(v3_view_paths[s])
            for s in ["front", "left", "back", "right"]
        },
    }

    validate_stage1_highpoly_m6_packet(meta, arrays)

    tmp_npz = out_dir / "packet.tmp.npz"
    final_npz = out_dir / "packet.npz"
    np.savez_compressed(tmp_npz, **arrays)
    if final_npz.exists():
        final_npz.unlink()
    tmp_npz.replace(final_npz)
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    # Render 3-panel visual audit sheet (Pass-1 2D Anime + Projected 3D Curves | Front Normal Map + Curves | Eye Texture 512x512)
    _render_audit_sheet(v2_front, arrays, v2_px_map, front_px_map, out_dir / "m6_curve_extraction_audit.png")
    print(f"[M6-Extract] VALIDATED packet written to {out_dir}")
    return out_dir


def _render_audit_sheet(
    v2_front: np.ndarray,
    arrays: dict[str, np.ndarray],
    v2_px_map: tuple[float, float, float, float],
    front_px_map: tuple[float, float, float, float],
    out_png: Path,
) -> None:
    panel_s = 640
    im_left = Image.fromarray(v2_front).resize((panel_s, panel_s), Image.Resampling.LANCZOS)
    dr1 = ImageDraw.Draw(im_left)
    u_l0, u_r0, v_b0, v_t0 = front_px_map

    def p2d_box(pts3d: np.ndarray, bmap: tuple[float, float, float, float]) -> list[tuple[float, float]]:
        ul, ur, vb, vt = bmap
        xs = (pts3d[:, 0] - ul) / (ur - ul) * panel_s
        ys = (vt - pts3d[:, 2]) / (vt - vb) * panel_s
        return [(float(x), float(y)) for x, y in zip(xs, ys)]

    # Panel 2: Direct 3D High-Poly Front Normal-Shaded Z-Buffer + 3D Semantic Curves
    hp_v = arrays["hp_vertices"]
    hp_n = arrays["hp_normals"]
    dome = arrays["hp_is_eyeball_dome"]
    zbuf = np.full((panel_s, panel_s), 1e9, dtype=np.float32)
    cbuf = np.full((panel_s, panel_s, 3), 24, dtype=np.uint8)
    px_v = np.clip(((hp_v[:, 0] - u_l0) / (u_r0 - u_l0) * panel_s).astype(np.int32), 0, panel_s - 1)
    py_v = np.clip(((v_t0 - hp_v[:, 2]) / (v_t0 - v_b0) * panel_s).astype(np.int32), 0, panel_s - 1)
    front_vis = hp_n[:, 1] < 0.15
    order = np.argsort(-hp_v[front_vis, 1])  # back-to-front painter so minimum Y (closest to front camera) wins
    idxs = np.where(front_vis)[0][order]
    shade = np.clip(0.22 + 0.68 * np.clip(-hp_n[idxs, 1], 0.0, 1.0) + 0.18 * np.clip(hp_n[idxs, 2], 0.0, 1.0), 0.0, 1.0)
    rgb_pts = np.stack([shade * 225, shade * 208, shade * 200], axis=1)
    is_d = dome[idxs] == 1
    rgb_pts[is_d] = np.stack([shade[is_d] * 145, shade[is_d] * 205, shade[is_d] * 245], axis=1)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            xx = np.clip(px_v[idxs] + dx, 0, panel_s - 1)
            yy = np.clip(py_v[idxs] + dy, 0, panel_s - 1)
            cbuf[yy, xx] = rgb_pts.astype(np.uint8)
    im_mid = Image.fromarray(cbuf)
    dr2 = ImageDraw.Draw(im_mid)

    for dr, bmap in ((dr1, v2_px_map), (dr2, front_px_map)):
        p2d = lambda pts: p2d_box(pts, bmap)
        for s in range(2):
            dr.line(p2d(arrays["orbital_outer_3d"][s]) + [p2d(arrays["orbital_outer_3d"][s])[0]], fill=(80, 190, 255), width=2)
            dr.line(p2d(arrays["eyelid_upper_3d"][s]), fill=(0, 255, 130), width=3)
            dr.line(p2d(arrays["eyelid_lower_3d"][s]), fill=(255, 220, 40), width=3)
            dr.line(p2d(arrays["lash_upper_bezier_3d"][s]), fill=(255, 70, 170), width=2)
            dr.line(p2d(arrays["brow_bezier_3d"][s]), fill=(190, 110, 255), width=3)
            dr.line(p2d(arrays["ear_helix_3d"][s]), fill=(120, 240, 220), width=2)
        dr.line(p2d(arrays["mouth_upper_3d"]), fill=(255, 90, 90), width=3)
        dr.line(p2d(arrays["mouth_lower_3d"]), fill=(255, 165, 80), width=3)
        dr.line(p2d(arrays["nose_bridge_3d"]), fill=(110, 255, 255), width=2)
        dr.line(p2d(arrays["nose_alar_3d"]), fill=(110, 255, 200), width=2)
        dr.line(p2d(arrays["jawline_3d"]), fill=(255, 180, 60), width=2)
        dr.line(p2d(arrays["neck_socket_ring_3d"]) + [p2d(arrays["neck_socket_ring_3d"])[0]], fill=(80, 255, 80), width=2)

    im_right = Image.fromarray(arrays["eye_texture_rgba"][0, :, :, :3]).resize((panel_s, panel_s), Image.Resampling.LANCZOS)

    sheet = Image.new("RGB", (3 * panel_s, panel_s), (14, 16, 22))
    for ci, (im, title) in enumerate([
        (im_left,  "1. Pass-1 2D Anime Front + Extracted 3D Bezier Loops"),
        (im_mid,   "2. Stage-1 High-Poly Surface (Blue=Eyeball Dome) + 3D Loops"),
        (im_right, "3. Synthesized 512x512 Anime Eyeball Texture (Eye_L)"),
    ]):
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, panel_s - 1, 30], fill=(16, 19, 26))
        d.text((8, 8), title, fill=(240, 245, 255))
        sheet.paste(im, (ci * panel_s, 0))
    sheet.save(out_png)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--stage1-glb",
        type=Path,
        default=REPO_ROOT / "runs/m6_highpoly_mv_bench/direct3d_v3_1_1_native/m6_anime_v3_d3v11_1536_clean.glb",
    )
    ap.add_argument("--views-v2", type=Path, default=REPO_ROOT / "runs/m6_highpoly_mv_bench/views_anime_v2")
    ap.add_argument("--views-v3", type=Path, default=REPO_ROOT / "runs/m6_highpoly_mv_bench/views_anime_v3")
    ap.add_argument("--mint-dir", type=Path, default=None)
    ap.add_argument("--out-dir", type=Path, default=REPO_ROOT / "runs/m6_stage1_packets/styleb_anime_v3")
    ap.add_argument("--sample-id", type=str, default="styleb_anime_v3")
    ap.add_argument("--allow-meshlib", action="store_true")
    args = ap.parse_args()

    glb = args.stage1_glb
    if not glb.is_file():
        fallback = REPO_ROOT / "runs/m6_highpoly_mv_bench/direct3d_v3_1_1_native/m6_anime_v3_d3v11_1024_clean.glb"
        if fallback.is_file():
            glb = fallback
    extract_stage1_packet(
        glb,
        args.views_v2,
        args.views_v3,
        args.mint_dir,
        args.out_dir,
        sample_id=args.sample_id,
        allow_meshlib=args.allow_meshlib,
    )


if __name__ == "__main__":
    main()
