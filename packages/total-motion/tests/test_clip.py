import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from motion_inputs import digest, record, sample, write
from scipy.spatial.transform import Rotation
from total_core import resolve_blender_bin
from total_motion import handoff, validate
from total_motion.cli import main


def check(tmp_path, data):
    clip = write(tmp_path / "clip.json", data)
    catalog = write(tmp_path / "catalog.json", {digest(clip): record()})
    return validate(clip, catalog=catalog)


@pytest.mark.parametrize("count", [30, 54, 56, 62])
def test_hashes(tmp_path, count):
    data = sample(count)
    a = check(tmp_path, data)
    assert a["joints"] == count and a["frames"] == 3
    data["rest"]["rotation_xyzw"][0][3] = -1
    b = check(tmp_path, data)
    assert a["clip_sha256"] != b["clip_sha256"]
    for key in ("rest_sha256", "motion_sha256", "time_sha256", "skeleton_sha256"):
        assert a[key] == b[key]
    data["channels"]["blink"][1] = 1
    assert check(tmp_path, data)["motion_sha256"] != b["motion_sha256"]


@pytest.mark.parametrize(("path", "value"), [
    ("axes.unit", "cm"), ("axes.up", "+Y"), ("source.version", ""),
    ("time_s", [0, 0, 1]), ("time_s", [0, 1, 0]), ("time_s", [0, True, 2]),
    ("time_s", [0, "1", 2]), ("time_s", []), ("time_s", [0, 1]),
    ("time_s", [0, 1, float("inf")]), ("time_s", [-1e308, 0, 1e308]),
    ("skeleton.parents", [1, 0, -1]), ("skeleton.parents", [-1, -1, 0]),
    ("skeleton.parents", [0, 1, 2]), ("skeleton.parents", [-1, 3, 0]),
    ("skeleton.parents", [-1, False, 1]), ("skeleton.names", ["a", "a", "c"]),
    ("skeleton.names", ["a", " ", "c"]), ("local.rotation_xyzw", []),
    ("rest.rotation_xyzw", [[0, 0, 0, 0]] * 3), ("rest.rotation_xyzw", [[0, 0, 0, 1.001]] * 3),
    ("rest.translation_m", [[float("nan"), 0, 0]] * 3),
    ("local.translation_m", [[[0, 0, 0]] * 2] * 3),
    ("contacts.j0", [1, 1, 0]), ("contacts.j1", [True]), ("contacts.unknown", [True] * 3),
    ("channels.blink", [0, [], 0]), ("channels.blink", [1, 2]), ("schema", "other"),
    ("catalog", "self-approval"),
])
def test_rejected_samples(tmp_path, path, value):
    data = sample(3)
    parent, _, key = path.rpartition(".")
    (data[parent] if parent else data)[key] = value
    with pytest.raises(ValueError):
        check(tmp_path, data)


def test_ancestry(tmp_path):
    clip = write(tmp_path / "renamed.json", sample())
    catalog = tmp_path / "catalog.json"
    child, left, right, source = digest(clip), "a" * 64, "b" * 64, "c" * 64
    entries = {child: record(left, right), left: record(source), right: record(source)}
    with pytest.raises(ValueError, match="missing ancestor"):
        validate(clip, catalog=write(catalog, entries))
    for change in (
        {"kind": "BONES"}, {"usage": "evaluation"}, {"evidence": ""},
        {"license": "NVIDIA Open Model Agreement"}, {"license": "GPL-3.0-CLI-ISOLATED"},
        {"license": "NC"}, {"kind": "derived"}, {"parents": [left]}, record(child),
    ):
        entries[source] = record() | change
        with pytest.raises(ValueError):
            validate(clip, catalog=write(catalog, entries))
    entries[source] = record()
    report = validate(clip, catalog=write(catalog, entries))
    order = [r["sha256"] for r in report["lineage"]]
    assert order[0] == source and order[-1] == child and sorted(order[1:-1]) == [left, right]
    clip.write_bytes(clip.read_bytes() + b" ")
    with pytest.raises(ValueError, match="unapproved"):
        validate(clip, catalog=catalog)


def test_duplicate_keys(tmp_path):
    clip = tmp_path / "clip.json"
    clip.write_text('{"schema":0,"schema":1}')
    catalog = write(tmp_path / "catalog.json", {digest(clip): record()})
    with pytest.raises(ValueError, match="duplicate"):
        validate(clip, catalog=catalog)


def test_request_paths(tmp_path, capsys):
    job = tmp_path / "job"
    job.mkdir()
    clip = write(tmp_path / "clip.json", sample())
    catalog = write(tmp_path / "catalog.json", {digest(clip): record()})
    for name in (str(clip), "../clip.json", "X:clip.json", "//server/share/clip.json"):
        request = write(job / "request.json", {"clip": name})
        assert main(["validate", "--request", str(request), "--catalog", str(catalog)]) == 1
        result = capsys.readouterr()
        assert not result.out and "request-local" in json.loads(result.err)["error"]


