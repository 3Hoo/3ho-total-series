import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import cv2
import numpy as np
import pytest

from test_guides import ROOT, checked, request_for
from test_repair import BLENDS
from total_texture.bake import bake
from total_texture.guides import guides
from total_texture.repair import MissingEvidence


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    folder = tmp_path_factory.mktemp("aligned")
    case = "jrpg_chest"
    guide = folder / "request.json"
    guide.write_text(json.dumps(request_for(case, folder)), encoding="utf8")
    version = folder / "guide"
    meta = guides(guide, version)
    shutil.copyfile(ROOT / f"research/legacy-models/total-prop/showcase/{case}/prop.blend", folder / "source.blend")
    path = version / "views.json"
    rows = []
    for v in meta["views"]:
        ref = v["images"]["color_id"]
        rows.append(dict(view_id=v["camera"]["view_id"], source_license=meta["source_license"],
                         rgb=dict(path="guide/" + ref["path"], sha256=ref["sha256"])))
    spec = dict(views=dict(path="guide/views.json", sha256=hashlib.sha256(path.read_bytes()).hexdigest()),
                blend=dict(path="source.blend", sha256=BLENDS[case]), images=rows[::-1],
                part="Body", slot="M_TotalProp_PBR", size=192, padding_px=3)
    return folder, spec, meta


def test_installed_bake(source):
    folder, spec, meta = source
    request = folder / "bake.json"
    request.write_text(json.dumps(spec), encoding="utf8")
    dest = folder / "result"
    exe = Path(sys.executable).with_name("total-texture.exe" if os.name == "nt" else "total-texture")
    subprocess.run([exe, "bake", "--request", request, "--out", dest], check=True)
    doc = json.loads((dest / "textures.json").read_bytes())
    assert doc["schema"] == "total.texture.set/1" and doc["glb_sha256"] == meta["glb_sha256"]
    row, = doc["maps"]
    assert (row["part"], row["slot"]) == (spec["part"], spec["slot"])
    assert (row["semantic"], row["uv_set"], row["color_space"]) == ("base_color", "TEXCOORD_0", "sRGB")
    image = cv2.imread(str(checked(dest, row)))
    expected = next(s["color_rgb"] for s in meta["surfaces"] if s["part"] == "Body")
    assert np.max(abs(image[image.any(axis=2), ::-1].astype(int) - expected)) == 0
    report = json.loads(checked(dest, doc["report"]).read_bytes())
    assert report["observed"] + report["filled"] == report["valid"] > 0
    assert report["missing"] == 0
    checked(dest, report["sheet"])
    checked(dest, report["coverage"])
    with pytest.raises(FileExistsError):
        bake(request, dest)


@pytest.mark.parametrize("reason", [
    "duplicate", "missing_view", "license", "pixels", "version", "size", "slot", "mask", "nonbinary",
])
def test_reject_misaligned_or_untrusted(source, reason):
    folder, original, _ = source
    spec = copy.deepcopy(original)
    row = spec["images"][0]
    if reason == "duplicate":
        row["view_id"] = spec["images"][1]["view_id"]
    elif reason == "missing_view":
        spec["images"].pop()
    elif reason == "nonbinary":
        path = folder / "gray.png"
        assert cv2.imwrite(str(path), np.full((192, 192), 128, np.uint8))
        row["mask"] = dict(path=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    elif reason == "license":
        row["source_license"] = "NC"
    elif reason == "pixels":
        row["rgb"]["sha256"] = "0" * 64
    elif reason == "version":
        spec["views"]["sha256"] = "0" * 64
    elif reason == "size":
        path = folder / "crop.png"
        assert cv2.imwrite(str(path), cv2.imread(str(folder / row["rgb"]["path"]))[:-1])
        row["rgb"] = dict(path=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    elif reason == "slot":
        spec["slot"] = "unknown"
    else:
        row["mask"] = row["rgb"]
    request = folder / f"{reason}.json"
    request.write_text(json.dumps(spec), encoding="utf8")
    with pytest.raises(ValueError):
        bake(request, folder / reason)
    assert not (folder / reason).exists()


def test_empty_masks_publish_diagnostic_only(source):
    folder, original, _ = source
    spec = copy.deepcopy(original)
    path = folder / "mask.png"
    assert cv2.imwrite(str(path), np.zeros((192, 192), np.uint8))
    for row in spec["images"]:
        row["mask"] = dict(path=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    request = folder / "masked.json"
    request.write_text(json.dumps(spec), encoding="utf8")
    output = folder / "rejected"
    with pytest.raises(MissingEvidence):
        bake(request, output)
    assert not (output / "textures.json").exists()
    report = json.loads((output / "report.json").read_bytes())
    assert report["missing"] == report["valid"] > 0
    assert np.count_nonzero(cv2.imread(str(checked(output, report["mask"])), 0)) == report["missing"]
