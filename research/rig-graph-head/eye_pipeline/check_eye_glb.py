import json
from pathlib import Path
import struct
import sys

import bpy
import numpy as np


def verify(path):
    buf = path.read_bytes()
    doc = json.loads(buf[20 : 20 + struct.unpack_from("<I", buf, 12)[0]])
    assert len(doc["animations"]) == 1
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 24
    assert bpy.ops.import_scene.gltf(filepath=str(path)) == {"FINISHED"}
    meshes = [o for o in scene.objects if o.type == "MESH"]
    assert len(meshes) == 9
    skin = next(o for o in meshes if o.name.startswith("Witch"))
    irises = [scene.objects["Iris." + side] for side in ("L", "R")]
    samples = []
    for frame, blink, gaze in [
        (1, (0, 0), (0, 0)),
        (14, (0.5, 0.5), (0, 0)),
        (48, (1, 1), (1, 0.65)),
        (71, (1, 0), (0, 0)),
        (76, (0, 0), (-1, -0.65)),
        (84, (0, 0), (0, 0)),
    ]:
        scene.frame_set(frame)
        lids = [
            skin.data.shape_keys.key_blocks["Blink." + side].value
            for side in ("L", "R")
        ]
        eyes = [
            [
                o.data.shape_keys.key_blocks["Gaze." + axis].value
                - o.data.shape_keys.key_blocks["Gaze." + axis + ".negative"].value
                for axis in ("X", "Z")
            ]
            for o in irises
        ]
        assert np.allclose(blink, lids, atol=1e-5), (frame, lids)
        assert np.allclose(eyes, gaze, atol=1e-5), (frame, eyes)
        graph = bpy.context.evaluated_depsgraph_get()
        centers = []
        for obj in irises:
            evaluated = obj.evaluated_get(graph)
            centers.append(
                np.mean(
                    [evaluated.matrix_world @ v.co for v in evaluated.data.vertices],
                    axis=0,
                )[[0, 2]]
            )
            for gx in (-1, 0, 1):
                for gz in (-1, 0, 1):
                    if gx or gz:
                        expected = max(0, 1 - abs(gaze[0] - gx)) * max(
                            0, 1 - abs(gaze[1] - gz)
                        )
                        key = obj.data.shape_keys.key_blocks[f"Surface.{gx}.{gz}"]
                        assert np.isclose(key.value, expected, atol=1e-5), (
                            obj.name,
                            frame,
                            key.name,
                        )
        if frame == 1:
            neutral = np.array(centers)
        delta = np.array(centers) - neutral
        if any(gaze):
            assert np.all(delta * np.sign(gaze) > 1e-6), (frame, delta)
        samples.append(
            dict(
                frame=frame, blink=lids, gaze_L_R=eyes, iris_delta_xz_L_R=delta.tolist()
            )
        )
    (path.parent / "glb-check.json").write_text(
        json.dumps(
            dict(mesh_objects=len(meshes), animation_clips=1, samples=samples), indent=2
        )
    )


if __name__ == "__main__":
    verify(Path(sys.argv[sys.argv.index("--") + 1]).resolve())
