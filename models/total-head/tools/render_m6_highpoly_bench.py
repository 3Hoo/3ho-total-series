"""Render full-resolution studio clay benchmark sheet and mesh hygiene audit across the 4 high-poly multiview models."""

from __future__ import annotations

import json
import math
from pathlib import Path

import bpy
from mathutils import Vector

BENCH_DIR = Path(r"D:\AIProjects\3ho-my-ai-models\models\total-head\runs\m6_highpoly_mv_bench")
MODELS = [
    ("1. TRELLIS.2-4B MV (4-view)", BENCH_DIR / "trellis2_mv" / "m6_trellis2_mv_00001_.glb", 366.68),
    ("2. Pixal3D MV (4-view)", BENCH_DIR / "pixal3d_mv" / "m6_pixal3d_mv_00001.glb", 221.92),
    ("3A. VecShape (1-view init)", BENCH_DIR / "vecshape_direct3d_mv" / "m6_vecshape_00001.glb", 79.82),
    ("3B. VecShape + Direct3D-V3 MV (4-view)", BENCH_DIR / "vecshape_direct3d_mv" / "m6_direct3d_v3_mv.glb", 197.33),
]


def _setup_studio_scene() -> bpy.types.Object:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.view_settings.view_transform = "Standard"
    scene.render.film_transparent = False

    world = bpy.data.worlds.new("ClayStudio")
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.09, 0.10, 0.125, 1.0)
        bg.inputs[1].default_value = 0.75
    scene.world = world

    # Three-point studio lighting to reveal subtle facial planes, nose bridge, jawline, and ear cartilage
    lights = [
        ("Key", "SUN", 2.8, (math.radians(52), math.radians(-12), math.radians(32)), (1.0, 0.97, 0.94)),
        ("Fill", "SUN", 1.1, (math.radians(65), math.radians(10), math.radians(-48)), (0.86, 0.91, 1.0)),
        ("Rim", "SUN", 1.8, (math.radians(115), math.radians(0), math.radians(155)), (0.95, 0.97, 1.0)),
    ]
    for name, ltype, energy, rot, col in lights:
        ld = bpy.data.lights.new(name, type=ltype)
        ld.energy = energy
        ld.color = col
        lo = bpy.data.objects.new(name, ld)
        lo.rotation_euler = rot
        scene.collection.objects.link(lo)

    cam_d = bpy.data.cameras.new("BenchCam")
    cam_d.type = "ORTHO"
    cam_d.ortho_scale = 1.15
    cam = bpy.data.objects.new("BenchCam", cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    scene.render.resolution_x = 512
    scene.render.resolution_y = 512
    return cam


def _make_clay_material() -> bpy.types.Material:
    mat = bpy.data.materials.new("ZBrushClay")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (0.76, 0.67, 0.63, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.52
        if "Specular IOR Level" in bsdf.inputs:
            bsdf.inputs["Specular IOR Level"].default_value = 0.32
    return mat


def main() -> None:
    renders_dir = BENCH_DIR / "renders"
    renders_dir.mkdir(parents=True, exist_ok=True)
    report_rows = []
    row_images = []

    angles = [
        ("FRONT 0°", 0.0, 1.16, 0.0),
        ("3/4 VIEW 35°", 35.0, 1.16, 0.0),
        ("PROFILE 90°", 90.0, 1.16, 0.0),
        ("BACK 180°", 180.0, 1.16, 0.0),
        ("FACE CLOSE-UP", 22.0, 0.72, 0.04),
    ]

    for label, glb_path, sec in MODELS:
        cam = _setup_studio_scene()
        clay = _make_clay_material()

        bpy.ops.import_scene.gltf(filepath=str(glb_path))
        meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
        bpy.ops.object.select_all(action="DESELECT")
        for m in meshes:
            m.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        if len(meshes) > 1:
            bpy.ops.object.join()
        obj = bpy.context.view_layer.objects.active
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

        # Normalize center & longest extent to 1.0 in Blender (+Z up, -Y front)
        verts_co = [obj.matrix_world @ v.co for v in obj.data.vertices]
        xs = [p.x for p in verts_co]
        ys = [p.y for p in verts_co]
        zs = [p.z for p in verts_co]
        cx, cy, cz = 0.5 * (min(xs) + max(xs)), 0.5 * (min(ys) + max(ys)), 0.5 * (min(zs) + max(zs))
        ext = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs), 1e-6)
        obj.location = Vector((-cx / ext, -cy / ext, -cz / ext))
        obj.scale = Vector((1.0 / ext, 1.0 / ext, 1.0 / ext))
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

        obj.data.materials.clear()
        obj.data.materials.append(clay)
        for poly in obj.data.polygons:
            poly.use_smooth = True

        n_v = len(obj.data.vertices)
        n_f = len(obj.data.polygons)

        row_tiles = []
        slug = glb_path.stem
        for a_name, az_deg, o_scale, z_off in angles:
            # Blender glTF importer maps glTF (+Y up, +Z front) -> Blender (+Z up, -Y front)
            rad = math.radians(az_deg)
            dist = 2.4
            cam.data.ortho_scale = o_scale
            target = Vector((0.0, 0.0, z_off))
            cam.location = Vector((dist * math.sin(rad), -dist * math.cos(rad), z_off + 0.05))
            cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()

            out_png = renders_dir / f"{slug}_{int(az_deg)}_{int(o_scale*100)}.png"
            bpy.context.scene.render.filepath = str(out_png)
            bpy.ops.render.render(write_still=True)
            row_tiles.append({"png": str(out_png), "angle": a_name})

        report_rows.append(
            {
                "model": label,
                "glb": str(glb_path),
                "file_mb": round(glb_path.stat().st_size / (1024 * 1024), 2),
                "vertices": n_v,
                "triangles": n_f,
                "elapsed_seconds": sec,
                "tiles": row_tiles,
            }
        )

    (BENCH_DIR / "report.json").write_text(json.dumps({"models": report_rows}, indent=2), encoding="utf-8")
    print("BLENDER_RENDERS_OK")


if __name__ == "__main__":
    main()
