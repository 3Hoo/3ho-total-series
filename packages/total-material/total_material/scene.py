"""Static, metre-scale default scene for the standalone Total GLB bundles."""

from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import struct

import numpy as np

from .materials import MaterialInputs, SlotSpec, normalize_materials


@dataclass(frozen=True)
class Surface:
    part: str
    slot: str
    vertices: np.ndarray
    indices: np.ndarray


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


def _uint(value):
    if type(value) is not int or value < 0:
        raise ValueError(f"Expected a nonnegative GLB integer, got {value!r}")
    return value


def _item(items, index):
    if _uint(index) >= len(items):
        raise ValueError(f"GLB index out of range: {index}")
    return items[index]


def _chunks(data):
    if len(data) < 28 or struct.unpack_from("<4sII", data) != (b"glTF", 2, len(data)):
        raise ValueError("Invalid GLB 2.0 header")
    length, tag = struct.unpack_from("<I4s", data, 12)
    end = 20 + length
    if tag != b"JSON" or length % 4 or end + 8 > len(data):
        raise ValueError("Invalid GLB JSON chunk")
    size, tag = struct.unpack_from("<I4s", data, end)
    if tag != b"BIN\0" or size % 4 or end + 8 + size != len(data):
        raise ValueError("Invalid GLB BIN chunk")
    doc = json.loads(data[20:end])
    if doc["asset"]["version"] != "2.0" or doc.get("extensionsRequired"):
        raise ValueError("Unsupported glTF version or required extension")
    buffer, = doc["buffers"]
    used = _uint(buffer["byteLength"])
    if "uri" in buffer or not 0 <= size - used <= 3:
        raise ValueError("Expected a self-contained GLB buffer")
    return doc, memoryview(data)[end + 8:end + 8 + used]


_TYPES = {5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
_WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _array(doc, binary, index, shape, allowed=(5126,)):
    acc = _item(doc["accessors"], index)
    component = acc["componentType"]
    if (acc["type"] != shape or component not in allowed or "sparse" in acc
            or acc.get("normalized", False)):
        raise ValueError(f"Unsupported GLB accessor {index}: expected dense {shape}")
    view = _item(doc["bufferViews"], acc["bufferView"])
    dtype = np.dtype(_TYPES[component])
    width = _WIDTHS[shape]
    packed = width * dtype.itemsize
    start = _uint(view.get("byteOffset", 0))
    length = _uint(view["byteLength"])
    offset = _uint(acc.get("byteOffset", 0))
    count = _uint(acc["count"])
    stride = _uint(view.get("byteStride", packed))
    if (view["buffer"] != 0 or start + length > len(binary) or not count
            or (start + offset) % dtype.itemsize or stride < packed or stride > 252
            or stride % dtype.itemsize or offset + (count - 1) * stride + packed > length):
        raise ValueError(f"Invalid byte range for GLB accessor {index}")
    array = np.ndarray((count, width), dtype, binary, start + offset, (stride, dtype.itemsize))
    if component == 5126 and not np.isfinite(array).all():
        raise ValueError(f"Non-finite GLB accessor {index}")
    return array


def _local(node):
    if "matrix" in node:
        if any(k in node for k in ("translation", "rotation", "scale")):
            raise ValueError("GLB node mixes matrix and TRS")
        m = np.asarray(node["matrix"], dtype=float).reshape(4, 4).T
    else:
        q = np.asarray(node.get("rotation", (0, 0, 0, 1)), dtype=float)
        if q.shape != (4,) or abs(q @ q - 1) > 1e-4:
            raise ValueError("Invalid node rotation")
        x, y, z, w = q / np.linalg.norm(q)
        skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
        m = np.eye(4)
        m[:3, :3] = (np.eye(3) + 2 * (w * skew + skew @ skew)) * np.asarray(
            node.get("scale", (1, 1, 1)), dtype=float).reshape(3)
        m[:3, 3] = np.asarray(node.get("translation", (0, 0, 0)), dtype=float).reshape(3)
    if not np.isfinite(m).all() or not np.array_equal(m[3], (0, 0, 0, 1)):
        raise ValueError("Invalid affine GLB node")
    return m


def _worlds(doc):
    scene = _item(doc["scenes"], doc.get("scene", 0))
    stack = [(i, np.eye(4)) for i in scene["nodes"]]
    worlds = {}
    while stack:
        i, parent = stack.pop()
        node = _item(doc["nodes"], i)
        if i in worlds:
            raise ValueError("Repeated node in GLB scene")
        worlds[i] = parent @ _local(node)
        stack.extend((child, worlds[i]) for child in node.get("children", []))
    return worlds


def _palette(doc, binary, worlds, skin_index):
    skin = _item(doc["skins"], skin_index)
    joints = np.stack([worlds[_uint(i)] for i in skin["joints"]])
    inv = _array(doc, binary, skin["inverseBindMatrices"], "MAT4")
    if len(inv) != len(joints):
        raise ValueError("Joint and inverse bind counts differ")
    return joints @ inv.reshape(-1, 4, 4).transpose(0, 2, 1)


_TO_CANONICAL = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]])


