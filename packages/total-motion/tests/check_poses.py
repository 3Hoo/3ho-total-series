import json
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion

source, result, out = map(Path, sys.argv[-3:])
data = json.loads(result.read_bytes())
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = 24
bpy.ops.import_scene.gltf(filepath=str(source), disable_bone_shape=True)
rig, = [obj for obj in scene.objects if obj.type == "ARMATURE"]
bones = [rig.pose.bones[n] for n in data["skeleton"]["names"]]


def capture():
    return [[list(row) for row in rig.matrix_world @ b.matrix] for b in bones]


original = []
for t in data["time_s"]:
    scene.frame_set(round(t * 24))
    original.append(capture())
rig.animation_data_clear()
inverse_rest = []
for b in bones:
    parent = b.parent.bone.matrix_local if b.parent else rig.matrix_world.inverted()
    inverse_rest.append(b.bone.matrix_local.inverted() @ parent)
solved = []
for translations, rotations in zip(data["local"]["translation_m"], data["local"]["rotation_xyzw"], strict=True):
    for bone, rest, t, (x, y, z, w) in zip(bones, inverse_rest, translations, rotations, strict=True):
        bone.matrix_basis = rest @ Matrix.LocRotScale(t, Quaternion((w, x, y, z)), None)
    bpy.context.view_layer.update()
    solved.append(capture())
out.write_text(json.dumps({"original": original, "solved": solved}))
