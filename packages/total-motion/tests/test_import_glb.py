import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from motion_inputs import digest, record, write
from scipy.spatial.transform import Rotation
from total_core import load_glb_motion, resolve_blender_bin
from total_motion import handoff, import_glb, validate
from total_motion.cli import main

ARCHIVE = Path(__file__).resolve().parents[3] / "research/legacy-models"
BODY = ARCHIVE / "total-body/showcase/female_stylized_npr16/body.glb"
CHEST = ARCHIVE / "total-prop/showcase/jrpg_chest/prop.glb"
BODY_SHA = "148d0ee6d9149d3a7cb9da862ae0e7da02ae6868a420fcbcc05ca632e6436ce2"
CHEST_SHA = "2bf2f11ca61ded8da5f37e95409aa6e93275c6522b694fa2055e6151923ccfa7"


def worlds(translations, quaternions, parents):
    out = np.zeros((*translations.shape[:-1], 4, 4))
    out[..., :3, 3] = translations
    out[..., 3, 3] = 1
    out[..., :3, :3] = Rotation.from_quat(quaternions.reshape(-1, 4)).as_matrix().reshape(out[..., :3, :3].shape)
    local = out.copy()
    for joint, parent in enumerate(parents):
        while parent != -1:
            out[:, joint] = local[:, parent] @ out[:, joint]
            parent = parents[parent]
    return out


@pytest.mark.parametrize(("src", "approval", "joints", "frames", "first"), [
    (BODY, BODY_SHA, 54, 65, 0), (CHEST, CHEST_SHA, 6, 30, 1),
])
def test_against_blender(tmp_path, src, approval, joints, frames, first):
    raw = src.read_bytes()
    target = tmp_path / "input.glb"
    target.write_bytes(raw)
    assert digest(target) == approval
    subprocess.run([
        resolve_blender_bin(), "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
        "-P", Path(__file__).with_name("sample_action.py"), "--", target, tmp_path,
    ], check=True, timeout=90)
    motion = load_glb_motion(target, expected_sha256=approval)
    assert motion.rotation_xyzw.shape == (frames, joints, 4)
    np.testing.assert_allclose(motion.time_s, (np.arange(frames) + first) / 24, atol=2e-7, rtol=0)
    sample = json.loads((tmp_path / "clip.json").read_bytes())
    order = [sample["skeleton"]["names"].index(n) for n in motion.names]
    assert sorted(order) == list(range(joints))
    for i, parent in enumerate(motion.parents):
        assert sample["skeleton"]["parents"][order[i]] == (order[parent] if parent >= 0 else -1)
    positions = np.concatenate((motion.rest_translation_m[None], motion.translation_m))
    rotations = np.concatenate((motion.rest_rotation_xyzw[None], motion.rotation_xyzw))
    actual = worlds(positions, rotations, motion.parents)
    rest = np.array(json.loads((tmp_path / "rest.json").read_bytes()))
    posed = np.array(json.loads((tmp_path / "worlds.json").read_bytes()))
    expected = np.concatenate((rest[None], posed))[:, order]
    error_m = np.linalg.norm((actual - expected)[..., :3, 3], axis=-1)
    left, right = [Rotation.from_matrix(m[..., :3, :3].reshape(-1, 3, 3)) for m in (actual, expected)]
    degrees = np.degrees((left.inv() * right).magnitude())
    print(motion.animation_name, "world max (m, degrees)", error_m.max(), degrees.max())
    assert error_m.max() < 0.0001 and degrees.max() < 0.01
    assert digest(target) == approval


def test_import_and_approval(tmp_path):
    src = tmp_path / "source.glb"
    src.write_bytes(BODY.read_bytes())
    assert digest(src) == BODY_SHA
    approved = {BODY_SHA: record() | {"evidence": "Blender Studio CC0 ROM showcase"}}
    catalog = write(tmp_path / "ledger.json", approved)
    before = digest(catalog)
    output = tmp_path / "api"
    report = import_glb(src, out=output, catalog=catalog, rate_hz=24)
    assert report["source_sha256"] == BODY_SHA and report["requires_derived_approval"]
    assert report["frames"] == 65 and report["animation_name"] == "ROM_StressTest"
    write(tmp_path / "job.json", {"mesh": src.name, "rate_hz": 24})
    for folder, args in (("direct", ["--mesh", src.name, "--rate-hz", "24"]), ("job", ["--request", "job.json"])):
        result = subprocess.run(["total-motion", "import-glb", *args, "--catalog", catalog.name, "--out", folder],
                                cwd=tmp_path, capture_output=True, text=True, check=True, timeout=30)
        assert json.loads(result.stdout) == report
        for file in ("clip.json", "report.json"):
            assert (tmp_path / folder / file).read_bytes() == (output / file).read_bytes()
    with pytest.raises(FileExistsError):
        import_glb(src, out=output, catalog=catalog)
    candidate = output / "clip.json"
    assert digest(candidate) == report["clip_sha256"] and digest(catalog) == before
    with pytest.raises(ValueError, match="unapproved"):
        validate(candidate, catalog=catalog)
    approved[digest(candidate)] = record(BODY_SHA) | {"evidence": "independently reviewed ROM import"}
    checked = validate(candidate, catalog=write(catalog, approved))
    for key in ("rest_sha256", "motion_sha256", "skeleton_sha256", "time_sha256"):
        assert checked[key] == report[key]
    times = json.loads(candidate.read_bytes())["time_s"]
    plan = write(tmp_path / "game.json", {
        "schema": "total.motion.plan/1",
        "movement": [{"owner": "mover", "start_s": times[0], "end_s": times[-1]}],
        "events": [{"id": "pose", "fixed": True, "time_s": times[52]}],
        "layers": {}, "masks": {}, "curves": {}, "warps": [], "videos": [],
    })
    assert handoff(candidate, plan, catalog=catalog)["validation"] == checked
    assert digest(src) == BODY_SHA


def test_rejection_before_publish(tmp_path, capsys):
    glb = tmp_path / "bad.glb"
    glb.write_bytes(b"not a GLB")
    catalog = write(tmp_path / "approved.json", {})
    out = tmp_path / "output"
    with pytest.raises(ValueError, match="unapproved"):
        import_glb(glb, catalog=catalog, out=out)
    with pytest.raises(ValueError, match="GLB"):
        import_glb(glb, catalog=write(catalog, {digest(glb): record()}), out=out)
    for request in [{"mesh": "../other.glb"}, {"mesh": glb.name, "catalog": "self.json"}]:
        path = write(tmp_path / "job.json", request)
        assert main(["import-glb", "--request", str(path), "--catalog", str(catalog), "--out", str(out)]) == 1
        assert not capsys.readouterr().out
    assert not out.exists()
