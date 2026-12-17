import hashlib
import json
from pathlib import Path
import struct

import numpy as np
import pytest

from total_preview.scene import _local, load_scene


MODELS = Path(__file__).resolve().parents[3] / "research" / "legacy-models"


def bundle(module, case):
    folder = MODELS / f"total-{module}" / "showcase" / case
    asset, bindings = (json.loads((folder / name).read_bytes()) for name in ("asset.json", "bindings.json"))
    path = folder / f"{module}.glb"
    if module == "head":
        attached = MODELS / "total-body/showcase/assembled_styleb_female/asset.json"
        source = json.loads(attached.read_bytes())
        assert source["head_source"] == "models/" + folder.relative_to(MODELS).as_posix()
        assert source["head_license"] == "ORIGINAL-COMMERCIAL"
        assert asset["engine_status"] == "verified"
        digest = asset["sha256"][path.name]
    elif module == "body":
        assert asset["source_license"] == "CC0-1.0" and asset["engine_status"] == "verified"
        digest = asset["glb_sha256"]
    else:
        assert asset["license"] in ("CC0", "CC0-1.0")
        assert json.loads((folder / "report.json").read_bytes())["status"] == "pass"
        digest = {
            "jrpg_chest": "2bf2f11ca61ded8da5f37e95409aa6e93275c6522b694fa2055e6151923ccfa7",
            "barramundi": "4ec6a54812962e6774ee4b52ba11a612cc81ebd774d2256cf8c6b4dc351782e9",
        }[case]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    return path, asset, bindings


@pytest.mark.parametrize("module,case,count,triangles", [
    ("prop", "jrpg_chest", 6, 8646),
    ("prop", "barramundi", 1, 2946),
    ("body", "female_stylized_npr16", 1, 11144),
    ("body", "female_realistic_pbr24", 1, 11972),
    ("head", "styleb_2eye", 6, 14742),
])
def test_default_scene(module, case, count, triangles):
    path, asset, bindings = bundle(module, case)
    scene = load_scene(path, asset, bindings)
    slots = {(m.part, m.slot): m for m in scene.materials.slots}
    assert len(slots) == len(scene.surfaces) == count
    assert sum(len(s.indices) for s in scene.surfaces) == triangles
    for s in scene.surfaces:
        assert s.indices.max() < len(s.vertices)
        np.testing.assert_allclose(np.linalg.norm(s.vertices[:, 3:6], axis=1), 1, atol=1e-6)
        expected_uv = "TEXCOORD_1" if module == "head" else "TEXCOORD_0"
        assert {t.uv_set for t in slots[s.part, s.slot].textures} == {expected_uv}
    frame = asset["canonical_frame"]
    if module == "prop":
        expected = frame["physical_bbox_min_m"], frame["physical_bbox_max_m"]
    elif module == "body":
        info = frame["normalization"]
        expected = info["aabb_min_m"], info["aabb_max_m"]
    else:
        assert ("Skin", "Skin_NPR.001") in slots
        return
    np.testing.assert_allclose(scene.bounds, expected, rtol=0, atol=2e-6)


def test_column_major_matches_trs():
    angle = np.pi / 4
    trs = _local(dict(translation=[2, 3, 4], rotation=[0, 0, np.sin(angle), np.cos(angle)], scale=[2, 3, 1]))
    matrix = _local(dict(matrix=[0, 2, 0, 0, -3, 0, 0, 0, 0, 0, 1, 0, 2, 3, 4, 1]))
    np.testing.assert_allclose(trs, matrix, atol=1e-12)


@pytest.mark.parametrize("problem,message", [
    ("range", "byte range"), ("uv", "missing TEXCOORD"), ("cycle", "Repeated node"),
    ("negative", "nonnegative"), ("index", "triangle indices"), ("weight", "skin weights"),
])
def test_invalid_scene_rejected(tmp_path, problem, message):
    path, asset, bindings = bundle("prop", "jrpg_chest")
    source = path.read_bytes()
    offset = 20 + struct.unpack_from("<I", source, 12)[0]
    doc = json.loads(source[20:offset])
    binary = bytearray(source[offset + 8:])
    prim = doc["meshes"][0]["primitives"][0]
    if problem == "range":
        doc["accessors"][prim["indices"]]["count"] += 3
    elif problem == "uv":
        del prim["attributes"]["TEXCOORD_0"]
    elif problem == "cycle":
        root = doc["scenes"][0]["nodes"][0]
        doc["nodes"][root]["children"].append(root)
    elif problem == "negative":
        prim["indices"] = -1
    else:
        acc = doc["accessors"][prim["indices"] if problem == "index" else prim["attributes"]["WEIGHTS_0"]]
        start = doc["bufferViews"][acc["bufferView"]].get("byteOffset", 0) + acc.get("byteOffset", 0)
        if problem == "index":
            binary[start:start + 2] = b"\xff\xff"
        else:
            struct.pack_into("<f", binary, start, -1)
    raw = json.dumps(doc).encode()
    raw += b" " * (-len(raw) % 4)
    altered = tmp_path / path.name
    altered.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 28 + len(raw) + len(binary), len(raw), b"JSON")
                        + raw + source[offset:offset + 8] + binary)
    with pytest.raises(ValueError, match=message):
        load_scene(altered, asset, bindings)
