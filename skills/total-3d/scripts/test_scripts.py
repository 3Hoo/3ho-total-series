"""Tests for 3d-pipeline scripts (side_by_side, clash_check)."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

import side_by_side

SCRIPTS_DIR = Path(__file__).resolve().parent


def _find_blender() -> str | None:
    for env_key in ("BLENDER_BIN", "BLENDER_EXE"):
        val = os.environ.get(env_key, "").strip()
        if val and Path(val).is_file():
            return val
    if shutil.which("blender"):
        return shutil.which("blender")
    prog_files = os.environ.get("ProgramFiles", "").strip()
    if prog_files:
        bf_dir = Path(prog_files) / "Blender Foundation"
        if bf_dir.is_dir():
            for candidate in sorted(bf_dir.glob("Blender */blender.exe"), reverse=True):
                if candidate.is_file():
                    return str(candidate)
    return None


def test_side_by_side_single_and_multi_pair(tmp_path: Path):
    ref_a = tmp_path / "ref_a.png"
    ren_a = tmp_path / "ren_a.png"
    ref_b = tmp_path / "ref_b.png"
    ren_b = tmp_path / "ren_b.png"

    Image.new("RGBA", (200, 100), (255, 0, 0, 128)).save(ref_a)
    Image.new("RGB", (100, 100), (0, 255, 0)).save(ren_a)
    Image.new("RGB", (150, 150), (0, 0, 255)).save(ref_b)
    Image.new("RGB", (300, 150), (255, 255, 0)).save(ren_b)

    single_out = tmp_path / "out_single.png"
    assert side_by_side.main(["--ref", str(ref_a), "--render", str(ren_a), "--title", "front", "--height", "128", "--out", str(single_out)]) == 0
    with Image.open(single_out) as img:
        assert img.mode == "RGB"
        assert img.width > 256 and img.height > 128

    multi_out = tmp_path / "out_multi.png"
    rc = side_by_side.main(
        [
            "--pair",
            f"front:{ref_a}:{ren_a}",
            "--pair",
            f"side:{ref_b}:{ren_b}",
            "--height",
            "100",
            "--out",
            str(multi_out),
        ]
    )
    assert rc == 0
    with Image.open(multi_out) as img:
        assert img.height > 250


def test_side_by_side_missing_input_fails(tmp_path: Path):
    rc = side_by_side.main(["--ref", str(tmp_path / "missing.png"), "--render", str(tmp_path / "missing2.png"), "--out", str(tmp_path / "out.png")])
    assert rc == 1


def test_clash_check_end_to_end_in_blender(tmp_path: Path):
    blender = _find_blender()
    if not blender:
        pytest.skip("Blender executable not found")

    blend_path = tmp_path / "rig_test.blend"
    setup_script = tmp_path / "setup_rig.py"
    setup_script.write_text(
        f"""
import math
import bpy

bpy.ops.wm.read_factory_settings(use_empty=True)

arm_data = bpy.data.armatures.new("RIG_Data")
arm = bpy.data.objects.new("RIG", arm_data)
bpy.context.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")

b_base = arm_data.edit_bones.new("base")
b_base.head = (0.0, 0.0, 0.0)
b_base.tail = (0.0, 0.0, 1.0)

b_arm = arm_data.edit_bones.new("arm")
b_arm.head = (0.0, 0.0, 1.0)
b_arm.tail = (0.0, 0.0, 2.0)
b_arm.parent = b_base

bpy.ops.object.mode_set(mode="OBJECT")

def add_box(name, loc, scale, bone_name):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
    ob = bpy.context.active_object
    ob.name = name
    ob.scale = scale
    bpy.ops.object.transform_apply(scale=True)
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    arm.data.bones.active = arm.data.bones[bone_name]
    bpy.ops.object.parent_set(type="BONE", keep_transform=True)
    return ob

add_box("BaseBody", (0.0, 0.0, 0.52), (0.3, 0.3, 1.04), "base")
add_box("MovingArm", (0.0, 0.0, 1.48), (0.25, 0.25, 1.04), "arm")
add_box("BaseGuard", (0.0, 0.55, 1.55), (0.4, 0.35, 0.4), "base")

bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, 1.65))
sleeve = bpy.context.active_object
sleeve.name = "ArmSleeve"
sleeve.scale = (0.32, 0.32, 0.32)
bpy.ops.object.transform_apply(scale=True)
vg = sleeve.vertex_groups.new(name="arm")
vg.add([v.index for v in sleeve.data.vertices], 1.0, "REPLACE")
mod = sleeve.modifiers.new("Arm", "ARMATURE")
mod.object = arm

arm.animation_data_create()
pb = arm.pose.bones["arm"]
pb.rotation_mode = "XYZ"

def make_action(name, angle_deg):
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    arm.animation_data.action = act
    if hasattr(act, "slots") and hasattr(arm.animation_data, "action_slot"):
        slot = act.slots.new(id_type="OBJECT", name=arm.name)
        arm.animation_data.action_slot = slot
    pb.rotation_euler = (0.0, 0.0, 0.0)
    pb.keyframe_insert("rotation_euler", frame=1)
    pb.rotation_euler = (math.radians(angle_deg), 0.0, 0.0)
    pb.keyframe_insert("rotation_euler", frame=10)
    return act

make_action("CleanBend", 35.0)
make_action("ClashBend", -45.0)
bpy.ops.wm.save_as_mainfile(filepath=r"{blend_path}")
""",
        encoding="utf-8",
    )

    res_setup = subprocess.run([blender, "-b", "--factory-startup", "-P", str(setup_script)], capture_output=True, text=True, timeout=30)
    assert res_setup.returncode == 0, res_setup.stderr

    clean_json = tmp_path / "clean.json"
    res_clean = subprocess.run(
        [
            blender,
            "-b",
            "--factory-startup",
            str(blend_path),
            "-P",
            str(SCRIPTS_DIR / "clash_check.py"),
            "--",
            "--armature",
            "RIG",
            "--actions",
            "CleanBend",
            "--step",
            "3",
            "--out",
            str(clean_json),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_clean.returncode == 0, res_clean.stderr + res_clean.stdout
    clean_report = json.loads(clean_json.read_text(encoding="utf-8"))
    assert clean_report["pass"] is True
    assert clean_report["rest_pairs_ignored"] == [["BaseBody", "MovingArm"]]
    assert clean_report["bone_owners"]["ArmSleeve"] == "arm"

    clash_json = tmp_path / "clash.json"
    res_clash = subprocess.run(
        [
            blender,
            "-b",
            "--factory-startup",
            str(blend_path),
            "-P",
            str(SCRIPTS_DIR / "clash_check.py"),
            "--",
            "--armature",
            "RIG",
            "--actions",
            "ClashBend",
            "--step",
            "2",
            "--out",
            str(clash_json),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_clash.returncode == 1, res_clash.stderr + res_clash.stdout
    clash_report = json.loads(clash_json.read_text(encoding="utf-8"))
    assert clash_report["pass"] is False
    pairs_hit = {(c["a"], c["b"]) for c in clash_report["clashes"]}
    assert ("BaseGuard", "MovingArm") in pairs_hit
    assert ("ArmSleeve", "BaseGuard") in pairs_hit
