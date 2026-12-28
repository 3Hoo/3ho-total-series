import json
import sys

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("cv2")
import reference_diff as diff


def test_no_alignment_or_cropping():
    ref = np.zeros((8, 10, 4), np.uint8)
    ref[2:6, 2:6] = [10, 20, 30, 255]
    got = np.roll(ref, 1, axis=1)
    m, heat = diff.measure(ref, got)
    assert m["silhouette_iou"] == 12 / 20
    assert m["extra_px"] == m["missing_px"] == 4
    assert m["boundary_p95_px"] == m["boundary_max_px"] == 1
    assert heat[3, 2].tolist() == [255, 255, 0]
    assert heat[3, 6].tolist() == [0, 0, 255]
    with pytest.raises(ValueError):
        diff.measure(ref, got[:, :-1])
    with pytest.raises(ValueError):
        diff.measure(ref, got[:, :, :3])


def test_transparent_rgb_soft_alpha_and_roi():
    ref = np.zeros((5, 6, 4), np.uint8)
    got = ref.copy()
    got[0, 0, 1] = 50
    m, _ = diff.measure(ref, got)
    assert m["visible_changed_px"] == 0 and m["silhouette_iou"] is None
    assert m["boundary_p95_px"] is None and m["deltaE76_mean"] is None
    ref[2, 2, 3], got[2, 2, 3] = 127, 128
    got[1, 1, 3] = 64
    roi = np.zeros(ref.shape[:2], bool)
    roi[2, 2] = True
    m, _ = diff.measure(ref, got, roi)
    assert m["alpha_changed_px"] == m["extra_px"] == m["visible_changed_px"] == 1
    assert m["silhouette_iou"] == 0 and m["boundary_max_px"] is None
    assert diff.measure(ref, got)[0]["visible_changed_px"] == 2
    with pytest.raises(ValueError):
        diff.measure(ref, got, roi[1:])


def test_solid_background_and_region_edges_are_not_silhouettes():
    ref = np.full((12, 12, 4), 255, np.uint8)
    got = ref.copy()
    got[4:6, 4:6, 0] = 0
    m, _ = diff.measure(ref, got)
    assert m["silhouette_iou"] is None and m["boundary_p95_px"] is None
    assert m["visible_changed_px"] == 4
    ref[0, :, 3] = got[0, :, 3] = 0
    roi = np.zeros(ref.shape[:2], bool)
    roi[3:7, 3:7] = True
    m, _ = diff.measure(ref, got, roi)
    assert m["boundary_max_px"] is None and m["deltaE76_p95"] > 0
    with pytest.raises(ValueError):
        diff.measure(ref, got, roi.astype(np.uint8))


def test_rgb_report_and_no_overwrite(tmp_path, monkeypatch):
    path, candidate, region, out = [
        tmp_path / name for name in ("기준.png", "render.png", "mask.png", "review")
    ]
    Image.new("RGB", (10, 10), "black").save(path)
    Image.new("RGB", (10, 10), "white").save(candidate)
    Image.new("L", (10, 10), 255).save(region)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "reference_diff",
            str(path),
            str(candidate),
            "--region",
            str(region),
            "--out",
            str(out),
        ],
    )
    diff.main()
    m = json.loads((out / "metrics.json").read_text())
    assert m["visible_changed_px"] == 100 and "silhouette_iou" not in m
    assert m["deltaE76_mean"] == pytest.approx(100, abs=0.01)
    assert m["candidate_sha256"] != m["reference_sha256"]
    assert (out / "diff.png").is_file()
    with pytest.raises(FileExistsError):
        diff.main()
    for value in (0, 128):
        Image.new("L", (10, 10), value).save(region)
        with pytest.raises(ValueError):
            diff.read_png(region, mask=True)
