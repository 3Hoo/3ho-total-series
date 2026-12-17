"""Project one calibrated, surface-constrained decal onto an opaque UV atlas."""

from hashlib import sha256
from io import BytesIO
from itertools import chain
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

import cv2
import numpy as np
from total_core.sockets import validate_license_gate

from .bake import _cameras, _image, _path, _read, _scene, _srgb, publish_color
from .continuity import adjacent_taps
from .detail import load_detail
from .gradient import _albedo, _decode, _padding_samples
from .guides import _file, _png
from .projection import Observation, _linear, _surface, _taps, _visible_samples
from .raster import render_visibility
from .repair import producer_geometry


def _alignment(raw, active):
    try:
        with np.load(BytesIO(raw), allow_pickle=False) as data:
            z, n = data["depth_m"], data["normal_world"]
    except (BadZipFile, EOFError, TypeError, KeyError) as error:
        raise ValueError("Expected decal depth and world normals in NPZ") from error
    for array, shape in ((z, active.shape), (n, (*active.shape, 3))):
        if array.shape != shape or array.dtype.kind != "f" or not np.isfinite(array).all():
            raise ValueError("Invalid decal surface field")
    if (z[active] <= 0).any() or (np.abs(np.linalg.norm(n[active], axis=1) - 1) > 1e-4).any():
        raise ValueError("Painted pixels require positive depth and unit world normals")
    return z, n


def _observation(scene, root, base, layer, surface):
    cam, item = _cameras(scene)[layer["view_id"]]
    ids, depth, normals, back = render_visibility(scene, cam)
    with np.load(BytesIO(_read(root, item["visibility"])), allow_pickle=False) as data:
        if (not np.array_equal(ids, data["triangle"]) or not np.array_equal(depth, data["depth_m"])
                or not np.array_equal(back, data["backface"]) or (ids >= 0).sum() != item["valid_pixels"]):
            raise ValueError("Guide visibility does not match the calibrated scene")
    rgba = _image(base, layer["rgba"], (*ids.shape, 4))
    alpha = rgba[..., 3]
    active = alpha > 0
    z, n = _alignment(_read(base, layer["surface"]), active)
    sid = scene.surfaces.index(surface)
    on_target = active & (ids >= 0) & ~back & (scene.surface_ids[ids] == sid)
    same_depth = on_target & (np.abs(depth - z) <= 0.5 / cam.pixels_per_meter)
    aligned = same_depth & (np.einsum("ijk,ijk->ij", n, normals) >= np.cos(np.pi / 6))
    counts = dict(off_target=int((active & ~on_target).sum()),
                  depth=int((on_target & ~same_depth).sum()), normal=int((same_depth & ~aligned).sum()),
                  accepted=int(aligned.sum()))
    return Observation(cam, ids, depth, rgba[..., 2::-1], aligned), alpha, counts


def _composite(scene, part, slot, original, view, alpha, pad, detail=None, topology=None):
    _, valid, target, xyz, normals, bary = _surface(scene, part, slot, len(original))
    ids, samples, xy, z, _ = _visible_samples(scene, target, xyz, normals, view.camera)
    coverage = np.zeros(len(ids))
    paint = np.zeros((len(ids), 3))
    if detail is not None:
        slopes = np.zeros((len(ids), 2))
    taps = _taps(view, samples, target[ids], xy, z)
    if topology is not None:
        taps = chain(taps, adjacent_taps(scene, topology, view, samples, target[ids], xy, z))
    for idx, x, y, weight in taps:
        opacity = weight * (alpha[y, x] / 255.0)
        coverage[idx] += opacity
        paint[idx] += _linear(view.rgb[y, x]) * opacity[:, None]
        if detail is not None:
            slopes[idx] += detail.slopes[y, x] * opacity[:, None]
    used = coverage > 0
    pixels = np.flatnonzero(valid)[ids[used]]
    before = original.reshape(-1, 3)[pixels]
    mixed = paint[used] + (1 - coverage[used, None]) * _linear(before)
    result = original.copy()
    result.reshape(-1, 3)[pixels] = _srgb(mixed)[..., ::-1]
    normal = None
    pairs = [(original, result)]
    if detail is not None:
        affected = ids[used]
        normal = detail.apply(view.camera, pixels, target[affected], bary.reshape(-1, 3)[pixels],
                              normals[affected], slopes[used])
        pairs.append((detail.original, normal))
    if pixels.size:
        border, nearest = _padding_samples(scene, part, slot, valid, pad)
        for source, output in pairs:
            changed = np.any(output != source, axis=2)
            extend = border & changed[nearest[0], nearest[1]]
            output[extend] = output[nearest[0][extend], nearest[1][extend]]
    opacity = np.zeros(valid.shape, dtype=np.float32)
    opacity.flat[pixels] = coverage[used]
    return result, opacity, valid, normal


