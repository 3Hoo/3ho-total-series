"""Run the walking regression in an isolated UE 5.9 editor via PythonScriptingTools."""

import hashlib
import json
import re
import traceback
from pathlib import Path

import unreal as u


def run(directory, expected_sha256, suffix):
    mesh_path = "/Game/TotalMotion/WalkE617/WalkCycle"
    animation_path = mesh_path + "_Anim"
    qa = Path(directory)
    if not re.fullmatch("[a-zA-Z0-9]+", suffix):
        raise ValueError("use an unused alphanumeric test name")
    output = qa / ("capture" + suffix + ".json")
    handoff = (qa / "handoff.json").read_bytes()
    if hashlib.sha256(handoff).hexdigest() != expected_sha256:
        raise ValueError("handoff mismatch")
    plan = json.loads(handoff)
    source = (qa / "move.json").read_bytes()
    if hashlib.sha256(source).hexdigest() != plan["validation"]["clip_sha256"]:
        raise ValueError("clip mismatch")
    clip = json.loads(source)
    times = plan["time_s"]
    folder = "/Game/TotalMotion/Regression" + suffix + "/"
    level = u.get_editor_subsystem(u.LevelEditorSubsystem)
    engine = u.get_editor_subsystem(u.UnrealEditorSubsystem)
    if (
        level.is_in_play_in_editor()
        or engine.get_editor_world().get_path_name() != "/Engine/Maps/Entry.Entry"
        or not u.Paths.get_project_file_path().endswith("/MotionQA/MotionQA.uproject")
    ):
        raise ValueError("expected an idle isolated MotionQA editor on Entry")
    if output.exists() or u.EditorAssetLibrary.does_directory_exist(folder.rstrip("/")):
        raise FileExistsError(suffix)
    content = Path(u.Paths.convert_relative_path_to_full(u.Paths.project_content_dir()))
    fixture = {
        mesh_path: "099f070c86d542caaf57d2210e0c0c71ce8fe529cbfc9095b6eda180242ad29c",
        animation_path: "e5e9a280dfe093ac894b6e6ee2bf88e782bb74e7c95664d130d3445eceefe1ab",
        mesh_path + "_Skeleton": "d39a60d1702773a17878bfff146617f8b2f30b8b64b798c93d3dffd6b3be5383",
    }
    def check_fixture():
        dirty = {str(p.get_name()) for p in u.EditorLoadingAndSavingUtils.get_dirty_content_packages()}
        for package, digest in fixture.items():
            path = content / (package.removeprefix("/Game/") + ".uasset")
            if package in dirty or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError("changed imported walk fixture")

    check_fixture()
    skin = u.load_asset(mesh_path)
    original = u.load_asset(animation_path)
    if (not isinstance(skin, u.SkeletalMesh) or not isinstance(original, u.AnimSequence)
            or skin.get_editor_property("skeleton") != original.get_editor_property("skeleton")
            or len(times) != 33 or clip["time_s"] != times
            or u.AnimationLibrary.get_num_frames(original) != 32
            or [str(n) for n in original.get_anim_pose_at_frame(0, u.AnimPoseEvaluationOptions()).get_bone_names()]
            != clip["skeleton"]["names"]):
        raise ValueError("expected the imported walk and matching skeleton")
    seq = u.EditorAssetLibrary.duplicate_asset(animation_path, folder + "Moving" + suffix)
    idx = clip["skeleton"]["names"].index(plan["root"])
    positions = [
        u.Vector(x * 100, -y * 100, z * 100)
        for x, y, z in (row[idx] for row in clip["local"]["translation_m"])
    ]
    options = u.AnimPoseEvaluationOptions()
    options.evaluation_type = u.AnimDataEvalType.RAW
    roots = [original.get_anim_pose_at_frame(i, options).get_bone_pose(plan["root"]) for i in range(len(times))]
    ok = seq.controller.set_bone_track_keys(
        plan["root"],
        positions,
        [t.rotation for t in roots],
        [t.scale3d for t in roots],
        False,
    )
    if not ok:
        raise ValueError("root track rejected")
    seq.set_editor_property("enable_root_motion", True)
    lib = u.AnimationLibrary

    def montage(name, warp):
        f = u.AnimMontageFactory()
        f.source_animation = seq
        f.target_skeleton = seq.get_editor_property("skeleton")
        m = u.AssetToolsHelpers.get_asset_tools().create_asset(
            name + suffix, folder.rstrip("/"), u.AnimMontage, f
        )
        if abs(m.get_play_length() - times[-1]) >= 1e-5:
            raise ValueError("duration mismatch")
        for k in ("blend_in", "blend_out"):
            a = m.get_editor_property(k)
            a.set_editor_property("blend_time", 0.0)
            m.set_editor_property(k, a)
        lib.add_animation_notify_track(m, "Steps")
        for e in plan["controls"]["events"]:
            marker = lib.add_animation_notify_event(
                m, "Steps", e["time_s"], u.AnimNotify_PlayMontageNotify
            )
            marker.set_editor_property("notify_name", e["id"])
        if warp:
            (spec,) = plan["controls"]["warps"]
            lib.add_animation_notify_track(m, "Warp")
            zone = lib.add_animation_notify_state_event(
                m,
                "Warp",
                spec["start_s"],
                spec["end_s"] - spec["start_s"],
                u.AnimNotifyState_MotionWarping,
            )
            mod = zone.get_editor_property("root_motion_modifier")
            if not isinstance(mod, u.RootMotionModifier_SkewWarp):
                raise ValueError("expected SkewWarp modifier")
            mod.warp_target_name = spec["target"]
            mod.warp_rotation = False
            mod.ignore_z_axis = True
        print(
            "MONTAGE",
            m.get_path_name(),
            m.get_play_length(),
            m.get_num_sections(),
            m.get_section_name(0),
        )
        return m

    normal = montage("Travel", False)
    warped = montage("Reach", True)
    actors = u.get_editor_subsystem(u.EditorActorSubsystem)
    if u.GameplayStatics.get_all_actors_with_tag(engine.get_editor_world(), "MotionProbe" + suffix):
        raise ValueError("probe tag already in use")
    state = {"t": 0, "playing": False, "done": False, "step": 0, "cycles": 0, "prev": 0.0}
    report = {
        "events": [], "frames": [], "handoff_sha256": expected_sha256,
        "engine": u.SystemLibrary.get_engine_version(), "origins": [],
    }

    def notify(name):
        ai = state["ai"]
        report["events"].append(
            [
                state["step"],
                str(name),
                float(ai.montage_get_position(state["asset"])),
                len(report["frames"]),
            ]
        )

    def play(m, cycle):
        c = state["character"]
        c.mesh.play_animation(m, False)
        ai = c.mesh.get_anim_instance()
        state.update(asset=m, ai=ai)
        ai.set_root_motion_mode(u.RootMotionMode.ROOT_MOTION_FROM_MONTAGES_ONLY)
        proxy = u.PlayMontageCallbackProxy.get_default_object().call_method(
            "CreateProxyObjectForPlayMontage", args=(c.mesh, m, 1.0, 0.0, "None", True)
        )
        if not ai.montage_is_playing(m):
            raise RuntimeError("montage did not start")
        state["proxy"] = proxy
        proxy.on_notify_begin.add_callable(notify)
        if cycle:
            ai.montage_set_next_section(m.get_section_name(0), m.get_section_name(0), m)
        origin = c.get_actor_location()
        report["origins"].append([origin.x, origin.y, origin.z])
        print(
            "START", m.get_name(), ai.montage_is_playing(m), str(c.get_actor_location())
        )

    def stop():
        state["done"] = True
        level.editor_request_end_play()

    def tick(dt):
        state["t"] += dt
        if state["playing"] and not level.is_in_play_in_editor():
            u.unregister_slate_post_tick_callback(handle)
            actors.destroy_actor(actor)
            check_fixture()
            report["verified_packages"] = fixture
            encoded = json.dumps(report, allow_nan=False)
            with output.open("x", encoding="utf-8") as f:
                f.write(encoded)
            return
        try:
            if state["done"]:
                return
            if state["t"] > 15:
                raise RuntimeError("timeout")
            if not level.is_in_play_in_editor() or state["t"] < 0.2:
                return
            world = engine.get_game_world()
            if not world:
                return
            state["playing"] = True
            if "character" not in state:
                (c,) = u.GameplayStatics.get_all_actors_with_tag(
                    world, "MotionProbe" + suffix
                )
                state["character"] = c
                c.character_movement.set_movement_mode(u.MovementMode.MOVE_FLYING)
                c.character_movement.set_editor_property(
                    "run_physics_with_no_controller", True
                )
                c.character_movement.set_editor_property(
                    "braking_deceleration_flying", 10000.0
                )
                w = c.call_method(
                    "AddComponentByClass",
                    args=(
                        u.MotionWarpingComponent.static_class(),
                        False,
                        u.Transform(),
                        False,
                    ),
                )
                state["warp"] = w
                play(normal, True)
                return
            ai, m, c = state["ai"], state["asset"], state["character"]
            p = ai.montage_get_position(m)
            loc = c.get_actor_location()
            report["frames"].append(
                [
                    state["step"],
                    p,
                    loc.x,
                    loc.y,
                    loc.z,
                    float(dt),
                    ai.montage_is_playing(m),
                ]
            )
            if state["step"] == 0 and ai.montage_is_playing(m):
                if p < state["prev"]:
                    state["cycles"] += 1
                    if state["cycles"] == 2:
                        ai.montage_set_next_section(m.get_section_name(0), "None", m)
                state["prev"] = p
            if not ai.montage_is_playing(m):
                if state["step"] == 0:
                    state["step"] = 1
                    state["warp"].add_or_update_warp_target_from_location(
                        plan["controls"]["warps"][0]["target"],
                        loc + u.Vector(0, 89.3, 0),
                    )
                    play(warped, False)
                else:
                    stop()
        except Exception:  # noqa: BLE001 - a Slate callback must terminate PIE on any scripting error.
            report["error"] = traceback.format_exc()
            print("MOTION_FAIL", repr(report["error"]))
            if level.is_in_play_in_editor():
                state["playing"] = True
                stop()
            else:
                u.unregister_slate_post_tick_callback(handle)
                actors.destroy_actor(actor)
                with output.open("x", encoding="utf-8") as f:
                    json.dump(report, f)

    actor = actors.spawn_actor_from_class(u.Character, u.Vector(0, 0, 200))
    handle = None
    try:
        actor.tags = ["MotionProbe" + suffix]
        actor.mesh.set_skinned_asset_and_update(skin)
        actor.mesh.set_editor_property(
            "visibility_based_anim_tick_option",
            u.VisibilityBasedAnimTickOption.ALWAYS_TICK_POSE_AND_REFRESH_BONES,
        )
        actor.mesh.override_animation_data(seq, False, False, 0.0, 1.0)
        handle = u.register_slate_post_tick_callback(tick)
        level.editor_play_simulate()
    except Exception:
        if handle is not None:
            u.unregister_slate_post_tick_callback(handle)
        actors.destroy_actor(actor)
        raise
