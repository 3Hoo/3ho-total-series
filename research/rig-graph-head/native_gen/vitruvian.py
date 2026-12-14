"""Extract the separately released CC0 cinematic head, without using any other rig's topology."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--textures", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--extras-only", action="store_true")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=a.extras_only)
    assert (
        digest(a.src)
        == "54efb42e9f3dd7e7cf3c3e86ed5298f3ba26e341d5743245cbe2621c547c5f1f"
    )
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(a.src.resolve()))
    sc = bpy.context.scene
    meshes = sorted([o for o in sc.objects if o.type == "MESH"], key=lambda o: o.name)
    vs = []
    fs = []
    roles = []
    ds = []
    ms = []
    ext = []
    ems = []
    off = 0
    for obj in meshes:
        mat = np.asarray(obj.matrix_world)
        mesh = obj.data
        shape = mesh.shape_keys
        world = lambda x: np.asarray([v.co[:] for v in x]) @ mat[:3, :3].T + mat[:3, 3]
        xyz = world(mesh.vertices if not shape else shape.reference_key.data)
        vdelta = np.zeros((len(xyz), 4, 3), np.float32)
        mask = np.zeros((len(xyz), 4), bool)
        ed = np.zeros((len(xyz), 6, 3), np.float32)
        em = np.zeros((len(xyz), 6), bool)
        if shape:
            for k in shape.key_blocks[1:]:
                k.value = 0.0
            for index, name in [(2, "Mouth_Large_Opened"), (3, "Smile_Lips_Closed")]:
                key = shape.key_blocks[name]
                assert key.relative_key == shape.reference_key and not key.vertex_group
                vdelta[:, index] = world(key.data) - xyz
                mask[:, index] = True
            for j, name in enumerate(["Eyebrows_Raised_Left", "Eyebrows_Raised_Right"]):
                key = shape.key_blocks[name]
                assert key.relative_key == shape.reference_key and not key.vertex_group
                ed[:, j] = world(key.data) - xyz
                em[:, j] = True
        ext.append(ed)
        ems.append(em)
        vs.append(xyz)
        ds.append(vdelta)
        ms.append(mask)
        for p in mesh.polygons:
            n = obj.material_slots[p.material_index].material.name.split(".")[0]
            role = (
                0
                if n == "VitSkin"
                else 5
                if n == "VitMouth"
                else 2
                if n == "VitIris"
                else 1
                if n in ("VitSclera", "VitCornea2", "VitEyeBack")
                else 6
            )
            ids = list(p.vertices)
            assert len(ids) in (3, 4)
            fs.append([off + i for i in ids] + [-1] * (4 - len(ids)))
            roles.append(role)
        off += len(xyz)
    if a.extras_only:
        with np.load(out / "target.npz") as original:
            assert np.array_equal(
                original["vertices"], np.concatenate(vs).astype("f")
            ) and np.array_equal(original["faces"], fs)
    with (out / "target_extra.npz").open("xb") as f:
        np.savez_compressed(f, delta=np.concatenate(ext), mask=np.concatenate(ems))
    if a.extras_only:
        return
    np.savez_compressed(
        out / "target.npz",
        vertices=np.concatenate(vs).astype("f"),
        faces=np.array(fs, "i"),
        role=np.array(roles, "i"),
        delta=np.concatenate(ds),
        mask=np.concatenate(ms),
    )
    lookup = {
        "VitSkin": "vit_face_bc",
        "VitMouth": "vit_mouth",
        "VitIris": "vit_iris",
        "VitSclera": "vit_sclera",
    }
    for m in bpy.data.materials:
        n = m.name.split(".")[0]
        nt = m.node_tree
        if not nt:
            continue
        bs = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if not bs:
            continue
        if n in lookup:
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = bpy.data.images.load(
                str((a.textures / (lookup[n] + ".png")).resolve()), check_existing=True
            )
            nt.links.new(tex.outputs[0], bs.inputs["Base Color"])
            bs.inputs["Roughness"].default_value = 0.52
        if n in ("VitCornea2", "VitEyeshadow", "VitTearline"):
            node = nt.nodes.new("ShaderNodeBsdfTransparent")
            nt.links.new(
                node.outputs[0],
                next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs[0],
            )
        if n == "VitCaruncle":
            bs.inputs["Base Color"].default_value = (0.31, 0.092, 0.084, 1)
    xyz = np.concatenate(vs)
    bb = np.stack([xyz.min(0), xyz.max(0)])
    c = Vector((bb[0] + bb[1]) / 2)
    scale = 1.16 * (bb[1, 2] - bb[0, 2])
    cam = bpy.data.cameras.new("Portrait")
    co = bpy.data.objects.new("Portrait", cam)
    sc.collection.objects.link(co)
    cam.type = "ORTHO"
    cam.ortho_scale = scale
    sc.camera = co
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 12
    sc.cycles.use_denoising = True
    sc.render.resolution_x = sc.render.resolution_y = 384
    sc.render.resolution_percentage = 100
    sc.world = bpy.data.worlds.new("Studio")
    sc.world.color = (0.26, 0.26, 0.26)
    for pos, energy, size in [
        ((-0.5, -0.6, 0.8), 29, 0.55),
        ((0.6, -0.4, 0.2), 19, 0.6),
        ((0.1, 0.45, 0.65), 35, 0.35),
    ]:
        lamp = bpy.data.lights.new("Softbox", "AREA")
        lamp.energy = energy
        lamp.size = size
        o = bpy.data.objects.new("Softbox", lamp)
        sc.collection.objects.link(o)
        o.location = c + Vector(pos)
        o.rotation_euler = (c - o.location).to_track_quat("-Z", "Y").to_euler()
    for i, angle in enumerate([-40, -25, -12, 0, 12, 25, 40]):
        th = math.radians(angle)
        co.location = c + Vector((math.sin(th), -math.cos(th), 0.025))
        co.rotation_euler = (c - co.location).to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = str(out / f"view-{i:02}.png")
        bpy.ops.render.render(write_still=True)
    info = {
        "id": "vitruvian",
        "family": "charmorph-vitruvian",
        "license": "CC0-1.0",
        "credit": "Sean Buckley, Olaf Delgado-Friedrichs, CharMorph contributors; cinematic conversion Agile Lens",
        "source_url": "https://github.com/ibrews/VitruvianGodot/tree/8b643c3e72f39cb2f775ddeeac1612f70a9e1606",
        "source_sha256": digest(a.src),
        "texture_sha256": {p.name: digest(p) for p in a.textures.glob("*.png")},
        "target": "Cinematic GLB head and separate ocular components, native triangle connectivity including export splits; jaw and smile authored offsets on head mesh only. No unilateral blink from this GLB.",
        "views_deg": [-40, -25, -12, 0, 12, 25, 40],
    }
    (out / "case.json").write_text(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
