from dataclasses import replace
import json
from math import nextafter
import re

import pytest

from test_scene import bundle
from total_material import MaterialContractError, MaterialInputs, SlotMaterial, build_ue_recipe
from total_material.look import apply_look, material_recipe
from total_material.scene import load_scene


@pytest.fixture(scope="module")
def chest():
    return load_scene(*bundle("prop", "jrpg_chest")).materials


def test_look_is_local_to_the_target_and_preserves_source(chest):
    original = build_ue_recipe(chest)
    target = chest.slots[0]
    assert chest.slots[1].slot == target.slot
    key = {"part": target.part, "slot": target.slot}
    tint = [0, 0.5, 2]
    first = apply_look(chest, [dict(key, tint=tint, roughness_bias=-1)])
    second = apply_look(chest, [dict(key, roughness_bias=1)])
    assert first == replace(chest, slots=(replace(target, tint=(0, 0.5, 2), roughness_bias=-1), *chest.slots[1:]))
    assert second.slots[0] == replace(target, roughness_bias=1)
    assert first.slots[0].textures is target.textures
    assert first.slots[1] is chest.slots[1]
    assert apply_look(chest, []) == chest
    assert (target.tint, target.roughness_bias) == ((1.0, 1.0, 1.0), 0.0)

    tint[0] = 1
    assert first.slots[0].tint == (0.0, 0.5, 2.0)
    assert apply_look(first, [dict(key, tint=tint)]).slots[0].roughness_bias == -1
    assert apply_look(first, [dict(key, roughness_bias=1)]).slots[0].tint == (0.0, 0.5, 2.0)
    assert build_ue_recipe(chest) == original

    recipes = [material_recipe(inputs, namespace=name, azimuth=45)
               for inputs, name in [(first, "room/A"), (second, "room_A"), (first, "hall/A")]]
    names = []
    for recipe, bias, expected_tint in zip(recipes, [-1, 1, -1], [[0, 0.5, 2], [1, 1, 1], [0, 0.5, 2]], strict=True):
        assert recipe["schema"] == "total.material.recipe/1"
        assert recipe["engine_status"] == "pending"
        assert recipe["asset_id"] == original["asset_id"]
        assert recipe["glb_sha256"] == original["glb_sha256"]
        assert recipe["masters"] == recipes[0]["masters"]
        master, = recipe["masters"]
        for instance, legacy in zip(recipe["instances"], original["instances"], strict=True):
            names.append(instance["name"].lower())
            assert instance["parent"] == master["name"]
            assert instance["textures"] == legacy["textures"]
            assert (instance["part"], instance["slot"]) == (legacy["part"], legacy["slot"])
            selected = (instance["part"], instance["slot"]) == (target.part, target.slot)
            assert instance["scalars"] == dict(legacy["scalars"], RoughnessBias=bias if selected else 0)
            assert instance["vectors"] == {"BaseColorTint": expected_tint if selected else [1, 1, 1]}
    assert len(names) == len(set(names))


def test_npr_face_azimuth_and_tint_use_existing_texture_bindings():
    source = load_scene(*bundle("head", "styleb_2eye")).materials
    skin = next(slot for slot in source.slots if slot.workflow == "npr_face")
    inputs = apply_look(source, [{"part": skin.part, "slot": skin.slot, "tint": [1, 0.75, 0.5]}])
    recipe = material_recipe(inputs, namespace="assembly", azimuth=-75.5)
    original = build_ue_recipe(source)
    for instance, legacy in zip(recipe["instances"], original["instances"], strict=True):
        is_face = instance["part"] == skin.part
        assert instance["textures"] == legacy["textures"]
        assert instance["scalars"] == (dict(legacy["scalars"], LightAzimuthDeg=-75.5) if is_face else legacy["scalars"])
        assert instance["vectors"]["BaseColorTint"] == ([1, 0.75, 0.5] if is_face else [1, 1, 1])
    assert json.loads(json.dumps(recipe, allow_nan=False)) == recipe


