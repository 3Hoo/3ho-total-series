import json

import pytest
from motion_inputs import digest, record, sample, write
from total_motion import handoff, validate
from total_motion.cli import main


def plan():
    return {
        "schema": "total.motion.plan/1",
        "movement": [
            {"start_s": 2, "end_s": 2.03, "owner": "mover"},
            {"start_s": 2.03, "end_s": 2.09, "owner": "clip_root"},
        ],
        "masks": {"upper": {"j0": 1, "j2": 0.25}, "arm": {"j2": 1}},
        "layers": {
            "aim": {"mode": "override", "mask": "upper", "priority": 1,
                    "start_s": 2, "end_s": 2.09, "weight": "aim_alpha"},
            "recoil": {"mode": "additive", "mask": "arm", "priority": 2,
                       "start_s": 2.03, "end_s": 2.09, "weight": 0.75, "base": "rest"},
        },
        "curves": {"aim_alpha": [0, 1, 0]},
        "events": [{"id": "impact", "time_s": 2.03, "fixed": True},
                   {"id": "fx", "time_s": 2.05, "fixed": False}],
        "warps": [{"start_s": 2.04, "end_s": 2.09, "target": "vault"}],
        "videos": [],
    }


@pytest.fixture
def files(tmp_path):
    data = json.loads(json.dumps(sample(3)))
    data["time_s"] = [2, 2.03, 2.09]
    data["local"]["rotation_xyzw"][1][1][3] = -1
    data["local"]["translation_m"][2][1][0] = 0.5
    data["local"]["translation_m"][1][0][1] = 0.2
    clip = write(tmp_path / "clip.json", data)
    settings = write(tmp_path / "plan.json", plan())
    catalog = write(tmp_path / "catalog.json", {digest(clip): record()})
    return clip, settings, catalog


def test_bound_output(files, tmp_path):
    clip, settings, catalog = files
    before = [digest(p) for p in files]
    out = tmp_path / "published"
    path = out / "handoff.json"
    result = handoff(clip, settings, catalog=catalog, out=out)
    assert result == json.loads(path.read_bytes()) == handoff(clip, settings, catalog=catalog, check=path)
    assert result["root"] == "j1"
    assert result["time_s"] == [2, 2.03, 2.09]
    assert result["contacts"] == sample(3)["contacts"]
    assert result["channels"] == sample(3)["channels"]
    assert result["controls"]["events"] == plan()["events"]
    assert str(tmp_path) not in path.read_text()
    assert before == [digest(p) for p in files]
    with pytest.raises(FileExistsError):
        handoff(clip, settings, catalog=catalog, out=out)
    assert result == json.loads(path.read_bytes())


@pytest.mark.parametrize("changed", ["clip", "plan", "catalog", "handoff"])
def test_stale(files, tmp_path, changed):
    clip, settings, catalog = files
    path = tmp_path / "handoff.json"
    result = handoff(clip, settings, catalog=catalog, out=tmp_path)
    if changed == "clip":
        clip.write_bytes(clip.read_bytes() + b" ")
        write(catalog, {digest(clip): record()})
    if changed == "catalog":
        write(catalog, {digest(clip): record() | {"evidence": "other"}})
    if changed == "plan":
        write(settings, plan() | {"events": []})
    if changed == "handoff":
        result["engine_status"] = "verified"
        write(path, result)
    with pytest.raises(ValueError, match="stale"):
        handoff(clip, settings, catalog=catalog, check=path)


@pytest.mark.parametrize(("field", "value"), [
    ("schema", "other"), ("movement", []), ("movement.0.owner", "both"),
    ("movement.0.start_s", 2.01), ("movement.1.end_s", 2.08),
    ("movement.0.end_s", 2.04), ("movement.1.start_s", 2.02),
    ("movement.1.start_s", 2.04), ("movement.1.owner", "mover"),
    ("masks.upper.j1", 1), ("masks.upper.j3", 1), ("masks.arm.j2", 0),
    ("masks.arm.j2", True), ("masks.arm.j2", 1.2), ("layers.aim.priority", 2),
    ("layers.aim.priority", True), ("layers.aim.mask", "missing"),
    ("layers.aim.weight", "missing"), ("layers.aim.weight", 1.01),
    ("layers.aim.end_s", 2), ("layers.aim.mode", "base"), ("layers.aim.base", "rest"),
    ("layers.recoil.base", 2.04), ("layers.recoil.base", None),
    ("curves.aim_alpha", [0, 1]), ("curves.blink", [0, 1, 0]),
    ("curves.aim_alpha", [0, float("nan"), 1]), ("curves.aim_alpha", [0, -1, 1]),
    ("events.0.time_s", 2.000001), ("events.1.time_s", 2.1), ("events.1.id", "impact"),
    ("events.0.fixed", 1), ("warps.0.start_s", 2.02), ("warps.0.end_s", 2.04),
    ("warps.0.target", ""), ("warps", plan()["warps"] * 2), ("videos", {}),
    ("videos", [{"path": "../x", "role": "target"}]), ("unexpected", 0),
])
def test_invalid_plan(files, tmp_path, field, value):
    clip, settings, catalog = files
    obj = p = plan()
    keys = field.split(".")
    for part in keys[:-1]:
        p = p[int(part)] if isinstance(p, list) else p[part]
    p[keys[-1]] = value
    write(settings, obj)
    with pytest.raises(ValueError):
        handoff(clip, settings, catalog=catalog, out=tmp_path)
    assert not (tmp_path / "handoff.json").exists()