def decal(request: Path, output: Path):
    if output.exists():
        raise FileExistsError(output)
    raw = request.read_bytes()
    spec = json.loads(raw)
    fields = {"views", "part", "slot", "base_color", "texture_set", "padding_px", "decal"}
    normal_fields = {"normal", "blend", "bindings"}
    if not isinstance(spec, dict) or spec.keys() - (fields | normal_fields):
        raise ValueError("Unexpected decal request")
    layer = spec["decal"]
    required = {"view_id", "source_license", "rgba", "surface"}
    relief = "normal" in spec or "bindings" in spec
    if relief:
        if not normal_fields <= spec.keys():
            raise ValueError("Missing normal, blend or bindings")
        required.add("detail_normal")
    if not isinstance(layer, dict) or layer.keys() != required:
        raise ValueError("Expected one calibrated decal")
    validate_license_gate(layer["source_license"], scope="asset_source")
    pad = spec["padding_px"]
    if type(pad) is not int or not 2 <= pad <= 4:
        raise ValueError("Expected 2 to 4 pixels of padding")
    base = request.parent
    root = _path(base, spec["views"]).parent
    meta = json.loads(_read(base, spec["views"]))
    scene = _scene(root, meta)
    part, slot = spec["part"], spec["slot"]
    surface = next((s for s in scene.surfaces if (s["part"], s["slot"]) == (part, slot)), None)
    if surface is None or surface["alpha_mode"] != "OPAQUE":
        raise ValueError("Expected a known opaque target")
    source, licenses = _albedo(base, spec, meta, surface)
    licenses.update((meta["source_license"], layer["source_license"]))
    original = _decode(source, 3)[..., ::-1]
    if original.shape[0] != original.shape[1]:
        raise ValueError("Expected square albedo")
    view, alpha, counts = _observation(scene, root, base, layer, surface)
    detail = topology = None
    if relief:
        detail, topology = load_detail(base, spec, scene, surface, len(original), alpha)
        licenses.add(spec["normal"]["source_license"])
    elif "blend" in spec:
        triangles = np.flatnonzero(scene.surface_ids == scene.surfaces.index(surface))
        blend = spec["blend"]
        uv_name = {"TEXCOORD_0": "UV0", "TEXCOORD_1": "BakeUV"}[surface["uv_set"]]
        data = producer_geometry(_path(base, blend), blend["sha256"], part, uv_name, scene.corners[triangles])
        topology = triangles, data["vertices"]
    result, opacity, valid, normal = _composite(scene, part, slot, original, view, alpha, pad, detail, topology)
    modified = np.any(result != original, axis=2)
    report = dict(glb_sha256=meta["glb_sha256"], part=part, slot=slot, uv_set=surface["uv_set"],
                  request_sha256=sha256(raw).hexdigest(), views_sha256=spec["views"]["sha256"],
                  base_color_sha256=sha256(source).hexdigest(), source_licenses=sorted(licenses),
                  view_id=view.camera.view_id, rgba_sha256=layer["rgba"]["sha256"],
                  surface_sha256=layer["surface"]["sha256"], input_pixels=counts,
                  valid=int(valid.sum()), covered=int((opacity > 0).sum()), padding_px=pad,
                  changed=int((modified & valid).sum()), padding_changed=int((modified & ~valid).sum()))
    if topology is not None:
        report["blend_sha256"] = spec["blend"]["sha256"]
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        stage = Path(scratch) / "decal"
        stage.mkdir()
        np.save(stage / "opacity.npy", opacity)
        report["opacity"] = _file(stage / "opacity.npy")
        if report["covered"]:
            tiles = [original, result, cv2.absdiff(original, result)]
            sheet = np.hstack([cv2.resize(t[..., ::-1], (512, 512), interpolation=cv2.INTER_AREA) for t in tiles])
            report["sheet"] = _png(stage / "sheet.png", sheet)
            normal_path = None
            if detail is not None:
                normal_path = stage / "normal.png"
                delta = np.any(detail.original != normal, axis=2)
                report.update(normal_sha256=spec["normal"]["sha256"],
                              detail_sha256=layer["detail_normal"]["sha256"],
                              normal_changed=int((delta & valid).sum()), normal_padding=int((delta & ~valid).sum()))
                if delta.any():
                    _png(normal_path, normal[..., ::-1])
                else:
                    normal_path.write_bytes(detail.raw)
            publish_color(stage, report, result[..., ::-1], original=source if not modified.any() else None,
                          normal=normal_path)
        else:
            (stage / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
        stage.rename(output)
    if not report["covered"]:
        raise ValueError("No visible decal contribution")
    return report
