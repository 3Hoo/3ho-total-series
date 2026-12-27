"""World-space BVH checks in Blender.

Timeline mode checks all pairs between explicit mesh groups, including the first
pose. Action mode checks inter-bone pairs minus the armature rest-pose baseline.

Usage:
  blender -b asset.blend -P clash_check.py -- [--armature RIG]
      [--actions Walk Attack] [--objects PartA PartB] [--exclude SkinMesh]
      [--step 2] [--eps 0.0] [--check-same-bone] [--out report.json]

  blender -b asset.blend -P clash_check.py -- --timeline 0 120 --group Body Trim --group Lid
  blender -b --factory-startup -P clash_check.py -- --glb asset.glb --fps 30
      --timeline 0 120 --group Body Trim --group Lid

MCP:
  import clash_check
  report = clash_check.run(armature="RIG", actions=["Walk"], step=2)

Exit code (CLI): 0 if pass, 1 if clashes detected or invalid input.
"""

import argparse
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

COLLISION_PREFIXES = ("UBX_", "UCP_", "USP_", "UCX_")
IGNORED_COLLECTION_TOKENS = ("bake_only", "hp_bake_only", "cutters", "collision")


def _find_armature(name: str | None):
    if name:
        ob = bpy.data.objects.get(name)
        if ob is None or ob.type != "ARMATURE":
            raise ValueError(f"armature not found: {name}")
        return ob
    arms = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    if len(arms) == 1:
        return arms[0]
    if not arms:
        raise ValueError("no armature found in scene")
    raise ValueError(f"multiple armatures found ({[a.name for a in arms]}); pass --armature")


def _in_ignored_collection(ob) -> bool:
    for coll in ob.users_collection:
        lname = coll.name.lower()
        if any(tok in lname for tok in IGNORED_COLLECTION_TOKENS):
            return True
    return False


def _bound_to_armature(ob, arm) -> bool:
    if ob.parent == arm:
        return True
    for mod in ob.modifiers:
        if mod.type == "ARMATURE" and mod.object == arm:
            return True
    return False


def _collect_meshes(arm, objects: list[str] | None, exclude: set[str]):
    if objects:
        selected = []
        for name in objects:
            ob = bpy.data.objects.get(name)
            if ob is None or ob.type != "MESH":
                raise ValueError(f"mesh object not found: {name}")
            if ob.name not in exclude:
                selected.append(ob)
        return selected

    out = []
    for ob in list(bpy.context.scene.objects):
        if ob.type != "MESH" or ob.name in exclude or ob.hide_viewport:
            continue
        if ob.name.startswith(COLLISION_PREFIXES) or _in_ignored_collection(ob):
            continue
        if _bound_to_armature(ob, arm):
            out.append(ob)
    return sorted(out, key=lambda o: o.name)


def _single_bone_owner(ob, arm) -> str | None:
    if ob.parent == arm and ob.parent_type == "BONE" and ob.parent_bone:
        return ob.parent_bone
    arm_bones = set(arm.data.bones.keys())
    used = set()
    vg_names = {vg.index: vg.name for vg in ob.vertex_groups}
    for v in ob.data.vertices:
        for g in v.groups:
            if g.weight > 1e-4:
                bname = vg_names.get(g.group)
                if bname in arm_bones:
                    used.add(bname)
                    if len(used) > 1:
                        return None
    return next(iter(used)) if len(used) == 1 else None