def _geometry(doc, binary, attrs, world, palette):
    pos = _array(doc, binary, attrs["POSITION"], "VEC3")
    normal = _array(doc, binary, attrs["NORMAL"], "VEC3")
    if len(pos) != len(normal):
        raise ValueError("Inconsistent normal count")
    if palette is not None:
        joints = _array(doc, binary, attrs["JOINTS_0"], "VEC4", (5121, 5123))
        weights = _array(doc, binary, attrs["WEIGHTS_0"], "VEC4")
        if ("JOINTS_1" in attrs or "WEIGHTS_1" in attrs or len(joints) != len(pos)
                or len(weights) != len(pos) or joints.max() >= len(palette) or weights.min() < 0
                or not np.allclose(weights.sum(axis=1), 1, atol=1e-4)):
            raise ValueError("Invalid or unsupported skin weights")
        # Joint world matrices already include the root; glTF ignores the skinned mesh node transform.
        world = np.einsum("ni,nijk->njk", weights, palette[joints])
    linear = _TO_CANONICAL @ world[..., :3, :3]
    det = np.linalg.det(linear)
    if np.any(np.abs(det) < 1e-12) or np.sign(det).min() != np.sign(det).max():
        raise ValueError("Singular or inconsistent GLB orientation")
    points = (linear @ pos[..., None])[..., 0]
    points += world[..., :3, 3] @ _TO_CANONICAL.T
    n = (np.linalg.inv(linear).swapaxes(-1, -2) @ normal[..., None])[..., 0]
    norm = np.linalg.norm(n, axis=1, keepdims=True)
    if not np.isfinite(points).all() or not np.isfinite(norm).all() or (norm < 1e-9).any():
        raise ValueError("Invalid transformed position or normal")
    return points, n / norm, np.all(det < 0)


def _load(path, asset, bindings, texture_set, texture_set_dir):
    data = Path(path).read_bytes()
    doc, binary = _chunks(data)
    frame = asset["canonical_frame"]
    if (frame["up"], frame["front"], frame["left"], frame.get("scale_m_per_unit", 1)) != ("+Z", "-Y", "+X", 1):
        raise ValueError("Expected canonical Total frame in metres")
    worlds = _worlds(doc)
    palettes = {}
    slots = []
    surfaces = []
    for i, world in worlds.items():
        node = doc["nodes"][i]
        if "mesh" not in node:
            continue
        mesh = _item(doc["meshes"], node["mesh"])
        if any(node.get("weights", mesh.get("weights", []))):
            raise ValueError("Nonzero default morph weights are unsupported")
        palette = None
        if "skin" in node:
            key = _uint(node["skin"])
            if key not in palettes:
                palettes[key] = _palette(doc, binary, worlds, key)
            palette = palettes[key]
        part = node["name"]
        for prim in mesh["primitives"]:
            if prim.get("mode", 4) != 4 or prim.get("extensions"):
                raise ValueError(f"{part}: expected uncompressed triangles")
            mat = _item(doc["materials"], prim["material"])
            slot = mat["name"]
            attrs = prim["attributes"]
            pbr = mat["pbrMetallicRoughness"]
            base = pbr["baseColorTexture"]
            uv_id = _uint(base.get("texCoord", 0))
            refs = [base, pbr.get("metallicRoughnessTexture"), mat.get("normalTexture"),
                    mat.get("occlusionTexture"), mat.get("emissiveTexture")]
            if any(ref.get("texCoord", 0) != uv_id or ref.get("extensions") for ref in refs if ref):
                raise ValueError(f"{part}/{slot}: inconsistent or transformed texture coordinates")
            uv_key = f"TEXCOORD_{uv_id}"
            uv_sets = tuple(k for k in attrs if k.startswith("TEXCOORD_"))
            if uv_key not in uv_sets:
                raise ValueError(f"{part}/{slot}: missing {uv_key}")
            slots.append(SlotSpec(part, slot, uv_sets, uv_key))
            uv = _array(doc, binary, attrs[uv_key], "VEC2")
            positions, normals, mirrored = _geometry(doc, binary, attrs, world, palette)
            indices = _array(doc, binary, prim["indices"], "SCALAR", (5121, 5123, 5125))
            if len(positions) != len(uv) or len(indices) % 3 or indices.max() >= len(uv):
                raise ValueError(f"{part}/{slot}: invalid UV count or triangle indices")
            indices = indices.reshape(-1, 3)
            if mirrored:
                indices = indices[:, ::-1]
            vertices = np.column_stack((positions, normals, uv)).astype("f4")
            if not np.isfinite(vertices).all():
                raise ValueError(f"{part}/{slot}: vertex overflow")
            surfaces.append(Surface(part, slot, vertices, np.ascontiguousarray(indices, dtype="u4")))
    materials = normalize_materials(asset, bindings, slots, glb_sha256=hashlib.sha256(data).hexdigest(),
                                    texture_set=texture_set, texture_set_dir=texture_set_dir)
    return Scene(tuple(surfaces), materials)


def load_scene(path, asset, bindings, *, texture_set=None, texture_set_dir=None) -> Scene:
    """Read the default scene of a standalone producer GLB, with Z up and -Y front."""
    try:
        return _load(path, asset, bindings, texture_set, texture_set_dir)
    except (KeyError, IndexError, TypeError, AttributeError, np.linalg.LinAlgError) as exc:
        raise ValueError(f"Invalid GLB or bundle data: {exc}") from exc
