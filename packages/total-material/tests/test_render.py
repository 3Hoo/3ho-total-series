import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import sys
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from test_scene import bundle
from total_preview.cli import render
from total_preview.render import AZIMUTHS


def request_at(tmp_path, module, case, **settings):
    glb, _, _ = bundle(module, case)
    path = tmp_path / "preview.json"
    source = tmp_path / "original-input"
    if not source.exists():
        source.mkdir()
        for item in (glb, glb.with_name("asset.json"), glb.with_name("bindings.json"), *glb.parent.glob("*.png")):
            shutil.copyfile(item, source / item.name)
    path.write_text(json.dumps(dict(glb=f"{source.name}/{glb.name}", **settings)), encoding="utf8")
    return path


def read_output(out):
    recipe = json.loads((out / "bindings.json").read_bytes())
    assert recipe["engine_status"] == "pending"
    assert recipe["schema"] == "total.preview.bindings/1"
    files = [recipe["sheet"], recipe["report"]]
    for instance in recipe["instances"]:
        files.extend(instance["textures"].values())
    for item in files:
        path = (out / item["path"]).resolve()
        assert path.is_relative_to(out.resolve())
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
    sheet = cv2.imdecode(np.frombuffer((out / "sheet.png").read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    assert sheet.shape == (1024, 1024, 3)
    report = json.loads((out / "report.json").read_bytes())
    assert [v["azimuth"] for v in report["views"][2:9]] == list(AZIMUTHS)
    for view in report["views"]:
        x, y, w, h = view["rect"]
        assert sheet[y:y+h, x:x+w].std() > 5
    return recipe, report, sheet


def test_facial_light_direction(tmp_path):
    request = request_at(tmp_path, "head", "styleb_2eye", azimuth=45)
    render(request, tmp_path / "head")
    recipe, report, _ = read_output(tmp_path / "head")
    assert report["cheek_delta"] > 0.008
    assert report["cheek_balance"]["90"] > report["cheek_balance"]["-90"]
    skin = next(i for i in recipe["instances"] if i["part"] == "Skin")
    assert skin["scalars"]["LightAzimuthDeg"] == 45
    assert not skin["textures"]["face_sdf"]["srgb"]


def test_directx_equivalent_normals(tmp_path):
    glb, _, _ = bundle("prop", "jrpg_chest")
    request = request_at(tmp_path, "prop", "jrpg_chest")
    render(request, tmp_path / "original")
    recipe, _, before = read_output(tmp_path / "original")
    image = cv2.imdecode(np.frombuffer(glb.with_name("Normal.png").read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    image[:, :, 1] = 255 - image[:, :, 1]
    raw = cv2.imencode(".png", image)[1].tobytes()
    (tmp_path / "dx.png").write_bytes(raw)
    rows = [dict(part=i["part"], slot=i["slot"], semantic="normal", uv_set="UV0", path="dx.png",
                 color_space="linear", normal_space="DirectX_-Y", sha256=hashlib.sha256(raw).hexdigest())
            for i in recipe["instances"]]
    override = dict(schema="total.texture.set/1", glb_sha256=recipe["glb_sha256"], maps=rows)
    (tmp_path / "textures.json").write_text(json.dumps(override), encoding="utf8")
    request = request_at(tmp_path, "prop", "jrpg_chest", texture_set="textures.json")
    render(request, tmp_path / "converted")
    updated, _, after = read_output(tmp_path / "converted")
    assert all(not i["textures"]["normal"]["flip_green_channel"] for i in updated["instances"])
    assert cv2.absdiff(before, after).mean() < 0.3
    for row in rows:
        row["normal_space"] = "OpenGL_+Y"
    (tmp_path / "textures.json").write_text(json.dumps(override), encoding="utf8")
    render(request, tmp_path / "wrong_space")
    _, _, wrong = read_output(tmp_path / "wrong_space")
    assert cv2.absdiff(before, wrong).mean() > 0.3
    with pytest.raises(FileExistsError):
        render(request, tmp_path / "original")
    (tmp_path / "dx.png").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="SHA-256"):
        render(request, tmp_path / "bad")
    assert not (tmp_path / "bad" / "bindings.json").exists()


def test_positive_green_faces_blender_bitangent(tmp_path):
    request = request_at(tmp_path, "prop", "jrpg_chest", azimuth=0)
    normal = tmp_path / "original-input" / "Normal.png"
    levels = []
    for green in (210, 45):
        image = np.full((32, 32, 3), (225, green, 128), np.uint8)
        normal.write_bytes(cv2.imencode(".png", image)[1].tobytes())
        output = tmp_path / f"green-{green}"
        render(request, output)
        _, _, sheet = read_output(output)
        # The front centre of this CC0 chest has an upward Blender bitangent.
        levels.append(sheet[260:355, 215:297].mean())
    assert levels[0] > levels[1] + 30


@pytest.mark.parametrize("case,workflow", [("female_stylized_npr16", "npr_body"),
                                           ("female_realistic_pbr24", "pbr")])
def test_body_tracks_with_opaque_fabric(tmp_path, case, workflow):
    request = request_at(tmp_path, "body", case, texture_set="fabric.json")
    _, asset, _ = bundle("body", case)
    textile = np.full((512, 512, 3), (99, 67, 27), dtype=np.uint8)
    textile[::12] = (128, 95, 51)
    textile[:, ::48] = (105, 184, 225)
    raw = cv2.imencode(".png", textile)[1].tobytes()
    (tmp_path / "fabric.png").write_bytes(raw)
    row = dict(part="Body", slot="MAT_TotalBody", semantic="base_color", uv_set="UV0",
               color_space="sRGB", path="fabric.png", sha256=hashlib.sha256(raw).hexdigest())
    override = dict(schema="total.texture.set/1", glb_sha256=asset["glb_sha256"], maps=[row])
    (tmp_path / "fabric.json").write_text(json.dumps(override), encoding="utf8")
    output = tmp_path / "body"
    render(request, output)
    recipe, report, _ = read_output(output)
    assert recipe["masters"][0]["workflow"] == workflow
    assert "cheek_balance" not in report
    assert report["light_delta_rgb255"] > 0
    assert recipe["instances"][0]["textures"]["base_color"]["sha256"] == row["sha256"]


def test_canvas_node_contract(tmp_path, monkeypatch):
    request_at(tmp_path, "prop", "barramundi")
    node = Path(__file__).resolve().parents[3] / "skills/total-board/canvas/stage_cli_node.py"
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
    out = tmp_path / "stage4"
    canvas = Mock()
    canvas.log.side_effect = print
    canvas.file.side_effect = lambda path: path
    args = dict(stage_name="preview", work_dir=str(tmp_path), output_file=str(out / "bindings.json"),
                preview_file=str(out / "sheet.png"), unrealcanvas=canvas)
    cli = "total-preview render --request preview.json --out stage4"
    result = runpy.run_path(str(node), init_globals=dict(args, command_line=cli))
    read_output(out)
    assert result["artifact_path"] == args["output_file"]
    assert result["output_sha256"] == hashlib.sha256((out / "bindings.json").read_bytes()).hexdigest()
    canvas.show.assert_any_call(preview=args["preview_file"])
    with pytest.raises(RuntimeError, match="failed with exit code"):
        runpy.run_path(str(node), init_globals=dict(args, command_line=cli))
    with pytest.raises(RuntimeError, match="expected output_file is missing"):
        runpy.run_path(str(node), init_globals=dict(args, command_line="python --version",
                                                  output_file=str(out / "missing.json")))
    (out / "sheet.png").rename(out / "unpublished.png")
    with pytest.raises(FileNotFoundError):
        read_output(out)
