import copy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np
import pytest
from scipy.ndimage import distance_transform_edt

from test_guides import ROOT, checked, request_for
from test_repair import BLENDS
from total_texture.gradient import gradient
from total_texture.guides import guides


@pytest.fixture(scope="module")
def chest(tmp_path_factory):
    base = tmp_path_factory.mktemp("gradient")
    case = "jrpg_chest"
    source = ROOT / "research/legacy-models/total-prop/showcase" / case
    request = base / "request.json"
    request.write_text(json.dumps(request_for(case, base)), encoding="utf8")
    meta = guides(request, base / "guide")

    def ref(path):
        return dict(path=path.relative_to(base).as_posix(), sha256=sha256(path.read_bytes()).hexdigest())

    def image(name, space):
        path = base / name
        path.write_bytes((source / name).read_bytes())
        return dict(**ref(path), source_license=meta["source_license"], color_space=space,
                    glb_sha256=meta["glb_sha256"], part="Body", slot="M_TotalProp_PBR", uv_set="TEXCOORD_0")

    blend = base / "prop.blend"
    blend.write_bytes((source / blend.name).read_bytes())
    assert ref(blend)["sha256"] == BLENDS[case]
    spec = dict(views=ref(base / "guide/views.json"), blend=ref(blend), part="Body", slot="M_TotalProp_PBR",
                padding_px=3, base_color=image("BaseColor.png", "sRGB"), ao=image("AO.png", "linear"),
                ramps=[dict(signal="ao", strength=0.1, stops=[[0, [0, 0, 0]], [1, [1, 1, 1]]]),
                       dict(signal="z", strength=1, stops=[[0, [0, 0, 0]], [1, [1, 0, 0]]])])
    return base, spec


def test_installed_gradient_and_reuse(chest):
    base, spec = chest
    request = base / "gradient.json"
    request.write_text(json.dumps(spec), encoding="utf8")
    dest = base / "stage3"
    exe = Path(sys.executable).with_name("total-texture.exe" if os.name == "nt" else "total-texture")
    subprocess.run([exe, "gradient", "--request", request, "--out", dest], check=True)
    doc = json.loads((dest / "textures.json").read_bytes())
    row, = doc["maps"]
    assert (row["part"], row["slot"], row["uv_set"]) == ("Body", "M_TotalProp_PBR", "TEXCOORD_0")
    assert row["semantic"] == "base_color" and row["color_space"] == "sRGB"
    out = cv2.imread(str(checked(dest, row)))
    report = json.loads(checked(dest, doc["report"]).read_bytes())
    checked(dest, report["sheet"])
    with np.load(checked(dest, report["signals"])) as data:
        valid = data["valid"]
        assert report["valid"] == valid.sum() > 0 and report["changed"] > 0
        ao = cv2.imread(str(checked(base, spec["ao"])), cv2.IMREAD_UNCHANGED)
        np.testing.assert_allclose(data["ao"][valid], ao[valid] / 255)
        assert data["curvature"][valid].min() < -1 and data["curvature"][valid].max() > 1
        z = data["z"][valid]
        assert -0.002 < z.min() < 0 and 0.48 < z.max() < 0.482
        assert not out[valid, :2].any()
        expected = np.where(z < 0.0031308, 12.92 * z, 1.055 * np.maximum(z, 0) ** (1 / 2.4) - 0.055)
        np.testing.assert_allclose(out[valid, 2], np.rint(np.clip(expected, 0, 1) * 255), atol=1)
        far = distance_transform_edt(~valid) > 3
        original = cv2.imread(str(checked(base, spec["base_color"])))
        np.testing.assert_array_equal(original[far], out[far])
        modified = np.any(out != original, axis=2)
        assert report["changed"] == (modified & valid).sum()
        assert report["padding_changed"] == (modified & ~valid).sum() > 0
        assert report["source_licenses"] == [spec["ao"]["source_license"]]
    with pytest.raises(FileExistsError):
        gradient(request, dest)

    reuse = copy.deepcopy(spec)
    del reuse["base_color"], reuse["ao"]
    reuse["texture_set"] = dict(path="stage3/textures.json",
                                sha256=sha256((dest / "textures.json").read_bytes()).hexdigest())
    reuse["ramps"] = [dict(spec["ramps"][1], strength=0)]
    request.write_text(json.dumps(reuse), encoding="utf8")
    result = gradient(request, base / "unchanged")
    assert result["changed"] == 0
    assert (base / "unchanged/base_color.png").read_bytes() == (dest / "base_color.png").read_bytes()


@pytest.mark.parametrize("field,value", [
    ("uv_set", "TEXCOORD_1"), ("part", "Lid"), ("color_space", "sRGB"),
    ("glb_sha256", "0" * 64), ("sha256", "0" * 64), ("source_license", "NC"),
])
def test_mismatched_signal_is_not_published(chest, field, value):
    base, spec = chest
    bad = copy.deepcopy(spec)
    bad["ao"][field] = value
    request = base / "bad.json"
    request.write_text(json.dumps(bad), encoding="utf8")
    with pytest.raises(ValueError):
        gradient(request, base / "bad")
    assert not (base / "bad").exists()


@pytest.mark.parametrize("fault", ["hash", "license", "missing", "target"])
def test_reject_invalid_bake_report(chest, fault, tmp_path):
    base, spec = chest
    ref = spec["base_color"]
    meta = json.loads((base / spec["views"]["path"]).read_bytes())
    data = (base / ref["path"]).read_bytes()
    (tmp_path / "base.png").write_bytes(data)
    surface = next(s for s in meta["surfaces"] if s["part"] == ref["part"])
    target = {key: surface[key] for key in ("part", "slot", "uv_set", "material_index", "surface_id")}
    target["scene_index"] = meta["scene_index"]
    report = dict(**target, glb_sha256=ref["glb_sha256"], missing=0,
                  observations=[dict(view_id=v["camera"]["view_id"], source_license=ref["source_license"])
                                for v in meta["views"]])
    if fault == "license":
        report["observations"][0]["source_license"] = "NC"
    elif fault == "missing":
        report["missing"] = 1
    elif fault == "target":
        report["part"] = "Lid"
    payload = json.dumps(report).encode()
    (tmp_path / "report.json").write_bytes(payload)
    row = dict(**target, semantic="base_color", color_space="sRGB", path="base.png", sha256=ref["sha256"])
    row["report"] = dict(path="report.json", sha256="0" * 64 if fault == "hash" else sha256(payload).hexdigest())
    doc = dict(schema="total.texture.set/1", glb_sha256=ref["glb_sha256"], maps=[row],
               source_license=ref["source_license"])
    (tmp_path / "textures.json").write_text(json.dumps(doc), encoding="utf8")
    request = dict(views=base / spec["views"]["path"], texture_set=tmp_path, part=ref["part"],
                   slot=ref["slot"], ramps=[spec["ramps"][1]])
    with pytest.raises(ValueError):
        gradient(request, tmp_path / "out")
