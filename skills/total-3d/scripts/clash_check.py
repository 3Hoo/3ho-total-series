"""Full-action inter-bone BVHTree clash check with rest-pose baseline subtraction.

Detects triangle intersections between mesh parts on different bones across all
sampled animation frames, automatically ignoring pairs that already touch or
overlap in the armature rest pose.

Usage:
  blender -b asset.blend -P clash_check.py -- [--armature RIG]
      [--actions Walk Attack] [--objects PartA PartB] [--exclude SkinMesh]
      [--step 2] [--eps 0.0] [--check-same-bone] [--out report.json]

MCP:
  import clash_check
  report = clash_check.run(armature="RIG", actions=["Walk"], step=2)

Exit code (CLI): 0 if pass, 1 if clashes detected or invalid input.
"""

import argparse
import json
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector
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
    bm = bmesh.new()
    try:
        bm.from_object(eval_ob, depsgraph)
        if not bm.faces:
            return None, None
        bm.transform(eval_ob.matrix_world)
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        xs = [v.co.x for v in bm.verts]
        ys = [v.co.y for v in bm.verts]
        zs = [v.co.z for v in bm.verts]
        aabb = (
            Vector((min(xs) - eps, min(ys) - eps, min(zs) - eps)),
            Vector((max(xs) + eps, max(ys) + eps, max(zs) + eps)),
        )
        bvh = BVHTree.FromBMesh(bm, epsilon=eps)
        return bvh, aabb
    finally:
        bm.free()


def _aabb_overlap(a, b) -> bool:
    return (
        a[0].x <= b[1].x
        and a[1].x >= b[0].x
        and a[0].y <= b[1].y
        and a[1].y >= b[0].y
        and a[0].z <= b[1].z
        and a[1].z >= b[0].z
    )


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
    step = max(1, int(step))
    frames = list(range(start, end + 1, step))
    if not frames or frames[-1] != end:
        frames.append(end)
    return frames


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
    arm = _find_armature(armature)
    meshes = _collect_meshes(arm, objects, set(exclude or ()))
    if len(meshes) < 2:
        raise ValueError(f"need at least 2 mesh objects to check clashes (found {len(meshes)})")

    owners = {ob.name: _single_bone_owner(ob, arm) for ob in meshes}
    pairs = _candidate_pairs(meshes, owners, check_same_bone=check_same_bone)
    target_actions = _resolve_actions(arm, actions)

    orig_pose_pos = arm.data.pose_position
    orig_frame = scene.frame_current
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
        dg = bpy.context.evaluated_depsgraph_get()
        rest_cache = {ob.name: _eval_bvh_and_aabb(ob, dg, eps) for ob in meshes}
        for a, b in pairs:
            bvh_a, box_a = rest_cache[a.name]
            bvh_b, box_b = rest_cache[b.name]
            if bvh_a and bvh_b and _aabb_overlap(box_a, box_b) and bvh_a.overlap(bvh_b):
                rest_pairs_ignored.add((a.name, b.name))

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

            for frame in frames:
                scene.frame_set(frame)
                dg = bpy.context.evaluated_depsgraph_get()
                cache = {ob.name: _eval_bvh_and_aabb(ob, dg, eps) for ob in meshes}
                for a, b in pairs:
                    if (a.name, b.name) in rest_pairs_ignored:
                        continue
                    bvh_a, box_a = cache[a.name]
                    bvh_b, box_b = cache[b.name]
                    if not (bvh_a and bvh_b and _aabb_overlap(box_a, box_b)):
                        continue
                    ov = bvh_a.overlap(bvh_b)
                    if ov:
                        clashes.append(
                            {
                                "action": act_name,
                                "frame": frame,
                                "a": a.name,
                                "b": b.name,
                                "overlaps": len(ov),
                            }
                        )
    finally:
        arm.data.pose_position = orig_pose_pos
        if orig_ad is not None:
            orig_ad.action = orig_action
            if hasattr(orig_ad, "action_slot"):
                try:
                    orig_ad.action_slot = orig_slot
                except Exception:
                    pass
        scene.frame_set(orig_frame)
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
    parser = argparse.ArgumentParser(description="Full-action inter-bone BVHTree clash checker.")
    parser.add_argument("--armature", help="Target armature object name (auto-detected if sole armature)")
    parser.add_argument("--actions", nargs="+", help="Action names to test (default: all linked actions)")
    parser.add_argument("--objects", nargs="+", help="Explicit mesh object names to check")
    parser.add_argument("--exclude", nargs="+", default=[], help="Mesh object names to exclude")
    parser.add_argument("--step", type=int, default=1, help="Frame stride (default: 1)")
    parser.add_argument("--eps", type=float, default=0.0, help="BVH overlap epsilon in meters (default: 0.0)")
    parser.add_argument("--check-same-bone", action="store_true", help="Also check pairs riding the exact same bone")
    parser.add_argument("--out", type=Path, help="Optional JSON report output path")
    return parser.parse_args(argv)


def main() -> int:
    try:
        args = _parse_cli_args()
        report = run(
            armature=args.armature,
            actions=args.actions,
            objects=args.objects,
            exclude=args.exclude,
            step=args.step,
            eps=args.eps,
            check_same_bone=args.check_same_bone,
        )
    except Exception as exc:
        print(json.dumps({"pass": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload, encoding="utf-8")
    print(payload)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
