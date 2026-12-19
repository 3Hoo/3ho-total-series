import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
import test_kinematics
from motion_inputs import digest, record, sample, write
from scipy.spatial.transform import Rotation
from total_core import evaluate_poses, resolve_blender_bin
from total_motion import retarget, validate
from total_motion.cli import main

rigs = test_kinematics.inputs


@pytest.mark.parametrize("index", [0, 1])
def test_transfer_and_return(rigs, tmp_path, index):
    files, catalog = rigs
    source = files[index][1]
    mesh, other = files[1 - index]
    original, target = (json.loads(path.read_bytes()) for path in (source, other))
    before = [digest(source), digest(other)]
    out = tmp_path / "candidate"
    report = retarget(source, counterpart=other, anchor="pelvis", catalog=catalog, out=out)
    assert report["requires_derived_approval"] and not report["contacts_verified"]
    assert [report[k]["clip_sha256"] for k in ("source_approval", "counterpart_approval")] == before
    candidate = out / "clip.json"
    with pytest.raises(ValueError, match="unapproved"):
        validate(candidate, catalog=catalog)
    result = json.loads(candidate.read_bytes())
    for key in ("rest", "skeleton"):
        assert result[key] == target[key]
    assert result["time_s"] == original["time_s"]
    motion_t = np.asarray(result["local"]["translation_m"])
    names = target["skeleton"]["names"]
    parents = target["skeleton"]["parents"]
    hip = names.index("pelvis")
    rest_t = np.asarray(target["rest"]["translation_m"])
    np.testing.assert_allclose(np.delete(motion_t - rest_t, hip, axis=1), 0, atol=1e-9)
    assert np.max(np.linalg.norm(motion_t[:, hip] - rest_t[hip], axis=-1)) > 0.1
    expected = evaluate_poses(parents, **result["local"])[0]
    reference = tmp_path / "blender.json"
    subprocess.run([resolve_blender_bin(), "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
                    "-P", Path(__file__).with_name("check_poses.py"), "--", mesh, candidate, reference],
                   check=True, timeout=90)
    actual = np.asarray(json.loads(reference.read_bytes())["solved"])
    error = np.linalg.norm(expected[..., :3] - actual[..., :3, 3], axis=-1).max()
    degrees = test_kinematics.angular_error(actual[..., :3, :3], expected[..., 3:])
    assert error < 1e-3 and degrees < 0.01
    ledger = json.loads(catalog.read_bytes())
    ledger[digest(candidate)] = record(*before)
    approved = write(tmp_path / "ledger.json", ledger)
    reverse = tmp_path / "return"
    retarget(candidate, counterpart=source, anchor="pelvis", catalog=approved, out=reverse)
    restored = json.loads((reverse / "clip.json").read_bytes())
    a, b = (evaluate_poses(v["skeleton"]["parents"], **v["local"])[0] for v in (original, restored))
    xyz = np.linalg.norm(a[..., :3] - b[..., :3], axis=-1).max()
    angle = test_kinematics.angular_error(Rotation.from_quat(a[..., 3:].reshape(-1, 4)).as_matrix(), b[..., 3:])
    print(mesh.parent.name, "Blender m/deg", error, degrees, "return m/deg", xyz, angle)
    assert xyz < 1e-3 and angle < 0.01
    assert before == [digest(source), digest(other)]


def pair():
    a = sample(3)
    a["skeleton"]["parents"] = [1, -1, 0]
    a["rest"]["translation_m"] = [[0, 1, 0], [0, 0, 0], [1, 0, 0]]
    a["local"]["translation_m"] = [[[0, 1 + t, 0], [t, 0, 1], [1, 0, 0]] for t in range(3)]
    spin = Rotation.from_euler("x", [[0], [30], [90]], degrees=True).as_quat()
    a["local"]["rotation_xyzw"] = [[q.tolist(), q.tolist(), (-q).tolist()] for q in spin]
    b = sample(3)
    b["skeleton"] = {"names": ["j2", "j0", "j1"], "parents": [1, 2, -1]}
    b["rest"]["rotation_xyzw"] = Rotation.from_euler("z", [[40], [45], [90]], degrees=True).as_quat().tolist()
    b["rest"]["translation_m"] = [[2, 0, 0], [3, 0, 0], [5, 0, 0]]
    return a, b


def test_rest_axes_and_reordered_cli(tmp_path, capsys):
    a, b = pair()
    src, dst = write(tmp_path / "a.json", a), write(tmp_path / "b.json", b)
    catalog = write(tmp_path / "catalog.json", {digest(src): record(), digest(dst): record()})
    job = write(tmp_path / "job.json", {"clip": src.name, "counterpart": dst.name, "anchor": "j0"})
    direct = ["--clip", str(src), "--counterpart", str(dst), "--anchor", "j0"]
    for i, options in enumerate([direct, ["--request", str(job)]]):
        assert main(["retarget", *options, "--catalog", str(catalog), "--out", str(tmp_path / str(i))]) == 0
        assert json.loads(capsys.readouterr().out)["anchor"] == "j0"
    raw = (tmp_path / "0/clip.json").read_bytes()
    assert raw == (tmp_path / "1/clip.json").read_bytes()
    result = json.loads(raw)
    assert result["contacts"] == a["contacts"] and result["channels"] == a["channels"]
    np.testing.assert_allclose(result["local"]["translation_m"][-1], [[2, 0, 0], [5, 0, 0], [7, 0, 1]], atol=1e-12)
    actual = evaluate_poses(b["skeleton"]["parents"], **result["local"])[0]
    for i, (turn, rest) in enumerate([(270, 175), (180, 135), (90, 90)]):
        expected = Rotation.from_euler("XZ", [turn, rest], degrees=True)
        assert (expected.inv() * Rotation.from_quat(actual[-1, i, 3:])).magnitude() < 1e-10
    for bad in (direct[:-2], ["--request", str(job), "--anchor", "j0"]):
        assert main(["retarget", *bad, "--catalog", str(catalog), "--out", str(tmp_path / "bad")]) == 1
    assert not (tmp_path / "bad").exists()


@pytest.mark.parametrize("case", ["missing", "parent", "translation", "unapproved", "ancestor", "anchor"])
def test_invalid_transfer(tmp_path, case):
    a, b = pair()
    if case == "missing":
        b["skeleton"]["names"][0] = "other"
    if case == "parent":
        b["skeleton"]["parents"][0] = 2
    if case == "translation":
        a["local"]["translation_m"][2][2][1] = 0.003
    src, dst = write(tmp_path / "a.json", a), write(tmp_path / "b.json", b)
    ledger = {digest(src): record()}
    if case != "unapproved":
        ledger[digest(dst)] = record("c" * 64) if case == "ancestor" else record()
    catalog = write(tmp_path / "catalog.json", ledger)
    with pytest.raises(ValueError):
        retarget(src, counterpart=dst, anchor="j2" if case == "anchor" else "j0", catalog=catalog, out=tmp_path / "bad")
    assert not (tmp_path / "bad").exists()
