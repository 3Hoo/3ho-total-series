import argparse
import json
import re
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from face_head.contracts import POSES, STYLES, approve, digest, pinned, target, text


def record(root, path):
    return {"path": path.resolve().relative_to(root.resolve()).as_posix(), "sha256": digest(path)}


def coordinates(matrix, points):
    return np.asarray([list(matrix @ point.co) for point in points], dtype=np.float32)


def face_arrays(mesh):
    faces = [tuple(poly.vertices) for poly in mesh.polygons]
    offsets = np.concatenate(([0], np.cumsum([len(face) for face in faces]))).astype(np.int64)
    indices = np.fromiter((index for face in faces for index in face), dtype=np.int64)
    return offsets, indices


def evaluated_frames(scene, head, frames, offsets, indices):
    if not isinstance(frames, dict) or "neutral" not in frames or not set(frames) <= {"neutral", *POSES}:
        raise ValueError("rig_frames requires a neutral frame and optional named expression frames")
    if any(type(frame) is not int for frame in frames.values()) or len(set(frames.values())) != len(frames):
        raise ValueError("Use distinct integer frames for each authored pose")
    sculpt_level = [modifier for modifier in head.modifiers if modifier.type == "SUBSURF" and modifier.show_viewport]
    for modifier in sculpt_level:
        modifier.show_viewport = False
    result = {}
    try:
        for role, frame in frames.items():
            scene.frame_set(frame)
            depsgraph = bpy.context.evaluated_depsgraph_get()
            evaluated = head.evaluated_get(depsgraph)
            mesh = evaluated.to_mesh()
            try:
                posed_offsets, posed_indices = face_arrays(mesh)
                if (len(mesh.vertices) != len(head.data.vertices)
                    or not np.array_equal(posed_offsets, offsets)
                    or not np.array_equal(posed_indices, indices)):
                    raise ValueError(f"{role}: evaluation changed canonical connectivity")
                result[role] = coordinates(evaluated.matrix_world, mesh.vertices)
            finally:
                evaluated.to_mesh_clear()
    finally:
        for modifier in sculpt_level:
            modifier.show_viewport = True
        scene.frame_set(frames["neutral"])
    return result.pop("neutral"), result


def standalone_shapes(head, pose_map):
    mesh = head.data
    keys = mesh.shape_keys
    basis = keys.reference_key if keys else None
    poses = {}
    if pose_map:
        if keys is None or not keys.use_relative:
            raise ValueError("Export expects relative shape keys authored on the neutral Basis")
        if keys.animation_data and any(f.data_path.startswith("key_blocks[") for f in keys.animation_data.drivers):
            raise ValueError("Driven shape keys are rig correctives; use named rig_frames instead")
        for role, name in pose_map.items():
            key = keys.key_blocks[name]
            if key == basis or key.relative_key != basis or key.vertex_group:
                raise ValueError(f"{name}: bake to a standalone Basis-relative pose without a vertex group")
            poses[role] = coordinates(head.matrix_world, key.data)
    rest = coordinates(head.matrix_world, basis.data if basis else mesh.vertices)
    return rest, poses


