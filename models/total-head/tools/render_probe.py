"""Render a quick Blender contact sheet of downloaded OSA VRMs + Broadside Virgil to inspect mesh/hair/eye structure."""
import shutil
import tempfile
from pathlib import Path
import bpy
from mathutils import Vector

OUT = Path("models/total-head/data/raw/osa_probe/probe_renders.png")
VRMS = [
    Path("research/character-topo/data/raw/stylized-probe/broadside-virgil-43.vrm"),
    Path("models/total-head/data/raw/osa_probe/100avatars-r1_0.vrm"),
    Path("models/total-head/data/raw/osa_probe/100avatars-r1_25.vrm"),
    Path("models/total-head/data/raw/osa_probe/100avatars-r2_10.vrm"),
    Path("models/total-head/data/raw/osa_probe/vipe_0.vrm"),
    Path("models/total-head/data/raw/osa_probe/vipe_10.vrm"),
]


def setup_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x = 384
    sc.render.resolution_y = 384
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "MATERIAL"
    sc.world = bpy.data.worlds.new("W")
    sc.world.color = (0.18, 0.2, 0.24)
    cam_data = bpy.data.cameras.new("Cam")
    cam_obj = bpy.data.objects.new("Cam", cam_data)
    sc.collection.objects.link(cam_obj)
    sc.camera = cam_obj
    return sc, cam_obj


def main():
    tmp_dir = Path(tempfile.gettempdir()) / "totalhead_probe"
    tmp_dir.mkdir(exist_ok=True)
    imgs = []
    for p in VRMS:
        if not p.exists():
            continue
        sc, cam = setup_scene()
        glb = tmp_dir / f"{p.stem}.glb"
        shutil.copy2(p, glb)
        bpy.ops.import_scene.gltf(filepath=str(glb))
        meshes = [o for o in bpy.data.objects if o.type == "MESH"]
        # Find Head bone Z if armature exists
        head_z = None
        for o in bpy.data.objects:
            if o.type == "ARMATURE":
                for b in o.data.bones:
                    if b.name.lower() in ("head", "j_bip_c_head"):
                        pt = o.matrix_world @ b.head_local
                        head_z = pt.z
                        break
        # Compute head bounding box or fallback top 22% of mesh
        all_pts = [o.matrix_world @ v.co for o in meshes for v in o.data.vertices]
        xs = [q.x for q in all_pts]
        ys = [q.y for q in all_pts]
        zs = [q.z for q in all_pts]
        zmax = max(zs)
        zmin = min(zs)
        if head_z is None:
            head_z = zmin + 0.85 * (zmax - zmin)
        span = max(zmax - head_z, 0.22)
        center = Vector((0.0, 0.0, head_z + 0.45 * span))
        # Check which side has eyes/face (usually +Y or -Y in Blender glTF import)
        # Render from -Y and +Y or check mesh Y
        cam.location = center + Vector((0.0, span * 2.6, 0.0))
        direction = (center - cam.location).normalized()
        cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        out_p = tmp_dir / f"{p.stem}.png"
        sc.render.filepath = str(out_p)
        bpy.ops.render.render(write_still=True)
        imgs.append((p.stem, out_p))
        print(f"Rendered {p.stem}: meshes={[(m.name, len(m.data.vertices)) for m in meshes]} head_z={head_z:.3f} zmax={zmax:.3f}")
    # Stitch in PIL
    from PIL import Image, ImageDraw
    tile = 384
    sheet = Image.new("RGB", (tile * len(imgs), tile), (30, 32, 38))
    draw = ImageDraw.Draw(sheet)
    for i, (name, ip) in enumerate(imgs):
        im = Image.open(ip).convert("RGB")
        sheet.paste(im, (i * tile, 0))
        draw.text((i * tile + 10, 10), name, fill=(255, 255, 255))
    sheet.save(OUT)
    print("Saved contact sheet:", OUT)


if __name__ == "__main__":
    main()
