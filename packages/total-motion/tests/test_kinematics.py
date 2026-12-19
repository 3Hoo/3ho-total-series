import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from motion_inputs import digest, record, write
from scipy.spatial.transform import Rotation
from total_core import resolve_blender_bin
from total_motion import UE5_SOMA30, compile_map, fk, ik, import_glb, validate
from total_motion.cli import main

BODIES = Path(__file__).resolve().parents[3] / "research/legacy-models/total-body/showcase"
SOURCES = {
    "female_stylized_npr16": "148d0ee6d9149d3a7cb9da862ae0e7da02ae6868a420fcbcc05ca632e6436ce2",
    "male_stylized_npr20": "f7d588a123dd558d670f156bb930a8fa820141f6c8801fd9d76100ae995459bc",
}


@pytest.fixture(scope="module")
def inputs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("poses")
    ledger = {h: record() | {"evidence": "CC0 Blender Studio ROM showcase"} for h in SOURCES.values()}
    catalog = write(folder / "approved.json", ledger)
    files = []
    for name, expected in SOURCES.items():
        source = BODIES / name / "body.glb"
        assert digest(source) == expected
        imported = import_glb(source, out=folder / name, catalog=catalog)
        clip = folder / name / "clip.json"
        assert digest(clip) == imported["clip_sha256"]
        ledger[digest(clip)] = record(expected) | {"evidence": "reviewed CC0 rig and ROM action"}
        files.append((source, clip))
    write(catalog, ledger)
    return files, catalog


def make_targets(world, inventory):
    names = world["skeleton"]["names"]
    xyz = np.array(world["world"]["translation_m"])
    goals = []
    for limb in inventory["limbs"]:
        a, b, c = (names.index(n) for n in limb["source"])
        target = xyz[:, c] + 0.08 * (xyz[:, a] - xyz[:, c])
        goals.append({"chain": limb["source"], "target_m": target.tolist(), "pole_m": xyz[:, b].tolist()})
    return {"schema": "total.motion.targets/1", "time_s": world["time_s"], "limbs": goals}


def angular_error(matrices, quaternions):
    measured = Rotation.from_matrix(matrices.reshape(-1, 3, 3))
    expected = Rotation.from_quat(np.asarray(quaternions).reshape(-1, 4))
    return np.degrees((measured.inv() * expected).magnitude()).max()


