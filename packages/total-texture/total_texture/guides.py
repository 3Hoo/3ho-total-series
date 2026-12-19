from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from .camera import build_views
from .geometry import load_scene
from .raster import render_visibility


def _file(path):
    return {"path": path.name, "sha256": sha256(path.read_bytes()).hexdigest()}


def _png(path, pixels):
    success, data = cv2.imencode(".png", pixels, [cv2.IMWRITE_PNG_COMPRESSION, 2])
    if not success:
        raise ValueError(f"Failed to encode {path.name}")
    path.write_bytes(data.tobytes())
    return _file(path)


def _images(view, scene, palette, owner, depth, normal, near, far):
    mask = owner >= 0
    light = np.array([-0.38, -0.55, -0.75])
    basis = view.world_to_pixel_matrix[:3, :3]
    light = light @ (basis / np.linalg.norm(basis, axis=1, keepdims=True))
    diffuse = np.clip(normal[mask] @ light, 0, 1)
    clay = np.full_like(normal, (38, 33, 30), dtype=np.uint8)
    clay[mask] = (np.sqrt(0.12 + 0.88 * diffuse[:, None]) * [208, 221, 232]).round()
    normals = np.zeros_like(clay)
    normals[mask] = np.rint((normal[mask, ::-1] + 1) * 127.5)
    distances = np.zeros_like(clay)
    span = max(far - near, np.finfo(float).eps)
    distances[mask] = np.rint(16 + 229 * (far - depth[mask, None]) / span)
    colors = np.zeros_like(clay)
    colors[mask] = palette[scene.surface_ids[owner[mask]]]
    return {"clay": clay, "normal": normals, "depth": distances, "color_id": colors}


def _sheet(rows):
    sheet = np.full((10 * 148 + 46, 4 * 148 + 148, 3), (26, 21, 19), np.uint8)

    def label(text, x, y):
        cv2.putText(sheet, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (224, 218, 215), 1, cv2.LINE_AA)

    for col, title in enumerate(("CLAY", "WORLD NORMAL", "DEPTH", "COLOR ID")):
        label(title, 150 + col * 148, 29)
    for row, (name, images) in enumerate(rows):
        y = 46 + row * 148
        label(name.upper(), 12, y + 76)
        for col, image in enumerate(images):
            x = 148 + col * 148
            sheet[y:y + 144, x:x + 144] = image
    return sheet


def guides(request: Path | dict, output: Path):
    direct = isinstance(request, dict)
    spec = request if direct else json.loads(request.read_bytes())
    if not isinstance(spec, dict) or spec.keys() - {
        "glb", "glb_sha256", "size", "source_license", "slots", "surface_ids", "uv_set", "scene_index"
    }:
        raise ValueError("Unexpected guide fields")
    size = spec.get("size", 512)
    if type(size) is not int or not 64 <= size <= 2048:
        raise ValueError("Guide size must be an integer between 64 and 2048")
    if output.exists():
        raise FileExistsError(output)
    mesh = Path(spec["glb"])
    if not direct:
        if mesh.anchor:
            raise ValueError("Use a request-relative GLB path")
        mesh = request.parent / mesh
    scene = load_scene(mesh, expected_sha256=spec.get("glb_sha256"), source_license=spec["source_license"],
                       slots=spec.get("slots"), surface_ids=spec.get("surface_ids"), uv_set=spec.get("uv_set"),
                       scene_index=spec.get("scene_index"))
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        staging = Path(scratch) / "guides"
        staging.mkdir()
        result = _publish(scene, size, staging)
        staging.rename(output)
        return result


def _publish(scene, size, output):
    cameras = build_views(*scene.bounds, size)
    snapshot = output / "scene.npz"
    np.savez(snapshot, corners=scene.corners, surface_ids=scene.surface_ids, alpha=scene.alpha,
             vertices=scene.vertices, mask_uv=scene.mask_uv)
    colors = (np.arange(1, len(scene.surfaces) + 1, dtype=np.uint64) * 0x9E3779) % (1 << 24)
    palette = ((colors[:, None] >> np.array([0, 8, 16], dtype=np.uint64)) & 255).astype(np.uint8)
    result = dict(schema="total.texture.views/1", **scene.source, scene=_file(snapshot),
                  surfaces=[dict(s, color_rgb=color[::-1].tolist()) for s, color in zip(scene.surfaces, palette)],
                  views=[])
    rows = []
    for camera in cameras:
        owner, depth, normal, backface = render_visibility(scene, camera)
        name = camera.view_id
        path = output / f"{name}.npz"
        np.savez(path, triangle=owner, depth_m=depth, backface=backface)
        near, far = float(depth[owner >= 0].min()), float(depth.max())
        images = _images(camera, scene, palette, owner, depth, normal, near, far)
        files = {key: _png(output / f"{name}_{key}.png", image) for key, image in images.items()}
        result["views"].append(dict(camera=camera.to_dict(), visibility=_file(path),
                                    valid_pixels=int((owner >= 0).sum()), images=files,
                                    depth_range_m=[near, far]))
        rows.append((name, [cv2.resize(img, (144, 144), interpolation=cv2.INTER_AREA)
                            for img in images.values()]))
    result["sheet"] = _png(output / "sheet.png", _sheet(rows))
    (output / "views.json").write_text(json.dumps(result, allow_nan=False, indent=2), encoding="utf8")
    return result
