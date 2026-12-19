"""Stage 4 contract checks on actual standalone GLBs and explicit maps."""

from hashlib import sha256
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from test_scene import bundle
from total_material.api import define, render
from total_material.look import apply_look, material_recipe
from total_material.scene import load_scene


@pytest.fixture()
def standalone(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "total-core/tests"))
    from cc0_glb import untextured_chest, write_glb

    doc, data = untextured_chest()
    doc["nodes"][6]["name"] = doc["nodes"][7]["name"]
    return write_glb(tmp_path / "free.glb", doc, data)


def test_rgb_override_preserves_mask_opacity(standalone, tmp_path):
    from cc0_glb import CHEST, untextured_chest, write_glb

    doc, raw = untextured_chest()
    doc["materials"][0].update(alphaMode="MASK", pbrMetallicRoughness={"baseColorFactor": [.2, .3, .4, .5]})
    path = write_glb(tmp_path / "masked.glb", doc, raw)
    spec = dict(map_license="CC0-1.0", defaults=dict(textures={"base_color": CHEST.with_name("BaseColor.png")}))
    scene, _, _ = load_scene(path, source_license="CC0-1.0", spec=spec)
    assert scene.materials.slots[0].base_factor == (1., 1., 1., .5)


def test_missing_normals_and_degenerate_indices(standalone, tmp_path):
    from cc0_glb import untextured_chest, write_glb

    doc, raw = untextured_chest()
    prim = doc["meshes"][0]["primitives"][0]
    del prim["attributes"]["NORMAL"]
    data = bytearray(raw)
    view = doc["bufferViews"][doc["accessors"][prim["indices"]]["bufferView"]]
    offset = view["byteOffset"]
    data[offset:offset+6] = bytes(6)
    scene, _, _ = load_scene(write_glb(tmp_path / "flat.glb", doc, data), source_license="CC0-1.0")
    assert sum(len(s.indices) for s in scene.surfaces) == 8645
    np.testing.assert_allclose(np.linalg.norm(scene.surfaces[0].vertices[:, 3:6], axis=1), 1, atol=1e-6)


def test_two_sided_winding_and_normal_reversal(standalone, tmp_path):
    from cc0_glb import untextured_chest, write_glb

    doc, raw = untextured_chest()
    data = bytearray(raw)
    spec = {"defaults": {"two_sided": True}}
    define(standalone, out=tmp_path / "front", spec=spec, source_license="CC0-1.0")
    processed = set()
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            attr = primitive["attributes"]
            if attr["NORMAL"] not in processed:
                a = doc["accessors"][attr["NORMAL"]]
                v = doc["bufferViews"][a["bufferView"]]
                np.frombuffer(data, "<f4", a["count"]*3, v["byteOffset"] + a.get("byteOffset", 0))[:] *= -1
                processed.add(attr["NORMAL"])
            if primitive["indices"] in processed:
                continue
            processed.add(primitive["indices"])
            a = doc["accessors"][primitive["indices"]]
            v = doc["bufferViews"][a["bufferView"]]
            dtype = {5121: "u1", 5123: "<u2", 5125: "<u4"}[a["componentType"]]
            ids = np.frombuffer(data, dtype, a["count"], v["byteOffset"] + a.get("byteOffset", 0)).reshape(-1, 3)
            ids[:, [1, 2]] = ids[:, [2, 1]]
    define(write_glb(tmp_path / "back.glb", doc, data), out=tmp_path / "back", spec=spec, source_license="CC0-1.0")
    a, b = [cv2.imread(str(tmp_path / name / "sheet.png"))[48:462] for name in ("front", "back")]
    assert cv2.absdiff(a, b).mean() < .1


def test_embedded_uv_survives_default(standalone, tmp_path):
    from cc0_glb import CHEST, write_glb

    raw = CHEST.read_bytes()
    end = 20 + int.from_bytes(raw[12:16], "little")
    doc = json.loads(raw[20:end])
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            attrs = primitive["attributes"]
            attrs["TEXCOORD_1"] = attrs["TEXCOORD_0"]
    doc["materials"][0]["normalTexture"]["texCoord"] = 1
    path = write_glb(tmp_path / "mixed.glb", doc, raw[end+8:])
    scene, _, _ = load_scene(path, source_license="CC0-1.0", spec={"defaults": {"uv_set": "TEXCOORD_0"}})
    assert {m.uv_set for s in scene.materials.slots for m in s.textures if m.semantic == "normal"} == {"TEXCOORD_1"}


def test_untextured_arbitrary_names_and_ambiguous_selector(standalone, tmp_path):
    spec = {"slots": {"미광": dict(workflow="trim", uv_set="TEXCOORD_1", two_sided=True)}}
    scene, blobs, _ = load_scene(standalone, source_license="CC0-1.0", spec=spec)
    assert not blobs and len(scene.materials.slots) == 7
    assert sum(s.workflow == "trim" for s in scene.materials.slots) == 3
    recipe = material_recipe(scene.materials, namespace="test", azimuth=20)
    assert len({i["name"] for i in recipe["instances"]}) == 7
    assert len({i["surface_id"] for i in recipe["instances"]}) == 7
    with pytest.raises(ValueError, match="ambiguous"):
        apply_look(scene.materials, [dict(part="unit.7", slot="미광", tint=[0, 1, 1])])
    result = apply_look(scene.materials, [dict(surface_id="6:0:1", tint=[0, 1, 1])])
    assert [s.surface_id for s in result.slots if s.tint != (1, 1, 1)] == ["6:0:1"]
    define(standalone, out=tmp_path / "out", source_license="CC0-1.0", spec=spec)
    render(material=tmp_path / "out", out=tmp_path / "preview")
    assert (tmp_path / "out/sheet.png").read_bytes() == (tmp_path / "preview/sheet.png").read_bytes()