@pytest.mark.parametrize("index", [0, 1])
def test_limb_playback(inputs, tmp_path, index):
    files, catalog = inputs
    source, clip = files[index]
    before = digest(clip)
    world = fk(clip, catalog=catalog)
    inventory = compile_map(clip, profile=UE5_SOMA30, catalog=catalog)
    assert inventory["world_rest_offsets"] is None and inventory["counterpart"] is None
    assert len(inventory["forward"]) == len(inventory["reverse"]) == 23
    assert all(inventory["reverse"][t] == s for s, t in inventory["forward"].items())
    assert inventory["root"] == {"source": "root", "anchor": "pelvis", "target": "Hips", "split": True}
    assert len(inventory["unmapped_source"]) == 30 and len(inventory["unmapped_target"]) == 7
    assert "Jaw" in inventory["unmapped_target"] and "thumb_03_l" in inventory["unmapped_source"]
    assert len(inventory["limbs"]) == 4
    plan = make_targets(world, inventory)
    targets = write(tmp_path / "goals.json", plan)
    out = tmp_path / "output"
    report = ik(clip, catalog=catalog, targets=targets, out=out)
    assert report["max_error_m"] < 1e-8 and report["requires_derived_approval"]
    candidate = out / "clip.json"
    assert digest(clip) == before and digest(candidate) == report["clip_sha256"] != before
    with pytest.raises(ValueError, match="unapproved"):
        validate(candidate, catalog=catalog)
    original = json.loads(clip.read_bytes())
    after = json.loads(candidate.read_bytes())
    for key in ("rest", "time_s", "channels", "contacts", "skeleton", "axes"):
        assert original[key] == after[key]
    assert original["local"]["translation_m"] == after["local"]["translation_m"]
    names = world["skeleton"]["names"]
    untouched = [n for n in names if all(n not in g["chain"] for g in plan["limbs"])]
    for n in untouched:
        i = names.index(n)
        assert all(a[i] == b[i] for a, b in zip(original["local"]["rotation_xyzw"],
                                                after["local"]["rotation_xyzw"], strict=True))
    reference = tmp_path / "matrices.json"
    subprocess.run([resolve_blender_bin(), "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
                    "-P", Path(__file__).with_name("check_poses.py"), "--", source, candidate, reference],
                   check=True, timeout=90)
    oracle = json.loads(reference.read_bytes())
    baseline, landed = np.array(oracle["original"]), np.array(oracle["solved"])
    fk_error = np.linalg.norm(baseline[..., :3, 3] - world["world"]["translation_m"], axis=-1).max()
    fk_angle = angular_error(baseline[..., :3, :3], world["world"]["rotation_xyzw"])
    assert fk_error < 1e-4 and fk_angle < 0.01
    endpoints = [names.index(g["chain"][-1]) for g in plan["limbs"]]
    goals = np.stack([g["target_m"] for g in plan["limbs"]], axis=1)
    change = np.linalg.norm(baseline[:, endpoints][:, :, :3, 3] - goals, axis=-1)
    error = np.linalg.norm(landed[:, endpoints][:, :, :3, 3] - goals, axis=-1).max()
    angle = angular_error(landed[:, endpoints, :3, :3], np.array(world["world"]["rotation_xyzw"])[:, endpoints])
    print(source.parent.name, "FK m/deg", fk_error, fk_angle, "target shift m", change.min(), change.max(),
          "IK m/deg", error, angle)
    assert change.min() > 0.01 and error < 0.001 and angle < 0.01


def test_unmapped_channels_survive_ik(inputs, tmp_path):
    files, catalog = inputs
    source = files[0][1]
    data = json.loads(source.read_bytes())
    frames = len(data["time_s"])
    data["channels"]["blink"] = [i / frames for i in range(frames)]
    data["contacts"]["foot_l"] = [i % 2 == 0 for i in range(frames)]
    data["skeleton"]["names"].append("accessory")
    data["skeleton"]["parents"].append(data["skeleton"]["names"].index("head"))
    for key, value in (("translation_m", [0.02, 0, 0]), ("rotation_xyzw", [0, 0, 0, 1])):
        data["rest"][key].append(value)
        for pose in data["local"][key]:
            pose.append(value)
    clip = write(tmp_path / "extended.json", data)
    ledger = json.loads(catalog.read_bytes())
    ledger[digest(clip)] = record(digest(source))
    approved = write(tmp_path / "extended_ledger.json", ledger)
    mapping = compile_map(clip, catalog=approved, profile=UE5_SOMA30)
    assert "accessory" in mapping["unmapped_source"]
    plan = make_targets(fk(clip, catalog=approved), mapping)
    out = tmp_path / "output"
    ik(clip, catalog=approved, targets=write(tmp_path / "goals.json", plan), out=out)
    result = json.loads((out / "clip.json").read_bytes())
    assert result["contacts"] == data["contacts"] and result["channels"] == data["channels"]
    for before, after in zip(data["local"]["rotation_xyzw"], result["local"]["rotation_xyzw"], strict=True):
        assert before[-1] == after[-1]


