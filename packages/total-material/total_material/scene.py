"""Map joint-evaluated GLB surfaces to shader attributes without changing the source."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from total_core import load_glb

from ._textures import SEMANTICS, MaterialContractError, surface_key
from .materials import MaterialInputs, normalize_materials


@dataclass(frozen=True)
class Surface:
    part: str
    slot: str
    surface_id: str
    vertices: np.ndarray
    indices: np.ndarray

    @property
    def key(self):
        return self.part, self.slot, self.surface_id


@dataclass(frozen=True)
class Scene:
    surfaces: tuple[Surface, ...]
    materials: MaterialInputs

    @property
    def bounds(self):
        positions = [surface.vertices[:, :3] for surface in self.surfaces]
        return np.min([p.min(axis=0) for p in positions], axis=0), np.max(
            [p.max(axis=0) for p in positions], axis=0
        )


def bind_scene(model, materials):
    if model.sha256 != materials.glb_sha256 or model.scene_index != materials.scene_index:
        raise MaterialContractError("Wrong GLB scene")
    output = []
    for surface, slot in zip(model.surfaces, materials.slots, strict=True):
        if surface_key(surface) != slot.surface_id or surface.material_index != slot.material_index:
            raise MaterialContractError("Material target does not match the GLB surface")
        ids, pos, normal = surface.indices, surface.positions, surface.normals
        coords = {t.semantic: surface.uv_sets[t.uv_set] for t in slot.textures}
        if normal is None:
            triangles = pos[ids]
            n = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
            lengths = np.linalg.norm(n, axis=1, keepdims=True)
            valid = lengths[:, 0] > 0
            if not valid.any():
                raise MaterialContractError("No drawable triangles")
            ids, triangles = ids[valid], triangles[valid]
            normal = np.repeat(n[valid] / lengths[valid], 3, axis=0)
            pos = triangles.reshape(-1, 3)
            coords = {k: uv[ids.ravel()] for k, uv in coords.items()}
            ids = np.arange(len(pos), dtype=np.uint32).reshape(-1, 3)
        vertices = np.zeros((len(pos), 6 + 2*len(SEMANTICS)), dtype="f4")
        vertices[:, :3], vertices[:, 3:6] = pos, normal
        for semantic, uv in coords.items():
            start = 6 + 2*SEMANTICS.index(semantic)
            vertices[:, start:start+2] = uv
        if not np.isfinite(vertices).all():
            raise MaterialContractError("Invalid surface data")
        output.append(Surface(slot.part, slot.slot, slot.surface_id, vertices, ids))
    return Scene(tuple(output), materials)


def load_scene(path, *, source_license=None, spec=None, texture_set=None, root=None, scene_index=None,
               expected_sha256=None):
    path = Path(path)
    model = load_glb(path, scene_index=scene_index, expected_sha256=expected_sha256)
    materials, blobs, texture_digest = normalize_materials(
        model, asset_id=path.stem, source_license=source_license, spec=spec,
        root=path.parent if root is None else Path(root), texture_set=texture_set,
    )
    return bind_scene(model, materials), blobs, texture_digest