def test_map_uvs_and_declarative_precedence(standalone, tmp_path):
    glb, _, _ = bundle("prop", "jrpg_chest")
    color = glb.with_name("BaseColor.png")
    normal = glb.with_name("Normal.png")
    orm = glb.with_name("ORM.png")
    refs = {"base_color": str(color), "normal": dict(path=normal, uv_set="TEXCOORD_1", normal_space="DirectX_-Y"),
            "orm": dict(path=orm, channels=dict(R="AO", G="Roughness", B="Metallic"))}
    spec = dict(map_license="CC0-1.0", slots={"미광": dict(textures=refs)},
                surfaces={"6:0:1": dict(textures=dict(normal=dict(path=normal, normal_space="OpenGL_+Y")))})
    scene, blobs, _ = load_scene(standalone, source_license="CC0-1.0", spec=spec)
    assert len(blobs) == 3
    recipe = material_recipe(scene.materials, namespace="test", azimuth=0)
    for i in recipe["instances"]:
        maps = i["textures"]
        if i["slot"] != "미광":
            assert not maps
            continue
        assert maps["normal"]["flip_green_channel"] == (i["surface_id"] == "6:0:1")
        assert maps["normal"]["uv_set"] == ("TEXCOORD_0" if i["surface_id"] == "6:0:1" else "TEXCOORD_1")
        assert maps["base_color"]["srgb"] and not maps["orm"]["srgb"]
        assert maps["orm"]["channels"] == refs["orm"]["channels"]
        assert maps["base_color"]["sha256"] == sha256(color.read_bytes()).hexdigest()


def test_unlit_emission_and_mask_are_rendered(standalone, tmp_path):
    image = np.zeros((64, 64, 3), np.uint8)
    image[:, :32, 2] = 150
    assert cv2.imwrite(str(tmp_path / "red.png"), image)
    mask = np.full((64, 64), 255, np.uint8)
    mask[16:32] = 0
    assert cv2.imwrite(str(tmp_path / "mask.png"), mask)
    spec = dict(defaults=dict(workflow="npr_unlit", base_factor=[.16, .16, .16, 1], two_sided=True),
                map_license="CC0-1.0")
    tiles = []
    for i, maps in enumerate(({}, {"emissive": "red.png"}, {"emissive": "red.png", "alpha_mask": "mask.png"})):
        spec["defaults"]["textures"] = maps
        out = tmp_path / str(i)
        path = tmp_path / "style.json"
        path.write_text(json.dumps(spec), encoding="utf8")
        report = define(standalone, out=out, spec=path, source_license="CC0-1.0")
        assert report["light_delta_rgb255"] == 0
        tiles.append(cv2.imread(str(out / "sheet.png"))[48:462, :512])
    assert np.max(tiles[1][:, :, 2].astype(int) - tiles[0][:, :, 2]) > 20
    assert cv2.absdiff(tiles[1], tiles[2]).max() > 10
    recipe = json.loads((out / "recipe.json").read_bytes())
    assert all(m["blend_mode"] == "BLEND_Masked" for m in recipe["masters"])


@pytest.mark.parametrize("invalid", [
    {"defaults": {"uv_set": "TEXCOORD_3"}}, {"defaults": {"workflow": "other"}},
    {"defaults": {"workflow": "npr_face"}}, {"defaults": {"workflow": "npr_body"}},
    {"defaults": {"two_sided": 1}}, {"defaults": {"alpha_cutoff": -0.1}},
    {"defaults": {"alpha_cutoff": 1.1}}, {"defaults": {"base_factor": [0, 0, 0]}},
    {"slots": {"unknown": {}}}, {"surfaces": {"0:7:9": {}}},
    {"defaults": {"textures": {"unknown": "invalid"}}},
])
def test_invalid_spec(standalone, invalid):
    with pytest.raises(ValueError):
        load_scene(standalone, source_license="CC0-1.0", spec=invalid)


@pytest.mark.parametrize("semantic,properties", [
    ("orm", {"channels": {"R": "Metallic", "G": "Roughness", "B": "AO"}}),
    ("orm", {"channels": {"R": "AO"}}), ("orm", {"color_space": "sRGB"}),
    ("base_color", {"color_space": "linear"}), ("emissive", {"color_space": "linear"}),
    ("normal", {"normal_space": "world"}), ("normal", {"uv_set": "TEXCOORD_100"}),
    ("normal", {"source_license": "NC"}), ("normal", {"sha256": "0"*64}),
])
def test_invalid_map(standalone, semantic, properties):
    glb, _, _ = bundle("prop", "jrpg_chest")
    ref = dict(path=glb.with_name("Normal.png"), **properties)
    spec = dict(map_license="CC0-1.0", defaults=dict(textures={semantic: ref}))
    with pytest.raises(ValueError):
        load_scene(standalone, source_license="CC0-1.0", spec=spec)


@pytest.mark.parametrize("bad", ["NC", None, "NoAI"])
def test_mesh_rights_required(standalone, bad):
    with pytest.raises(ValueError):
        load_scene(standalone, source_license=bad)
