"""Export an orbital viewer copy, keeping the editable Blender rig untouched."""

from pathlib import Path
import argparse
import json
import bpy
from bpy_extras.object_utils import world_to_camera_view
import numpy as np


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--obs", type=Path, required=True)
    import sys

    a = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    root = Path(bpy.data.filepath).parent
    scene = bpy.context.scene
    meshes = [o for o in scene.objects if o.type == "MESH"]
    skin = next(o for o in meshes if o.name.startswith("Witch"))
    data = json.loads(a.obs.read_text("utf8"))
    eye = data["eyes"]
    centers = np.array(
        [eye[s]["iris"]["centroid_xy_px"] for s in ("image_left", "image_right")]
    )
    gap = np.linalg.norm(centers[1] - centers[0])
    dx, dy = (centers[1] - centers[0]) / gap
    rot = np.array([[dx, dy], [-dy, dx]])
    cal = {}
    wires = {}
    scene.frame_set(1)
    bpy.context.view_layer.update()
    g = bpy.context.evaluated_depsgraph_get()
    for code, side in [("R", "image_left"), ("L", "image_right")]:
        vg = skin.vertex_groups["Lid." + code].index
        sel = [
            v.index
            for v in skin.data.vertices
            if any(gg.group == vg for gg in v.groups)
        ]
        assert len(sel) == 32 * 6
        ids = sel[128:160]
        obj = skin.evaluated_get(g)
        q = np.array([obj.data.vertices[i].co[:] for i in ids])
        base = np.stack([290 + 2000 * q[:, 0], 290 - 2000 * (q[:, 2] - 1.264)], axis=-1)
        xy = (base - [290, 307]) @ rot * (gap / 168) + centers.mean(0)
        stats = []
        for curve, kind in [
            (xy[:17], "upper_lid"),
            (xy[np.r_[0, 31:15:-1]], "lower_lid"),
        ]:
            ref = np.asarray(eye[side][kind][0]["points_xy_px"])
            mask = (ref[:, 0] >= curve[0, 0]) & (ref[:, 0] <= curve[-1, 0])
            err = np.abs(
                np.interp(ref[mask, 0], curve[:, 0], curve[:, 1]) - ref[mask, 1]
            )
            stats.append(
                {
                    "role": kind,
                    "n": int(mask.sum()),
                    "source_trace_points": len(ref),
                    "median_vertical_px": float(np.median(err)),
                    "p95_vertical_px": float(np.quantile(err, 0.95)),
                }
            )
        cal[side] = stats
        iset = set(sel)
        elist = [list(e.vertices) for e in skin.data.edges if set(e.vertices) & iset]
        vs = sorted(set(k for e in elist for k in e))
        coords = {}
        for i in vs:
            pp = world_to_camera_view(
                scene, scene.camera, obj.matrix_world @ obj.data.vertices[i].co
            )
            coords[i] = [float(pp.x * 800), float((1 - pp.y) * 450)]
        wires[side] = {
            "lines": [[coords[i], coords[j]] for i, j in elist],
            "rim": [coords[i] for i in ids],
        }
    (root / "neutral-wire.json").write_text(json.dumps(wires))
    (root / "image-agreement.json").write_text(
        json.dumps(
            {"scope": "same fitted source guide; not held-out accuracy", "sides": cal},
            indent=2,
        )
    )
    values = {obj.name: {} for obj in meshes}
    for frame in range(1, 85):
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        for obj in meshes:
            if obj.data.shape_keys:
                for key in list(obj.data.shape_keys.key_blocks)[1:]:
                    values[obj.name].setdefault(key.name, []).append(float(key.value))
    scene.frame_set(1)
    for obj in meshes:
        if obj.data.shape_keys:
            obj.data.shape_keys.animation_data_clear()
            keys = obj.data.shape_keys.key_blocks
            for axis in ("X", "Z"):
                name = "Gaze." + axis
                if name not in keys:
                    continue
                reverse = obj.shape_key_add(name=name + ".negative", from_mix=False)
                for p, b, k in zip(reverse.data, keys[0].data, keys[name].data):
                    p.co = 2 * b.co - k.co
                signed = np.asarray(values[obj.name][name])
                values[obj.name][reverse.name] = np.maximum(-signed, 0)
                values[obj.name][name] = np.maximum(signed, 0)
                keys[name].slider_min = 0
            for key in list(obj.data.shape_keys.key_blocks)[1:]:
                for frame, val in enumerate(values[obj.name][key.name], 1):
                    key.value = val
                    key.keyframe_insert(data_path="value", frame=frame)
    for mat in {
        slot.material for ob in meshes for slot in ob.material_slots if slot.material
    }:
        nt = mat.node_tree
        bs = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
        if bs is None or out is None:
            continue
        if mat.name.startswith("Witch • sampled iris"):
            tex = next(n for n in nt.nodes if n.type == "TEX_IMAGE")
            nt.links.new(tex.outputs["Color"], bs.inputs["Base Color"])
            bs.inputs["Emission Strength"].default_value = 0
        nt.links.new(bs.outputs[0], out.inputs["Surface"])
        bs.inputs["Metallic"].default_value = 0
        bs.inputs["Roughness"].default_value = 0.93
    bpy.ops.object.select_all(action="DESELECT")
    for ob in meshes:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = skin
    scene.frame_set(1)
    target = root / "Witch_EyeRig.glb"
    assert not target.exists()
    assert bpy.ops.export_scene.gltf(
        filepath=str(target),
        export_format="GLB",
        use_selection=True,
        export_morph=True,
        export_morph_animation=True,
        export_animations=True,
        export_animation_mode="SCENE",
        export_frame_range=True,
        export_force_sampling=True,
        export_cameras=False,
        export_lights=False,
    ) == {"FINISHED"}


if __name__ == "__main__":
    main()
