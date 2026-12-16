"""Build ICT-FaceKit Light (MIT) canonical quad head dataset + Blender multi-view renders + DINOv2 tokens."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.contracts import (  # noqa: E402
    ARCHETYPE_TO_ID,
    CANONICAL_YAWS_DEG,
    EXPR_CHANNELS,
    PART_LABELS,
    fit_canonical_box,
    ict_to_blender,
)
from total_head.geometry import (  # noqa: E402
    compute_vertex_normals,
    encode_dinov2_images,
    extract_ict_landmarks,
    faces_to_padded_quads,
    ict_material_to_part,
    load_dinov2,
    load_obj_mesh,
    padded_quads_to_tris,
)

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
ICT_DIR = ROOT / "data/raw/ict-facekit/FaceXModel"
OUT_DIR = ROOT / "data/ict"

# Map TotalHead 10 standard channels to ICT-FaceKit 53 ARKit expressions
ICT_EXPR_MAP: Dict[str, List[Tuple[str, float]]] = {
    "blink_l": [("eyeBlink_L", 1.0)],
    "blink_r": [("eyeBlink_R", 1.0)],
    "jaw_open": [("jawOpen", 1.0)],
    "smile_l": [("mouthSmile_L", 1.0)],
    "smile_r": [("mouthSmile_R", 1.0)],
    "brow_up": [("browInnerUp_L", 0.5), ("browInnerUp_R", 0.5), ("browOuterUp_L", 0.5), ("browOuterUp_R", 0.5)],
    "look_left": [("eyeLookOut_L", 1.0), ("eyeLookIn_R", 1.0)],
    "look_right": [("eyeLookIn_L", 1.0), ("eyeLookOut_R", 1.0)],
    "look_up": [("eyeLookUp_L", 1.0), ("eyeLookUp_R", 1.0)],
    "look_down": [("eyeLookDown_L", 1.0), ("eyeLookDown_R", 1.0)],
}


def load_obj_verts_fast(path: Path) -> np.ndarray:
    verts = []
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                verts.append((float(p[1]), float(p[2]), float(p[3])))
    return np.asarray(verts, dtype=np.float32)


def build_basis(basis_path: Path) -> Dict[str, np.ndarray]:
    if basis_path.exists():
        return dict(np.load(basis_path, allow_pickle=False))

    print("Building ICT-FaceKit Light basis from OBJ files...")
    neutral_raw, raw_faces, face_mats, uv = load_obj_mesh(ICT_DIR / "generic_neutral_mesh.obj")
    neutral_b = ict_to_blender(neutral_raw)
    faces = faces_to_padded_quads(raw_faces)
    tris = padded_quads_to_tris(faces)
    face_parts = np.asarray([ict_material_to_part(m) for m in face_mats], dtype=np.uint8)

    # Assign each vertex its dominant part ID (priority: eye > lash > oral > other > skin)
    vert_parts = np.zeros(len(neutral_b), dtype=np.uint8)
    priority = {0: 0, 5: 1, 4: 2, 3: 3, 1: 4, 2: 4}
    for fi, f in enumerate(faces):
        p = int(face_parts[fi])
        for vi in f:
            if vi >= 0 and priority[p] > priority[int(vert_parts[vi])]:
                vert_parts[vi] = p

    vi_meta = json.loads((ICT_DIR / "vertex_indices.json").read_text(encoding="utf-8"))
    lm68 = np.asarray(vi_meta["idx_to_landmark_verts"], dtype=np.int32)

    id_deltas = []
    for i in range(100):
        v_id = ict_to_blender(load_obj_verts_fast(ICT_DIR / f"identity{i:03d}.obj"))
        id_deltas.append(v_id - neutral_b)
    id_basis = np.stack(id_deltas, axis=0).astype(np.float32)  # (100, V, 3)

    expr_deltas = np.zeros((len(EXPR_CHANNELS), len(neutral_b), 3), dtype=np.float32)
    expr_cache: Dict[str, np.ndarray] = {}
    for ch_idx, ch_name in enumerate(EXPR_CHANNELS):
        for expr_name, w in ICT_EXPR_MAP[ch_name]:
            if expr_name not in expr_cache:
                expr_cache[expr_name] = ict_to_blender(load_obj_verts_fast(ICT_DIR / f"{expr_name}.obj")) - neutral_b
            expr_deltas[ch_idx] += float(w) * expr_cache[expr_name]

    # Store original material names on faces? Keep 6 parts in basis, plus flag iris/sclera/other in render
    basis_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        basis_path,
        neutral=neutral_b.astype(np.float32),
        faces=faces,
        tris=tris,
        uv=uv.astype(np.float32),
        face_parts=face_parts,
        face_is_iris=np.asarray(["iris" in m.lower() for m in face_mats], dtype=bool),
        vert_parts=vert_parts,
        lm68=lm68,
        id_basis=id_basis.astype(np.float16),
        expr_deltas=expr_deltas.astype(np.float16),
    )
    print(f"Saved {basis_path} (V={len(neutral_b)}, F={len(faces)}, id_basis={id_basis.shape})")
    return dict(np.load(basis_path, allow_pickle=False))


def blender_render_batch(jobs_json: Path) -> None:
    script = f"""
