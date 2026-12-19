"""Corner-domain view of a complete scene. Selection never removes occluders."""

from dataclasses import dataclass
from pathlib import Path
import re

import cv2
import numpy as np
from total_core import GlbScene, load_glb, validate_license_gate


@dataclass(frozen=True)
class Scene:
    source: dict
    surfaces: list[dict]
    corners: np.ndarray
    surface_ids: np.ndarray
    alpha: np.ndarray
    vertices: np.ndarray
    mask_uv: np.ndarray
    model: GlbScene | None = None

    @property
    def bounds(self):
        xyz = self.corners[..., :3].reshape(-1, 3)
        return xyz.min(0), xyz.max(0)


def _alpha(glb, base, factor):
    if base is None or factor == 0:
        return np.full((1, 1), 255, dtype=np.uint8)
    if base.get("extensions"):
        raise ValueError("Unsupported MASK texture transform")
    texture = glb.textures[base["index"]]
    sampler = glb.samplers[texture["sampler"]] if "sampler" in texture else {}
    if (any(sampler.get(axis, 10497) != 10497 for axis in ("wrapS", "wrapT"))
            or sampler.get("magFilter", 9729) != 9729):
        raise ValueError("MASK requires linear repeat sampling")
    image = glb.images[texture["source"]]
    rgba = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_UNCHANGED)
    if rgba is None or rgba.dtype != np.uint8:
        raise ValueError("Expected an 8-bit MASK image")
    if rgba.ndim == 2 or rgba.shape[2] == 3:
        return np.full((1, 1), 255, dtype=np.uint8)
    return rgba[..., 3].copy()


def _corners(surface, uv):
    indices = surface.indices
    xyz = surface.positions[indices]
    if surface.normals is not None:
        normals = surface.normals[indices]
    else:
        n = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0])
        lengths = np.linalg.norm(n, axis=1, keepdims=True)
        if (lengths == 0).any():
            raise ValueError("Degenerate triangle without normals")
        normals = np.broadcast_to((n / lengths)[:, None, :], xyz.shape)
    coords = uv[indices] if uv is not None else np.zeros((*indices.shape, 2))
    return np.concatenate((xyz, normals, coords), axis=2)


def targets(surfaces, *, slots=None, surface_ids=None, part=None):
    result = [s for s in surfaces if s["selected"]]
    if slots is not None:
        if not isinstance(slots, (list, tuple)) or not slots:
            raise ValueError("Expected a nonempty slot list")
        chosen = set()
        for slot in slots:
            if isinstance(slot, str):
                matches = {s["material_index"] for s in result if s["slot"] == slot}
            elif slot is None or type(slot) is int:
                matches = {s["material_index"] for s in result if s["material_index"] == slot}
            else:
                raise ValueError("Invalid slot selector")
            if len(matches) != 1:
                raise ValueError(f"Unknown or ambiguous slot {slot!r}; select by material index")
            chosen.update(matches)
        result = [s for s in result if s["material_index"] in chosen]
    if surface_ids is not None:
        if not isinstance(surface_ids, (list, tuple)) or not surface_ids:
            raise ValueError("Expected surface IDs in node:mesh:primitive form")
        if not set(surface_ids) <= {s["surface_id"] for s in result}:
            raise ValueError("Unknown or unselected surface ID")
        result = [s for s in result if s["surface_id"] in surface_ids]
    if part is not None:
        result = [s for s in result if s["part"] == part]
        if len(result) != 1:
            raise ValueError("Unknown or ambiguous part; select by surface ID")
    if not result:
        raise ValueError("No target surfaces")
    return result


def load_scene(glb: Path, *, source_license: str, slots=None, surface_ids=None, uv_set=None,
               expected_sha256=None, scene_index=None, map_uvs=None) -> Scene:
    validate_license_gate(source_license, scope="asset_source")
    if uv_set is not None and not re.fullmatch(r"TEXCOORD_(0|[1-9][0-9]*)", uv_set):
        raise ValueError("Expected TEXCOORD_n")
    model = load_glb(glb, scene_index=scene_index, expected_sha256=expected_sha256)
    surfaces, corners, mask_uv, masks = [], [], [], []
    offset = 0
    for s in model.surfaces:
        key = f"{s.id.node}:{s.id.mesh}:{s.id.primitive}"
        mat = model.materials[s.material_index] if s.material_index is not None else {}
        pbr = mat.get("pbrMetallicRoughness", {})
        base = pbr.get("baseColorTexture")
        color_uv = f"TEXCOORD_{base.get('texCoord', 0)}" if base else "TEXCOORD_0"
        mode = mat.get("alphaMode", "OPAQUE")
        if mode not in ("MASK", "OPAQUE"):
            raise ValueError("Unsupported alpha mode")
        cutoff = mat.get("alphaCutoff", 0.5)
        factor = pbr.get("baseColorFactor", [1] * 4)[3]
        if not 0 <= cutoff <= 1 or not 0 <= factor <= 1:
            raise ValueError("Invalid material opacity")
        height = width = 0
        if mode == "MASK":
            if base and color_uv not in s.uv_sets:
                raise ValueError("Missing MASK UV coordinates")
            mask = _alpha(model, base, factor)
            cutoff = min(2., cutoff / factor) if factor else float(cutoff > 0) * 2
            height, width = mask.shape
            masks.append(mask.ravel())
        surfaces.append(dict(surface_id=key, part=s.node_name, slot=mat.get("name"),
                             material_index=s.material_index, selected=True, uv_set=color_uv,
                             triangles=len(s.indices), two_sided=mat.get("doubleSided", False),
                             alpha_mode=mode, cutoff=cutoff, alpha_offset=offset, height=height, width=width))
        offset += height * width
    selected = {s["surface_id"] for s in targets(surfaces, slots=slots, surface_ids=surface_ids)}
    selected_materials = {s["material_index"] for s in surfaces if s["surface_id"] in selected}
    for s, item in zip(model.surfaces, surfaces, strict=True):
        chosen = item["surface_id"] in selected
        inherited = map_uvs.get(item["surface_id"]) if map_uvs else None
        shares_atlas = item["material_index"] in selected_materials and uv_set in s.uv_sets
        requested = uv_set if uv_set is not None and (chosen or shares_atlas) else inherited
        key = item["uv_set"] if requested is None else requested
        if requested is not None and key not in s.uv_sets:
            raise ValueError(f"Missing {key} on surface {item['surface_id']}")
        group = _corners(s, s.uv_sets.get(key))
        corners.append(group)
        alpha_uv = s.uv_sets.get(item["uv_set"])
        mask_uv.append(alpha_uv[s.indices] if item["width"] and alpha_uv is not None else np.zeros_like(group[..., 6:]))
        item.update(selected=chosen, uv_set=key if key in s.uv_sets else None)
    ids = np.repeat(np.arange(len(surfaces), dtype=np.int32), [s["triangles"] for s in surfaces])
    source = dict(glb_sha256=model.sha256, scene_index=model.scene_index, source_license=source_license,
                  uv_origin="top_left", normal_space="world", scale_m_per_unit=1.0, uv_set=uv_set)
    return Scene(source, surfaces, np.concatenate(corners), ids,
                 np.concatenate(masks) if masks else np.empty(0, np.uint8),
                 np.concatenate([s.indices for s in model.surfaces]), np.concatenate(mask_uv).astype(np.float64), model)