def test_master_identity_uses_the_full_structure():
    base = SlotMaterial("part", "surface", "pbr", (), normal_strength=1.0)
    slots = (
        base,
        replace(base, slot="tinted", tint=(0.5, 1.0, 1.0), roughness_bias=0.5, normal_strength=0.5),
        replace(base, slot="unlit", workflow="npr_unlit"),
        replace(base, slot="two_sided", two_sided=True),
        replace(base, slot="custom_normals", preserve_custom_normals=True),
        replace(base, slot="masked", alpha_cutoff=0.5),
        replace(base, slot="other_cutoff", alpha_cutoff=nextafter(0.5, 1.0)),
    )
    inputs = MaterialInputs("asset", None, slots)
    recipe = material_recipe(inputs, namespace="assembly", azimuth=0)
    parents = {row["slot"]: row["parent"] for row in recipe["instances"]}
    assert parents["surface"] == parents["tinted"]
    assert len(set(parents.values())) == len(recipe["masters"]) == len(slots) - 1
    for slot in slots:
        other = MaterialInputs("another_asset", None, (slot,))
        solo = material_recipe(other, namespace="another_assembly", azimuth=90)
        assert solo["masters"] == [master for master in recipe["masters"] if master["name"] == parents[slot.slot]]
    reordered = replace(inputs, slots=tuple(reversed(slots)))
    assert material_recipe(reordered, namespace="assembly", azimuth=0) == recipe


def test_instance_names_distinguish_ambiguous_labels():
    long_label = "x" * 100
    identities = [
        ("A-B", "asset", "part", "surface"),
        ("A_B", "asset", "part", "surface"),
        ("a_b", "asset", "part", "surface"),
        ("한글", "asset", "part", "surface"),
        ("다른", "asset", "part", "surface"),
        ("A_B", "asset-part", "x", "surface"),
        ("A_B", "asset", "part_x", "surface"),
        ("A_B", "asset", "part", "x_surface"),
        (long_label, "asset", "part", "surface"),
        (long_label, "asset", "part", "Surface"),
    ]
    names = set()
    for namespace, asset, part, slot in identities:
        inputs = MaterialInputs(asset, None, (SlotMaterial(part, slot, "pbr", ()),))
        instance, = material_recipe(inputs, namespace=namespace, azimuth=0)["instances"]
        name = instance["name"]
        assert re.fullmatch(r"MI_[A-Za-z0-9_]+", name)
        names.add(name.casefold())
    assert len(names) == len(identities)


TARGET = {"part": "part", "slot": "surface"}


@pytest.mark.parametrize("rows", [
    None, {}, (), [True], [{}], [TARGET],
    [{"part": "part", "tint": [1, 1, 1]}],
    [dict(TARGET, part=[], tint=[1, 1, 1])], [dict(TARGET, slot=True, roughness_bias=0)],
    [dict(TARGET, part="unknown", tint=[1, 1, 1])], [dict(TARGET, slot="unknown", roughness_bias=0)],
    [dict(TARGET, roughness_bias=0, two_sided=True)],
    [dict(TARGET, roughness_bias=0), dict(TARGET, tint=[1, 1, 1])],
])
def test_invalid_override_structure(rows):
    inputs = MaterialInputs("asset", None, (SlotMaterial(**TARGET, workflow="pbr", textures=()),))
    with pytest.raises(MaterialContractError):
        apply_look(inputs, rows)


@pytest.mark.parametrize("changes", [
    {"tint": None}, {"tint": (1, 1, 1)}, {"tint": [1, 1]}, {"tint": [1, 1, 1, 1]},
    {"tint": [True, 1, 1]}, {"tint": ["1", 1, 1]}, {"tint": [float("nan"), 1, 1]},
    {"tint": [float("inf"), 1, 1]}, {"tint": [-0.01, 1, 1]}, {"tint": [2.01, 1, 1]},
    {"roughness_bias": True}, {"roughness_bias": None}, {"roughness_bias": []},
    {"roughness_bias": "0"}, {"roughness_bias": float("nan")}, {"roughness_bias": float("-inf")},
    {"roughness_bias": -1.01}, {"roughness_bias": 1.01}, {"roughness_bias": 10**400},
])
def test_invalid_override_value(changes):
    inputs = MaterialInputs("asset", None, (SlotMaterial(**TARGET, workflow="pbr", textures=()),))
    with pytest.raises(MaterialContractError):
        apply_look(inputs, [dict(TARGET, **changes)])


def test_npr_rejects_even_neutral_roughness_bias():
    inputs = MaterialInputs("asset", None, (SlotMaterial(**TARGET, workflow="npr_face", textures=()),))
    with pytest.raises(MaterialContractError, match="requires PBR"):
        apply_look(inputs, [dict(TARGET, roughness_bias=0)])
