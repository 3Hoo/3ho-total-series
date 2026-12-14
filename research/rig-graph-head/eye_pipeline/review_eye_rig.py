import argparse
import json
import math
from pathlib import Path
import sys
import bpy
import numpy as np
from mathutils import Vector


def camera(scene, angle):
    cam = scene.camera
    c = Vector((0, -0.073, 1.255))
    theta = math.radians(angle)
    d = Vector((math.sin(theta), -math.cos(theta), 0))
    cam.location = c + 1.1 * d
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()


def frames(sc, root):
    folder = root / "motion-frames"
    folder.mkdir(exist_ok=False)
    sc.cycles.samples = 8
    for frame in range(sc.frame_start, sc.frame_end + 1):
        a = np.clip((frame - 21) / 16, 0, 1)
        b = np.clip((frame - 57) / 13, 0, 1)
        ease = lambda u: u * u * (3 - 2 * u)
        sc.frame_set(frame)
        camera(sc, 35 * ease(a) * (1 - ease(b)))
        sc.render.filepath = str(folder / f"{frame:03d}.png")
        bpy.ops.render.render(write_still=True)


def validate(sc, root):
    rig = bpy.data.objects["Witch • eye controls"]
    meshes = [o for o in sc.objects if o.type == "MESH"]
    skin = next(o for o in meshes if o.name.startswith("Witch"))
    assert len(meshes) == 9
    for frame, want in [
        (1, (0, 0)),
        (14, (0.5, 0.5)),
        (19, (1, 1)),
        (71, (1, 0)),
        (84, (0, 0)),
    ]:
        sc.frame_set(frame)
        bpy.context.view_layer.update()
        assert np.allclose(
            [skin.data.shape_keys.key_blocks["Blink." + s].value for s in ("L", "R")],
            want,
        )
    rig.animation_data_clear()
    sc.frame_set(1)
    mats = []
    for name, color in [
        ("Other", (0.0, 0.0, 0.0, 1)),
        ("Iris", (1.0, 0.0, 0.0, 1)),
        ("Sclera", (0.0, 1.0, 0.0, 1)),
    ]:
        m = bpy.data.materials.new(name + " ID")
        m.use_nodes = True
        nt = m.node_tree
        e = nt.nodes.new("ShaderNodeEmission")
        e.inputs[0].default_value = color
        nt.links.new(
            e.outputs[0],
            next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs[0],
        )
        mats.append(m)
    for ob in meshes:
        mat = mats[
            1
            if ob.name.startswith("Iris.")
            else 2
            if ob.name.startswith("Sclera.")
            else 0
        ]
        for slot in ob.material_slots:
            slot.material = mat
    sc.world.use_nodes = True
    sc.world.node_tree.nodes.get("Background").inputs[0].default_value = (0, 0, 0, 1)
    sc.cycles.samples = 1
    sc.cycles.use_denoising = False
    sc.render.resolution_percentage = 75
    dst = root / "coverage"
    dst.mkdir(exist_ok=False)
    records = []
    irises = [bpy.data.objects["Iris." + side] for side in ("L", "R")]

    def centroid(ob):
        mesh = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        return np.mean([v.co[:] for v in mesh.vertices], axis=0)[[0, 2]]

    neutral = {}
    for angle in [0, 35, -35]:
        camera(sc, angle)
        for gx, gz in [(0, 0), (1, 1), (-1, 1), (1, -1), (-1, -1)]:
            for blink in [0, 0.25, 0.5, 0.75, 1] if (gx, gz) == (0, 0) else [0, 0.5, 1]:
                for k, val in [
                    ("Gaze.X", gx),
                    ("Gaze.Z", gz),
                    ("Blink.L", blink),
                    ("Blink.R", blink),
                    ("Raise.R", 0),
                ]:
                    rig[k] = float(val)
                rig.update_tag()
                bpy.context.view_layer.update()
                assert (
                    abs(skin.data.shape_keys.key_blocks["Blink.L"].value - blink) < 1e-6
                )
                displacements = []
                for iris in irises:
                    keys = iris.data.shape_keys.key_blocks
                    assert np.allclose(
                        [keys["Gaze.X"].value, keys["Gaze.Z"].value], [gx, gz]
                    )
                    center = centroid(iris)
                    if gx == gz == 0:
                        neutral[iris.name] = center
                    delta = center - neutral[iris.name]
                    if gx or gz:
                        assert np.all(delta * [gx, gz] > 1e-6), (
                            iris.name,
                            gx,
                            gz,
                            delta,
                        )
                    displacements.append(delta.tolist())
                fn = dst / f"{angle}_{gx}_{gz}_{blink}.png"
                sc.render.filepath = str(fn)
                bpy.ops.render.render(write_still=True)
                image = bpy.data.images.load(str(fn))
                arr = np.empty(len(image.pixels), np.float32)
                image.pixels.foreach_get(arr)
                arr = arr.reshape(-1, 4)
                r, g, b = arr[:, :3].T
                records.append(
                    dict(
                        camera_deg=angle,
                        gaze=[gx, gz],
                        iris_delta_xz_L_R=displacements,
                        blink=blink,
                        iris_pixels=int(((r > 0.1) & (r > g)).sum()),
                        sclera_pixels=int(((g > 0.1) & (g > r)).sum()),
                    )
                )
                bpy.data.images.remove(image)
    closed = [x for x in records if x["blink"] == 1]
    open_ = [x for x in records if x["blink"] == 0]
    tot = lambda x: x["iris_pixels"] + x["sclera_pixels"]
    worst = max(map(tot, closed))
    assert min(x["iris_pixels"] for x in open_) > 0
    report = {
        "scope": "camera sampled object-visibility test, not an all-surface collision proof",
        "resolution_percent_of_800x450": 75,
        "linear_coverage_threshold": 0.1,
        "open_conditions": len(open_),
        "closed_conditions": len(closed),
        "worst_closed_optical_pixels": worst,
        "samples": records,
    }
    (root / "visibility.json").write_text(json.dumps(report, indent=2))
    print("CLOSED_OPTICAL_PIXELS_MAX", worst)
    if worst:
        raise ValueError("optical geometry visible in a fully closed sample")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["frames", "validate"])
    a = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    sc = bpy.context.scene
    root = Path(bpy.data.filepath).parent
    (frames if a.mode == "frames" else validate)(sc, root)


if __name__ == "__main__":
    main()
