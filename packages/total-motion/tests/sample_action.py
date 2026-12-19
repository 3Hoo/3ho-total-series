import json
import sys
from pathlib import Path

import bpy


def pose(matrices):
    rotations, offsets = [], []
    for matrix in matrices:
        offset, q, scale = matrix.decompose()
        assert max(abs(s - 1) for s in scale) < 2e-5
        offsets.append(list(offset))
        rotations.append([q.x, q.y, q.z, q.w])
    return {"translation_m": offsets, "rotation_xyzw": rotations}


source, out = map(Path, sys.argv[-2:])
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = 24
bpy.ops.import_scene.gltf(filepath=str(source), disable_bone_shape=True)
rig, = [obj for obj in scene.objects if obj.type == "ARMATURE"]
action = rig.animation_data.action
start, end = map(round, action.frame_range)
frames = range(start, end + 1)
bones = list(rig.pose.bones)
names = [b.name for b in bones]
parents = [names.index(b.parent.name) if b.parent else -1 for b in bones]


def local(world):
    return pose([world[p].inverted() @ m if p >= 0 else m for p, m in zip(parents, world)])


rest_world = [rig.matrix_world @ b.bone.matrix_local for b in bones]
rest = local(rest_world)
(out / "rest.json").write_text(json.dumps([[list(row) for row in m] for m in rest_world]))
samples = []
worlds = []
for frame in frames:
    scene.frame_set(frame)
    world = [rig.matrix_world @ b.matrix for b in bones]
    worlds.append([[list(row) for row in m] for m in world])
    samples.append(local(world))
clip = {
    "schema": "total.motion.clip/1",
    "source": {"format": "glTF", "version": "2.0"},
    "axes": {"up": "+Z", "front": "-Y", "unit": "m"},
    "skeleton": {"names": names, "parents": parents},
    "rest": rest,
    "time_s": [i / 24 for i in frames],
    "local": {key: [sample[key] for sample in samples] for key in rest},
    "contacts": {},
    "channels": {},
}
(out / "clip.json").write_text(json.dumps(clip, separators=(",", ":")), encoding="utf-8")
(out / "worlds.json").write_text(json.dumps(worlds), encoding="utf-8")