import bpy, json, math
import numpy as np
from mathutils import Vector

jobs = json.loads(open({str(jobs_json)!r}, "r").read())
basis = np.load(jobs["basis_path"])
neutral = basis["neutral"].astype(np.float32)
faces = basis["faces"]
face_parts = basis["face_parts"]
face_is_iris = basis["face_is_iris"]
id_basis = basis["id_basis"].astype(np.float32)

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 16
sc.render.resolution_x = jobs["res"]
sc.render.resolution_y = jobs["res"]
sc.render.image_settings.file_format = "PNG"

# World lighting
w = bpy.data.worlds.new("W")
sc.world = w
w.use_nodes = True
bg = w.node_tree.nodes.get("Background")
bg.inputs["Color"].default_value = (0.16, 0.18, 0.22, 1.0)
bg.inputs["Strength"].default_value = 0.9

# Key + Fill + Rim lights
def add_light(name, ltype, loc, energy, size=1.5):
    ld = bpy.data.lights.new(name, ltype)
    ld.energy = energy
    if hasattr(ld, "size"):
        ld.size = size
    lo = bpy.data.objects.new(name, ld)
    sc.collection.objects.link(lo)
    lo.location = loc
    d = (Vector((0,0,0)) - lo.location).normalized()
    lo.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return lo

key_l = add_light("Key", "AREA", (-1.8, -2.5, 1.8), 160.0, 2.0)
fill_l = add_light("Fill", "AREA", (2.0, -2.0, 0.5), 75.0, 2.5)
rim_l = add_light("Rim", "AREA", (0.2, 2.2, 1.6), 90.0, 2.0)

cam_d = bpy.data.cameras.new("Cam")
cam_d.lens = 55.0
cam_o = bpy.data.objects.new("Cam", cam_d)
sc.collection.objects.link(cam_o)
sc.camera = cam_o

# Build base mesh once (excluding M_EyeBlend/M_EyeOcclusion overlay faces so eyeballs are crisp!)
keep_mask = face_parts != 5
kept_faces = faces[keep_mask]
kept_parts = face_parts[keep_mask]
kept_iris = face_is_iris[keep_mask]

me = bpy.data.meshes.new("ICTHead")
poly_list = [[int(x) for x in f if x >= 0] for f in kept_faces]
me.from_pydata(neutral.tolist(), [], poly_list)
me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))

# Materials: 0=skin, 1=sclera, 2=iris, 3=lash, 4=oral
mat_names = ["skin", "sclera", "iris", "lash", "oral"]
mats = {{}}
for i, pn in enumerate(mat_names):
    m = bpy.data.materials.new(pn)
    m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.08 if pn in ("sclera", "iris") else 0.55
    me.materials.append(m)
    mats[pn] = bsdf

