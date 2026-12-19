"""Project one calibrated, surface-constrained decal onto an opaque UV atlas."""

from hashlib import sha256
from io import BytesIO
from itertools import chain
import json
from pathlib import Path
from zipfile import BadZipFile

import cv2
import numpy as np
from total_core.sockets import validate_license_gate

from .bake import _cameras, _input, _read, _reference, _srgb, publish_color
from .camera import build_views
from .continuity import adjacent_taps
from .detail import load_detail
from .gradient import _padding_samples
from .guides import _file, _png
from .layers import apply_layers
from .projection import Observation, _linear, _surface, _taps, _visible_samples
from .raster import render_visibility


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


def _observation(job, layer):
    scene, surface = job.scene, job.surface
    rgba = cv2.imdecode(np.frombuffer(layer["rgba"], np.uint8), cv2.IMREAD_UNCHANGED)
    if (rgba is None or rgba.dtype != np.uint8 or rgba.ndim != 3 or rgba.shape[2] != 4
            or rgba.shape[0] != rgba.shape[1] or not 64 <= rgba.shape[0] <= 2048):
        raise ValueError("Expected a square 8-bit RGBA decal")
    if job.guide_dir:
        cam, item = _cameras(scene)[layer["view_id"]]
        if cam.size != rgba.shape[0]:
            raise ValueError("Decal resolution does not match guide")
    else:
        cameras = {cam.view_id: cam for cam in build_views(*scene.bounds, rgba.shape[0])}
        cam = cameras[layer["view_id"]]
    ids, depth, normals, back = render_visibility(scene, cam)
    if job.guide_dir:
        with np.load(BytesIO(_read(job.guide_dir, item["visibility"])), allow_pickle=False) as data:
            if (not np.array_equal(ids, data["triangle"]) or not np.array_equal(depth, data["depth_m"])
                    or not np.array_equal(back, data["backface"]) or (ids >= 0).sum() != item["valid_pixels"]):
                raise ValueError("Guide visibility does not match the calibrated scene")
    alpha = rgba[..., 3]
    active = alpha > 0
    z, n = _alignment(layer["surface"], active)
    sid = scene.surfaces.index(surface)
    on_target = active & (ids >= 0) & ~back & (scene.surface_ids[ids] == sid)
    same_depth = on_target & (np.abs(depth - z) <= 0.5 / cam.pixels_per_meter)
    aligned = same_depth & (np.einsum("ijk,ijk->ij", n, normals) >= np.cos(np.pi / 6))
    counts = dict(off_target=int((active & ~on_target).sum()),
                  depth=int((on_target & ~same_depth).sum()), normal=int((same_depth & ~aligned).sum()),
                  accepted=int(aligned.sum()))
    return Observation(cam, ids, depth, rgba[..., 2::-1], aligned), alpha, counts


def _composite(scene, surface, original, view, alpha, pad, detail=None, topology=None):
    _, valid, target, xyz, normals, bary = _surface(scene, surface, len(original))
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
        border, nearest = _padding_samples(scene, surface, valid, pad)
        for source, output in pairs:
            changed = np.any(output != source, axis=2)
            extend = border & changed[nearest[0], nearest[1]]
            output[extend] = output[nearest[0][extend], nearest[1][extend]]
    opacity = np.zeros(valid.shape, dtype=np.float32)
    opacity.flat[pixels] = coverage[used]
    return result, opacity, valid, normal


def decal(request: Path | dict, output: Path):
    return apply_layers(request, output, {"decal", "normal"}, _decal)


def _layer(job):
    base = job.base
    layer = job.spec["decal"]
    if isinstance(layer, (str, Path)):
        path = base / layer
        raw = path.read_bytes()
        job.report["decal_sha256"] = sha256(raw).hexdigest()
        layer, base = json.loads(raw), path.parent
    required = {"view_id", "source_license", "rgba", "surface"}
    if not isinstance(layer, dict) or not required <= layer.keys() <= required | {"detail_normal"}:
        raise ValueError("Expected one calibrated decal")
    if "normal" in job.spec and "detail_normal" not in layer:
        raise ValueError("Normal input requires relief detail")
    validate_license_gate(layer["source_license"], scope="asset_source")
    job.licenses.add(layer["source_license"])
    resolved = {"view_id": layer["view_id"]}
    for field in ("rgba", "surface", "detail_normal"):
        if field in layer:
            ref = _reference(base, layer[field])
            resolved[field] = _input(base, ref)
            job.report[field + "_sha256"] = ref["sha256"]
    return resolved


def _decal(job, stage):
    scene, surface, report = job.scene, job.surface, job.report
    layer = _layer(job)
    source, original = job.rgb("base_color")
    view, alpha, counts = _observation(job, layer)
    detail = None
    if "detail_normal" in layer:
        detail, topology = load_detail(job, len(original), alpha, layer["detail_normal"])
    elif job.original:
        topology = job.triangles, job.geometry()["vertices"]
    else:
        topology = job.triangles, scene.vertices[job.triangles]
    result, opacity, valid, normal = _composite(scene, surface, original, view, alpha,
                                               report["padding_px"], detail, topology)
    modified = np.any(result != original, axis=2)
    report.update(source_licenses=sorted(job.licenses), view_id=view.camera.view_id, input_pixels=counts,
                  valid=int(valid.sum()), covered=int((opacity > 0).sum()),
                  changed=int((modified & valid).sum()), padding_changed=int((modified & ~valid).sum()))
    np.save(stage / "opacity.npy", opacity)
    report["opacity"] = _file(stage / "opacity.npy")
    if not report["covered"]:
        (stage / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
        return None
    tiles = [original, result, cv2.absdiff(original, result)]
    sheet = np.hstack([cv2.resize(t[..., ::-1], (512, 512), interpolation=cv2.INTER_AREA) for t in tiles])
    report["sheet"] = _png(stage / "sheet.png", sheet)
    normal_path = None
    if detail is not None:
        normal_path = stage / "normal.png"
        delta = np.any(detail.original != normal, axis=2)
        report.update(normal_changed=int((delta & valid).sum()), normal_padding=int((delta & ~valid).sum()))
        if delta.any():
            _png(normal_path, normal[..., ::-1])
        else:
            normal_path.write_bytes(detail.raw)
    return publish_color(stage, report, result[..., ::-1], original=source if not modified.any() else None,
                         normal=normal_path)
