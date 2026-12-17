from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np
import pytest

from test_render import request_at
from total_material.assembly import calibrate
from total_material.definition import define, view_settings
from total_preview.cli import render


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def frozen(folder):
    return {p.relative_to(folder): file_hash(p) for p in folder.rglob("*") if p.is_file()}


def row(folder, key, x):
    path = folder / "material.json"
    return dict(id=key, material=dict(path=f"{folder.name}/material.json", sha256=file_hash(path)),
                transform=[[1, 0, 0, x], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])


def invoke(command, path, dest):
    exe = Path(sys.executable).with_name("total-material.exe" if os.name == "nt" else "total-material")
    subprocess.run([exe, command, "--request", path, "--out", dest], check=True)
    recipe = json.loads((dest / "bindings.json").read_bytes())
    marker = "material.json" if command == "define" else "handoff.json"
    version = json.loads((dest / marker).read_bytes())
    assert version["engine_status"] == recipe["engine_status"] == "pending"
    assert version["bindings_sha256"] == file_hash(dest / "bindings.json")
    for ref in [recipe["sheet"], recipe["report"], *(v for i in recipe["instances"] for v in i["textures"].values())]:
        assert file_hash(dest / ref["path"]) == ref["sha256"]
    return recipe


def assembly(tmp, placements, label):
    path = tmp / f"{label}.json"
    path.write_text(json.dumps({"assembly_id": label, "placements": placements}), encoding="utf8")
    return path


LID = dict(part="Lid", slot="M_TotalProp_PBR")


def test_frozen_texture_set_and_independent_adjustments(tmp_path):
    request = request_at(tmp_path, "prop", "jrpg_chest", texture_set="textures.json",
                         settings=[dict(LID, tint=[0.3, 0.85, 1])])
    source = tmp_path / "original-input"
    pixels = cv2.imread(str(source / "BaseColor.png"))
    changed = tmp_path / "retint.png"
    assert cv2.imwrite(str(changed), pixels[:, :, ::-1])
    override = dict(LID, semantic="base_color", uv_set="UV0", path=changed.name,
                    sha256=file_hash(changed), color_space="sRGB")
    manifest = dict(schema="total.texture.set/1", glb_sha256=file_hash(source / "prop.glb"), maps=[override])
    (tmp_path / "textures.json").write_text(json.dumps(manifest), encoding="utf8")
    part = tmp_path / "frozen"
    define(request, part)
    changed.rename(tmp_path / "disconnected.png")
    placement = row(part, "single", 0)
    placement["overrides"] = [dict(LID, roughness_bias=0.6)]
    result = tmp_path / "adjusted"
    calibrate(assembly(tmp_path, [placement], "prop"), result)
    recipe = json.loads((result / "bindings.json").read_bytes())
    for item in recipe["instances"]:
        target = item["part"] == "Lid"
        expected = override["sha256"] if target else file_hash(source / "BaseColor.png")
        assert item["textures"]["base_color"]["sha256"] == expected
        assert item["vectors"]["BaseColorTint"] == ([0.3, 0.85, 1] if target else [1, 1, 1])
        assert item["scalars"]["RoughnessBias"] == (0.6 if target else 0)
    assert file_hash(part / "sheet.png") != file_hash(result / "sheet.png")


