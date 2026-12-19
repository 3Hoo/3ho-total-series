"""Transfer aligned observations and publish per-surface maps."""

from hashlib import sha256
from io import BytesIO
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from total_core.sockets import validate_license_gate

from .camera import OrthographicView, build_views
from .geometry import Scene, load_scene, targets
from .guides import _file, _png
from .projection import Observation, Projection, project
from .repair import MissingEvidence, repair


def _path(root, ref):
    path = Path(ref["path"])
    if path.anchor:
        raise ValueError("Expected request-relative path")
    return root / path


def _input(root, ref):
    path = root / ref["path"]
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    if ref.setdefault("sha256", digest) != digest:
        raise ValueError(f"SHA-256 mismatch: {path.name}")
    return raw


def _read(root, ref):
    if "sha256" not in ref:
        raise ValueError("Missing artifact hash")
    _path(root, ref)
    return _input(root, ref)


def _image(root, ref, shape):
    raw = _input(root, ref)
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
        vertices, mask_uv = data["vertices"], data["mask_uv"]
    if (ids.ndim != 1 or ids.dtype != np.int32 or not len(ids)
            or corners.shape != (len(ids), 3, 8) or corners.dtype != np.float64
            or vertices.shape != (len(ids), 3) or vertices.dtype != np.uint32
            or mask_uv.shape != (len(ids), 3, 2) or mask_uv.dtype != np.float64 or not np.isfinite(mask_uv).all()
            or not np.isfinite(corners).all() or alpha.ndim != 1 or alpha.dtype != np.uint8):
        raise ValueError("Invalid guide geometry")
    count = offset = 0
    seen = set()
    for i, item in enumerate(meta["surfaces"]):
        n, w, h = item["triangles"], item["width"], item["height"]
        key = item["surface_id"]
        if (not re.fullmatch(r"[0-9]+:[0-9]+:[0-9]+", key) or key in seen
                or any(type(x) is not int or x < 0 for x in (w, h, n))
                or not n or not np.all(ids[count:count + n] == i) or item["alpha_offset"] != offset
                or type(item["two_sided"]) is not bool or not 0 <= item["cutoff"] <= 2
                or (item["alpha_mode"], bool(w), bool(h)) not in
                (("OPAQUE", False, False), ("MASK", True, True))
                or type(item["selected"]) is not bool
                or (item["uv_set"] is not None and not re.fullmatch(r"TEXCOORD_[0-9]+", item["uv_set"]))):
            raise ValueError("Invalid guide surface")
        seen.add(key)
        count += n
        offset += w * h
    if count != len(ids) or offset != len(alpha):
        raise ValueError("Guide counts disagree")
    return Scene(meta, meta["surfaces"], corners, ids, alpha, vertices, mask_uv)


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
    for item in textures["maps"]:
        item.update({k: report[k] for k in ("scene_index", "surface_id", "material_index")})
    return textures


def _spec(request, allowed):
    if isinstance(request, dict):
        base, spec = Path.cwd(), dict(request)
    else:
        base, spec = request.parent.resolve(), json.loads(request.read_bytes())
    if not isinstance(spec, dict) or spec.keys() - allowed:
        raise ValueError("Unexpected request fields")
    return base, spec


def _reference(base, value, filename=None):
    if isinstance(value, dict):
        return dict(value)
    path = base / value
    if filename and path.is_dir():
        path /= filename
    return {"path": path.resolve()}


def _original(base, spec):
    if "blend" not in spec:
        if "uv_layer" in spec:
            raise ValueError("A source layer requires an original blend")
        return {}
    ref = _reference(base, spec["blend"])
    _input(base, ref)
    return dict(blend=base / ref["path"], blend_sha256=ref["sha256"], layer=spec.get("uv_layer"))


def _inputs(base, spec, meta):
    images = spec["images"]
    if isinstance(images, list):
        return [{k: _reference(base, v) if k in ("rgb", "mask") else v
                 for k, v in row.items()} for row in images]
    directory = Path(images)
    rows = []
    for view in meta["views"]:
        key = view["camera"]["view_id"]
        row = dict(view_id=key, source_license=spec["image_license"],
                   rgb=_reference(base, directory / f"{key}.png"))
        mask = directory / f"{key}_mask.png"
        if (base / mask).exists():
            row["mask"] = _reference(base, mask)
        rows.append(row)
    return rows


