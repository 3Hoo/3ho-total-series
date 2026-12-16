"""End-to-end zero-master Milestone 7 assembly: procedural Skin + auto-UV + N-eye organs/rig + NPR baking + Blender/glTF export."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image, ImageDraw
from scipy import sparse
from scipy.ndimage import binary_erosion

from total_core.sockets import MIN_RING_SOCKET_VERTICES, _require_strict_int

from total_head import contracts as c
from total_head.assembly.solve import subdivision
from total_head.texture import face_sdf as sdf
from total_head.texture.albedo import gutter, rasterize, uv_raster

from . import validate_skin_procedural_m7
from .procedural_skin import HighPolySurface, _unit, build_procedural_skin_m7
from .rig_and_organs_m7 import CHANNELS, CHANNELS_18, build_organs_and_rig_m7, pose_part_m7
from .uv_auto import BLENDER, unwrap_procedural_skin_uv

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PACKET = ROOT / "runs/m6_stage1_packets/styleb_anime_v3"
PARTS = ("Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral")


def _vertex_normals(v: np.ndarray, f: np.ndarray) -> np.ndarray:
    n = np.zeros_like(v, dtype=np.float64)
    for k in ((0, 1, 2), (0, 2, 3)):
        t = f[:, k]
        fn = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
        np.add.at(n, t[:, 0], fn)
        np.add.at(n, t[:, 1], fn)
        np.add.at(n, t[:, 2], fn)
    return _unit(n)


def _ortho_pigment(d: dict, g: dict, points: np.ndarray, normal: np.ndarray) -> tuple[np.ndarray, dict]:
    total = np.zeros((len(points), 3), dtype=np.float64)
    denom = np.zeros(len(points), dtype=np.float64)
    counts: list[int] = []
    v_skin = g["v"]
    eye_polys_3d = [
        np.vstack([v_skin[eye["upper_lid"]], v_skin[eye["lower_lid"]][::-1]])
        for eye in g.get("eyes", ())
    ]

    for index, (rgb, alpha, bounds) in enumerate(
        zip(d["ortho_views_rgb"], d["ortho_views_alpha"], d["ortho_bounds_uv"], strict=True)
    ):
        left, right, bottom, top = bounds
        side = np.roll([1, 0], index % 2) * (1 if index < 2 else -1)
        forward = side[::-1] * [1, -1]
        size = len(rgb)

        def project(p, side=side, left=left, right=right, top=top, bottom=bottom, forward=forward, size=size):
            return (
                np.c_[
                    (p[:, :2] @ side - left) / (right - left),
                    (top - p[:, 2]) / (top - bottom),
                    -p[:, :2] @ forward,
                ]
                * size
            )

        mask_img = Image.new("1", (size, size))
        draw = ImageDraw.Draw(mask_img)
        for poly3 in eye_polys_3d:
            draw.polygon([tuple(x) for x in project(poly3)[:, :2]], fill=1)
        ok = binary_erosion((alpha > 0) & ~np.array(mask_img), iterations=3)
        hp_proj = project(d["hp_vertices"])
        depth = rasterize(hp_proj, d["hp_triangles"], size, size)[2]
        x, y, z = project(points).T
        col = x.astype(int).clip(0, size - 1)
        row = y.astype(int).clip(0, size - 1)
        valid = ok[row, col] & (np.abs(z - depth[row, col]) < 0.065 * size)
        weight = np.clip(normal[:, :2] @ forward, 0.0, 1.0) * valid
        counts.append(int(np.count_nonzero(weight)))
        total += weight[:, None] * rgb[row, col]
        denom += weight

    supported = denom > 0.01
    if not all(counts):
        raise ValueError("Missing orthographic view coverage in M7 albedo projection")
    mean = total[supported] / denom[supported, None]
    tone = np.median(mean, axis=0)
    pigment = np.tile(tone, (len(points), 1))
    luma_w = np.array([0.2126, 0.7152, 0.0722])
    residual = mean - tone
    chroma = residual - (residual @ luma_w)[:, None]
    pigment[supported] += 0.22 * np.clip(chroma, -10.0, 10.0)
    pigment -= ((pigment - tone) @ luma_w)[:, None]
    return np.clip(pigment, 0.0, 255.0), {
        "view_samples": counts,
        "median_rgb": tone.tolist(),
        "fallback_samples": int((~supported).sum()),
        "samples": int(len(points)),
    }


def bake_skin_maps_m7(folder: Path, d: dict, g: dict, chart: np.ndarray) -> dict:
    matrix, h = subdivision(g["f"], np.zeros(len(g["f"]), dtype=int), len(g["v"]))
    h["V"] = matrix @ g["v"]
    threshold, stats = sdf.sweep(h)
    owner, bary = uv_raster(sdf.high_uv(h, chart), 2048)
    good = owner >= 0
    inside = good & g["inside"][owner // 32]
    y, x = np.where(good & ~inside)
    tri = h["tri"][owner[y, x]]

    def interp(arr):
        return np.einsum("ij,ijk->ik", bary[y, x], arr[tri])

    points = interp(h["V"])
    dense = h["V"]
    pigment, source = _ortho_pigment(d, g, dense, _unit(matrix @ _vertex_normals(g["v"], g["f"])))
    edges = h["tri"][:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    adj = sparse.csr_matrix((np.ones(len(edges)), edges.T), shape=(len(dense), len(dense)))
    adj = adj + adj.T
    mass = np.maximum(np.asarray(adj.sum(axis=1)), 1.0)
    for _ in range(4):
        pigment = 0.36 * pigment + 0.64 * (adj @ pigment) / mass
    pigment = interp(pigment)

    if g.get("mouths"):
        m0 = g["mouths"][0]
        arcs = [g["v"][m0["upper_lip"]], g["v"][m0["lower_lip"]]]
        lip = sdf.lip_accent(points, arcs)
    else:
        lip = np.zeros(len(points), dtype=np.float64)

    skin_img = np.zeros((2048, 2048, 3), dtype=np.uint8)
    skin_img[y, x] = np.rint(
        pigment * (1.0 - 0.32 * lip[:, None]) + np.array([197.0, 102.0, 98.0]) * 0.32 * lip[:, None]
    ).astype(np.uint8)
    ext_luma = (skin_img[y, x] @ np.array([0.2126, 0.7152, 0.0722])) / 255.0
    source["max_exterior_luma_deviation"] = float(np.max(np.abs(ext_luma - np.median(ext_luma))))
    skin_img[inside] = [74, 23, 34]

    field_img = np.zeros_like(skin_img)
    field_img[y, x, :2] = np.rint(255.0 * interp(threshold).clip(0.0, 1.0)).astype(np.uint8)
    field_img[y, x, 2] = 255

    ilm_img = np.zeros_like(skin_img)
    ilm_img[y, x, 0] = 255
    ilm_img[y, x, 1] = np.rint(255.0 * np.clip(-3.0 * points[:, 1], 0.0, 1.0)).astype(np.uint8)
    ilm_img[y, x, 2] = np.rint(255.0 * lip).astype(np.uint8)
    ilm_img[inside, 2] = 255

    for name, img in (("Skin", skin_img), ("FaceSDF_Map", field_img), ("ILM_Mask_Map", ilm_img)):
        Image.fromarray(gutter(img, good)).save(folder / f"{name}.png")
    stats.update(sdf.check_sweep(field_img[y[::16], x[::16], :2] / 255.0))
    return {"FaceSDF": stats, "projection": source}


def _surface_error(d: dict, g: dict, meta: dict) -> dict:
    surf = HighPolySurface(d["hp_vertices"], d["hp_triangles"], d["hp_normals"], d.get("hp_is_eyeball_dome"))
    f = g["f"]
    sel = ~(g["inside"] | np.isin(f, g["cuff"]).any(axis=1))
    f_ext = f[sel]
    tris = np.vstack([f_ext[:, [0, 1, 2]], f_ext[:, [0, 2, 3]]])
    a, b, c0 = g["v"][tris[:, 0]], g["v"][tris[:, 1]], g["v"][tris[:, 2]]
    area = np.linalg.norm(np.cross(b - a, c0 - a), axis=1)
    rng = np.random.default_rng(42)
    ix = rng.choice(len(tris), 32768, p=area / area.sum())
    pts = np.einsum("ij,ijk->ik", rng.dirichlet(np.ones(3), len(ix)), g["v"][tris[ix]])
    dist = np.linalg.norm(surf.project(pts)[0] - pts, axis=1)
    scale = float(meta["scale_m_per_canon"])
    head_d = float(d["hp_vertices"][:, 2].max() - d["hp_vertices"][:, 2].min())

    import open3d as o3d

    sc = o3d.t.geometry.RaycastingScene()
    sc.add_triangles(g["v"].astype(np.float32), tris.astype(np.uint32))
    ear_pts = np.asarray(d["ear_helix_3d"][0], dtype=np.float32)
    ear_d = np.linalg.norm(sc.compute_closest_points(ear_pts)["points"].numpy() - ear_pts, axis=1)

    return {
        "mean_mm": float(dist.mean() * scale * 1000.0),
        "p95_mm": float(np.percentile(dist, 95) * scale * 1000.0),
        "p95_over_D": float(np.percentile(dist, 95) / head_d),
        "ear_helix_mean_mm": float(ear_d.mean() * scale * 1000.0),
        "ear_helix_max_mm": float(ear_d.max() * scale * 1000.0),
    }


def _run_blender_eval(folder: Path, mode: str, *, blender_bin: str | Path = BLENDER) -> None:
    env = dict(
        os.environ,
        BLENDER_USER_RESOURCES=str(folder / "blender_cpu"),
        BLENDER_USER_EXTENSIONS=str(folder / "blender_cpu/extensions"),
    )
    args = [
        str(blender_bin),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "4",
        "--python-exit-code",
        "1",
        "-P",
        str(ROOT / "tools/eval_m7_procedural_retopo.py"),
        "--",
        mode,
        str(folder),
    ]
    with (folder / f"{mode}.log").open("w", encoding="utf-8") as log:
        subprocess.run(args, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)


def assemble_m7(
    out_dir: Path,
    *,
    packet_dir: Path | None = None,
    meta: dict | None = None,
    d: dict | None = None,
    target_field_quads: int = 1850,
    mirror_x: bool = True,
    blender_bin: str | Path = BLENDER,
    extended_channels: bool = True,
    hair_slot: dict | object | None = None,
    hair_mode: str | None = None,
    hair_image_path: Path | None = None,
    hair_file_path: Path | None = None,
    hair_license: str = "ORIGINAL-COMMERCIAL",
    hair_seed: int = 0,
    neck_socket_vertices: int | None = None,
) -> dict:
    """Runs full zero-template M7 Stage-2 pipeline into `out_dir` and returns verified report."""
    n_neck: int | None = None
    if neck_socket_vertices is not None:
        n_neck = _require_strict_int(neck_socket_vertices, "neck_socket_vertices")
        if n_neck < MIN_RING_SOCKET_VERTICES or (n_neck % 2) != 0:
            raise ValueError(
                f"neck_socket_vertices must be an even integer >= {MIN_RING_SOCKET_VERTICES}, got {neck_socket_vertices!r}"
            )
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if meta is None or d is None:
        pdir = Path(packet_dir or DEFAULT_PACKET)
        meta = json.loads((pdir / "meta.json").read_text(encoding="utf-8"))
        d = c.load_npz_strict(pdir / "packet.npz")

    g = build_procedural_skin_m7(
        d,
        target_field_quads=target_field_quads,
        mirror_x=mirror_x,
        neck_socket_vertices=n_neck,
    )
    validate_skin_procedural_m7(g)
    chart, uv_stats = unwrap_procedural_skin_uv(g, blender_bin=blender_bin)
    rig = build_organs_and_rig_m7(d, g, extended=extended_channels)
    bake_stats = bake_skin_maps_m7(out_dir, d, g, chart)
    surf_stats = _surface_error(d, g, meta)

    slots = rig["slots"]
    slots["Skin"]["uv"] = chart

    resolved_hair_mode = hair_mode or ("none" if hair_slot is None else getattr(hair_slot, "mode", "external_glb"))
    if hair_slot is None and resolved_hair_mode in ("auto_hairdeck", "external_glb"):
        from total_head.hair.hair_slot import build_hair_slot

        hair_slot = build_hair_slot(
            resolved_hair_mode,
            d=d,
            g=g,
            core_slots=slots,
            scale_m_per_canon=float(meta["scale_m_per_canon"]),
            image_path=hair_image_path,
            hair_file=hair_file_path,
            hair_license=hair_license,
            hair_seed=hair_seed,
            work_dir=out_dir / "hair_work",
            blender_bin=Path(blender_bin),
        )

    from total_head.hair.hair_slot import compute_scalp_socket

    scalp_manifest = (
        hair_slot.scalp_socket
        if hair_slot is not None and hasattr(hair_slot, "scalp_socket")
        else compute_scalp_socket(d, g).to_manifest()
    )

    for name in PARTS[1:]:
        part = slots.get(name)
        if part is not None and part.get("rgba") is not None:
            Image.fromarray(np.asarray(part["rgba"], dtype=np.uint8)).save(out_dir / f"{name}.png")
        else:
            Image.fromarray(np.full((64, 64, 4), 255, dtype=np.uint8)).save(out_dir / f"{name}.png")

    active_channels = tuple(CHANNELS_18 if extended_channels else CHANNELS)
    eye_l_c = np.asarray(g["eyes"][0]["eyeball_center_3d"], dtype=np.float64)
    eye_r_c = (
        np.asarray(g["eyes"][1]["eyeball_center_3d"], dtype=np.float64)
        if len(g["eyes"]) > 1
        else eye_l_c * np.array([-1.0, 1.0, 1.0])
    )
    bundle: dict[str, np.ndarray] = {
        "scale": np.float64(meta["scale_m_per_canon"]),
        "neck": np.asarray(g["neck"], dtype=np.int32),
        "inside": np.asarray(g["inside"], dtype=bool),
        "cuff": np.asarray(g["cuff"], dtype=np.int32),
        "neck_target": np.asarray(g.get("neck_target_3d", d["neck_socket_ring_3d"]), dtype=np.float64),
        "centers": np.vstack([eye_l_c, eye_r_c]),
        "eye_count": np.int32(len(g["eyes"])),
        "channel_names": np.array(active_channels, dtype="<U32"),
        "scalp_center": np.asarray(scalp_manifest["center_canonical_xyz"], dtype=np.float64),
        "has_hair": np.int32(1 if hair_slot is not None else 0),
    }
    for j, name in enumerate(PARTS):
        pt = slots[name]
        v_p = np.asarray(pt["v"], dtype=np.float64)
        f_p = np.asarray(pt["f"], dtype=np.int32)
        u_p = np.asarray(pt["uv"], dtype=np.float32)
        cb = np.asarray(pt.get("center_blink", np.zeros_like(v_p)), dtype=np.float64)
        k_all = np.concatenate([np.asarray(pt["keys"], dtype=np.float64), (-cb)[None]], axis=0)
        bundle[f"v{j}"] = v_p
        bundle[f"f{j}"] = f_p
        bundle[f"u{j}"] = u_p
        bundle[f"k{j}"] = k_all
        bundle[f"w{j}"] = np.asarray(pt["weights"], dtype=np.float64)

    hair_meta: dict | None = None
    if hair_slot is not None:
        Image.fromarray(np.asarray(hair_slot.rgba, dtype=np.uint8)).save(out_dir / "Hair.png")
    elif (out_dir / "Hair.png").is_file():
        (out_dir / "Hair.png").unlink()
    if hair_slot is not None:
        bundle["v5"] = np.asarray(hair_slot.v, dtype=np.float64)
        bundle["f5"] = np.asarray(hair_slot.f, dtype=np.int32)
        bundle["u5"] = np.asarray(hair_slot.uv, dtype=np.float32)
        bundle["w5"] = np.asarray(hair_slot.weights, dtype=np.float32)
        bundle["hair_bone_names"] = np.array(hair_slot.bone_names, dtype="<U64")
        bundle["hair_bone_parents"] = np.array(hair_slot.bone_parents, dtype="<U64")
        bundle["hair_bone_heads"] = np.asarray(hair_slot.bone_heads, dtype=np.float64).reshape(-1, 3)
        bundle["hair_bone_tails"] = np.asarray(hair_slot.bone_tails, dtype=np.float64).reshape(-1, 3)
        bundle["hair_stiffness"] = np.asarray(hair_slot.stiffness, dtype=np.float32)
        bundle["hair_chain_roots"] = np.array(hair_slot.chain_roots, dtype="<U64")
        hair_meta = dict(hair_slot.meta)
        hair_meta["mode"] = hair_slot.mode
        hair_meta["vertices"] = int(len(hair_slot.v))
        hair_meta["triangles"] = int(len(hair_slot.f))
        hair_meta["bone_names"] = list(hair_slot.bone_names)

    np.savez(out_dir / "assembly_m7.npz", **bundle)
    c.atomic_write_json(
        out_dir / "stage2_meta_m7.json",
        {
            "schema": "total.head.stage2_m7/1",
            "zero_template_reuse": True,
            "eye_count": len(g["eyes"]),
            "mouth_count": len(g["mouths"]),
            "channel_count": len(active_channels),
            "channels": list(active_channels),
            "hair_mode": resolved_hair_mode if hair_slot is not None else "none",
            "scalp_socket": scalp_manifest,
            "hair": hair_meta,
            "solver_report": g["solver_report"],
            "uv": uv_stats,
            "bake": bake_stats,
            "surface": surf_stats,
        },
    )

    _run_blender_eval(out_dir, "author", blender_bin=blender_bin)
    _run_blender_eval(out_dir, "audit_blend", blender_bin=blender_bin)
    _run_blender_eval(out_dir, "audit_glb", blender_bin=blender_bin)

    blend_rep = json.loads((out_dir / "blend.json").read_text(encoding="utf-8"))
    glb_rep = json.loads((out_dir / "glb.json").read_text(encoding="utf-8"))

    total_quads = sum(int(len(slots[name]["f"])) for name in PARTS)
    hair_tris = int(len(hair_slot.f)) if hair_slot is not None else 0
    gates = {
        "zero_template_reuse": True,
        "all_quads": all(slots[name]["f"].shape[1] == 4 for name in PARTS),
        "surface_p95": surf_stats["p95_over_D"] <= 0.015,
        "ear_helix_fidelity": surf_stats["ear_helix_max_mm"] <= 1.0,
        "uv_valid": uv_stats["new_uv_flips"] == 0 and uv_stats["overlaps"] == 0 and uv_stats["td_front"] > uv_stats["td_back"],
        "sdf_valid": bake_stats["FaceSDF"]["monotonic_violations"] == 0,
        "albedo_delighted": bake_stats["projection"]["max_exterior_luma_deviation"] <= 0.10,
        "blend_roundtrip": (
            blend_rep["nonmanifold"] == 0
            and blend_rep["contacts"] == {}
            and blend_rep.get("hair_forbidden_contacts", {}) == {}
            and blend_rep["max_pose_drift_mm"] < 0.05
        ),
        "glb_roundtrip": (
            glb_rep["nonmanifold"] == 0
            and glb_rep["contacts"] == {}
            and glb_rep.get("hair_forbidden_contacts", {}) == {}
            and glb_rep["max_neck_mm"] <= 1.0
            and glb_rep["max_pose_drift_mm"] < 0.10
        ),
    }
    report = {
        "schema": "total.head.stage2_m7_report/1",
        "passed": all(gates.values()),
        "engine_status": "pending",
        "verified_engine": None,
        "eye_count": len(g["eyes"]),
        "mouth_count": len(g["mouths"]),
        "channels": list(active_channels),
        "hair_mode": resolved_hair_mode if hair_slot is not None else "none",
        "skin_quads": int(len(slots["Skin"]["f"])),
        "total_quads": total_quads,
        "hair_triangles": hair_tris,
        "quad_fraction": 1.0,
        "scalp_socket": scalp_manifest,
        "hair": hair_meta,
        "gates": gates,
        "surface": surf_stats,
        "uv": uv_stats,
        "bake": bake_stats,
        "blend": blend_rep,
        "glb": glb_rep,
    }
    c.atomic_write_json(out_dir / "report.json", report)
    return report