def test_mover_rotating_or_travelling_between_equal_endpoints(files):
    clip, settings, catalog = files
    obj = json.loads(clip.read_bytes())
    obj["local"]["translation_m"][2][1][0] = 0
    write(settings, plan() | {"movement": [{"owner": "mover", "start_s": 2, "end_s": 2.09}], "warps": []})
    for rotation, travel in [([0, 0, 1, 0], 0), ([0, 0, 0, 1], 0.01)]:
        obj["local"]["rotation_xyzw"][1][1] = rotation
        obj["local"]["translation_m"][1][1][0] = travel
        write(clip, obj)
        with pytest.raises(ValueError, match="stationary"):
            handoff(clip, settings, catalog=write(catalog, {digest(clip): record()}))


def test_adjacent_layers(files):
    clip, settings, catalog = files
    cfg = plan()
    cfg["layers"]["aim"].update(priority=2, end_s=2.03, weight="blink")
    cfg["layers"]["recoil"]["base"] = 2.03
    handoff(clip, write(settings, cfg), catalog=catalog)


def test_single_pose(files):
    clip, settings, catalog = files
    data = sample(3)
    data["time_s"] = [0]
    for group in ("contacts", "channels", "local"):
        data[group] = {k: v[:1] for k, v in data[group].items()}
    write(clip, data)
    write(catalog, {digest(clip): record()})
    write(settings, plan() | {"movement": [{"owner": "mover", "start_s": 0, "end_s": 0}],
                              "warps": [], "layers": {}, "curves": {}, "events": []})
    assert handoff(clip, settings, catalog=catalog)["time_s"] == [0]


def test_reference_is_not_a_derivation(files, tmp_path):
    clip, settings, catalog = files
    media = tmp_path / "source.bin"
    media.write_bytes(b"opaque provenance test input")
    source = digest(media)
    key = digest(clip)
    video = record() | {"video_roles": ["target", "reference", "extract"]}
    entries = {key: record(), source: video}
    item = {"path": media.name, "role": "reference"}
    for role in ("reference", "target"):
        item["role"] = role
        write(settings, plan() | {"videos": [item]})
        report = handoff(clip, settings, catalog=write(catalog, entries))
        assert report["videos"][source]["role"] == role
        assert report["validation"]["lineage"] == [{"sha256": key, **record()}]
    with pytest.raises(ValueError, match="video role"):
        handoff(clip, settings, catalog=write(catalog, entries | {source: record()}))
    entries[key] = record(source)
    with pytest.raises(ValueError, match="ancestry"):
        handoff(clip, settings, catalog=write(catalog, entries))
    with pytest.raises(ValueError, match="missing extraction"):
        handoff(clip, write(settings, plan()), catalog=catalog)
    item["role"] = "extract"
    write(settings, plan() | {"videos": [item]})
    assert handoff(clip, settings, catalog=catalog)["videos"][source]["role"] == "extract"
    write(catalog, entries | {source: video | {"video_roles": ["reference"]}})
    with pytest.raises(ValueError, match="video role"):
        validate(clip, catalog=catalog)
    with pytest.raises(ValueError, match="ancestry"):
        handoff(clip, settings, catalog=write(catalog, entries | {key: record()}))
    media.write_bytes(b"changed")
    with pytest.raises(ValueError):
        handoff(clip, settings, catalog=write(catalog, entries))


@pytest.mark.parametrize("role", ["reference", "target"])
@pytest.mark.parametrize("ancestor_role", ["reference", "target", "extract"])
def test_derived_video_requires_declared_role_throughout(files, tmp_path, role, ancestor_role):
    clip, settings, catalog = files
    source = tmp_path / "source.bin"
    source.write_bytes(b"licensed source")
    trim = tmp_path / "trim.bin"
    trim.write_bytes(b"trimmed source")
    transcode = tmp_path / "transcode.bin"
    transcode.write_bytes(b"transcoded trim")
    write(catalog, {
        digest(clip): record(),
        digest(source): record() | {"video_roles": [ancestor_role]},
        digest(trim): record(digest(source)) | {"video_roles": [role, "extract"]},
        digest(transcode): record(digest(trim)) | {"video_roles": [role]},
    })
    write(settings, plan() | {"videos": [{"path": transcode.name, "role": role}]})
    if ancestor_role != role:
        with pytest.raises(ValueError, match="video role not authorized"):
            handoff(clip, settings, catalog=catalog, out=tmp_path)
        assert not (tmp_path / "handoff.json").exists()
    else:
        result = handoff(clip, settings, catalog=catalog)
        video = result["videos"][digest(transcode)]
        assert [entry["sha256"] for entry in video["lineage"]] == [
            digest(source), digest(trim), digest(transcode)
        ]


def test_request_rejection(files, tmp_path, capsys):
    clip, settings, catalog = files
    request = tmp_path / "job.json"
    for job in [{"clip": clip.name, "plan": "../plan.json"},
                {"clip": clip.name, "plan": settings.name, "catalog": catalog.name}]:
        write(request, job)
        assert main(["handoff", "--request", str(request), "--catalog", str(catalog)]) == 1
        io = capsys.readouterr()
        assert not io.out and "error" in json.loads(io.err)
    settings.write_text('{"events":[],"events":[]}')
    with pytest.raises(ValueError, match="duplicate"):
        handoff(clip, settings, catalog=catalog)
