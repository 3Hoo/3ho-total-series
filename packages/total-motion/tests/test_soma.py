import json
import os
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest
import test_kinematics
from motion_inputs import digest, record, write
from scipy.spatial.transform import Rotation
from total_core import evaluate_poses
from total_motion import UE5_SOMA30, from_soma, restore_soma, to_soma, validate
from total_motion.cli import main
from total_motion.provenance import Catalog
from total_motion.soma import _bounded, _pack, _unpack

rigs = test_kinematics.inputs


@pytest.fixture(scope="module")
def rig_dir():
    if "SOMA_MODEL_DIR" not in os.environ:
        pytest.skip("requires approved Apache SOMA USD")
    return Path(os.environ["SOMA_MODEL_DIR"])


def test_residual_size_limit(tmp_path):
    path = tmp_path / "payload"
    path.write_bytes(b"123")
    assert _bounded(path, 3) == b"123"
    with pytest.raises(ValueError, match="oversized"):
        _bounded(path, 2)


def test_residual_rejects_corruption(tmp_path):
    raw = b"source" * 1000
    target = b"projected"
    profile = digest(UE5_SOMA30)
    patch = _pack(raw, target, profile)
    source_id = sha256(raw).hexdigest()
    ledger = Catalog(write(tmp_path / "ledger.json", {
        source_id: record(), sha256(target).hexdigest(): record(source_id),
    }))
    assert _unpack(target, patch, profile, ledger) == raw
    for other in [patch[:-1], patch + b"extra", patch[1:], patch[:5], patch[:-1] + bytes([patch[-1] ^ 1])]:
        with pytest.raises(ValueError):
            _unpack(target, other, profile, ledger)
    with pytest.raises(ValueError):
        _unpack(target, patch, "0" * 64, ledger)
    with pytest.raises(ValueError):
        _unpack(target + b" ", patch, profile, ledger)


def test_refuse_without_approval(rigs, tmp_path):
    clip = rigs[0][0][1]
    out = tmp_path / "out"
    common = {"catalog": write(tmp_path / "empty.json", {}), "out": out, "rig_dir": tmp_path}
    with pytest.raises(ValueError, match="unapproved"):
        to_soma(clip, **common)
    with pytest.raises(ValueError, match="unapproved"):
        from_soma(clip, counterpart=clip, **common)
    assert not out.exists()


@pytest.mark.parametrize("index", [0, 1])
def test_exchange(rigs, rig_dir, tmp_path, index):
    files, catalog = rigs
    original = files[index][1]
    before = digest(original)
    folder = tmp_path / "projection"
    report = to_soma(original, rig_dir=rig_dir, catalog=catalog, out=folder, preserve=True)
    assert report["roundtrip"]["paired_joints"] == 23
    assert report["roundtrip"]["max_paired_angle_deg"] < 1e-6
    assert report["roundtrip"]["max_paired_position_m"] < 1e-6
    assert report["joints"] == 77 and report["frames"] == 65
    clip, patch = folder / "clip.json", folder / "residual.bin"
    assert report["clip_sha256"] == digest(clip)
    assert report["residual_sha256"] == digest(patch)
    with pytest.raises(ValueError, match="unapproved"):
        restore_soma(clip, residual=patch, rig_dir=rig_dir, catalog=catalog, out=tmp_path / "bad")
    ledger = json.loads(catalog.read_bytes())
    ledger[digest(clip)] = record(before)
    approved = write(tmp_path / "approved.json", ledger)
    out = tmp_path / "restored"
    common = {"catalog": approved, "rig_dir": rig_dir}
    exact = restore_soma(clip, residual=patch, out=out, **common)
    assert exact["byte_exact"] and exact["clip_sha256"] == before == digest(out / "clip.json")
    assert (out / "clip.json").read_bytes() == original.read_bytes()
    reverse = from_soma(clip, counterpart=original, out=tmp_path / "reverse", **common)
    assert reverse["requires_derived_approval"] and reverse["clip_sha256"] != before
    with pytest.raises(ValueError, match="unapproved"):
        validate(tmp_path / "reverse/clip.json", catalog=approved)
    assert not (tmp_path / "bad").exists() and digest(original) == before


