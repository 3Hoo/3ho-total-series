"""Verified disk boundary between producer guides, aligned observations and Preview."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from total_core.sockets import validate_license_gate

from .camera import OrthographicView, build_views
from .geometry import Scene
from .guides import _file, _png
from .projection import Observation, project
from .repair import MissingEvidence, repair


def _path(root, ref):
    path = Path(ref["path"])
    if path.anchor:
        raise ValueError("Expected request-relative path")
    return root / path


def _read(root, ref):
    path = _path(root, ref)
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != ref["sha256"]:
        raise ValueError(f"SHA-256 mismatch: {path.name}")
    return raw


def _image(root, ref, shape):
    raw = _read(root, ref)
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Expected a PNG observation")
    pixels = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
    if pixels is None or pixels.shape != shape or pixels.dtype != np.uint8:
        raise ValueError("Expected aligned 8-bit observation")
    return pixels


def _scene(root, meta):
    if (meta["schema"] != "total.texture.views/1" or meta["uv_origin"] != "top_left"
            or meta["normal_space"] != "world" or meta["scale_m_per_unit"] != 1):
        raise ValueError("Unsupported guide convention")
    validate_license_gate(meta["source_license"], scope="asset_source")
    with np.load(BytesIO(_read(root, meta["scene"])), allow_pickle=False) as data:
        corners, ids, alpha = data["corners"], data["surface_ids"], data["alpha"]
    if (ids.ndim != 1 or ids.dtype != np.int32 or not len(ids)
            or corners.shape != (len(ids), 3, 8) or corners.dtype != np.float64
            or not np.isfinite(corners).all() or alpha.ndim != 1 or alpha.dtype != np.uint8):
        raise ValueError("Invalid guide geometry")
    count = offset = 0
    seen = set()
    for i, item in enumerate(meta["surfaces"]):
        n, w, h = item["triangles"], item["width"], item["height"]
        key = item["part"], item["slot"]
        if (key in seen or any(type(x) is not int or x < 0 for x in (w, h, n))
                or not n or not np.all(ids[count:count + n] == i) or item["alpha_offset"] != offset
                or type(item["two_sided"]) is not bool or not 0 <= item["cutoff"] <= 1
                or (item["alpha_mode"], bool(w), bool(h)) not in
                (("OPAQUE", False, False), ("MASK", True, True))
                or item["uv_set"] not in ("TEXCOORD_0", "TEXCOORD_1")):
            raise ValueError("Invalid guide surface")
        seen.add(key)
        count += n
        offset += w * h
    if count != len(ids) or offset != len(alpha):
        raise ValueError("Guide counts disagree")
    return Scene(meta, meta["surfaces"], corners, ids, alpha)


def _cameras(scene):
    views = scene.source["views"]
    if len(views) != 10:
        raise ValueError("Expected ten calibrated views")
    size = views[0]["camera"]["size"]
    if type(size) is not int or not 64 <= size <= 2048:
        raise ValueError("Invalid guide resolution")
    expected = {v.view_id: v for v in build_views(*scene.bounds, size)}
    cameras = {}
    for item in views:
        cam = OrthographicView.from_dict(item["camera"])
        if cam != expected.pop(cam.view_id, None):
            raise ValueError("Duplicate or uncalibrated view")
        cameras[cam.view_id] = (cam, item)
    return cameras


def _observations(scene, root, images, directory):
    expected = _cameras(scene)
    supplied = {row["view_id"]: row for row in images}
    if len(supplied) != len(images) or supplied.keys() != expected.keys():
        raise ValueError("Exactly one observation per guide view is required")
    for cam, item in expected.values():
        row = supplied[cam.view_id]
        if set(row) - {"view_id", "source_license", "rgb", "mask"}:
            raise ValueError("Unexpected observation fields")
        validate_license_gate(row["source_license"], scope="asset_source")
        with np.load(BytesIO(_read(root, item["visibility"])), allow_pickle=False) as data:
            ids, depth = data["triangle"], data["depth_m"]
        shape = (cam.size, cam.size)
        if (ids.shape != shape or ids.dtype != np.int32 or depth.shape != shape
                or ids.min() < -1 or ids.max() >= len(scene.corners)
                or (ids >= 0).sum() != item["valid_pixels"] or (depth[ids < 0] != 0).any()
                or (depth[ids >= 0] <= 0).any()):
            raise ValueError("Invalid guide visibility")
        rgb = _image(directory, row["rgb"], (*shape, 3))[..., ::-1]
        mask = ids >= 0
        if "mask" in row:
            values = _image(directory, row["mask"], shape)
            if not np.all((values == 0) | (values == 255)):
                raise ValueError("Expected a binary mask")
            mask &= values == 255
        yield Observation(cam, ids, depth, rgb, mask)


def _srgb(linear):
    encoded = np.where(linear <= 0.0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - 0.055)
    return np.rint(encoded[..., ::-1] * 255).astype(np.uint8)


def _sheet(observed, repaired, status):
    sheet = np.full((388, 1088, 3), (29, 23, 20), np.uint8)
    for i, (title, image) in enumerate((("OBSERVED", observed), ("COVERAGE", status), ("BASE COLOR", repaired))):
        x = 10 + 360 * i
        cv2.putText(sheet, title, (x, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.54, (234, 220, 205), 1, cv2.LINE_AA)
        sheet[36:384, x:x + 348] = cv2.resize(image, (348, 348), interpolation=cv2.INTER_AREA)
    return sheet


def publish_color(stage, report, pixels, original=None, *, normal=None):
    path = stage / "base_color.png"
    if original is None:
        color = _png(path, pixels)
    else:
        path.write_bytes(original)
        color = _file(path)
    (stage / "report.json").write_text(json.dumps(report, allow_nan=False, indent=2), encoding="utf8")
    row = dict(part=report["part"], slot=report["slot"], semantic="base_color",
               uv_set=report["uv_set"], color_space="sRGB", **color)
    textures = dict(schema="total.texture.set/1", glb_sha256=report["glb_sha256"],
                    report=_file(stage / "report.json"), maps=[row])
    if normal is not None:
        textures["maps"].append(dict(part=row["part"], slot=row["slot"], uv_set=row["uv_set"],
                                     semantic="normal", normal_space="OpenGL_+Y", color_space="linear",
                                     **_file(normal)))
    (stage / "textures.json").write_text(json.dumps(textures, indent=2), encoding="utf8")


def bake(request: Path, output: Path):
    if output.exists():
        raise FileExistsError(output)
    raw = request.read_bytes()
    spec = json.loads(raw)
    if not isinstance(spec, dict) or set(spec) != {"views", "blend", "images", "part", "slot", "size", "padding_px"}:
        raise ValueError("Expected single-slot BaseColor request")
    base = request.parent
    root = _path(base, spec["views"]).parent
    meta = json.loads(_read(base, spec["views"]))
    scene = _scene(root, meta)
    part, slot = spec["part"], spec["slot"]
    surface = next((s for s in scene.surfaces if (s["part"], s["slot"]) == (part, slot)), None)
    if surface is None:
        raise ValueError("Unknown part or slot")
    observations = _observations(scene, root, spec["images"], base)
    projected = project(scene, observations, part, slot, spec["size"])
    observed = projected.weight > 0
    report = dict(request_sha256=sha256(raw).hexdigest(), views_sha256=spec["views"]["sha256"],
                  blend_sha256=spec["blend"]["sha256"], glb_sha256=meta["glb_sha256"],
                  part=part, slot=slot, uv_set=surface["uv_set"], observed=int(observed.sum()),
                  valid=int((projected.triangle >= 0).sum()), padding_px=spec["padding_px"],
                  observations=[dict(view_id=row["view_id"], source_license=row["source_license"],
                                     rgb_sha256=row["rgb"]["sha256"], mask_sha256=row.get("mask", {}).get("sha256"))
                                for row in spec["images"]])
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        stage = Path(scratch) / "bake"
        stage.mkdir()
        try:
            fixed = repair(scene, projected, part, slot, blend=_path(base, spec["blend"]),
                           blend_sha256=spec["blend"]["sha256"], padding_px=spec["padding_px"])
        except MissingEvidence as error:
            report.update(missing=int(error.mask.sum()), mask=_png(stage / "missing.png", error.mask.astype("u1") * 255))
            (stage / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
            stage.rename(output)
            raise
        status = np.zeros_like(projected.linear_rgb, dtype=np.uint8)
        status[observed] = (127, 202, 85)
        status[fixed.filled] = (42, 160, 255)
        status[fixed.padding] = (226, 117, 106)
        pixels = _srgb(fixed.linear_rgb)
        report.update(missing=0, filled=int(fixed.filled.sum()), padding=int(fixed.padding.sum()),
                      coverage=_png(stage / "coverage.png", status),
                      sheet=_png(stage / "sheet.png", _sheet(_srgb(projected.linear_rgb), pixels, status)))
        publish_color(stage, report, pixels)
        stage.rename(output)
    return report
