"""Per-slot geometry signals and linear color ramps for producer or baked albedo."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt
from total_core.sockets import validate_license_gate

from .bake import _path, _read, _scene, publish_color
from .guides import _file, _png
from .projection import _target
from .ramp import apply_ramps
from .repair import producer_geometry


def _decode(raw, channels):
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Expected PNG input")
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None or image.dtype != np.uint8 or image.ndim != channels:
        raise ValueError("Expected 8-bit data")
    if channels == 3 and image.shape[-1] != 3:
        raise ValueError("Expected RGB albedo")
    return image


def _input_map(base, ref, meta, surface, color_space):
    validate_license_gate(ref["source_license"], scope="asset_source")
    if (ref["glb_sha256"] != meta["glb_sha256"] or ref["color_space"] != color_space
            or any(ref[key] != surface[key] for key in ("part", "slot", "uv_set"))):
        raise ValueError("Map must match the target GLB, slot, UV and color space")
    return _read(base, ref)


def _albedo(base, spec, meta, surface):
    if ("base_color" in spec) == ("texture_set" in spec):
        raise ValueError("Provide one source albedo or one baked set")
    if "base_color" in spec:
        image = spec["base_color"]
        return _input_map(base, image, meta, surface, "sRGB"), {image["source_license"]}
    ref = spec["texture_set"]
    doc = json.loads(_read(base, ref))
    if doc["schema"] != "total.texture.set/1" or doc["glb_sha256"] != meta["glb_sha256"]:
        raise ValueError("Texture set GLB mismatch")
    row, = doc["maps"]
    if (any(row[k] != surface[k] for k in ("part", "slot", "uv_set"))
            or row["semantic"] != "base_color" or row["color_space"] != "sRGB"):
        raise ValueError("Expected a matching BaseColor slot")
    root = _path(base, ref).parent
    report = json.loads(_read(root, doc["report"]))
    if (report["glb_sha256"] != meta["glb_sha256"]
            or any(report[k] != surface[k] for k in ("part", "slot", "uv_set"))):
        raise ValueError("Texture report target mismatch")
    if "observations" in report:
        views = report["observations"]
        expected = {v["camera"]["view_id"] for v in meta["views"]}
        if (report["missing"] != 0 or len(views) != 10 or len(expected) != 10
                or {v["view_id"] for v in views} != expected):
            raise ValueError("Incomplete baked texture")
        licenses = [v["source_license"] for v in views]
    else:
        licenses = report["source_licenses"]
        if not isinstance(licenses, list) or not licenses:
            raise ValueError("Expected source licenses")
    for license_id in licenses:
        validate_license_gate(license_id, scope="asset_source")
    return _read(root, row), set(licenses)


def _signals(scene, owner, bary, geometry):
    valid = owner >= 0
    sid = scene.surface_ids[owner[valid][0]]
    indices = np.flatnonzero(scene.surface_ids == sid)
    corners = scene.corners[indices]
    vertices = geometry["vertices"]
    local = np.searchsorted(indices, owner[valid])
    signals = {}
    for name, per_corner in (("z", corners[:, :, 2]), ("curvature", geometry["curvature"][vertices])):
        values = np.zeros(valid.shape, dtype=np.float32)
        values[valid] = np.einsum("ij,ij->i", bary[valid], per_corner[local])
        signals[name] = values
    return signals


def _padding_samples(scene, part, slot, valid, pad):
    occupied = valid.copy()
    for surface in scene.surfaces:
        if surface["slot"] == slot and surface["part"] != part:
            owner, _ = _target(scene, surface["part"], slot, len(valid))
            occupied |= owner >= 0
    distance, nearest = distance_transform_edt(~occupied, return_indices=True)
    return ~occupied & (distance <= pad) & valid[nearest[0], nearest[1]], nearest


def gradient(request: Path, output: Path):
    if output.exists():
        raise FileExistsError(output)
    raw = request.read_bytes()
    spec = json.loads(raw)
    allowed = {"views", "blend", "base_color", "texture_set", "part", "slot", "ramps", "ao", "padding_px"}
    if not isinstance(spec, dict) or spec.keys() - allowed:
        raise ValueError("Unexpected gradient fields")
    base = request.parent
    root = _path(base, spec["views"]).parent
    meta = json.loads(_read(base, spec["views"]))
    scene = _scene(root, meta)
    part, slot = spec["part"], spec["slot"]
    surface = next((s for s in scene.surfaces if (s["part"], s["slot"]) == (part, slot)), None)
    if surface is None or surface["alpha_mode"] != "OPAQUE":
        raise ValueError("Expected a known opaque target")
    source, licenses = _albedo(base, spec, meta, surface)
    licenses.add(meta["source_license"])
    original = _decode(source, 3)[..., ::-1]
    size = original.shape[0]
    if original.shape[1] != size:
        raise ValueError("Expected square albedo")
    pad = spec["padding_px"]
    if type(pad) is not int or not 2 <= pad <= 4:
        raise ValueError("Expected 2 to 4 pixels of padding")
    owner, bary = _target(scene, part, slot, size)
    valid = owner >= 0
    if not isinstance(spec["ramps"], list) or not spec["ramps"]:
        raise ValueError("Expected a list of ramps")
    needs_ao = any(row["signal"] == "ao" for row in spec["ramps"])
    if "ao" in spec:
        if not needs_ao:
            raise ValueError("Unused AO input")
        ao = _decode(_input_map(base, spec["ao"], meta, surface, "linear"), 2)
        if ao.shape != valid.shape:
            raise ValueError("AO must match target size")
    elif needs_ao and (part != "Skin" or surface["uv_set"] != "TEXCOORD_1"):
        raise ValueError("Supply matched AO for targets other than Skin BakeUV")
    sid = scene.surface_ids[owner[valid][0]]
    layer = {"TEXCOORD_0": "UV0", "TEXCOORD_1": "BakeUV"}[surface["uv_set"]]
    geometry = producer_geometry(_path(base, spec["blend"]), spec["blend"]["sha256"], part, layer,
                                 scene.corners[scene.surface_ids == sid],
                                 dihedrals=True, ao_size=size if needs_ao and "ao" not in spec else 0)
    signals = _signals(scene, owner, bary, geometry)
    ao_source = None
    if "ao" in spec:
        signals["ao"] = ao.astype(np.float32) / 255
        ao_source = spec["ao"]["sha256"]
        licenses.add(spec["ao"]["source_license"])
    elif needs_ao:
        if not geometry["ao_valid"][valid].all():
            raise ValueError("Incomplete AO coverage")
        signals["ao"] = geometry["ao"]
        ao_source = "isolated_cycles_self_bake"
    if needs_ao:
        values = signals["ao"][valid]
        if values.min() < -1e-6 or values.max() > 1 + 1e-6 or np.ptp(values) < 1e-6:
            raise ValueError("Invalid or flat AO")
        np.clip(signals["ao"], 0, 1, out=signals["ao"])
    changed = apply_ramps(original, signals, valid, spec["ramps"])
    if not np.array_equal(original, changed):
        border, nearest = _padding_samples(scene, part, slot, valid, pad)
        changed[border] = changed[nearest[0][border], nearest[1][border]]
    difference = cv2.absdiff(original, changed)
    modified = np.any(difference, axis=-1)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        stage = Path(scratch) / "gradient"
        stage.mkdir()
        report = dict(glb_sha256=meta["glb_sha256"], part=part, slot=slot, uv_set=surface["uv_set"],
                      request_sha256=sha256(raw).hexdigest(), base_color_sha256=sha256(source).hexdigest(),
                      source_licenses=sorted(licenses),
                      views_sha256=spec["views"]["sha256"], blend_sha256=spec["blend"]["sha256"],
                      curvature="signed_low_mesh_dihedral_radians", z="canonical_m", ao=ao_source,
                      ramps=spec["ramps"], valid=int(valid.sum()), padding_px=pad,
                      changed=int((modified & valid).sum()), padding_changed=int((modified & ~valid).sum()))
        np.savez(stage / "signals.npz", valid=valid, **signals)
        report["signals"] = _file(stage / "signals.npz")
        tiles = [original[..., ::-1], difference[..., ::-1], changed[..., ::-1]]
        report["sheet"] = _png(stage / "sheet.png", np.hstack(
            [cv2.resize(tile, (512, 512), interpolation=cv2.INTER_AREA) for tile in tiles]))
        publish_color(stage, report, changed[..., ::-1], original=source if not difference.any() else None)
        stage.rename(output)
    return report