for pi, p in enumerate(me.polygons):
    fp = int(kept_parts[pi])
    if fp in (1, 2):
        p.material_index = 2 if kept_iris[pi] else 1
    elif fp == 3:
        p.material_index = 3
    elif fp == 4:
        p.material_index = 4
    else:
        p.material_index = 0

obj = bpy.data.objects.new("ICTHead", me)
sc.collection.objects.link(obj)

yaws = jobs["yaws"]
for item in jobs["items"]:
    w_id = np.asarray(item["id_weights"], dtype=np.float32)
    v = neutral + np.tensordot(w_id, id_basis, axes=(0, 0))
    c = np.asarray(item["box_center"], dtype=np.float32)
    s = float(item["box_scale"])
    v_canon = (v - c[None, :]) / s
    me.vertices.foreach_set("co", v_canon.reshape(-1).tolist())
    me.update()

    sc_col = item["skin_color"]
    iris_col = item["iris_color"]
    mats["skin"].inputs["Base Color"].default_value = (*sc_col, 1.0)
    mats["sclera"].inputs["Base Color"].default_value = (0.95, 0.95, 0.96, 1.0)
    mats["iris"].inputs["Base Color"].default_value = (*iris_col, 1.0)
    mats["lash"].inputs["Base Color"].default_value = (0.04, 0.03, 0.03, 1.0)
    mats["oral"].inputs["Base Color"].default_value = (0.45, 0.18, 0.18, 1.0)

    dist = 3.2
    for vi, yaw in enumerate(yaws):
        rad = math.radians(yaw)
        cam_o.location = (dist * math.sin(rad), -dist * math.cos(rad), 0.05)
        d = (Vector((0, 0, 0)) - cam_o.location).normalized()
        cam_o.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = item["render_paths"][vi]
        bpy.ops.render.render(write_still=True)