def test_edit_and_channels(rigs, rig_dir, tmp_path, capsys):
    files, catalog = rigs
    original = files[0][1]
    data = json.loads(original.read_bytes())
    names = data["skeleton"]["names"]
    root = names.index("root")
    data["channels"]["blink"] = np.linspace(0, 1, 65).tolist()
    data["contacts"] = {k: [i % 3 == 0 for i in range(65)] for k in ("foot_r", "index_01_l", "root")}
    for idx, frame in enumerate(data["local"]["translation_m"]):
        frame[root][0] += .02 * idx
    data["local"]["rotation_xyzw"][12][root] = Rotation.from_rotvec([0, 0, .3]).as_quat().tolist()
    src = tmp_path / "a.json"
    src.write_bytes(json.dumps(data, indent=1).encode() + b"\r\n")
    ledger = json.loads(catalog.read_bytes())
    ledger[digest(src)] = record(digest(original))
    approved = write(tmp_path / "catalog.json", ledger)
    args = ["--rig-dir", str(rig_dir), "--catalog", str(approved)]
    job = write(tmp_path / "job.json", {"clip": src.name, "preserve": True})
    folder = tmp_path / "p"
    assert main(["to-soma", *args, "--request", str(job), "--out", str(folder)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["roundtrip"]["contacts_equal"] and result["roundtrip"]["channels_equal"]
    clip, patch = folder / "clip.json", folder / "residual.bin"
    target = json.loads(clip.read_bytes())
    assert list(target["contacts"]) == ["RightFoot"]
    ledger[digest(clip)] = record(digest(src))
    write(approved, ledger)
    restore_job = write(tmp_path / "restore.json", {"clip": "p/clip.json", "residual": "p/residual.bin"})
    restore_args = ["restore-soma", *args, "--request", str(restore_job)]
    assert main([*restore_args, "--out", str(tmp_path / "exact")]) == 0
    assert (tmp_path / "exact/clip.json").read_bytes() == src.read_bytes()
    assert main([*restore_args, "--out", str(folder)]) == 1
    assert digest(clip) == result["clip_sha256"]
    for i in (0, 32, 64):
        target["local"]["translation_m"][i][0][0] += .05
    arm = target["skeleton"]["names"].index("LeftArm")
    target["local"]["rotation_xyzw"][32][arm] = [0, 0, 0, 1]
    target["contacts"]["RightFoot"][1] = True
    target["channels"]["blink"][20] = .8
    edit = write(tmp_path / "edited.json", target)
    ledger[digest(edit)] = record(digest(clip))
    write(approved, ledger)
    with pytest.raises(ValueError, match="edited"):
        restore_soma(edit, residual=patch, catalog=approved, rig_dir=rig_dir, out=tmp_path / "bad")
    output = tmp_path / "changed"
    assert main(["from-soma", *args, "--clip", str(edit), "--counterpart", str(src), "--out", str(output)]) == 0
    back = json.loads((output / "clip.json").read_bytes())
    assert back["contacts"]["foot_r"][1] and back["channels"]["blink"][20] == .8
    assert back["contacts"]["root"] == data["contacts"]["root"]
    assert back["contacts"]["index_01_l"] == data["contacts"]["index_01_l"]
    before, after = [evaluate_poses(obj["skeleton"]["parents"], **obj["local"])[0] for obj in (data, back)]
    np.testing.assert_allclose(before[:, root], after[:, root], atol=1e-12)
    assert np.all((after - before)[[0, 32, 64], names.index("pelvis"), 0] > .035)
    assert np.linalg.norm((after - before)[32, names.index("hand_l"), :3]) > .02
    for i in range(65):
        joint = names.index("index_01_l")
        assert back["local"]["rotation_xyzw"][i][joint] == data["local"]["rotation_xyzw"][i][joint]
    assert not (tmp_path / "bad").exists()


def test_binding_and_revocation(rigs, rig_dir, tmp_path):
    files, catalog = rigs
    original = files[0][1]
    folder = tmp_path / "p"
    report = to_soma(original, rig_dir=rig_dir, catalog=catalog, out=folder)
    assert report["residual_sha256"] is None and not (folder / "residual.bin").exists()
    ledger = json.loads(catalog.read_bytes())
    approved = tmp_path / "ledger.json"
    bad = tmp_path / "bad"
    for issue, why in [("time", "timeline"), ("rest", "reference pose"), ("offset", "offsets"),
                       ("finger", "edited SOMA joint"), ("contact", "SOMA contact")]:
        obj = json.loads((folder / "clip.json").read_bytes())
        if issue == "time":
            obj["time_s"][-1] += .1
        if issue == "rest":
            obj["rest"]["translation_m"][1][0] += .04
        if issue == "offset":
            obj["local"]["translation_m"][0][1][0] += .05
        if issue == "finger":
            obj["local"]["rotation_xyzw"][0][obj["skeleton"]["names"].index("Jaw")] = [1, 0, 0, 0]
        if issue == "contact":
            obj["contacts"]["Jaw"] = [True] * len(obj["time_s"])
        changed = write(tmp_path / "a.json", obj)
        ledger[digest(changed)] = record(digest(original))
        write(approved, ledger)
        with pytest.raises(ValueError, match=why):
            from_soma(changed, counterpart=original, catalog=approved, rig_dir=rig_dir, out=bad)
    projected = folder / "clip.json"
    ledger[digest(projected)] = record(digest(original))
    patch = tmp_path / "wrong.bin"
    patch.write_bytes(_pack(original.read_bytes(), projected.read_bytes(), digest(UE5_SOMA30)))
    ledger[digest(original)]["usage"] = "evaluation"
    write(approved, ledger)
    with pytest.raises(ValueError, match="authorized"):
        restore_soma(projected, residual=patch, catalog=approved, rig_dir=rig_dir, out=bad)
    assert not bad.exists()
