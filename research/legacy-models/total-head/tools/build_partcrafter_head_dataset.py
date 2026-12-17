"""Build fixed-slot shared-surface + 6-view Blender EEVEE PartCrafter dataset.

Reads curated_families.json (already leakage-checked & visual-vetoed), performs a
deterministic stratified family-level 85/15 train/val split, exports jointly
normalized glTF Y-up surface point clouds (`surfaces/<family_id>.npz`), renders
6 clean white-background conditioning views in Blender EEVEE (`renders/<family_id>/`),
writes `train_configs.json` / `val_configs.json` / `dataset_summary.json`, and creates
`dataset_sanity_sheet.png` for visual verification.
"""

from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Set

import numpy as np
import trimesh
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
OUT_ROOT = ROOT / "runs/partcrafter_dataset_v1"
SPLIT_SNAPSHOT = ROOT / "runs/evaluator_alignment_v1/split_snapshot.json"

VIEWS = [
    ("v00_front", 0.0, 0.0),
    ("v01_fl20", 20.0, 4.0),
    ("v02_fr20", -20.0, 4.0),
    ("v03_fl38", 38.0, 8.0),
    ("v04_fr38", -38.0, 8.0),
    ("v05_high", 0.0, 15.0),
]


def _load_trimesh_merged(glb_path: Path) -> trimesh.Trimesh:
    loaded = trimesh.load(str(glb_path))
    if isinstance(loaded, trimesh.Scene):
        loaded = loaded.to_geometry()
    if not isinstance(loaded, trimesh.Trimesh) or len(loaded.faces) == 0:
        raise ValueError(f"Empty mesh loaded from {glb_path}")
    return loaded


def _stratified_family_split(families: List[Dict], val_ratio: float = 0.15, seed: int = 42) -> tuple[List[Dict], List[Dict]]:
    rng = random.Random(seed)
    buckets: Dict[tuple, List[Dict]] = defaultdict(list)
    for fam in families:
        buckets[(fam["eye_style"], int(fam["slot_count"]))].append(fam)

    train_fams: List[Dict] = []
    val_fams: List[Dict] = []
    for _key, group in sorted(buckets.items()):
        g = sorted(group, key=lambda x: x["key"])
        rng.shuffle(g)
        if len(g) >= 5:
            n_val = max(1, int(round(len(g) * val_ratio)))
            val_fams.extend(g[:n_val])
            train_fams.extend(g[n_val:])
        else:
            train_fams.extend(g)

    # Ensure non-empty val split even on small buckets
    if not val_fams and len(train_fams) >= 2:
        val_fams.append(train_fams.pop())

    train_fams.sort(key=lambda x: x["key"])
    val_fams.sort(key=lambda x: x["key"])
    return train_fams, val_fams


