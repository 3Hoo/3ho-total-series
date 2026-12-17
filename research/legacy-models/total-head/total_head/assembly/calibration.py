"""Independent CPU controls for the OQ-05 master. Distances use actual triangle surfaces."""

import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

_CORE_ROOT = str(Path(__file__).resolve().parents[4] / "packages" / "total-core")
if _CORE_ROOT not in sys.path:
    sys.path.insert(0, _CORE_ROOT)

from total_core.paths import resolve_licensed_artist_dir
from total_head import contracts as c

STYLE = resolve_licensed_artist_dir() / "StyleC_MOD_V01_TK13_RIG_pack.blend"
STYLE_SHA = "7e9677ce923bc692b0ce72a303c6e13df9d41c7738ca9a63c329ab401b8cca4b"
DEV_PARTS = [
    ("head",),
    ("L_eyeball", "L_eye_spec"),
    ("R_eyeball", "R_eye_spec"),
    ("eyebrow", "eyelash"),
    ("upperTooth", "downTooth", "toungue"),
]
SAMPLES = 8192


def style_reference():
    import bpy

    if c.sha256_file(STYLE) != STYLE_SHA:
        raise ValueError("Unexpected dev asset revision")
    bpy.ops.wm.open_mainfile(filepath=str(STYLE), load_ui=False, use_scripts=False)
    points, faces, eyes, offset = [], [], [], 0
    for slot, names in enumerate(DEV_PARTS):
        for name in names:
            obj = bpy.data.objects[name]
            mesh = obj.data
            xyz = np.array([obj.matrix_world @ v.co for v in mesh.vertices])
            points.append(xyz)
            if name.endswith("_eyeball"):
                eyes.append(xyz)
            mesh.calc_loop_triangles()
            faces.extend((slot, *(np.asarray(t.vertices) + offset)) for t in mesh.loop_triangles)
            offset += len(xyz)
    return np.concatenate(points), np.array(faces, np.int32), eyes


def native_frame(xyz, keys, eyes):
    skin = xyz[np.unique(keys[keys[:, 0] == 0, 1:])]
    chin = skin[skin[:, 1] < -0.045, 2].min()
    crown = skin[:, 2].max()
    origin = np.mean([(eye.min(0) + eye.max(0)) * 0.5 for eye in eyes], axis=0)
    return {
        "origin_m": origin.tolist(),
        "D_m": float(crown - chin),
        "chin_z_m": float(chin),
        "crown_z_m": float(crown),
    }


def directed_p95(source, target, rng):
    from mathutils.bvhtree import BVHTree

    xyz, tri = source
    p = xyz[tri]
    areas = np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    chosen = p[rng.choice(len(p), SAMPLES, p=areas / areas.sum())]
    u, v = rng.random((2, SAMPLES, 1))
    r = np.sqrt(u)
    samples = chosen[:, 0] * (1 - r) + chosen[:, 1] * (r * (1 - v)) + chosen[:, 2] * r * v
    tree = BVHTree.FromPolygons(target[0].tolist(), target[1].tolist(), all_triangles=True)
    return float(np.percentile([tree.find_nearest(q)[3] for q in samples.tolist()], 95))


def per_slot(pred, gt, d):
    rng = np.random.default_rng(42)
    scores = {}
    for slot, name in enumerate(c.EXPORT_PART_SLOTS):
        a, b = [(x, keys[keys[:, 0] == slot, 1:]) for x, keys in (pred, gt)]
        if not len(a[1]) or not len(b[1]):
            raise ValueError(f"Missing required {name}")
        p, q = directed_p95(a, b, rng), directed_p95(b, a, rng)
        scores[name] = {"pred_to_gt_p95_m": p, "gt_to_pred_p95_m": q, "p95_over_D": max(p, q) / d}
    return scores


def controls(work, catalog, a, keys, glb, replay_keys, poses, material_ids, materials):
    scale = catalog["scale_m"]
    center = np.array(catalog["center_m"])
    mint = a["V0"] * scale + center
    eyes = [mint[slice(*catalog["source_spans"]["Body.Eye." + side])] for side in ("L", "R")]
    mint_frame = native_frame(mint, keys, eyes)
    dev, dev_keys, eyes = style_reference()
    dev_frame = native_frame(dev, dev_keys, eyes)
    mint -= mint_frame["origin_m"]
    dev -= dev_frame["origin_m"]
    pred = glb * scale + center - mint_frame["origin_m"]
    positive = per_slot((pred, replay_keys), (mint, keys), mint_frame["D_m"])
    negative = per_slot((pred, replay_keys), (dev, dev_keys), dev_frame["D_m"])
    data = {
        "mint": mint,
        "mint_keys": keys,
        "pred": pred,
        "pred_keys": replay_keys,
        "dev": dev,
        "dev_keys": dev_keys,
        "material_ids": material_ids,
        "materials": np.asarray(materials),
        "yaws": np.array(c.CANONICAL_YAWS_DEG),
    }
    for name, state in poses.items():
        data[name] = state * scale + center - mint_frame["origin_m"]
    c.atomic_save_npz(work / "views.npz", data)
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv required for CPU visual audit")
    subprocess.run(
        [
            uv,
            "run",
            "--no-project",
            "--with",
            "numpy",
            "--with",
            "pillow",
            "python",
            str(Path(__file__).with_name("sheet.py")),
            str(work),
        ],
        check=True,
    )
    (work / "views.npz").unlink()
    from total_head.assembly.masters import read_json

    views = read_json(work / "views.json")
    passed = (
        all(v["p95_over_D"] <= 0.02 for v in positive.values())
        and any(v["p95_over_D"] > 0.02 for v in negative.values())
        and all(
            v["correct_iou"] >= 0.95 and v["wrong_camera_iou"] < 0.95 and v["wrong_family_iou"] < 0.95
            for v in views["views"]
        )
    )
    return dict(
        status="pass" if passed else "fail",
        mint_frame=mint_frame,
        dev_frame=dev_frame,
        frames="Blender meters, origin = midpoint of native eyeball AABB centers. Same Mint origin for GLB and master. No fitting, rescaling or slot matching.",
        D_definition="Crown minus chin on source Skin; chin is min Z anterior to native Y=-45mm (excludes neck).",
        surface="area-weighted uniform samples to closest triangle; max of two directed P95 / reference D",
        samples_per_slot_direction=SAMPLES,
        seed=42,
        positive_glb_vs_master=positive,
        negative_undeformed_mint_vs_dev=negative,
        dev={
            "split": "dev",
            "family_id": "coloso_park_stylec",
            "file": STYLE.name,
            "sha256": STYLE_SHA,
            "parts": DEV_PARTS,
            "geometry": "authored rest cage, no modifiers",
        },
        **views,
    )
