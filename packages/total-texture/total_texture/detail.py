"""Reorient screen-space relief into the producer's tangent frame."""

from dataclasses import dataclass
from itertools import product
import json

import numpy as np

from .bake import _path, _read
from .gradient import _decode, _input_map
from .repair import producer_geometry


def _unit(vectors):
    lengths = np.linalg.norm(vectors, axis=-1, keepdims=True)
    if not np.isfinite(lengths).all() or (lengths < 1e-8).any():
        raise ValueError("Degenerate normal or tangent")
    return vectors / lengths


def _rnm(base, detail):
    # Rotate the flat +Z detail frame onto the base, without averaging away slopes.
    t = base + (0, 0, 1)
    u = detail * (-1, -1, 1)
    return _unit(t * np.sum(t * u, axis=1, keepdims=True) - u * t[:, 2:])


def _decode_normals(rgb):
    vectors = rgb.astype(np.float64) / 127.5 - 1
    if np.any(np.abs(np.linalg.norm(vectors, axis=-1) - 1) > 0.008):
        raise ValueError("Normal must be encoded as linear RGB8 unit vectors")
    vectors[..., :2][rgb[..., :2] == 128] = 0
    return _unit(vectors)


def _encode_normals(vectors):
    # Choose the nearest direction after sampling and renormalizing, not the nearest RGB triplet.
    codes = (vectors.clip(-1, 1) + 1) * 127.5
    rounded = np.rint(codes)
    other = np.floor(codes) + np.ceil(codes) - rounded
    encoded = rounded.copy()
    best = np.full(len(vectors), -np.inf)
    for choose in product((False, True), repeat=3):
        rgb = np.where(choose, other, rounded)
        decoded = rgb / 127.5 - 1
        length = np.linalg.norm(decoded, axis=1)
        score = np.einsum("ij,ij->i", decoded, vectors) / length
        better = (np.abs(length - 1) <= 0.008) & (score > best)
        best[better] = score[better]
        encoded[better] = rgb[better]
    return encoded.astype(np.uint8)


@dataclass(frozen=True)
class Detail:
    raw: bytes
    original: np.ndarray
    slopes: np.ndarray
    frames: np.ndarray
    triangles: np.ndarray

    def apply(self, camera, pixels, triangles, bary, normals, slopes):
        result = self.original.copy()
        active = np.any(slopes != 0, axis=1)
        if not active.any():
            return result
        ids = pixels[active]
        local = np.searchsorted(self.triangles, triangles[active])
        frame = np.einsum("ij,ijk->ik", bary[active], self.frames[local])
        n = normals[active]
        t = frame[:, :3]
        t = _unit(t - n * np.sum(t * n, axis=1, keepdims=True))
        b = np.cross(n, t) * np.sign(frame[:, 3:])
        screen = camera.pixel_to_world_matrix[:3, :2] * camera.pixels_per_meter
        world = (slopes[active] * (1, -1)) @ screen.T
        detail = _unit(np.column_stack((np.sum(world * t, axis=1), np.sum(world * b, axis=1), np.ones(len(ids)))))
        base = _decode_normals(self.original.reshape(-1, 3)[ids])
        mixed = _rnm(base, detail)
        result.reshape(-1, 3)[ids] = _encode_normals(mixed)
        return result


def load_detail(base, spec, scene, surface, size, alpha):
    meta = scene.source
    if spec["bindings"]["sha256"] != meta["bindings_sha256"]:
        raise ValueError("Wrong producer bindings")
    bindings = json.loads(_read(base, spec["bindings"]))
    ref = spec["normal"]
    if (bindings["schema"] != "total.prop.bindings/1" or surface["uv_set"] != "TEXCOORD_0"
            or bindings["textures"].get("Normal.png") != "Non-Color"
            or not bindings["normal_space"].startswith("OpenGL_+Y")
            or ref["normal_space"] != "OpenGL_+Y"):
        raise ValueError("Expected an existing OpenGL +Y Prop normal slot")
    raw = _input_map(base, ref, meta, surface, "linear")
    original = _decode(raw, 3)[..., ::-1]
    detail = _decode(_read(base, spec["decal"]["detail_normal"]), 3)[..., ::-1]
    if original.shape[:2] != (size, size) or detail.shape[:2] != alpha.shape:
        raise ValueError("Unaligned normal resolution")
    painted = alpha > 0
    vectors = _decode_normals(detail[painted])
    if np.any(vectors[:, 2] <= 0):
        raise ValueError("Detail normal must face the projector")
    slopes = np.zeros((*alpha.shape, 2))
    slopes[painted] = vectors[:, :2] / vectors[:, 2:]
    triangles = np.flatnonzero(scene.surface_ids == scene.surfaces.index(surface))
    blend = spec["blend"]
    data = producer_geometry(_path(base, blend), blend["sha256"], surface["part"], "UV0",
                             scene.corners[triangles], tangents=True)
    return Detail(raw, original, slopes, data["tangents"], triangles), (triangles, data["vertices"])