def export(args):
    root = args.request.resolve().parent
    req = json.loads(args.request.read_text(encoding="utf-8"))
    template = req.get("kind") == "template"
    if req.get("kind") not in {"template", "case"}:
        raise ValueError("Request kind must be template or case")
    cid = req["id"]
    if not isinstance(cid, str) or re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", cid) is None:
        raise ValueError("Invalid case ID")
    if not text(req.get("family")):
        raise ValueError("A template or case must declare its source family")
    split = req.get("split")
    if not template and (split not in ("train", "val") or req["style"] not in STYLES):
        raise ValueError("A case requires a supported split and style")
    approve(req["approval"], "model-selection" if split == "val" and not template else "train")
    source = pinned(root, req["source"])
    out = root / "registered" / cid
    out.resolve().relative_to(root)
    if out.exists():
        raise ValueError(f"Refusing to overwrite {out}")
    if source.suffix.lower() != ".blend":
        raise ValueError("Expected a curated .blend")
    bpy.ops.wm.open_mainfile(filepath=str(source), use_scripts=False)
    scene = bpy.data.scenes[req["scene"]]
    head = scene.objects[req["head"]]
    if head.type != "MESH":
        raise ValueError("The registered head must be a mesh object")
    if bpy.context.scene != scene:
        raise ValueError("Curated source must open on its specified scene")
    if bpy.context.object and bpy.context.object.mode == "EDIT":
        bpy.ops.object.mode_set(mode="OBJECT")
    if "poses" in req and "rig_frames" in req:
        raise ValueError("Choose either standalone poses or evaluated rig_frames")
    offsets, indices = face_arrays(head.data)
    if "rig_frames" in req:
        rest, poses = evaluated_frames(scene, head, req["rig_frames"], offsets, indices)
    else:
        pose_map = req.get("poses", {})
        if not isinstance(pose_map, dict) or not set(pose_map) <= set(POSES):
            raise ValueError("Unrecognized pose label")
        rest, poses = standalone_shapes(head, pose_map)
    if template and set(poses) != set(POSES):
        raise ValueError("Template requires all four authored poses")
    cameras = req.get("cameras", [])
    if not template and not cameras:
        raise ValueError("A case requires one or more authored beauty cameras")
    if len(set(cameras)) != len(cameras):
        raise ValueError("Repeated camera")
    for name in cameras:
        if scene.objects[name].type != "CAMERA":
            raise ValueError(f"{name}: not a camera")
    out.mkdir(parents=True)
    result = out / "target.npz"
    with result.open("xb") as handle:
        np.savez(handle, vertices=rest, offsets=offsets, indices=indices, **poses)
    target(result)
    output = record(root, result)
    if template:
        fragment = {"template": output | {k: req[k] for k in ("approval", "source", "family")}}
    else:
        scene.render.image_settings.file_format = "PNG"
        scene.render.use_file_extension = True
        images = []
        for i, name in enumerate(cameras):
            path = out / f"view-{i:02}.png"
            scene.camera = scene.objects[name]
            scene.render.filepath = str(path)
            bpy.ops.render.render(scene=scene.name, write_still=True)
            images.append(record(root, path))
        fragment = {
            "case": {key: req[key] for key in ("id", "family", "split", "style", "source", "approval")}
            | {"target": output, "renders": images}
        }
    (out / "fragment.json").write_text(json.dumps(fragment, indent=2) + "\n", encoding="utf-8")
    print(f"FACE_HEAD_BLENDER_EXPORT_OK {out}")


def preview(args):
    if args.out.exists() or args.out.suffix.lower() != ".blend":
        raise ValueError("Expected a new .blend preview path")
    (rest, offsets, indices), values, mask = target(args.input)
    if not mask.all():
        raise ValueError("Preview input needs four valid pose meshes")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mesh = bpy.data.meshes.new("FaceHead")
    mesh.from_pydata(rest.tolist(), [], [face.tolist() for face in np.split(indices, offsets[1:-1])])
    mesh.update()
    obj = bpy.data.objects.new("FaceHead", mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.shape_key_add(name="Basis")
    for role, delta in zip(POSES, values[1:]):
        key = obj.shape_key_add(name=role)
        key.data.foreach_set("co", np.ascontiguousarray(rest.reshape(-1) + delta))
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.out.resolve()))


def main():
    parser = argparse.ArgumentParser(description="FaceHead Blender bridge")
    actions = parser.add_subparsers(dest="command", required=True)
    source = actions.add_parser("export")
    source.add_argument("--request", type=Path, required=True)
    view = actions.add_parser("preview")
    view.add_argument("--input", type=Path, required=True)
    view.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    {"export": export, "preview": preview}[args.command](args)


if __name__ == "__main__":
    main()
