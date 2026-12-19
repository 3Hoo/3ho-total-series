from hashlib import sha256
import json
from pathlib import Path
import struct

import numpy as np


CHEST = Path(__file__).resolve().parents[3] / "research/legacy-models/total-prop/showcase/jrpg_chest/prop.glb"
CC0_SHA256 = "2bf2f11ca61ded8da5f37e95409aa6e93275c6522b694fa2055e6151923ccfa7"


def write_glb(path, doc, data):
    meta = json.dumps(doc).encode()
    meta += b" " * (-len(meta) % 4)
    data += b"\0" * (-len(data) % 4)
    path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 28 + len(meta) + len(data), len(meta), b"JSON")
                     + meta + struct.pack("<I4s", len(data), b"BIN\0") + data)
    return path


def untextured_chest():
    raw = CHEST.read_bytes()
    assert sha256(raw).hexdigest() == CC0_SHA256
    end = 20 + struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20:end])
    blob = raw[end + 8:]
    doc.pop("textures")
    doc.pop("samplers")
    images = {image["bufferView"] for image in doc.pop("images")}
    views, data, mapping = [], bytearray(), {}
    for i, view in enumerate(doc["bufferViews"]):
        if i in images:
            continue
        mapping[i] = len(views)
        start = view["byteOffset"]
        views.append(dict(view, byteOffset=len(data)))
        data.extend(blob[start:start + view["byteLength"]])
        data.extend(b"\0" * (-len(data) % 4))
    doc["bufferViews"] = views
    for acc in doc["accessors"]:
        acc["bufferView"] = mapping[acc["bufferView"]]
    doc["materials"] = [{"name": name} for name in ("Hinge", "미광", "Outer Shell")]
    for i, node in enumerate(doc["nodes"]):
        node["name"] = f"unit.{i}"
    for i, mesh in enumerate(doc["meshes"]):
        mesh["name"] = f"section.{i}"
        prim, = mesh["primitives"]
        prim["material"] = i % 3
        attrs = prim["attributes"]
        uv = doc["accessors"][attrs["TEXCOORD_0"]]
        base = views[uv["bufferView"]]
        tex = np.frombuffer(data, "<f4", uv["count"] * 2, base["byteOffset"]).reshape(-1, 2).copy()
        tex[:, 0] = 1 - tex[:, 0]
        attrs["TEXCOORD_1"] = len(doc["accessors"])
        doc["accessors"].append(dict(uv, bufferView=len(views)))
        views.append(dict(base, byteOffset=len(data)))
        data.extend(tex.tobytes())
    prim, = doc["meshes"][0]["primitives"]
    acc = doc["accessors"][prim["indices"]]
    assert acc["componentType"] == 5123 and acc["count"] % 6 == 0
    acc["count"] //= 2
    second = dict(prim, indices=len(doc["accessors"]), material=1)
    doc["accessors"].append(dict(acc, byteOffset=acc["count"] * 2))
    doc["meshes"][0]["primitives"].append(second)
    doc["buffers"][0]["byteLength"] = len(data)
    return doc, bytes(data)


def split_chest(path):
    doc, data = untextured_chest()
    item = doc["meshes"][1]
    first, = item["primitives"]
    index = doc["accessors"][first["indices"]]
    index["count"] //= 2
    item["primitives"].append(dict(first, indices=len(doc["accessors"]), material=3))
    doc["accessors"].append(dict(index, byteOffset=2 * index["count"]))
    first["material"] = 3
    doc["materials"].append(dict(name="HydraulicPiston"))
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            attrs = primitive["attributes"]
            attrs["TEXCOORD_2"] = attrs["TEXCOORD_1"]
    return write_glb(path, doc, data)
