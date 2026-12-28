"""Read-only inspection of the exported glTF base-color path, not a visual verdict."""

from dataclasses import asdict
from io import BytesIO
from math import isclose

import numpy as np
from PIL import Image
from total_core import load_glb


def _atlas(blob):
    with Image.open(BytesIO(blob)) as image:
        histogram = image.convert("RGBA").getchannel("A").histogram()
        return {
            "size": list(image.size),
            "transparent": histogram[0],
            "partial": sum(histogram[1:255]),
            "opaque": histogram[255],
        }


def _density(surface, uv, size):
    a, b, c = surface.positions[surface.indices].transpose(1, 0, 2)
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    x, y, z = (uv[surface.indices] * size).transpose(1, 0, 2)
    u, v = (y - x).T
    s, t = (z - x).T
    pixels = np.abs(u * t - v * s)
    valid = (area > 0) & (pixels > 0)
    density = np.sqrt(pixels[valid] / area[valid])
    return {
        "degenerate_triangles": int((area == 0).sum()),
        "degenerate_uvs": int((pixels == 0).sum()),
        "texels_per_m_p05_p50_p95": np.percentile(density, [5, 50, 95]).tolist()
        if density.size
        else None,
    }


def audit(path, *, slots=None, nearest=False, mask_cutoff=None):
    """Report selected surfaces, checking only the explicitly requested settings."""
    if mask_cutoff is not None and not 0 <= mask_cutoff <= 1:
        raise ValueError("Expected a mask cutoff between 0 and 1")
    scene = load_glb(path)
    atlases = {}
    rows = []
    for surface in scene.select(slots=slots):
        idx = surface.material_index
        mat = scene.materials[idx] if idx is not None else {}
        mode = mat.get("alphaMode", "OPAQUE")
        cutoff = mat.get("alphaCutoff", 0.5) if mode == "MASK" else None
        errors = []
        row = {
            "id": asdict(surface.id),
            "mesh": surface.mesh_name,
            "material_index": idx,
            "material": mat.get("name"),
            "triangles": len(surface.indices),
            "alpha_mode": mode,
            "alpha_cutoff": cutoff,
            "double_sided": mat.get("doubleSided", False),
            "base_color": None,
            "errors": errors,
        }
        rows.append(row)
        if mask_cutoff is not None and (
            cutoff is None or not isclose(cutoff, mask_cutoff, abs_tol=1e-6)
        ):
            errors.append(f"Expected MASK with cutoff {mask_cutoff}")
        ref = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        if ref is None:
            if nearest:
                errors.append("No base-color texture to sample")
            continue
        tex = scene.textures[ref["index"]]
        sampler = scene.samplers[tex["sampler"]] if "sampler" in tex else {}
        mag, mini = sampler.get("magFilter"), sampler.get("minFilter")
        if nearest and (mag != 9728 or mini not in (9728, 9984)):
            errors.append(
                "Expected explicit nearest filtering without interpolation between mips"
            )
        transform = ref.get("extensions", {}).get("KHR_texture_transform", {})
        channel = transform.get("texCoord", ref.get("texCoord", 0))
        key = f"TEXCOORD_{channel}"
        source = tex.get("source")
        color = {"uv": key, "image": source, "mag_filter": mag, "min_filter": mini}
        row["base_color"] = color
        if source is None or tex.get("extensions"):
            color["unmeasured"] = "Unsupported alternative image source"
            continue
        if source not in atlases:
            atlases[source] = _atlas(scene.images[source])
        color["atlas"] = atlases[source]
        if key not in surface.uv_sets:
            errors.append(f"Missing {key} for base color")
            continue
        scale = np.asarray(transform.get("scale", [1, 1]), dtype=float)
        color.update(
            _density(surface, surface.uv_sets[key] * scale, atlases[source]["size"])
        )
    if not rows:
        raise ValueError("No surfaces selected")
    return {"sha256": scene.sha256, "surfaces": rows}