def test_binding_actual_rests(inputs, tmp_path):
    files, catalog = inputs
    a, b = (clip for _, clip in files)
    first, second = (fk(c, catalog=catalog) for c in (a, b))
    names = first["skeleton"]["names"]
    profile = write(tmp_path / "both.json", {
        "schema": "total.motion.correspondence/1", "source_root": "root", "source_anchor": "root", "target_root": "root",
        "joints": [[n, n, names[p] if p >= 0 else None] for n, p in zip(names, first["skeleton"]["parents"], strict=True)],
        "bilateral": [["thigh_l", "thigh_r"]], "limbs": [["thigh_l", "calf_l", "foot_l"]],
    })
    bound = compile_map(a, profile=profile, counterpart=b, catalog=catalog)
    assert bound["source"]["rest_sha256"] != bound["counterpart"]["rest_sha256"]
    assert not bound["unmapped_source"] and not bound["unmapped_target"]
    offsets = bound["world_rest_offsets"]
    assert len(offsets) == 54
    for i, name in enumerate(names):
        origin = Rotation.from_quat(first["rest_world"]["rotation_xyzw"][i])
        target_index = second["skeleton"]["names"].index(name)
        target = Rotation.from_quat(second["rest_world"]["rotation_xyzw"][target_index])
        fwd = Rotation.from_quat(offsets[name]["forward_xyzw"])
        back = Rotation.from_quat(offsets[name]["reverse_xyzw"])
        assert (target.inv() * origin * fwd).magnitude() < 1e-10
        assert (origin.inv() * target * back).magnitude() < 1e-10
    with pytest.raises(ValueError, match="target"):
        compile_map(a, profile=UE5_SOMA30, counterpart=b, catalog=catalog)


def test_cli_and_rejections(inputs, tmp_path, capsys):
    files, catalog = inputs
    clip = tmp_path / "clip.json"
    clip.write_bytes(files[0][1].read_bytes())
    world = fk(clip, catalog=catalog)
    mapping = compile_map(clip, profile=UE5_SOMA30, catalog=catalog)
    targets = make_targets(world, mapping)
    goal = write(tmp_path / "arm.json", targets)
    result = ik(clip, catalog=catalog, targets=goal, out=tmp_path / "api")
    for command, extra, expected in [
        ("fk", {}, world), ("map", {"profile": "ue5_soma30"}, mapping), ("ik", {"targets": goal.name}, result),
    ]:
        request = write(tmp_path / "job.json", {"clip": clip.name, **extra})
        direct = ["--clip", str(clip)]
        if extra:
            direct.extend(["--profile", "ue5_soma30"] if command == "map" else ["--targets", str(goal)])
        for mode, args in (("direct", direct), ("request", ["--request", str(request)])):
            out = tmp_path / f"{command}-{mode}"
            assert main([command, "--catalog", str(catalog), "--out", str(out), *args]) == 0
            assert json.loads(capsys.readouterr().out) == expected
            if command == "ik":
                assert (out / "clip.json").read_bytes() == (tmp_path / "api/clip.json").read_bytes()
    targets["limbs"][0]["target_m"][-1] = [100, 200, 300]
    write(goal, targets)
    with pytest.raises(ValueError, match="unreachable"):
        ik(clip, catalog=catalog, targets=goal, out=tmp_path / "bad")
    targets["time_s"][5] += 1e-3
    with pytest.raises(ValueError, match="timeline"):
        ik(clip, catalog=catalog, targets=write(goal, targets), out=tmp_path / "bad")
    assert not (tmp_path / "bad").exists()


@pytest.mark.parametrize("issue", ["missing", "duplicate", "parent", "side", "chain", "root", "merged"])
def test_invalid_mapping(inputs, tmp_path, issue):
    files, catalog = inputs
    data = json.loads(UE5_SOMA30.read_bytes())
    rows = data["joints"]
    if issue == "missing":
        rows[1][1] = "unknown"
    if issue == "duplicate":
        rows[2][0] = rows[1][0]
    if issue == "parent":
        rows[2][2] = "pelvis"
    if issue == "side":
        data["bilateral"][0].reverse()
    if issue == "chain":
        data["limbs"][0].reverse()
    if issue == "merged":
        data.update(joints=[["Hips", "root", None], ["Spine1", "pelvis", "root"]], limbs=[], bilateral=[])
    if issue == "root":
        data["target_root"] = "Spine1"
    with pytest.raises(ValueError):
        compile_map(files[0][1], catalog=catalog, profile=write(tmp_path / "wrong.json", data))