def test_real_action(tmp_path):
    src = Path(__file__).resolve().parents[3] / "research/legacy-models/total-body/showcase/female_stylized_npr16/body.glb"
    approved = "148d0ee6d9149d3a7cb9da862ae0e7da02ae6868a420fcbcc05ca632e6436ce2"
    assert digest(src) == approved
    job = tmp_path / "job"
    job.mkdir()
    raw = job / "input.glb"
    raw.write_bytes(src.read_bytes())
    assert digest(raw) == approved
    subprocess.run([
        resolve_blender_bin(), "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
        "-P", Path(__file__).with_name("sample_action.py"), "--", raw, job,
    ], check=True, timeout=90)
    clip = job / "clip.json"
    approved_clip = digest(clip)
    catalog = write(tmp_path / "catalog.json", {
        approved: record() | {"evidence": "Blender Studio Human Base Meshes v1.4.1 / CC0 ROM showcase"},
        approved_clip: record(approved) | {"evidence": "Blender sampled ROM_StressTest at 24 Hz"},
    })
    report = validate(clip, catalog=catalog)
    assert report["joints"] == 54 and report["frames"] == 65 and report["duration_s"] == 64 / 24
    write(job / "request.json", {"clip": "clip.json"})

    def cli(*args):
        return subprocess.run(["total-motion", "validate", "--catalog", catalog, *args], check=False,
                              cwd=tmp_path, capture_output=True, text=True, timeout=30)

    for args in [("--clip", "job/clip.json"), ("--request", "job/request.json")]:
        result = cli(*args)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == report
    times = [i / 24 for i in range(65)]
    plan = write(job / "plan.json", {
        "schema": "total.motion.plan/1",
        "movement": [{"owner": "mover", "start_s": 0, "end_s": times[-1]}],
        "masks": {"arm": {"upperarm_l": 1, "clavicle_l": 0.5}},
        "layers": {"gesture": {
            "mode": "override", "priority": 1, "mask": "arm", "weight": "alpha",
            "start_s": times[2], "end_s": times[59],
        }},
        "curves": {"alpha": np.sin(np.linspace(0, np.pi, 65)).tolist()},
        "events": [{"id": "pose", "time_s": times[52], "fixed": True}],
        "videos": [], "warps": [],
    })
    write(job / "game.json", {"clip": "clip.json", "plan": "plan.json"})
    game = handoff(clip, plan, catalog=catalog)
    assert game["validation"] == report and game["time_s"] == times
    assert game["engine_status"] == "pending" and game["root"] == "root"
    for args in [("--clip", "job/clip.json", "--plan", "job/plan.json"), ("--request", "job/game.json")]:
        result = subprocess.run(["total-motion", "handoff", "--catalog", catalog, *args], check=True,
                                cwd=tmp_path, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == game
    assert digest(clip) == approved_clip
    data = json.loads(clip.read_bytes())
    parents = data["skeleton"]["parents"]
    local = np.zeros((65, 54, 4, 4))
    q = np.array(data["local"]["rotation_xyzw"])
    local[:, :, :3, :3] = Rotation.from_quat(q.reshape(-1, 4)).as_matrix().reshape(65, 54, 3, 3)
    local[:, :, :3, 3] = data["local"]["translation_m"]
    local[:, :, 3, 3] = 1
    for i, p in enumerate(parents):
        if p != -1:
            assert p < i
            local[:, i] = local[:, p] @ local[:, i]
    expected = np.array(json.loads((job / "worlds.json").read_bytes()))
    error = np.linalg.norm((local - expected)[:, :, :3, 3], axis=-1).max()
    actual_r, reference_r = [
        Rotation.from_matrix(m[:, :, :3, :3].reshape(-1, 3, 3)) for m in (local, expected)
    ]
    degrees = np.degrees((actual_r.inv() * reference_r).magnitude()).max()
    print("Blender world max error (m, degrees):", error, degrees)
    assert error < 1e-5 and degrees < 0.01
    assert np.ptp(local[:, parents.index(-1), 1, 3]) < 1e-6
    assert np.ptp(local[:, data["skeleton"]["names"].index("pelvis"), 1, 3]) > 0.09
    write(job / "request.json", {"clip": "clip.json", "catalog": "other.json"})
    result = cli("--request", "job/request.json")
    assert result.returncode and not result.stdout and "error" in json.loads(result.stderr)
    clip.write_bytes(clip.read_bytes() + b" ")
    result = cli("--clip", clip)
    assert result.returncode and not result.stdout and "unapproved" in result.stderr
