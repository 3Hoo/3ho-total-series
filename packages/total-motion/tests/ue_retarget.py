"""Build and exercise the in-place bidirectional IKRig fixtures in the isolated UE editor."""

import json
import re
from hashlib import sha256
from pathlib import Path

import unreal as u


def run(directory, profile_path, suffix):
    if (
        not u.Paths.get_project_file_path().endswith("/MotionQA/MotionQA.uproject")
        or u.get_editor_subsystem(u.LevelEditorSubsystem).is_in_play_in_editor()
    ):
        raise ValueError("expected isolated MotionQA outside play")
    if not re.fullmatch("[A-Za-z0-9]+", suffix):
        raise ValueError("alphanumeric test identifier required")
    raw = Path(profile_path).read_bytes()
    profile = json.loads(raw)
    output = Path(directory) / ("retarget" + suffix + ".json")
    if output.exists():
        raise FileExistsError(output)
    pairs = {a: b for a, b, c in profile["joints"] if b}
    if len(pairs) != 23 or len(set(pairs.values())) != 23:
        raise ValueError("expected 23 distinct joint pairs")
    meshes = [
        u.load_asset("/Game/TotalMotion/WalkE617/WalkCycle"),
        u.load_asset("/Game/TotalMotion/SomaA/SomaA"),
    ]
    animations = [
        u.load_asset("/Game/TotalMotion/WalkE617/WalkCycle_Anim"),
        u.load_asset("/Game/TotalMotion/SomaA/SomaA_Anim"),
    ]
    target = "/Game/TotalMotion/Pair" + suffix
    if u.EditorAssetLibrary.does_directory_exist(target):
        raise FileExistsError(target)
    tools = u.AssetToolsHelpers.get_asset_tools()
    rigs = []
    for side, mesh in enumerate(meshes):
        rig = tools.create_asset(
            "Rig" + str(side), target, u.IKRigDefinition, u.IKRigDefinitionFactory()
        )
        con = u.IKRigController.get_controller(rig)
        con.set_skeletal_mesh(mesh)
        con.set_retarget_root("Hips" if side else "pelvis")
        for first, last in [("Spine1", "Chest"), ("Neck1", "Head")] + [
            (p + a, p + b)
            for p in ["Left", "Right"]
            for a, b in [("Shoulder", "Shoulder"), ("Arm", "Hand"), ("Leg", "ToeBase")]
        ]:
            con.add_retarget_chain(
                first,
                first if side else pairs[first],
                last if side else pairs[last],
                "None",
            )
        rep = con.validate_ik_rig(mesh)
        if not rep.is_valid or rep.errors or len(con.get_retarget_chains()) != 8:
            raise ValueError(str(rep.errors))
        rigs.append(rig)
    rets = []
    for side in range(2):
        ret = tools.create_asset(
            "Transfer" + str(side), target, u.IKRetargeter, u.IKRetargetFactory()
        )
        ctl = u.IKRetargeterController.get_controller(ret)
        for role, index in [
            (u.RetargetSourceOrTarget.SOURCE, side),
            (u.RetargetSourceOrTarget.TARGET, 1 - side),
        ]:
            ctl.set_ik_rig(role, rigs[index])
            ctl.set_preview_mesh(role, meshes[index])
        ctl.add_default_ops()
        ctl.auto_map_chains(u.AutoMapChainType.EXACT, True)
        for k in range(ctl.get_num_retarget_ops()):
            op = ctl.get_op_controller(k)
            if isinstance(op, u.IKRetargetRootMotionController):
                ctl.set_retarget_op_enabled(k, False)
            if isinstance(op, u.IKRetargetFKChainsController):
                settings = op.get_settings()
                chains = list(settings.chains_to_retarget)
                for chain in chains:
                    chain.rotation_mode = u.FKChainRotationMode.ONE_TO_ONE
                settings.chains_to_retarget = chains
                op.set_settings(settings)
        rep = ctl.validate_retargeter(*[meshes[side], meshes[1 - side]])
        if not rep.is_ready or rep.errors or rep.ops_that_cannot_run:
            raise ValueError(str(rep.errors))
        rets.append(ret)

    def convert(seq, side, tag):
        source = u.EditorAssetLibrary.find_asset_data(seq.get_path_name())
        generated = u.IKRetargetBatchOperation.duplicate_and_retarget(
            [source],
            meshes[side],
            meshes[1 - side],
            rets[side],
            prefix=tag + "_",
            target_path=target,
            include_referenced_assets=False,
        )
        items = [
            a.get_asset()
            for a in generated
            if isinstance(a.get_asset(), u.AnimSequence)
        ]
        print("GENERATED", tag, [o.get_path_name() for o in items])
        (result,) = items
        if result.get_editor_property("skeleton") != meshes[
            1 - side
        ].get_editor_property("skeleton"):
            raise ValueError("wrong target skeleton")
        return result

    def capture(seq):
        opts = u.AnimPoseEvaluationOptions()
        opts.should_retarget = False
        opts.evaluation_type = u.AnimDataEvalType.RAW
        count = u.AnimationLibrary.get_num_frames(seq)
        if count != 32 or abs(seq.get_play_length() - 32 / 30) >= 1e-5:
            raise ValueError("unexpected frame count or duration")
        names = [str(n) for n in seq.get_anim_pose_at_frame(0, opts).get_bone_names()]

        def pack(t):
            p = t.translation
            q = t.rotation
            return [p.x, p.y, p.z, q.x, q.y, q.z, q.w]

        def frame(i):
            pose = seq.get_anim_pose_at_frame(i, opts)
            return [pack(pose.get_bone_pose(n, u.AnimPoseSpaces.WORLD)) for n in names]

        return {"path": seq.get_path_name(), "names": names, "poses": [frame(i) for i in range(count + 1)]}

    results = {}
    for side in range(2):
        source = animations[side]
        fwd = convert(source, side, "F" + str(side))
        back = convert(fwd, 1 - side, "B" + str(side))
        results[side] = [capture(s) for s in (source, fwd, back)]
    encoded = json.dumps({"profile_sha256": sha256(raw).hexdigest(), "runs": results}, allow_nan=False)
    with output.open("x", encoding="utf-8") as stream:
        stream.write(encoded)
