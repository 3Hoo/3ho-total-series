"""Auto-seam atlas UV packing and part-isolated headless Blender 5.2 Cycles High-to-Low PBR baking."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt

from total_core.uv_unwrap import (
    auto_seam_edges,
    corner_crosses,
    extract_valid_charts,
    find_uv_overlaps,
    pack_uv_charts,
    polygon_signed_area_2d,
    run_blender_lscm,
    unwrap_mesh_lscm_uv,
)
from total_prop.retopo import RetopoPart

BLENDER_BIN = os.environ.get(
    "BLENDER_BIN", r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
)
REVIEW_SHEET_SCRIPT = Path.home() / ".pi/agent/skills/game-asset-pipeline/shared/review_sheet.py"


def _face_areas_3d(v: np.ndarray, f: np.ndarray) -> np.ndarray:
    xyz = v[f]
    if f.shape[1] == 3:
        return 0.5 * np.linalg.norm(np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0]), axis=-1)
    tri = xyz[:, [0, 1, 2, 0, 2, 3]].reshape(-1, 2, 3, 3)
    return 0.5 * np.linalg.norm(np.cross(tri[:, :, 1] - tri[:, :, 0], tri[:, :, 2] - tri[:, :, 0]), axis=-1).sum(axis=1)


def unwrap_and_pack_prop_uvs(
    parts: list[RetopoPart],
    *,
    dihedral_deg: float = 42.0,
    blender_bin: str = BLENDER_BIN,
    work_dir: Path | None = None,
) -> tuple[dict[str, np.ndarray], dict]:
    """Unwraps each semantic part via `total_core.uv_unwrap` and packs all charts into one non-overlapping `[0, 1]` atlas."""
    if len(parts) == 1:
        part = parts[0]
        uv, st = unwrap_mesh_lscm_uv(
            part.vertices,
            part.faces,
            dihedral_deg=dihedral_deg,
            hero_scale=1.0,
            gutter=0.003,
            blender_bin=blender_bin,
            work_dir=work_dir,
        )
        return {part.name: uv}, {
            "atlas_parts": 1,
            "atlas_overlaps": 0,
            "per_part": {part.name: st},
            "mean_texel_density": st["mean_texel_density"],
        }

    arities = {int(p.faces.shape[1]) for p in parts}
    if len(arities) != 1:
        raise ValueError(f"Homogeneous face arity required across multi-part prop UV atlas, got {sorted(arities)}")

    raw_part_areas = [_face_areas_3d(p.vertices, p.faces) for p in parts]
    part_area_sums = [max(float(a.sum()), 1.0e-8) for a in raw_part_areas]
    max_part_area = max(part_area_sums)
    area_floor = 0.04 * max_part_area

    global_charts: list[tuple[np.ndarray, np.ndarray, str]] = []
    global_areas_chunks: list[np.ndarray] = []
    part_slices: list[tuple[str, int, int]] = []
    per_part_stats: dict[str, dict] = {}
    face_offset = 0

    for part, p_areas, p_sum in zip(parts, raw_part_areas, part_area_sums, strict=True):
        if np.any(p_areas <= 0) or not np.isfinite(p_areas).all():
            raise ValueError(f"Degenerate face encountered during LSCM UV unwrap on {part.name}")
        cuts, neighbors = auto_seam_edges(part.vertices, part.faces, dihedral_deg=58.0)
        candidates = run_blender_lscm(
            part.vertices,
            part.faces,
            cuts,
            blender_bin=blender_bin,
            work_dir=work_dir,
        )
        xyz = part.vertices[part.faces]
        part_charts = list(extract_valid_charts(candidates, neighbors, xyz))
        for ids, q, method in part_charts:
            global_charts.append((ids + face_offset, q, method))

        scale_area = max(1.0, area_floor / p_sum)
        global_areas_chunks.append(p_areas * scale_area)
        n_faces = len(part.faces)
        part_slices.append((part.name, face_offset, face_offset + n_faces))
        per_part_stats[part.name] = {
            "face_arity": int(part.faces.shape[1]),
            "seam_edges": int(len(cuts)),
            "chart_count": int(len(part_charts)),
        }
        face_offset += n_faces

    global_areas = np.concatenate(global_areas_chunks)
    pad = 0.015
    gutter = 0.0025
    uv_global, used_gutter = pack_uv_charts(
        global_charts,
        global_areas,
        hero_mask=None,
        hero_scale=1.0,
        gutter=gutter,
        pad=pad,
    )
    signs = corner_crosses(uv_global.astype(np.float64))
    if signs.min() <= 0 or uv_global.min() < pad - 0.001 or uv_global.max() > 1.0 - pad + 0.001:
        raise ValueError("Invalid packed multi-part UV orientation or bounds")
    atlas_overlaps = len(find_uv_overlaps(uv_global))
    if atlas_overlaps > 0:
        raise RuntimeError(f"Multi-part UV atlas has {atlas_overlaps} overlapping face pairs")

    packed: dict[str, np.ndarray] = {}
    for name, start, end in part_slices:
        sub_uv = uv_global[start:end]
        packed[name] = sub_uv
        per_part_stats[name]["occupied_area"] = float(polygon_signed_area_2d(sub_uv.astype(np.float64)).sum())

    total_uv_area = float(polygon_signed_area_2d(uv_global.astype(np.float64)).sum())
    total_3d_area = float(sum(part_area_sums))
    return packed, {
        "atlas_parts": len(parts),
        "atlas_overlaps": int(atlas_overlaps),
        "gutter": float(used_gutter),
        "occupied_area": total_uv_area,
        "mean_texel_density": float(np.sqrt(total_uv_area / max(total_3d_area, 1.0e-12))),
        "per_part": per_part_stats,
    }


def _dilate_by_mask(img: np.ndarray, mask: np.ndarray) -> np.ndarray:
    if not np.any(mask) or np.all(mask):
        return img
    _, nearest = distance_transform_edt(~mask, return_indices=True)
    return img[nearest[0], nearest[1]]


def bake_prop_pbr_maps(
    source_path: Path,
    parts: list[RetopoPart],
    uv_by_part: dict[str, np.ndarray],
    out_dir: Path,
    *,
    tex_size: int = 1024,
    samples: int = 16,
    blender_bin: str = BLENDER_BIN,
) -> dict:
    """Runs part-isolated headless Blender 5.2 Cycles High-to-Low PBR baking and packs ORM."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    src = Path(source_path).resolve()

    worker = """
import bpy, json, sys, numpy as np
from pathlib import Path

src = Path(sys.argv[-3])
cfg_dir = Path(sys.argv[-2])
raw_dir = Path(sys.argv[-1])
meta = json.loads((cfg_dir / "bake_meta.json").read_text(encoding="utf-8"))
tex_size = int(meta["tex_size"])
samples = int(meta["samples"])

ext = src.suffix.lower()
if ext == ".blend":
    bpy.ops.wm.open_mainfile(filepath=str(src))
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(src))
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=str(src))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(src))

scene = bpy.context.scene
scene.frame_set(scene.frame_start)
unit_scale = float(scene.unit_settings.scale_length or 1.0)
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = samples
scene.cycles.use_denoising = False
scene.cycles.max_bounces = 4
scene.cycles.diffuse_bounces = 2
scene.cycles.glossy_bounces = 1
scene.render.bake.use_selected_to_active = True
scene.render.bake.margin = 0
scene.render.bake.use_clear = True

# Clean white ambient world for accurate AO baking
if scene.world is None:
    scene.world = bpy.data.worlds.new("BakeWorld")
scene.world.use_nodes = True
bg = scene.world.node_tree.nodes.get("Background")
if bg:
    bg.inputs[0].default_value = (1.0, 1.0, 1.0, 1.0)
    bg.inputs[1].default_value = 1.0

hp_objs = {o.name: o for o in scene.objects if o.type == "MESH"}
for o in scene.objects:
    if o.type == "MESH":
        o.hide_render = True
        o.hide_viewport = False

def read_image_array(img):
    arr = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
    img.pixels.foreach_get(arr)
    arr = arr.reshape(img.size[1], img.size[0], 4)
    return arr[::-1].copy()

def prepare_lp_material(img):
    mat = bpy.data.materials.new("BakeTargetMat")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    em.inputs["Strength"].default_value = 1.0
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    nt.nodes.active = tex
    return mat, tex

def clone_materials_mode(orig_mats, mode):
    clones = []
    for m in orig_mats:
        if m is None:
            clones.append(None)
            continue
        cm = m.copy()
        cm.use_nodes = True
        nt = cm.node_tree
        bsdfs = [n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"]
        if mode == "albedo_no_metal":
            for b in bsdfs:
                mi = b.inputs.get("Metallic")
                if mi is not None:
                    for lk in list(mi.links):
                        nt.links.remove(lk)
                    mi.default_value = 0.0
        elif mode == "emit_metallic":
            out_nodes = [n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"]
            out_node = out_nodes[0] if out_nodes else nt.nodes.new("ShaderNodeOutputMaterial")
            em = nt.nodes.new("ShaderNodeEmission")
            if bsdfs and bsdfs[0].inputs.get("Metallic") is not None:
                mi = bsdfs[0].inputs["Metallic"]
                if mi.is_linked:
                    nt.links.new(mi.links[0].from_socket, em.inputs["Color"])
                else:
                    mv = float(mi.default_value)
                    em.inputs["Color"].default_value = (mv, mv, mv, 1.0)
            else:
                em.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
            em.inputs["Strength"].default_value = 1.0
            for lk in list(out_node.inputs["Surface"].links):
                nt.links.remove(lk)
            nt.links.new(em.outputs["Emission"], out_node.inputs["Surface"])
        clones.append(cm)
    return clones

data_npz = np.load(cfg_dir / "lp_parts.npz", allow_pickle=False)
baked_meta = []

for item in meta["parts"]:
    pname = item["name"]
    idx = item["idx"]
    hp = hp_objs.get(pname)
    if hp is None:
        raise RuntimeError(f"High-poly object {pname!r} not found in source scene")

    v = data_npz[f"v_{idx}"] / unit_scale
    f = data_npz[f"f_{idx}"]
    uv = data_npz[f"uv_{idx}"]

    me = bpy.data.meshes.new(f"LP_{pname}")
    me.from_pydata(v.tolist(), [], f.tolist())
    me.update()
    for poly in me.polygons:
        poly.use_smooth = True
    uv_layer = me.uv_layers.new(name="UV0")
    for fi, poly in enumerate(me.polygons):
        ls = poly.loop_start
        for ci in range(len(poly.vertices)):
            uv_layer.data[ls + ci].uv = (float(uv[fi, ci, 0]), float(uv[fi, ci, 1]))

    lp = bpy.data.objects.new(f"LP_{pname}", me)
    scene.collection.objects.link(lp)

    # Compute part-adaptive cage extrusion in scene units so thin hardware never shoots through opposite faces
    dims = v.max(axis=0) - v.min(axis=0)
    min_dim = float(np.min(np.maximum(dims, 1e-4 / unit_scale)))
    diag = float(np.linalg.norm(dims))
    cage = min(0.32 * min_dim, max(0.008 / unit_scale, 0.045 * diag))
    max_ray = max(cage * 3.5, 0.025 / unit_scale)
    scene.render.bake.cage_extrusion = cage
    scene.render.bake.max_ray_distance = max_ray

    # Isolate strictly this HP <-> LP pair
    hp.hide_render = False
    lp.hide_render = False

    img = bpy.data.images.new(f"tmp_{pname}", width=tex_size, height=tex_size, alpha=True, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"
    mat, _ = prepare_lp_material(img)
    lp.data.materials.append(mat)

    def select_pair(selected_to_active=True):
        bpy.ops.object.select_all(action="DESELECT")
        if selected_to_active:
            hp.select_set(True)
        lp.select_set(True)
        bpy.context.view_layer.objects.active = lp
        scene.render.bake.use_selected_to_active = selected_to_active

    # 1. Exact UV island mask from LP self-emission
    select_pair(False)
    bpy.ops.object.bake(type="EMIT")
    cov = read_image_array(img)[:, :, 0] > 0.5

    orig_hp_mats = list(hp.data.materials)

    def swap_hp_materials(new_mats):
        if len(orig_hp_mats) > 0:
            for slot_i, mat_item in enumerate(new_mats):
                hp.data.materials[slot_i] = mat_item
        else:
            hp.data.materials.clear()
            for mat_item in new_mats:
                hp.data.materials.append(mat_item)

    # 2. BaseColor (with Metallic temporarily zeroed) preserving per-polygon material_index slots
    albedo_mats = clone_materials_mode(orig_hp_mats, "albedo_no_metal")
    swap_hp_materials(albedo_mats)
    select_pair(True)
    bpy.ops.object.bake(type="DIFFUSE", pass_filter={"COLOR"})
    base_col = read_image_array(img)[:, :, :3]

    # Restore original materials in-place for Normal, AO, Roughness
    swap_hp_materials(orig_hp_mats)

    # 3. Tangent Normal
    select_pair(True)
    bpy.ops.object.bake(type="NORMAL", normal_space="TANGENT")
    normal_map = read_image_array(img)[:, :, :3]

    # 4. Ambient Occlusion (part-isolated)
    select_pair(True)
    bpy.ops.object.bake(type="AO")
    ao_map = read_image_array(img)[:, :, 0]

    # 5. Roughness
    select_pair(True)
    bpy.ops.object.bake(type="ROUGHNESS")
    rough_map = read_image_array(img)[:, :, 0]

    # 6. Metallic via Emission swap preserving material slots
    metal_mats = clone_materials_mode(orig_hp_mats, "emit_metallic")
    swap_hp_materials(metal_mats)
    select_pair(True)
    bpy.ops.object.bake(type="EMIT")
    metal_map = read_image_array(img)[:, :, 0]

    # Restore HP materials in-place and re-hide both objects
    swap_hp_materials(orig_hp_mats)
    hp.hide_render = True
    lp.hide_render = True
    bpy.data.objects.remove(lp, do_unlink=True)
    bpy.data.meshes.remove(me)
    bpy.data.images.remove(img)
    bpy.data.materials.remove(mat)

    np.savez_compressed(
        raw_dir / f"part_{idx}.npz",
        cov=cov,
        base_col=base_col,
        normal=normal_map,
        ao=ao_map,
        rough=rough_map,
        metal=metal_map,
    )
    baked_meta.append({"name": pname, "idx": idx, "covered_px": int(cov.sum()), "cage_m": cage})

(raw_dir / "baked_meta.json").write_text(json.dumps(baked_meta), encoding="utf-8")
"""

    with tempfile.TemporaryDirectory(prefix="prop_bake_") as td:
        tdir = Path(td)
        cfg_dir = tdir / "cfg"
        raw_dir = tdir / "raw"
        cfg_dir.mkdir()
        raw_dir.mkdir()

        arrays = {}
        part_entries = []
        for idx, part in enumerate(parts):
            arrays[f"v_{idx}"] = part.vertices
            arrays[f"f_{idx}"] = part.faces
            arrays[f"uv_{idx}"] = uv_by_part[part.name]
            part_entries.append({"idx": idx, "name": part.name})
        np.savez(cfg_dir / "lp_parts.npz", **arrays)
        (cfg_dir / "bake_meta.json").write_text(
            json.dumps({"tex_size": int(tex_size), "samples": int(samples), "parts": part_entries}),
            encoding="utf-8",
        )
        script = tdir / "bake_worker.py"
        script.write_text(worker, encoding="utf-8")

        run = subprocess.run(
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
                str(src),
                str(cfg_dir),
                str(raw_dir),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=300,
            check=False,
        )
        if run.returncode != 0:
            raise RuntimeError(run.stdout.decode(errors="replace")[-3000:])

        cov_all = np.zeros((tex_size, tex_size), dtype=bool)
        base_lin = np.zeros((tex_size, tex_size, 3), dtype=np.float32)
        normal = np.tile(np.array([0.5, 0.5, 1.0], dtype=np.float32), (tex_size, tex_size, 1))
        ao = np.ones((tex_size, tex_size), dtype=np.float32)
        rough = np.full((tex_size, tex_size), 0.5, dtype=np.float32)
        metal = np.zeros((tex_size, tex_size), dtype=np.float32)

        for idx, _ in enumerate(parts):
            with np.load(raw_dir / f"part_{idx}.npz", allow_pickle=False) as pd:
                c = np.asarray(pd["cov"], dtype=bool)
                bc = np.asarray(pd["base_col"], dtype=np.float32)
                nm = np.asarray(pd["normal"], dtype=np.float32)
                am = np.asarray(pd["ao"], dtype=np.float32)
                rm = np.asarray(pd["rough"], dtype=np.float32)
                mm = np.asarray(pd["metal"], dtype=np.float32)

                # Repair rare missed rays where normal stays zeroed inside a covered island.
                hit_ok = c & (np.linalg.norm(nm - 0.5, axis=-1) > 1e-4)
                if np.any(hit_ok) and np.any(c & ~hit_ok):
                    bc = _dilate_by_mask(bc, hit_ok)
                    nm = _dilate_by_mask(nm, hit_ok)
                    am = _dilate_by_mask(am, hit_ok)
                    rm = _dilate_by_mask(rm, hit_ok)
                    mm = _dilate_by_mask(mm, hit_ok)

                cov_all |= c
                base_lin[c] = np.clip(bc[c], 0.0, 1.0)
                normal[c] = np.clip(nm[c], 0.0, 1.0)
                ao[c] = np.clip(am[c], 0.0, 1.0)
                rough[c] = np.clip(rm[c], 0.04, 1.0)
                metal[c] = np.clip(mm[c], 0.0, 1.0)

        baked_meta = json.loads((raw_dir / "baked_meta.json").read_text(encoding="utf-8"))

    # If a source material had constant scalar roughness, add physically plausible cavity/AO wear variation.
    if np.any(cov_all) and float(np.std(rough[cov_all])) < 0.015:
        ao_centered = ao - float(np.mean(ao[cov_all]))
        rough = np.clip(rough - 0.14 * ao_centered, 0.08, 0.96)

    # Dilate covered islands smoothly across UV gutters so mipmaps never bleed dark borders.
    base_lin = _dilate_by_mask(base_lin, cov_all)
    normal = _dilate_by_mask(normal, cov_all)
    ao = _dilate_by_mask(ao, cov_all)
    rough = _dilate_by_mask(rough, cov_all)
    metal = _dilate_by_mask(metal, cov_all)

    # Linear -> sRGB encoding for BaseColor.png; all other PBR maps remain linear Non-Color.
    base_srgb = np.where(
        base_lin <= 0.0031308,
        base_lin * 12.92,
        1.055 * np.power(np.clip(base_lin, 0.0, 1.0), 1.0 / 2.4) - 0.055,
    )
    orm = np.stack([ao, rough, metal], axis=-1)

    def save_u8(path: Path, arr: np.ndarray, mode: str) -> None:
        u8 = np.clip(np.round(arr * 255.0), 0, 255).astype(np.uint8)
        Image.fromarray(u8, mode=mode).save(path)

    bc_path = out_dir / "BaseColor.png"
    nm_path = out_dir / "Normal.png"
    ao_path = out_dir / "AO.png"
    rg_path = out_dir / "Roughness.png"
    mt_path = out_dir / "Metallic.png"
    orm_path = out_dir / "ORM.png"

    save_u8(bc_path, base_srgb, "RGB")
    save_u8(nm_path, normal, "RGB")
    save_u8(ao_path, ao, "L")
    save_u8(rg_path, rough, "L")
    save_u8(mt_path, metal, "L")
    save_u8(orm_path, orm, "RGB")

    pbr_check = verify_pbr_maps_gate(normal=nm_path, orm=orm_path, basecolor=bc_path)
    return {
        "textures": {
            "BaseColor.png": "sRGB",
            "Normal.png": "Non-Color",
            "ORM.png": "Non-Color",
            "AO.png": "Non-Color",
            "Roughness.png": "Non-Color",
            "Metallic.png": "Non-Color",
        },
        "covered_ratio": float(cov_all.mean()),
        "parts_baked": baked_meta,
        "pbr_gate": pbr_check,
    }


def verify_pbr_maps_gate(
    *,
    normal: Path,
    orm: Path,
    basecolor: Path,
    profile: str = "pbr-prop",
    review_script: Path = REVIEW_SHEET_SCRIPT,
) -> dict:
    """Runs `game-asset-pipeline/shared/review_sheet.py --check-pbr-maps --profile pbr-prop`."""
    if not Path(review_script).is_file():
        raise FileNotFoundError(f"Shared review_sheet.py not found at {review_script}")
    proc = subprocess.run(
        [
            sys.executable,
            str(review_script),
            "--check-pbr-maps",
            "--profile",
            profile,
            "--normal",
            str(normal),
            "--orm",
            str(orm),
            "--basecolor",
            str(basecolor),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    payload = {}
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            payload = json.loads(line)
            break
    if proc.returncode != 0:
        raise RuntimeError(f"PBR map gate failed (exit {proc.returncode}): {proc.stdout}\n{proc.stderr}")
    payload["exit_code"] = proc.returncode
    return payload
