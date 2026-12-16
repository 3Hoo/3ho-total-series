"""Assemble a validated M6 packet and bake CPU-only NPR maps."""

import json
import os
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import binary_erosion

from total_head import contracts as c
from total_head.assembly.solve import subdivision
from total_head.texture import face_sdf as sdf
from total_head.texture.albedo import gutter, rasterize, uv_raster

from . import parametric_organs as organs
from . import surface_slide_skin as slide

ROOT = slide.ROOT
PACKET = ROOT / "runs/m6_stage1_packets/styleb_anime_v3"
BLENDER = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())


def load_packet(path):
    meta = json.loads((path / "meta.json").read_text(encoding="utf8"))
    d = c.load_npz_strict(path / "packet.npz")
    c.validate_stage1_highpoly_m6_packet(meta, d)
    return meta, d


def blender(folder, mode):
    env = dict(
        os.environ,
        BLENDER_USER_RESOURCES=str(folder / "blender_cpu"),
        BLENDER_USER_EXTENSIONS=str(folder / "blender_cpu/extensions"),
    )
    args = [
        BLENDER,
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "4",
        "--python-exit-code",
        "1",
        "-P",
        ROOT / "tools/eval_m6_stage2_retopo.py",
        "--",
        mode,
        folder,
    ]
    with (folder / (mode + ".log")).open("w") as log:
        subprocess.run(args, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)


def ortho(d, points, normal):
    total = np.zeros((len(points), 3))
    denominator = np.zeros(len(points))
    counts = []
    for index, (rgb, alpha, bounds) in enumerate(
        zip(
            d["ortho_views_rgb"],
            d["ortho_views_alpha"],
            d["ortho_bounds_uv"],
            strict=True,
        )
    ):
        left, right, bottom, top = bounds
        side = np.roll([1, 0], index % 2) * (1 if index < 2 else -1)
        forward = side[::-1] * [1, -1]
        size = len(rgb)

        def project(
            p,
            side=side,
            left=left,
            right=right,
            top=top,
            bottom=bottom,
            forward=forward,
            size=size,
        ):
            return (
                np.c_[
                    (p[:, :2] @ side - left) / (right - left),
                    (top - p[:, 2]) / (top - bottom),
                    -p[:, :2] @ forward,
                ]
                * size
            )

        image = Image.new("1", (size, size))
        draw = ImageDraw.Draw(image)
        for u, l in zip(d["eyelid_upper_3d"], d["eyelid_lower_3d"], strict=True):
            draw.polygon(
                [tuple(x) for x in project(np.vstack([u, l[::-1]]))[:, :2]], fill=1
            )
        ok = binary_erosion((alpha > 0) & ~np.array(image), iterations=3)
        hp = project(d["hp_vertices"])
        depth = rasterize(hp, d["hp_triangles"], size, size)[2]
        x, y, z = project(points).T
        col = x.astype(int).clip(0, size - 1)
        row = y.astype(int).clip(0, size - 1)
        valid = ok[row, col] & (abs(z - depth[row, col]) < 0.065 * size)
        weight = np.clip(normal[:, :2] @ forward, 0, 1) * valid
        counts.append(int(np.count_nonzero(weight)))
        total += weight[:, None] * rgb[row, col]
        denominator += weight
    supported = denominator > 0.01
    if not all(counts):
        raise ValueError("Missing orthographic support")
    mean = total[supported] / denominator[supported, None]
    tone = np.median(mean, axis=0)
    pigment = np.tile(tone, (len(points), 1))
    luminance = np.array([0.2126, 0.7152, 0.0722])
    residual = mean - tone
    chroma = residual - (residual @ luminance)[:, None]
    pigment[supported] += 0.22 * np.clip(chroma, -10, 10)
    pigment -= ((pigment - tone) @ luminance)[:, None]
    return np.clip(pigment, 0, 255), {
        "view_samples": counts,
        "median_rgb": tone.tolist(),
        "max_luma_deviation_before_lip": float(
            np.max(abs((pigment - tone) @ luminance)) / 255
        ),
        "fallback_samples": int((~supported).sum()),
        "samples": len(points),
    }


