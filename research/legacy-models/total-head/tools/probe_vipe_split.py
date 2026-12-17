"""Probe VIPE VRM full-color hair-on renders vs bare-head (shape-key-active + skin) extraction."""
import shutil
import tempfile
from pathlib import Path
import bpy
import bmesh
from mathutils import Vector

OUT = Path("models/total-head/data/raw/osa_probe/vipe_split_check.png")
FILES = [
    Path("models/total-head/data/raw/osa_probe/vipe_0.vrm"),
    Path("models/total-head/data/raw/osa_probe/vipe_10.vrm"),
    Path("models/total-head/data/raw/osa_probe/vipe_50.vrm"),
    Path("models/total-head/data/raw/osa_probe/vipe_100.vrm"),
]


def setup_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x = 256
    sc.render.resolution_y = 256
    sc.display.shading.light = "FLAT"
    sc.display.shading.color_type = "TEXTURE"
    sc.world = bpy.data.worlds.new("W")
    sc.world.color = (0.18, 0.2, 0.24)
    cam_d = bpy.data.cameras.new("Cam")
    cam_d.lens = 50.0
    cam_o = bpy.data.objects.new("Cam", cam_d)
    sc.collection.objects.link(cam_o)
    sc.camera = cam_o
    return sc, cam_o


def find_bare_head_indices(obj):
    """Return face indices belonging to bare head (skin, eyes, brows, mouth), stripping hair/accessories/body."""
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

    vgs = {g.index: g.name for g in obj.vertex_groups}
    basis = me.shape_keys.key_blocks[0].data if me.shape_keys else None
    kbs = me.shape_keys.key_blocks[1:] if me.shape_keys else []

    visited = set()
    keep_faces = set()
    for f in bm.faces:
        if f.index in visited:
            continue
        st = [f]
        visited.add(f.index)
        fl = []
        vs = set()
        while st:
            cf = st.pop()
            fl.append(cf)
            for v in cf.verts:
                vs.add(v.index)
                for lf in v.link_faces:
                    if lf.index not in visited:
                        visited.add(lf.index)
                        st.append(lf)

        zs = [me.vertices[vi].co.z for vi in vs]
        if max(zs) < 1.25:
            continue
        # Check if component is head-weighted and has active facial shape keys
        head_w = 0.0
        tot_w = 0.0
        for vi in vs:
            for g in me.vertices[vi].groups:
                nm = vgs[g.group].lower()
                tot_w += g.weight
                if "head" in nm or "neck" in nm:
                    head_w += g.weight
        if tot_w > 0 and head_w / tot_w < 0.7:
            continue
        has_sk = False
        if basis is not None:
            for kb in kbs:
                if any((kb.data[vi].co - basis[vi].co).length > 1e-4 for vi in vs):
                    has_sk = True
                    break
        # Keep head components with active shape keys, OR small symmetric ear/face parts without hair height?
        if has_sk:
            # Also exclude duplicate backface outline shell? Check mean normal dot radial
            # Actually keep all front-facing or active-sk head components; check if outline shell has reversed winding
            for cf in fl:
                keep_faces.add(cf.index)
    bm.free()
    return keep_faces


def main():
    tmp = Path(tempfile.gettempdir()) / "vipe_split"
    tmp.mkdir(exist_ok=True)
    pairs = []
    for p in FILES:
        sc, cam = setup_scene()
        glb = tmp / f"{p.stem}.glb"
        shutil.copy2(p, glb)
        bpy.ops.import_scene.gltf(filepath=str(glb))

        # Find head bone center
        head_z = 1.38
        for o in bpy.data.objects:
            if o.type == "ARMATURE":
                for b in o.data.bones:
                    if b.name.lower() == "head":
                        head_z = (o.matrix_world @ b.head_local).z
        center = Vector((0.0, 0.0, head_z + 0.10))
        cam.location = center + Vector((0.0, 0.65, 0.0))
        cam.rotation_euler = (center - cam.location).normalized().to_track_quat("-Z", "Y").to_euler()

        # 1. Render hair-on portrait (full color texture)
        p_full = tmp / f"{p.stem}_full.png"
        sc.render.filepath = str(p_full)
        bpy.ops.render.render(write_still=True)

        # 2. Strip everything except bare head active-sk components and render
        for o in list(bpy.data.objects):
            if o.type == "MESH":
                if not (o.data.shape_keys and len(o.data.shape_keys.key_blocks) > 1):
                    bpy.data.objects.remove(o, do_unlink=True)
                else:
                    keep = find_bare_head_indices(o)
                    bm = bmesh.new()
                    bm.from_mesh(o.data)
                    bm.faces.ensure_lookup_table()
                    to_del = [f for f in bm.faces if f.index not in keep]
                    bmesh.ops.delete(bm, geom=to_del, context="FACES")
                    bm.to_mesh(o.data)
                    bm.free()
                    o.data.update()
        sc.display.shading.light = "STUDIO"
        sc.display.shading.color_type = "MATERIAL"
        p_bare = tmp / f"{p.stem}_bare.png"
        sc.render.filepath = str(p_bare)
        bpy.ops.render.render(write_still=True)
        pairs.append((p.stem, str(p_full), str(p_bare)))
    import json
    (tmp / "pairs.json").write_text(json.dumps(pairs))


if __name__ == "__main__":
    main()