def test_reusable_definition_and_placement_isolation(tmp_path):
    request = request_at(tmp_path, "prop", "jrpg_chest")
    baseline = frozen(tmp_path / "original-input")
    part = tmp_path / "part"
    recipe = invoke("define", request, part)
    assert len(recipe["masters"]) == 1 and len(recipe["instances"]) == 6
    render(request, tmp_path / "legacy")
    assert file_hash(part / "sheet.png") == file_hash(tmp_path / "legacy/sheet.png")
    assert frozen(tmp_path / "original-input") == baseline
    (tmp_path / "original-input").rename(tmp_path / "offline")
    before = frozen(part)
    left, right = row(part, "left", -0.48), row(part, "right", 0.48)
    plain = invoke("calibrate", assembly(tmp_path, [left, right], "plain"), tmp_path / "plain")
    adjusted = dict(right, overrides=[dict(LID, tint=[0.1, 0.9, 0.2], roughness_bias=0.4)])
    changed = invoke("calibrate", assembly(tmp_path, [left, adjusted], "variant"), tmp_path / "variant")
    assert len(changed["masters"]) == 1 and len({i["name"] for i in changed["instances"]}) == 12
    assert {i["name"] for i in plain["instances"]}.isdisjoint(i["name"] for i in changed["instances"])
    for inst in changed["instances"]:
        selected = inst["placement"] == "right" and inst["part"] == "Lid"
        assert inst["vectors"]["BaseColorTint"] == ([0.1, 0.9, 0.2] if selected else [1, 1, 1])
        assert inst["scalars"]["RoughnessBias"] == (0.4 if selected else 0)
        assert inst["parent"] == changed["masters"][0]["name"]
    images = [cv2.imread(str(tmp_path / version / "sheet.png")) for version in ("plain", "variant")]
    difference = cv2.absdiff(*images)[48:462, :512]
    assert not difference[:, :256].any() and difference[:, 256:].max() > 20
    assert frozen(part) == before and frozen(tmp_path / "offline") == baseline


def test_head_calibration_respects_local_light_and_base_settings(tmp_path):
    spec = dict(part="Skin", slot="Skin_NPR.001", tint=[1, 0.85, 0.9])
    request = request_at(tmp_path, "head", "styleb_2eye", settings=[spec])
    part = tmp_path / "head"
    define(request, part)
    pose = row(part, "portrait", 0)
    pose["transform"][:2] = [[0, -1, 0, 0], [1, 0, 0, 0]]
    dest = tmp_path / "result"
    result = invoke("calibrate", assembly(tmp_path, [pose], "turn"), dest)
    skin = next(i for i in result["instances"] if i["part"] == "Skin")
    assert skin["scalars"]["LightAzimuthDeg"] == -52
    rendered = json.loads((dest / "report.json").read_bytes())
    assert rendered["views"][0]["face_azimuths"] == [-52]
    assert rendered["views"][2]["face_azimuths"] == [135]
    assert skin["vectors"]["BaseColorTint"] == spec["tint"]
    for semantic, name in (("ilm", "ILM_Mask_Map.png"), ("face_sdf", "FaceSDF_Map.png")):
        assert skin["textures"][semantic]["sha256"] == file_hash(request.parent / "original-input" / name)


def test_extreme_view_angle():
    with pytest.raises(ValueError):
        view_settings({"yaw": 10**400})


def test_invalid_and_stale_assembly_inputs_leave_no_output(tmp_path):
    part = tmp_path / "part"
    define(request_at(tmp_path, "prop", "jrpg_chest"), part)
    original = row(part, "instance", 0)
    broken = deepcopy(original)
    broken["material"]["sha256"] = "0" * 64
    for variants in ([broken], [original, dict(original, id="INSTANCE")], [],
                     [dict(original, transform=np.zeros((4, 4)).tolist())],
                     [dict(original, transform=np.diag([1, 1, 1e-9, 1]).tolist())],
                     [dict(original, overrides=[dict(LID, tint=[1, 1, 1])] * 2)],
                     [dict(original, overrides=[dict(LID, part="unknown", tint=[1, 1, 1])])]):
        with pytest.raises(ValueError):
            calibrate(assembly(tmp_path, variants, "bad"), tmp_path / "out")
        assert not (tmp_path / "out").exists()
    request = assembly(tmp_path, [original], "stale")
    for path in (next((part / "textures").glob("*.png")), part / "bindings.json", part / "sheet.png",
                 part / "source" / "asset.json", part / "source" / "scene.glb"):
        data = path.read_bytes()
        path.write_bytes(data + b"changed")
        with pytest.raises(ValueError):
            calibrate(request, tmp_path / "out")
        assert not (tmp_path / "out").exists()
        path.write_bytes(data)