"""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(script)
        py_path = Path(f.name)
    try:
        subprocess.run(
            [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(py_path)],
            check=True,
        )
    finally:
        py_path.unlink(missing_ok=True)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--count", type=int, default=240)
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--res", type=int, default=256)
    p.add_argument("--sanity", action="store_true", help="Render first 4 samples and save sanity_sheet.png")
    p.add_argument("--skip-tokens", action="store_true")
    args = p.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    basis_path = OUT_DIR / "ict_basis.npz"
    basis = build_basis(basis_path)
    neutral = basis["neutral"].astype(np.float32)
    id_basis = basis["id_basis"].astype(np.float32)
    lm68 = basis["lm68"].tolist()

    rng = np.random.default_rng(args.seed)
    n_total = args.count
    yaws = [0.0, -35.0, 35.0]
    render_jobs = []
    manifest = {"schema": 1, "source": "ICT-FaceKit-Light", "license": "MIT", "yaws": yaws, "samples": []}

    samples_dir = OUT_DIR / "samples"
    renders_dir = OUT_DIR / "renders"
    samples_dir.mkdir(exist_ok=True)
    renders_dir.mkdir(exist_ok=True)

    for idx in range(n_total):
        cid = f"ict_{idx:04d}"
        if idx < int(n_total * 0.833):
            split = "train"
        elif idx < int(n_total * 0.916):
            split = "val"
        else:
            split = "test"

        # Sample plausible PCA coefficients (first 40 modes stronger, slight stylization tail)
        sigma = np.linspace(1.15, 0.55, 100, dtype=np.float32)
        id_w = np.clip(rng.normal(0.0, sigma), -2.4, 2.4).astype(np.float32)
        verts_world = neutral + np.tensordot(id_w, id_basis, axes=(0, 0))
        box = fit_canonical_box(verts_world, margin=1.06)
        verts_canon = box.to_canonical(verts_world)
        landmarks = extract_ict_landmarks(verts_canon, lm68)

        # Skin tone & iris palette
        tone = rng.uniform(0.0, 1.0)
        skin_col = [
            float(np.clip(0.32 + 0.56 * tone + rng.normal(0, 0.03), 0.18, 0.94)),
            float(np.clip(0.22 + 0.48 * tone + rng.normal(0, 0.03), 0.12, 0.85)),
            float(np.clip(0.16 + 0.42 * tone + rng.normal(0, 0.03), 0.09, 0.80)),
        ]
        iris_choices = [
            [0.18, 0.28, 0.55],
            [0.24, 0.42, 0.25],
            [0.32, 0.19, 0.12],
            [0.35, 0.36, 0.40],
            [0.50, 0.34, 0.16],
        ]
        iris_col = iris_choices[int(rng.integers(len(iris_choices)))]

        npz_path = samples_dir / f"{cid}.npz"
        np.savez_compressed(
            npz_path,
            id_weights=id_w,
            box_center=box.center,
            box_scale=np.float32(box.scale),
            landmarks=landmarks,
            archetype_id=np.int64(ARCHETYPE_TO_ID["stylized_globe"]),
        )

        r_paths = [str((renders_dir / f"{cid}_v{vi}.png").resolve()) for vi in range(len(yaws))]
        need_render = any(not Path(rp).exists() for rp in r_paths)
        if need_render:
            render_jobs.append(
                {
                    "id": cid,
                    "id_weights": id_w.tolist(),
                    "box_center": box.center.tolist(),
                    "box_scale": float(box.scale),
                    "skin_color": skin_col,
                    "iris_color": iris_col,
                    "render_paths": r_paths,
                }
            )

        manifest["samples"].append(
            {
                "id": cid,
                "split": split,
                "archetype": "stylized_globe",
                "npz": str(npz_path.relative_to(ROOT)),
                "renders": [str(Path(rp).relative_to(ROOT)) for rp in r_paths],
            }
        )

    if render_jobs:
        print(f"Rendering {len(render_jobs)} ICT identities x {len(yaws)} views in Blender...")
        batch_sz = 40
        for b0 in range(0, len(render_jobs), batch_sz):
            job_payload = {
                "basis_path": str(basis_path.resolve()),
                "res": args.res,
                "yaws": yaws,
                "items": render_jobs[b0 : b0 + batch_sz],
            }
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as jf:
                json.dump(job_payload, jf)
                jpath = Path(jf.name)
            try:
                blender_render_batch(jpath)
            finally:
                jpath.unlink(missing_ok=True)

    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if args.sanity:
        from PIL import Image, ImageDraw

        n_show = min(4, len(manifest["samples"]))
        tile = args.res
        sheet = Image.new("RGB", (tile * len(yaws), tile * n_show), (20, 22, 26))
        draw = ImageDraw.Draw(sheet)
        for ri in range(n_show):
            s = manifest["samples"][ri]
            for ci, rp in enumerate(s["renders"]):
                im = Image.open(ROOT / rp).convert("RGB")
                sheet.paste(im, (ci * tile, ri * tile))
                if ci == 0:
                    draw.text((10, ri * tile + 10), s["id"], fill=(255, 255, 255))
        sheet_path = OUT_DIR / "sanity_sheet.png"
        sheet.save(sheet_path)
        print("Saved sanity sheet:", sheet_path)

    if not args.skip_tokens:
        tok_dir = OUT_DIR / "tokens"
        tok_dir.mkdir(exist_ok=True)
        pending = [s for s in manifest["samples"] if not (tok_dir / f"{s['id']}.npz").exists()]
        if pending:
            print(f"Encoding {len(pending)} ICT samples with DINOv2 ViT-L/14...")
            net = load_dinov2("cuda")
            img_paths = [ROOT / rp for s in pending for rp in s["renders"]]
            patches, cls_tok = encode_dinov2_images(net, img_paths, batch_size=32)
            k = len(yaws)
            for si, s in enumerate(pending):
                np.savez_compressed(
                    tok_dir / f"{s['id']}.npz",
                    patches=patches[si * k : (si + 1) * k],
                    cls=cls_tok[si * k : (si + 1) * k],
                    yaws=np.asarray(yaws, dtype=np.float32),
                )
            del net


if __name__ == "__main__":
    main()