def _eval_bvh_and_aabb(ob, depsgraph, eps: float):
    eval_ob = ob.evaluated_get(depsgraph)
    mesh = eval_ob.data
    if not mesh.loop_triangles:
        raise ValueError(f"{ob.name}: no evaluated triangles at frame {depsgraph.scene.frame_current}")
    positions = np.empty((len(mesh.vertices), 3), dtype=np.float32)
    mesh.vertices.foreach_get("co", positions.ravel())
    transform = np.asarray(eval_ob.matrix_world)
    points = positions @ transform[:3, :3].T + transform[:3, 3]
    if not np.isfinite(points).all():
        raise ValueError(f"{ob.name}: non-finite world coordinates")
    triangles = np.empty((len(mesh.loop_triangles), 3), dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", triangles.ravel())
    bounds = (points.min(axis=0) - eps, points.max(axis=0) + eps)
    return BVHTree.FromPolygons(points, triangles, all_triangles=True, epsilon=eps), bounds


def _aabb_overlap(a, b) -> bool:
    return bool(np.all(a[0] <= b[1]) and np.all(a[1] >= b[0]))


def _intersections(pairs, eps):
    dg = bpy.context.evaluated_depsgraph_get()
    objects = {ob for pair in pairs for ob in pair}
    cache = {ob.name: _eval_bvh_and_aabb(ob, dg, eps) for ob in objects}
    for a, b in pairs:
        tree_a, box_a = cache[a.name]
        tree_b, box_b = cache[b.name]
        if _aabb_overlap(box_a, box_b):
            count = len(tree_a.overlap(tree_b))
            if count:
                yield a.name, b.name, count


def _sweep(scene, pairs, frames, name, eps):
    for frame in frames:
        scene.frame_set(frame)
        for a, b, count in _intersections(pairs, eps):
            yield {"action": name, "frame": frame, "a": a, "b": b, "overlaps": count}


def _candidate_pairs(obs, owners: dict[str, str | None], check_same_bone: bool):
    pairs = []
    for i in range(len(obs)):
        for j in range(i + 1, len(obs)):
            a, b = obs[i], obs[j]
            oa, ob_ = owners.get(a.name), owners.get(b.name)
            if not check_same_bone and oa is not None and oa == ob_:
                continue
            pairs.append((a, b))
    return pairs


def _assign_action(arm, action):
    if arm.animation_data is None:
        arm.animation_data_create()
    ad = arm.animation_data
    ad.action = action
    if action is not None and hasattr(action, "slots") and hasattr(ad, "action_slot"):
        slots = [s for s in action.slots if getattr(s, "target_id_type", "OBJECT") == "OBJECT"]
        if slots:
            preferred = next((s for s in slots if getattr(s, "name_display", "") == arm.name), slots[0])
            try:
                ad.action_slot = preferred
            except Exception:
                pass


def _resolve_actions(arm, action_names: list[str] | None):
    if action_names:
        resolved = []
        for name in action_names:
            act = bpy.data.actions.get(name)
            if act is None:
                raise ValueError(f"action not found: {name}")
            resolved.append(act)
        return resolved

    found = []
    if arm.animation_data:
        if arm.animation_data.action:
            found.append(arm.animation_data.action)
        for track in arm.animation_data.nla_tracks:
            for strip in track.strips:
                if strip.action and strip.action not in found:
                    found.append(strip.action)
    if not found and bpy.data.actions:
        found = list(bpy.data.actions)
    return found


def _frame_range(action, scene) -> tuple[int, int]:
    if action is None:
        return int(scene.frame_start), int(scene.frame_end)
    f0, f1 = action.frame_range
    start, end = int(round(f0)), int(round(f1))
    if end < start:
        return int(scene.frame_start), int(scene.frame_end)
    return start, end


def _sample_frames(start: int, end: int, step: int) -> list[int]:
    if step < 1 or end < start:
        raise ValueError("expected start <= end and a positive frame stride")
    frames = list(range(start, end + 1, step))
    if not frames or frames[-1] != end:
        frames.append(end)
    return frames


def run_timeline(groups: list[list[str]], start: int, end: int, step: int = 1) -> dict:
    """Check the evaluated scene as-is, without changing actions or subtracting rest contacts."""
    if len(groups) < 2 or any(not group for group in groups):
        raise ValueError("provide at least two nonempty mesh groups")
    scene = bpy.context.scene
    frames = _sample_frames(start, end, step)
    parts = {}
    pairs = []
    for group in groups:
        previous = list(parts.values())
        for name in group:
            if name in parts:
                raise ValueError(f"duplicate mesh in groups: {name}")
            ob = bpy.context.view_layer.objects.get(name)
            if ob is None or ob.type != "MESH" or not ob.visible_get():
                raise ValueError(f"mesh unavailable in active view layer: {name}")
            parts[name] = ob
            pairs.extend((a, ob) for a in previous)
    frame, subframe = scene.frame_current, scene.frame_subframe
    try:
        clashes = list(_sweep(scene, pairs, frames, "<scene>", 0.0))
    finally:
        scene.frame_set(frame, subframe=subframe)
    return {
        "pass": not clashes,
        "groups": groups,
        "checked_objects": list(parts),
        "pairs_per_frame": len(pairs),
        "fps": scene.render.fps / scene.render.fps_base,
        "sampled_frames": frames,
        "clash_count": len(clashes),
        "clashes": clashes,
    }


def run(
    armature: str | None = None,
    actions: list[str] | None = None,
    objects: list[str] | None = None,
    exclude: list[str] | None = None,
    step: int = 1,
    eps: float = 0.0,
    check_same_bone: bool = False,
) -> dict:
    scene = bpy.context.scene
    if not math.isfinite(eps) or eps < 0:
        raise ValueError("eps must be finite and nonnegative")
    arm = _find_armature(armature)
    meshes = _collect_meshes(arm, objects, set(exclude or ()))
    if len(meshes) < 2:
        raise ValueError(f"need at least 2 mesh objects to check clashes (found {len(meshes)})")

    owners = {ob.name: _single_bone_owner(ob, arm) for ob in meshes}
    pairs = _candidate_pairs(meshes, owners, check_same_bone=check_same_bone)
    target_actions = _resolve_actions(arm, actions)

    orig_pose_pos = arm.data.pose_position
    orig_frame, orig_subframe = scene.frame_current, scene.frame_subframe
    orig_ad = arm.animation_data
    orig_action = orig_ad.action if orig_ad else None
    orig_slot = getattr(orig_ad, "action_slot", None) if orig_ad else None

    rest_pairs_ignored: set[tuple[str, str]] = set()
    clashes: list[dict] = []
    actions_checked: list[dict] = []

    try:
        # 1. Capture rest-pose baseline overlaps.
        arm.data.pose_position = "REST"
        bpy.context.view_layer.update()
        rest_pairs_ignored.update((a, b) for a, b, _ in _intersections(pairs, eps))
        pairs = [(a, b) for a, b in pairs if (a.name, b.name) not in rest_pairs_ignored]

        # 2. Sweep posed frames across actions (or current timeline if no actions).
        arm.data.pose_position = "POSE"
        sweep_targets = target_actions if target_actions else [None]
        for act in sweep_targets:
            if act is not None:
                _assign_action(arm, act)
            start, end = _frame_range(act, scene)
            frames = _sample_frames(start, end, step)
            act_name = act.name if act is not None else "<scene>"
            actions_checked.append({"name": act_name, "frame_start": start, "frame_end": end, "sampled": len(frames)})

            clashes.extend(_sweep(scene, pairs, frames, act_name, eps))
    finally:
        arm.data.pose_position = orig_pose_pos
        if orig_ad is not None:
            orig_ad.action = orig_action
            if hasattr(orig_ad, "action_slot"):
                try:
                    orig_ad.action_slot = orig_slot
                except Exception:
                    pass
        scene.frame_set(orig_frame, subframe=orig_subframe)
        bpy.context.view_layer.update()

    return {
        "pass": len(clashes) == 0,
        "armature": arm.name,
        "checked_objects": [ob.name for ob in meshes],
        "bone_owners": owners,
        "rest_pairs_ignored": [list(p) for p in sorted(rest_pairs_ignored)],
        "actions_checked": actions_checked,
        "clash_count": len(clashes),
        "clashes": clashes,
    }


def _parse_cli_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description="World-space triangle intersections at sampled frames.")
    parser.add_argument("--timeline", nargs=2, type=int, metavar=("START", "END"), help="Inclusive scene range")
    parser.add_argument("--group", action="append", nargs="+", help="Mesh names; only test between groups")
    parser.add_argument("--glb", type=Path, help="Import into a fresh background process for --timeline")
    parser.add_argument("--fps", type=int, help="Set frame rate before GLB import")
    parser.add_argument("--armature", help="Target armature object name (auto-detected if sole armature)")
    parser.add_argument("--actions", nargs="+", help="Action names to test (default: all linked actions)")
    parser.add_argument("--objects", nargs="+", help="Explicit mesh object names to check")
    parser.add_argument("--exclude", nargs="+", default=[], help="Mesh object names to exclude")
    parser.add_argument("--step", type=int, default=1, help="Frame stride (default: 1)")
    parser.add_argument("--eps", type=float, default=0.0, help="BVH overlap epsilon in meters (default: 0.0)")
    parser.add_argument("--check-same-bone", action="store_true", help="Also check pairs riding the exact same bone")
    parser.add_argument("--out", type=Path, help="Optional JSON report output path")
    return parser.parse_args(argv)