BLENDER_6VIEW_RENDER = r'''
import bpy, json, math, sys
from pathlib import Path
from mathutils import Vector

jobs = json.loads(open(sys.argv[-1], "r", encoding="utf-8").read())
views = json.loads(open(sys.argv[-2], "r", encoding="utf-8").read())

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 24
sc.render.resolution_x = 512
sc.render.resolution_y = 512
sc.render.image_settings.file_format = "PNG"
sc.render.image_settings.color_mode = "RGB"
sc.view_settings.view_transform = "Standard"

w = bpy.data.worlds.new("WhiteWorld")
sc.world = w
w.use_nodes = True
nt = w.node_tree
nt.nodes.clear()
out_w = nt.nodes.new("ShaderNodeOutputWorld")
mix_w = nt.nodes.new("ShaderNodeMixShader")
lp = nt.nodes.new("ShaderNodeLightPath")
bg_cam = nt.nodes.new("ShaderNodeBackground")
bg_cam.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
bg_cam.inputs["Strength"].default_value = 1.0
bg_env = nt.nodes.new("ShaderNodeBackground")
bg_env.inputs["Color"].default_value = (0.16, 0.17, 0.19, 1.0)
bg_env.inputs["Strength"].default_value = 0.55
nt.links.new(lp.outputs["Is Camera Ray"], mix_w.inputs["Fac"])
nt.links.new(bg_env.outputs["Background"], mix_w.inputs[1])
nt.links.new(bg_cam.outputs["Background"], mix_w.inputs[2])
nt.links.new(mix_w.outputs["Shader"], out_w.inputs["Surface"])

# Sculpted 3-point studio lighting so even untextured white base meshes show crisp 3D contours on white BG
for nm, loc, en in [
    ("Key", (-1.8, -2.5, 1.8), 75.0),
    ("Fill", (2.2, -2.0, 0.2), 28.0),
    ("Rim", (0.2, 2.2, 1.9), 55.0),
]:
    ld = bpy.data.lights.new(nm, "AREA")
    ld.energy = en
    ld.size = 2.5
    lo = bpy.data.objects.new(nm, ld)
    sc.collection.objects.link(lo)
    lo.location = loc
    lo.rotation_euler = (Vector((0, 0, 0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()

cam_d = bpy.data.cameras.new("Cam")
cam_d.lens = 55.0
cam_o = bpy.data.objects.new("Cam", cam_d)
sc.collection.objects.link(cam_o)
sc.camera = cam_o

fallback_colors = {
    0: (0.86, 0.74, 0.66, 1.0),
    1: (0.20, 0.45, 0.78, 1.0),
    2: (0.20, 0.45, 0.78, 1.0),
    3: (0.16, 0.13, 0.12, 1.0),
    4: (0.55, 0.22, 0.22, 1.0),
}

def set_cam_az_el(az_deg: float, el_deg: float, center, radius: float):
    az = math.radians(az_deg)
    el = math.radians(el_deg)
    cx, cy, cz = center
    x = cx + radius * math.cos(el) * math.sin(az)
    y = cy - radius * math.cos(el) * math.cos(az)
    z = cz + radius * math.sin(el)
    cam_o.location = (x, y, z)
    cam_o.rotation_euler = (Vector((cx, cy, cz)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

for job in jobs:
    out_dir = Path(job["render_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    imported_objs = []
    for slot_str, glb_path in job["part_glbs"].items():
        slot = int(slot_str)
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=glb_path)
        new_objs = [o for o in bpy.data.objects if o not in before]
        for o in new_objs:
            if o.type == "MESH":
                o.data.polygons.foreach_set("use_smooth", [True] * len(o.data.polygons))
                if len(o.data.materials) == 0:
                    m = bpy.data.materials.new(f"Fallback_{slot}")
                    m.use_nodes = True
                    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = fallback_colors.get(slot, (0.8, 0.8, 0.8, 1.0))
                    o.data.materials.append(m)
            imported_objs.append(o)

    # Frame camera consistently to canonical bare head bbox
    all_pts = []
    for o in imported_objs:
        if o.type == "MESH":
            mw = o.matrix_world
            for v in o.data.vertices:
                p = mw @ v.co
                all_pts.append((p.x, p.y, p.z))
    if all_pts:
        xs = [p[0] for p in all_pts]; ys = [p[1] for p in all_pts]; zs = [p[2] for p in all_pts]
        center = (0.5*(min(xs)+max(xs)), 0.5*(min(ys)+max(ys)), 0.5*(min(zs)+max(zs)))
        max_ext = max(max(xs)-min(xs), max(ys)-min(ys), max(zs)-min(zs), 1e-3)
        radius = max_ext * 1.95
    else:
        center = (0.0, 0.0, 0.0)
        radius = 3.6

    for vid, az, el in views:
        set_cam_az_el(az, el, center, radius)
        sc.render.filepath = str(out_dir / f"{vid}.png")
        bpy.ops.render.render(write_still=True)

    for o in imported_objs:
        me = o.data if o.type == "MESH" else None
        bpy.data.objects.remove(o, do_unlink=True)
        if me is not None:
            bpy.data.meshes.remove(me)
    bpy.ops.outliner.orphans_purge(do_recursive=True)
'''