def _report(scene, surface, projected, padding):
    return dict(glb_sha256=scene.source["glb_sha256"], source_license=scene.source["source_license"],
                scene_index=scene.source["scene_index"], surface_id=surface["surface_id"],
                material_index=surface["material_index"], part=surface["part"], slot=surface["slot"],
                uv_set=surface["uv_set"], observed=int((projected.weight > 0).sum()),
                valid=int((projected.triangle >= 0).sum()), padding_px=padding)


def _publish_projection(stage, scene, surface, projected, report, original):
    if original:
        report["blend_sha256"] = original["blend_sha256"]
    try:
        fixed = repair(scene, projected, surface, padding_px=report["padding_px"], **original)
    except MissingEvidence as error:
        report.update(missing=int(error.mask.sum()), mask=_png(stage / "missing.png", error.mask.astype("u1") * 255))
        (stage / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
        raise
    status = np.zeros_like(projected.linear_rgb, dtype=np.uint8)
    status[projected.weight > 0] = (127, 202, 85)
    status[fixed.filled] = (42, 160, 255)
    status[fixed.padding] = (226, 117, 106)
    pixels = _srgb(fixed.linear_rgb)
    report.update(missing=0, filled=int(fixed.filled.sum()), padding=int(fixed.padding.sum()),
                  coverage=_png(stage / "coverage.png", status),
                  sheet=_png(stage / "sheet.png", _sheet(_srgb(projected.linear_rgb), pixels, status)))
    return publish_color(stage, report, pixels)


def _save_projection(stage, projected, report):
    path = stage / "projection.npz"
    np.savez(path, triangle=projected.triangle, weight=projected.weight, linear_rgb=projected.linear_rgb,
             metadata=json.dumps(report, allow_nan=False))
    report["projection"] = _file(path)


def publish_batch(output, scene, selected, render, carry=None):
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    maps = []
    with TemporaryDirectory(dir=output.parent) as scratch:
        root = Path(scratch) / "result"
        for surface in selected:
            stage = root if len(selected) == 1 else root / surface["surface_id"].replace(":", "-")
            stage.mkdir(parents=True)
            try:
                report, doc = render(stage, surface)
            except MissingEvidence:
                stage.rename(output)
                raise
            if doc is None:
                continue
            ref = dict(doc["report"], path=(stage / "report.json").relative_to(root).as_posix())
            for row in doc["maps"]:
                maps.append(dict(row, path=(stage / row["path"]).relative_to(root).as_posix(), report=ref))
        if not maps:
            root.rename(output)
            raise ValueError("No visible decal contribution")
        if carry is not None:
            carry(root, maps)
        result = dict(schema="total.texture.set/1", glb_sha256=scene.source["glb_sha256"],
                      source_license=scene.source["source_license"], maps=maps)
        if len(selected) == 1:
            result["report"] = maps[0]["report"]
        (root / "textures.json").write_text(json.dumps(result, indent=2), encoding="utf8")
        root.rename(output)
        return report if len(selected) == 1 else result


def resolve_guides(base, spec, map_uvs=None):
    ref = _reference(base, spec["views"], "views.json")
    root = (base / ref["path"]).parent
    meta = json.loads(_input(base, ref))
    scene = _scene(root, meta)
    if "slot" in spec and "slots" in spec:
        raise ValueError("Specify slots once")
    selected = targets(scene.surfaces, slots=[spec["slot"]] if "slot" in spec else spec.get("slots"),
                       surface_ids=spec.get("surface_ids"), part=spec.get("part"))
    if "source_license" in spec and spec["source_license"] != meta["source_license"]:
        raise ValueError("Mesh license disagrees with guides")
    if "glb" in spec:
        live = load_scene(base / spec["glb"], expected_sha256=meta["glb_sha256"], scene_index=meta["scene_index"],
                          source_license=meta["source_license"], uv_set=meta["uv_set"],
                          surface_ids=[s["surface_id"] for s in scene.surfaces if s["selected"]])
        if ([{k: v for k, v in s.items() if k != "color_rgb"} for s in scene.surfaces] != live.surfaces
                or not np.array_equal(scene.surface_ids, live.surface_ids)
                or not np.array_equal(scene.corners, live.corners)
                or not np.array_equal(scene.mask_uv, live.mask_uv)
                or not np.array_equal(scene.alpha, live.alpha)
                or not np.array_equal(scene.vertices, live.vertices)):
            raise ValueError("GLB and guide geometry disagree")
        scene = Scene(meta, scene.surfaces, scene.corners, scene.surface_ids, scene.alpha, scene.vertices,
                      scene.mask_uv, live.model)
        if map_uvs or ("uv_set" in spec and any(s["uv_set"] != spec["uv_set"] for s in selected)):
            live = load_scene(base / spec["glb"], expected_sha256=meta["glb_sha256"], scene_index=meta["scene_index"],
                              source_license=meta["source_license"], uv_set=spec.get("uv_set"), map_uvs=map_uvs,
                              surface_ids=[s["surface_id"] for s in selected])
            selected = targets(live.surfaces)
            scene = Scene(meta, live.surfaces, live.corners, live.surface_ids, live.alpha, live.vertices, live.mask_uv, live.model)
    elif "uv_set" in spec:
        raise ValueError("A UV override requires a mesh")
    return root, ref, scene, selected


def bake(request: Path | dict, output: Path):
    base, spec = _spec(request, {"glb", "views", "images", "image_license", "part", "slot", "slots",
                                 "surface_ids", "uv_set", "size", "padding_px", "source_license",
                                 "blend", "uv_layer", "save_projection"})
    root, ref, scene, selected = resolve_guides(base, spec)
    images = _inputs(base, spec, scene.source)
    observations = list(_observations(scene, root, images, base))
    original = _original(base, spec)

    def render(stage, surface):
        projected = project(scene, observations, surface, spec.get("size", 1024))
        report = _report(scene, surface, projected, spec.get("padding_px", 3))
        report.update(views_sha256=ref["sha256"], observations=[
            dict(view_id=row["view_id"], source_license=row["source_license"],
                 rgb_sha256=row["rgb"]["sha256"], mask_sha256=row.get("mask", {}).get("sha256"))
            for row in images])
        if spec.get("save_projection"):
            _save_projection(stage, projected, report)
        return report, _publish_projection(stage, scene, surface, projected, report, original)

    return publish_batch(output, scene, selected, render)


def repair_projection(request: Path | dict, output: Path):
    base, spec = _spec(request, {"glb", "projection", "padding_px", "source_license", "blend", "uv_layer",
                                 "slots", "surface_ids", "uv_set"})
    ref = _reference(base, spec["projection"])
    with np.load(BytesIO(_input(base, ref)), allow_pickle=False) as data:
        info = json.loads(data["metadata"].item())
        projected = Projection(data["triangle"], data["linear_rgb"], data["weight"])
    if spec.get("source_license", info["source_license"]) != info["source_license"]:
        raise ValueError("Mesh license disagrees with projection")
    scene = load_scene(base / spec["glb"], source_license=info["source_license"],
                       expected_sha256=info["glb_sha256"], scene_index=info["scene_index"],
                       surface_ids=[info["surface_id"]], uv_set=info["uv_set"])
    surface, = targets(scene.surfaces, slots=spec.get("slots"), surface_ids=spec.get("surface_ids"))
    if spec.get("uv_set", surface["uv_set"]) != surface["uv_set"]:
        raise ValueError("UV selection differs from projection")
    report = _report(scene, surface, projected, spec.get("padding_px", info["padding_px"]))
    if (projected.triangle.dtype != np.int32 or projected.triangle.ndim != 2
            or projected.triangle.shape[0] != projected.triangle.shape[1]
            or projected.linear_rgb.dtype != np.float32 or projected.weight.dtype != np.float32
            or len(info["observations"]) != 10
            or {r["view_id"] for r in info["observations"]} != {v.view_id for v in build_views(*scene.bounds, 64)}
            or any(info[k] != surface[k] for k in ("material_index", "part", "slot", "uv_set"))):
        raise ValueError("Invalid projection metadata")
    for row in info["observations"]:
        validate_license_gate(row["source_license"], scope="asset_source")
    report.update(projection_sha256=ref["sha256"], observations=info["observations"])
    def render(stage, target):
        return report, _publish_projection(stage, scene, target, projected, report, _original(base, spec))

    return publish_batch(output, scene, [surface], render)