def bake(folder, d, g, chart):
    matrix, h = subdivision(g["f"], np.zeros(len(g["f"]), int), len(g["v"]))
    h["V"] = matrix @ g["v"]
    threshold, stats = sdf.sweep(h)
    owner, bary = uv_raster(sdf.high_uv(h, chart), 2048)
    good = owner >= 0
    inside = good & g["inside"][owner // 32]
    y, x = np.where(good & ~inside)
    tri = h["tri"][owner[y, x]]

    def interp(data):
        return np.einsum("ij,ijk->ik", bary[y, x], data[tri])

    points = interp(h["V"])
    # Reconstruct pigment on shared subdivision vertices so mirrored seams and
    # visibility boundaries cannot turn into discontinuities in the bake.
    from scipy import sparse

    dense = h["V"]
    pigment, source = ortho(
        d, dense, slide.unit(matrix @ organs.normals(g["v"], g["f"]))
    )
    edges = h["tri"][:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    adj = sparse.csr_matrix(
        (np.ones(len(edges)), edges.T), shape=(len(dense), len(dense))
    )
    adj = adj + adj.T
    mass = adj.sum(axis=1).A
    for _ in range(4):
        pigment = 0.36 * pigment + 0.64 * (adj @ pigment) / mass
    pigment = interp(pigment)
    arcs = [g["v"][g[key]] for key in ["upper_lip", "lower_lip"]]
    lip = sdf.lip_accent(points, arcs)
    skin = np.zeros((2048, 2048, 3), np.uint8)
    skin[y, x] = np.rint(
        pigment * (1 - 0.32 * lip[:, None])
        + np.array([197, 102, 98]) * 0.32 * lip[:, None]
    )
    exterior_luma = skin[y, x] @ np.array([0.2126, 0.7152, 0.0722]) / 255
    source["max_exterior_luma_deviation"] = float(
        np.max(abs(exterior_luma - np.median(exterior_luma)))
    )
    skin[inside] = [74, 23, 34]
    field = np.zeros_like(skin)
    field[y, x, :2] = np.rint(255 * interp(threshold).clip(0, 1))
    field[y, x, 2] = 255
    ilm = np.zeros_like(skin)
    ilm[y, x, 0] = 255
    ilm[y, x, 1] = np.rint(255 * np.clip(-3 * points[:, 1], 0, 1))
    ilm[y, x, 2] = np.rint(255 * lip)
    ilm[inside, 2] = 255
    for key, img in [("Skin", skin), ("FaceSDF_Map", field), ("ILM_Mask_Map", ilm)]:
        Image.fromarray(gutter(img, good)).save(folder / (key + ".png"))
    stats.update(sdf.check_sweep(field[y[::16], x[::16], :2] / 255))
    return {"FaceSDF": stats, "projection": source}


def surface_error(g, surf, meta):
    f = g["f"]
    sel = ~(g["inside"] | np.isin(f, g["cuff"]).any(1))
    tri = organs.tris(f[sel])
    a, b, c0 = g["v"][tri].transpose(1, 0, 2)
    area = np.linalg.norm(np.cross(b - a, c0 - a), axis=1)
    rng = np.random.default_rng(42)
    ix = rng.choice(len(tri), 32768, p=area / area.sum())
    pts = np.einsum("ij,ijk->ik", rng.dirichlet(np.ones(3), len(ix)), g["v"][tri[ix]])
    distance = np.linalg.norm(surf.query(pts)[0] - pts, axis=1)
    scale = meta["scale_m_per_canon"]
    return {
        "samples": len(pts),
        "non_cuff_quads": int(sel.sum()),
        "non_dome_triangles": len(surf.tri),
        "p95_over_D": float(
            np.quantile(distance, 0.95) * scale / meta["head_height_m"]
        ),
        "p95_mm": float(np.quantile(distance, 0.95) * scale * 1000),
        "symmetry_error": float(
            np.max(abs(g["v"] - g["v"][g["mirror"]] * slide.REFLECT))
        ),
    }


def assemble(folder, packet=PACKET):
    folder.mkdir(parents=True, exist_ok=True)
    meta, d = load_packet(packet)
    surf = slide.Surface(d)
    g = slide.solve(d, surf)
    np.savez(folder / "skin.npz", **g)
    blender(folder, "uv")
    atlas = dict(np.load(folder / "atlas.npz"))
    info = bake(folder, d, g, atlas["chart"])
    info["surface"] = surface_error(g, surf, meta)
    parts = organs.organs(d, g, folder)
    scale = meta["scale_m_per_canon"]
    v = g["v"]
    arcs = np.zeros((2, len(v), 3))
    for j in range(2):
        arcs[j, :, 1] = -0.54 * g["keys"][j, :, 2] ** 2
    arrays = {
        "neck": g["neck"],
        "socket": d["neck_socket_ring_3d"],
        "centers": d["eyeball_center_3d"],
        "scale": scale,
        "radius": d["eyeball_radius"],
        "chart": atlas["chart"],
        "inside": g["inside"],
    }
    for i, (p, q, uv, delta) in enumerate(
        [(v, g["f"], atlas["uv"], g["keys"]), *parts]
    ):
        if i == 3:
            card_arcs = np.zeros((2, len(p), 3))
            for j in range(2):
                card_arcs[j, :, 1] = -0.54 * delta[j, :, 2] ** 2
            delta = np.concatenate([delta, card_arcs])
        if not i:
            delta = np.concatenate([delta, arcs])
        for name, value in zip("vfuk", (p, q, uv, delta), strict=True):
            arrays[name + str(i)] = value
    np.savez(folder / "parts.npz", **arrays)
    np.savez(
        folder / "interfaces.npz",
        ring_order=g["neck"],
        neck_socket_ring_3d=d["neck_socket_ring_3d"],
        neck_m=scale * v[g["neck"]],
        eye_centers_m=scale * d["eyeball_center_3d"],
        scalp_indices=np.flatnonzero(v[:, 2] > 0.5),
        scale_m_per_canon=scale,
    )
    info["stage1"] = {
        key: meta[key]
        for key in [
            "run_id",
            "sample_id",
            "head_height_m",
            "scale_m_per_canon",
            "symmetric_x",
            "stage1_glb_sha256",
        ]
    }
    info["packet_sha256"] = c.sha256_file(packet / "packet.npz")
    info["uv"] = json.loads((folder / "uv.json").read_text())
    c.atomic_write_json(folder / "build.json", info)
    return info