def _build_sanity_sheet(families: List[Dict], surfaces_dir: Path, renders_dir: Path, out_path: Path) -> None:
    sample = families[:8]
    tile_w, tile_h = 256, 256
    sheet = Image.new("RGB", (tile_w * 4 + 16, max(1, len(sample)) * (tile_h + 26) + 16), (245, 246, 248))
    draw = ImageDraw.Draw(sheet)
    palette = {
        0: (215, 165, 140),
        1: (40, 110, 235),
        2: (20, 185, 210),
        3: (215, 140, 25),
        4: (210, 50, 50),
    }

    def _proj_pc(pts_list, slots_list, x_idx, y_idx, flip_y=True) -> Image.Image:
        img = Image.new("RGB", (tile_w, tile_h), (25, 28, 34))
        px = img.load()
        for sid, p in zip(slots_list, pts_list):
            col = palette.get(int(sid), (200, 200, 200))
            sub = p[::4]
            for pt in sub:
                u = int((float(pt[x_idx]) * 0.45 + 0.5) * (tile_w - 1))
                v_raw = float(pt[y_idx]) * 0.45 + 0.5
                v = int(((1.0 - v_raw) if flip_y else v_raw) * (tile_h - 1))
                if 0 <= u < tile_w and 0 <= v < tile_h:
                    px[u, v] = col
        return img

    for row, fam in enumerate(sample):
        y0 = 8 + row * (tile_h + 26)
        v0_p = renders_dir / fam["key"] / "v00_front.png"
        v3_p = renders_dir / fam["key"] / "v03_fl38.png"
        if v0_p.exists():
            sheet.paste(Image.open(v0_p).convert("RGB").resize((tile_w, tile_h)), (8, y0 + 22))
        if v3_p.exists():
            sheet.paste(Image.open(v3_p).convert("RGB").resize((tile_w, tile_h)), (8 + tile_w, y0 + 22))

        sd = np.load(surfaces_dir / f"{fam['key']}.npz", allow_pickle=False)
        sids = sd["slot_ids"]
        pts = sd["points"].astype(np.float32)
        # Front in glTF Y-up: X right (+X left), Y up (+Y up)
        front_pc = _proj_pc(pts, sids, 0, 1, flip_y=True)
        # Side in glTF Y-up: +Z front (horizontal), +Y up (vertical)
        side_pc = _proj_pc(pts, sids, 2, 1, flip_y=True)
        sheet.paste(front_pc, (8 + 2 * tile_w, y0 + 22))
        sheet.paste(side_pc, (8 + 3 * tile_w, y0 + 22))

        draw.rectangle([8, y0, 8 + 4 * tile_w, y0 + 20], fill=(35, 42, 52))
        draw.text(
            (14, y0 + 3),
            f"{fam['key']} | {fam['eye_style']} | slots={list(map(int, sids))} | (+X left, +Y up, +Z front)",
            fill=(240, 244, 248),
        )
    sheet.save(out_path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--curated_json", type=Path, default=OUT_ROOT / "curated_families.json")
    ap.add_argument("--num_pc", type=int, default=20480)
    ap.add_argument("--val_ratio", type=float, default=0.15)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--skip_renders", action="store_true")
    args = ap.parse_args()

    curated = json.loads(args.curated_json.read_text(encoding="utf-8"))
    families: List[Dict] = curated["families"]
    if not families:
        raise ValueError("curated_families.json contains 0 families!")

    # Leakage sanity check against split_snapshot
    snap_txt = SPLIT_SNAPSHOT.read_text(encoding="utf-8").lower()
    for fam in families:
        uid8 = fam["uid"][:8].lower()
        if fam["uid"].lower() in snap_txt or (len(uid8) == 8 and uid8 in snap_txt):
            raise RuntimeError(f"LEAKAGE DETECTED: {fam['key']} appears in {SPLIT_SNAPSHOT}!")

    surfaces_dir = OUT_ROOT / "surfaces"
    renders_dir = OUT_ROOT / "renders"
    surfaces_dir.mkdir(parents=True, exist_ok=True)
    renders_dir.mkdir(parents=True, exist_ok=True)

    # 1. Sample shared-surface glTF Y-up point clouds into [-1, 1]^3
    family_meta_enriched: List[Dict] = []
    for idx, fam in enumerate(families, 1):
        ext_dir = Path(fam["out_dir"])
        slot_ids: List[int] = []
        meshes_gltf: List[trimesh.Trimesh] = []
        for s in fam["slots"]:
            glb_p = ext_dir / f"part_{s:02d}.glb"
            if glb_p.exists():
                slot_ids.append(int(s))
                meshes_gltf.append(_load_trimesh_merged(glb_p))

        if 0 not in slot_ids or 1 not in slot_ids or 2 not in slot_ids:
            raise RuntimeError(f"Missing required slot in {fam['key']}: slots={slot_ids}")

        all_v = np.concatenate([m.vertices for m in meshes_gltf], axis=0)
        lo, hi = all_v.min(axis=0), all_v.max(axis=0)
        center_vec = ((lo + hi) * 0.5).astype(np.float32)
        scale_val = float(max(float((hi - lo).max()) * 0.5 * 1.05, 1e-6))

        # Estimate realistic metric head scaling factor (~0.23 m head height) for evaluator metadata
        skin_m = meshes_gltf[slot_ids.index(0)]
        skin_y_ext = float(skin_m.vertices[:, 1].max() - skin_m.vertices[:, 1].min())
        metric_scale = float(0.23 / max(skin_y_ext, 1e-4)) * scale_val

        # Verify glTF Y-up coordinate frame: Eye_L > Eye_R in +X, eyes forward (+Z) vs skin bbox center
        eye_l_raw = meshes_gltf[slot_ids.index(1)].vertices
        eye_r_raw = meshes_gltf[slot_ids.index(2)].vertices
        eye_l_v = (eye_l_raw - center_vec[None, :]) / scale_val
        eye_r_v = (eye_r_raw - center_vec[None, :]) / scale_val
        skin_v_norm = (skin_m.vertices - center_vec[None, :]) / scale_val
        skin_z_mid = 0.5 * (float(skin_v_norm[:, 2].min()) + float(skin_v_norm[:, 2].max()))
        assert float(eye_l_raw[:, 0].mean()) > 0.0 and float(eye_l_v[:, 0].mean()) > float(eye_r_v[:, 0].mean()) + 0.05, (
            f"{fam['key']}: Eye_L not left (+X) in glTF Y-up! raw=({eye_l_raw[:,0].mean():.3f},{eye_r_raw[:,0].mean():.3f})"
        )
        assert float(eye_r_raw[:, 0].mean()) < 0.0, f"{fam['key']}: Eye_R raw X >= 0 in glTF Y-up!"
        assert float(eye_l_v[:, 2].mean()) > skin_z_mid - 0.10, f"{fam['key']}: eyes not +Z front!"

        pts_out = []
        nrm_out = []
        for m in meshes_gltf:
            m_norm = m.copy()
            m_norm.vertices = (m_norm.vertices - center_vec[None, :]) / scale_val
            pts, f_idx = m_norm.sample(args.num_pc, return_index=True)
            nrms = m_norm.face_normals[f_idx]
            pts_out.append(pts.astype(np.float16))
            nrm_out.append(nrms.astype(np.float16))

        npz_p = surfaces_dir / f"{fam['key']}.npz"
        np.savez_compressed(
            npz_p,
            slot_ids=np.asarray(slot_ids, dtype=np.int64),
            points=np.stack(pts_out, axis=0),
            normals=np.stack(nrm_out, axis=0),
            center_m=np.zeros(3, dtype=np.float32),
            scale_m=np.asarray(metric_scale, dtype=np.float32),
        )
        family_meta_enriched.append({
            **fam,
            "surface_rel": f"surfaces/{fam['key']}.npz",
            "metric_scale_m": round(metric_scale, 6),
            "D_m": 0.23,
        })
        if idx % 20 == 0 or idx == len(families):
            print(f"[surfaces] {idx}/{len(families)} sampled", flush=True)

    # 2. Render 6 clean white-background conditioning views in Blender EEVEE
    if not args.skip_renders:
        tmp = Path(tempfile.mkdtemp(prefix="pc_render6_"))
        worker_py = tmp / "render_6view.py"
        worker_py.write_text(BLENDER_6VIEW_RENDER, encoding="utf-8")
        views_json = tmp / "views.json"
        views_json.write_text(json.dumps(VIEWS), encoding="utf-8")

        render_jobs = []
        for fam in family_meta_enriched:
            ext_dir = Path(fam["out_dir"])
            part_glbs = {str(s): str(ext_dir / f"part_{s:02d}.glb") for s in fam["slots"]}
            render_jobs.append({
                "key": fam["key"],
                "part_glbs": part_glbs,
                "render_dir": str(renders_dir / fam["key"]),
            })
        for s in range(0, len(render_jobs), 15):
            cfg_p = tmp / f"jobs_{s}.json"
            cfg_p.write_text(json.dumps(render_jobs[s : s + 15]), encoding="utf-8")
            subprocess.run(
                [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(worker_py), "--", str(views_json), str(cfg_p)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print(f"[renders] {min(s + 15, len(render_jobs))}/{len(render_jobs)} heads rendered (x6 views)", flush=True)

    # 3. Stratified family-level split
    train_fams, val_fams = _stratified_family_split(family_meta_enriched, val_ratio=args.val_ratio, seed=args.seed)
    train_keys: Set[str] = {f["key"] for f in train_fams}
    val_keys: Set[str] = {f["key"] for f in val_fams}
    assert train_keys.isdisjoint(val_keys), "Train/val family overlap detected!"

    def _expand_views(fams: List[Dict], split_name: str) -> List[Dict]:
        rows = []
        for fam in fams:
            for vid, az, el in VIEWS:
                img_p = renders_dir / fam["key"] / f"{vid}.png"
                if not img_p.exists():
                    raise FileNotFoundError(f"Missing render {img_p}")
                rows.append({
                    "valid": True,
                    "split": split_name,
                    "family_id": fam["key"],
                    "uid": fam["uid"],
                    "source": fam["source"],
                    "source_sha256": fam["source_sha256"],
                    "license": fam["license"],
                    "eye_style": fam["eye_style"],
                    "slot_ids": fam["slots"],
                    "num_parts": len(fam["slots"]),
                    "view_id": vid,
                    "yaw_deg": az,
                    "elev_deg": el,
                    "D_m": fam["D_m"],
                    "surface_path": fam["surface_rel"],
                    "image_path": f"renders/{fam['key']}/{vid}.png",
                })
        return rows

    train_rows = _expand_views(train_fams, "train")
    val_rows = _expand_views(val_fams, "val")
    (OUT_ROOT / "train_configs.json").write_text(json.dumps(train_rows, indent=2), encoding="utf-8")
    (OUT_ROOT / "val_configs.json").write_text(json.dumps(val_rows, indent=2), encoding="utf-8")

    def _stats(fams: List[Dict]) -> Dict:
        return {
            "unique_families": len(fams),
            "render_view_rows": len(fams) * len(VIEWS),
            "slot_completeness": dict(sorted(Counter(f"{f['slot_count']}-slot" for f in fams).items())),
            "eye_style": dict(sorted(Counter(f["eye_style"] for f in fams).items())),
            "sources": dict(sorted(Counter(f["source"] for f in fams).items())),
        }

    summary = {
        "schema": "craw.dataset_summary.v1",
        "shuffle_parts": False,
        "views_per_family": len(VIEWS),
        "num_pc_per_part": args.num_pc,
        "zero_leakage_verified_against": str(SPLIT_SNAPSHOT),
        "train": _stats(train_fams),
        "val": _stats(val_fams),
        "total_unique_families": len(family_meta_enriched),
        "total_render_view_rows": len(train_rows) + len(val_rows),
    }
    (OUT_ROOT / "dataset_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    sanity_path = OUT_ROOT / "dataset_sanity_sheet.png"
    _build_sanity_sheet(family_meta_enriched, surfaces_dir, renders_dir, sanity_path)
    print("\n=== DATASET BUILD COMPLETE ===")
    print(json.dumps(summary, indent=2))
    print(f"Sanity sheet: {sanity_path}")


if __name__ == "__main__":
    main()
