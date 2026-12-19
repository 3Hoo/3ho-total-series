"""GLB surfaces and sampled skeletal motion in metres. UVs retain the glTF convention."""

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
from os import PathLike
from pathlib import Path
from typing import Literal

import numpy as np

from .sockets import compute_canonical_normalization


@dataclass(frozen=True)
class SurfaceId:
    scene: int
    node: int
    mesh: int
    primitive: int


@dataclass(frozen=True, eq=False)
class GlbSurface:
    id: SurfaceId
    node_name: str | None
    mesh_name: str | None
    material_index: int | None
    positions: np.ndarray
    normals: np.ndarray | None
    tangents: np.ndarray | None
    indices: np.ndarray
    uv_sets: dict[str, np.ndarray]


@dataclass(frozen=True, eq=False)
class GlbScene:
    sha256: str
    coordinates: Literal["gltf", "blender"]
    scene_index: int
    surfaces: tuple[GlbSurface, ...]
    materials: tuple[dict, ...]
    textures: tuple[dict, ...]
    samplers: tuple[dict, ...]
    images: tuple[bytes, ...]
    extensions_used: tuple[str, ...]

    @property
    def normalization(self) -> dict:
        bounds = [point for s in self.surfaces for point in (s.positions.min(0), s.positions.max(0))]
        return compute_canonical_normalization(np.asarray(bounds))

    def select(self, *, slots: Sequence[str | int | None] | None = None) -> tuple[GlbSurface, ...]:
        if slots is None:
            return self.surfaces
        if isinstance(slots, (str, bytes)) or not slots:
            raise ValueError("expected a nonempty list of slots")
        used = {s.material_index for s in self.surfaces}
        selected = set()
        for slot in slots:
            if isinstance(slot, str):
                matches = [i for i in used if i is not None and self.materials[i].get("name") == slot]
                if len(matches) != 1:
                    raise ValueError(f"unknown or ambiguous slot {slot!r}; specify a material index")
                selected.add(matches[0])
            elif (slot is None or type(slot) is int) and slot in used:
                selected.add(slot)
            else:
                raise ValueError(f"unknown slot {slot!r}")
        return tuple(s for s in self.surfaces if s.material_index in selected)


def _surface(scene: int, row: dict) -> GlbSurface:
    return GlbSurface(
        id=SurfaceId(scene, row["node"], row["mesh"], row["primitive"]),
        node_name=row["node_name"], mesh_name=row["mesh_name"], material_index=row["material_index"],
        positions=np.frombuffer(row["positions"], np.float64).reshape(-1, 3),
        normals=np.frombuffer(row["normals"], np.float64).reshape(-1, 3) if row["normals"] else None,
        tangents=np.frombuffer(row["tangents"], np.float64).reshape(-1, 4) if row["tangents"] else None,
        indices=np.frombuffer(row["indices"], np.uint32).reshape(-1, 3),
        uv_sets={name: np.frombuffer(buf, np.float32).reshape(-1, 2) for name, buf in row["uv_sets"].items()},
    )


def _index(value: int | None, kind: str) -> None:
    if value is not None and (type(value) is not int or not 0 <= value < 2**32):
        raise ValueError(f"invalid GLB {kind} index")


def _source(path, coordinates, scene_index, expected_sha256):
    if coordinates not in ("blender", "gltf"):
        raise ValueError("coordinates must be blender or gltf")
    _index(scene_index, "scene")
    raw = path if isinstance(path, bytes) else Path(path).read_bytes()
    digest = sha256(raw).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256.lower():
        raise ValueError("GLB SHA-256 mismatch")
    return raw, digest


@dataclass(frozen=True, eq=False)
class GlbMotion:
    sha256: str
    coordinates: Literal["gltf", "blender"]
    scene_index: int
    skin_index: int
    animation_index: int
    animation_name: str | None
    nodes: tuple[int, ...]
    names: tuple[str | None, ...]
    parents: tuple[int, ...]
    time_s: np.ndarray
    rest_translation_m: np.ndarray
    rest_rotation_xyzw: np.ndarray
    translation_m: np.ndarray
    rotation_xyzw: np.ndarray


def load_glb_motion(
    path: str | PathLike[str] | bytes,
    *,
    coordinates: Literal["gltf", "blender"] = "blender",
    scene_index: int | None = None,
    skin_index: int | None = None,
    animation_index: int | None = None,
    rate_hz: float | None = None,
    expected_sha256: str | None = None,
) -> GlbMotion:
    from ._glb import decode_motion

    _index(skin_index, "skin")
    _index(animation_index, "animation")
    if rate_hz is not None and (type(rate_hz) not in (float, int) or not 0 < rate_hz <= sys.float_info.max):
        raise ValueError("expected positive finite sample rate")
    raw, digest = _source(path, coordinates, scene_index, expected_sha256)
    row = decode_motion(raw, coordinates == "blender", scene_index, skin_index, animation_index, rate_hz)
    times = np.frombuffer(row["times"], np.float64)
    poses = np.frombuffer(row["poses"], np.float64).reshape(len(times) + 1, len(row["nodes"]), 7)
    return GlbMotion(
        digest, coordinates, row["scene_index"], row["skin_index"], row["animation_index"],
        row["animation_name"], tuple(row["nodes"]), tuple(row["names"]), tuple(row["parents"]),
        times, poses[0, :, :3], poses[0, :, 3:], poses[1:, :, :3], poses[1:, :, 3:],
    )


def load_glb(
    path: str | PathLike[str],
    *,
    coordinates: Literal["gltf", "blender"] = "blender",
    scene_index: int | None = None,
    expected_sha256: str | None = None,
) -> GlbScene:
    from ._glb import decode

    raw, digest = _source(path, coordinates, scene_index, expected_sha256)
    result = decode(raw, coordinates == "blender", scene_index)
    scene = result["scene_index"]
    materials, textures, samplers = json.loads(result["metadata"])
    return GlbScene(
        digest, coordinates, scene, tuple(_surface(scene, s) for s in result["surfaces"]),
        tuple(materials), tuple(textures), tuple(samplers), tuple(result["images"]), tuple(result["extensions_used"]),
    )
