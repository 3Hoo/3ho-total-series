"""Convert a standalone producer bundle to a reproducible corner-domain snapshot."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from total_core.paths import resolve_blender_bin
from total_core.sockets import validate_license_gate


@dataclass(frozen=True)
class Scene:
    source: dict
    surfaces: list[dict]
    corners: np.ndarray
    surface_ids: np.ndarray
    alpha: np.ndarray

    @property
    def bounds(self):
        xyz = self.corners[..., :3].reshape(-1, 3)
        return xyz.min(0), xyz.max(0)


def _chunks(raw):
    magic, version, length, size, tag = struct.unpack_from("<4sIII4s", raw)
    if (magic, version, length, tag) != (b"glTF", 2, len(raw), b"JSON"):
        raise ValueError("Expected GLB 2.0")
    doc = json.loads(raw[20:20 + size])
    count, kind = struct.unpack_from("<I4s", raw, 20 + size)
    binary = memoryview(raw)[28 + size:]
    if (kind != b"BIN\x00" or count != len(binary) or len(doc["buffers"]) != 1
            or any("uri" in item for item in doc["buffers"] + doc["images"])
            or doc.get("extensionsRequired")):
        raise ValueError("Expected a self-contained producer GLB")
    return doc, binary


def _item(items, index):
    if type(index) is not int or not 0 <= index < len(items):
        raise ValueError("Invalid GLB index")
    return items[index]


def _alpha(doc, binary, base):
    texture = _item(doc["textures"], base["index"])
    sampler = _item(doc["samplers"], texture["sampler"]) if "sampler" in texture else {}
    if (any(sampler.get(axis, 10497) != 10497 for axis in ("wrapS", "wrapT"))
            or sampler.get("magFilter", 9729) != 9729):
        raise ValueError("MASK requires linear repeat sampling")
    image = _item(doc["images"], texture["source"])
    view = _item(doc["bufferViews"], image["bufferView"])
    start, length = view.get("byteOffset", 0), view["byteLength"]
    if start < 0 or length <= 0 or start + length > len(binary):
        raise ValueError("Invalid MASK buffer")
    rgba = cv2.imdecode(np.frombuffer(binary, np.uint8, length, start), cv2.IMREAD_UNCHANGED)
    if rgba is None or rgba.ndim != 3 or rgba.shape[2] != 4 or rgba.dtype != np.uint8:
        raise ValueError("MASK requires an 8-bit alpha channel")
    return rgba[..., 3].copy()


def _surfaces(doc, binary, parts, uv_index):
    surfaces, masks = [], []
    offset = 0
    for node in doc["nodes"]:
        if "mesh" not in node:
            continue
        mesh = _item(doc["meshes"], node["mesh"])
        if len(mesh["primitives"]) != 1 or any(node.get("weights", mesh.get("weights", []))):
            raise ValueError("Expected one primitive per part in default pose")
        prim = mesh["primitives"][0]
        mat = _item(doc["materials"], prim["material"])
        pbr = mat["pbrMetallicRoughness"]
        base = pbr["baseColorTexture"]
        uv_set = f"TEXCOORD_{uv_index}"
        count = _item(doc["accessors"], prim["indices"])["count"]
        if (not mat["name"] or type(mat.get("doubleSided", False)) is not bool
                or prim.get("mode", 4) != 4 or prim.get("extensions")
                or count < 3 or count % 3 or base.get("extensions")
                or base.get("texCoord", 0) != uv_index
                or not {"POSITION", "NORMAL", uv_set} <= prim["attributes"].keys()):
            raise ValueError("Expected indexed triangles and untransformed producer UVs")
        mode = mat.get("alphaMode", "OPAQUE")
        if mode not in ("MASK", "OPAQUE"):
            raise ValueError("Unsupported alpha mode")
        cutoff = float(mat.get("alphaCutoff", 0.5))
        if not 0 <= cutoff <= 1 or pbr.get("baseColorFactor", [1] * 4)[3] != 1:
            raise ValueError("Unsupported material opacity")
        height = width = 0
        if mode == "MASK":
            alpha = _alpha(doc, binary, base)
            height, width = alpha.shape
            masks.append(alpha.ravel())
        surfaces.append(dict(part=node["name"], slot=mat["name"], uv_index=uv_index, uv_set=uv_set,
                             triangles=count // 3, two_sided=mat.get("doubleSided", False),
                             alpha_mode=mode, cutoff=cutoff, alpha_offset=offset,
                             height=height, width=width))
        offset += height * width
    if not parts or sorted(parts) != sorted(s["part"] for s in surfaces) or len(set(parts)) != len(parts):
        raise ValueError("GLB and manifest part lists differ")
    return surfaces, np.concatenate(masks) if masks else np.empty(0, np.uint8)


def _extract(raw, surfaces):
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "source.glb").write_bytes(raw)
        (folder / "surfaces.json").write_text(json.dumps(surfaces), encoding="utf8")
        result = subprocess.run(
            [resolve_blender_bin(), "-b", "--factory-startup", "--disable-autoexec",
             "--python-exit-code", "1", "--python", Path(__file__).with_name("_blender.py"), "--", folder],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
        )
        if result.returncode:
            raise ValueError("Blender extraction failed: " + result.stdout[-1400:].decode(errors="replace"))
        return np.concatenate([np.load(folder / f"{i}.npy", allow_pickle=False) for i in range(len(surfaces))])


def load_scene(glb: Path, digest: str, license_id: str, *, asset_sha256: str, bindings_sha256: str) -> Scene:
    validate_license_gate(license_id, scope="asset_source")
    raw = glb.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("GLB SHA-256 mismatch")
    asset_raw, bindings_raw = [(glb.parent / name).read_bytes() for name in ("asset.json", "bindings.json")]
    if sha256(asset_raw).hexdigest() != asset_sha256 or sha256(bindings_raw).hexdigest() != bindings_sha256:
        raise ValueError("Producer metadata SHA-256 mismatch")
    asset, bindings = json.loads(asset_raw), json.loads(bindings_raw)
    frame = asset["canonical_frame"]
    if [frame[k] for k in ("up", "front", "left")] != ["+Z", "-Y", "+X"]:
        raise ValueError("Expected canonical Blender axes")
    schemas = asset["schema"], bindings["schema"]
    if schemas == ("total.head.asset_m7/1", "total.head.bindings_m7/1"):
        if asset["sha256"]["head.glb"] != digest or bindings["uv"]["BakeUV"] != "TEXCOORD_1":
            raise ValueError("Head GLB or BakeUV mismatch")
        parts, uv_index = asset["parts"], 1
    elif schemas == ("total.prop.asset/1", "total.prop.bindings/1"):
        if ("UV0" not in bindings["uv"] or asset["profile"] != bindings["profile"]
                or "scale_m_per_unit" not in frame or asset["license"] != license_id):
            raise ValueError("Prop metadata mismatch")
        parts, uv_index = [item["name"] for item in asset["parts"]], 0
    else:
        raise ValueError("Expected a standalone Head or Prop bundle")
    scale = frame.get("scale_m_per_unit", 1.0)
    if (type(scale) not in (int, float) or scale != 1 or asset.get("glb_sha256", digest) != digest
            or asset.get("license", license_id) != license_id):
        raise ValueError("Conflicting scale, hash or license")
    surfaces, alpha = _surfaces(*_chunks(raw), parts, uv_index)
    corners = _extract(raw, surfaces)
    ids = np.repeat(np.arange(len(surfaces), dtype=np.int32), [s["triangles"] for s in surfaces])
    source = dict(glb_sha256=digest, asset_sha256=asset_sha256, bindings_sha256=bindings_sha256,
                  source_license=license_id, uv_origin="top_left", normal_space="world",
                  case_id=asset["case_id"], scale_m_per_unit=scale,
                  scale_source="canonical_frame" if "scale_m_per_unit" in frame else "glTF metre")
    scene = Scene(source, surfaces, corners, ids, alpha)
    for key, bound in zip(("physical_bbox_min_m", "physical_bbox_max_m"), scene.bounds):
        if key in frame and not np.allclose(bound, frame[key], rtol=0, atol=2e-6):
            raise ValueError("Geometry differs from physical bounds")
    return scene