def _check(args):
    if args.timeline is not None:
        if args.armature or args.actions or args.objects or args.exclude or args.check_same_bone or args.eps:
            raise ValueError("--timeline uses --group, not armature/action options")
        if args.glb is not None:
            if not bpy.app.background or bpy.data.filepath:
                raise ValueError("--glb requires a separate background Blender without a .blend")
            if args.fps is None or args.fps <= 0:
                raise ValueError("--glb requires a positive --fps")
            source = args.glb.resolve(strict=True)
            if source.suffix.lower() != ".glb":
                raise ValueError("expected a GLB file")
            bpy.ops.wm.read_factory_settings(use_empty=True)
            render = bpy.context.scene.render
            render.fps = args.fps
            render.fps_base = 1
            if render.fps != args.fps or "FINISHED" not in bpy.ops.import_scene.gltf(filepath=str(source)):
                raise ValueError("GLB import failed at the requested frame rate")
        elif args.fps is not None:
            raise ValueError("--fps is only for GLB import")
        return run_timeline(args.group or [], *args.timeline, step=args.step)
    if args.group or args.glb is not None or args.fps is not None:
        raise ValueError("--group, --glb and --fps require --timeline START END")
    return run(
        armature=args.armature, actions=args.actions, objects=args.objects, exclude=args.exclude,
        step=args.step, eps=args.eps, check_same_bone=args.check_same_bone,
    )


def main() -> int:
    args = _parse_cli_args()
    if args.out and args.out.exists():
        sources = [Path(p) for p in (args.glb, bpy.data.filepath) if p]
        if any(p.exists() and p.samefile(args.out) for p in sources):
            print("--out cannot overwrite the source asset", file=sys.stderr)
            return 1
    try:
        report = _check(args)
    except Exception as exc:
        report = {"pass": False, "error": str(exc)}

    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload, encoding="utf-8")
    print(payload, file=sys.stderr if "error" in report else sys.stdout)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
