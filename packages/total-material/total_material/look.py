"""Apply assembly look overrides and build shared Unreal material recipes."""

from dataclasses import replace
from hashlib import sha256
import json
import re
from sys import float_info

from ._textures import MaterialContractError
from .materials import MaterialInputs, _name
from .recipe import build_ue_recipe


def _bounded_number(value: object, low: float, high: float, context: str) -> float:
    if type(value) not in (int, float) or not low <= value <= high:
        raise MaterialContractError(f"{context}: expected a finite number in [{low}, {high}]")
    return float(value)


def apply_look(inputs: MaterialInputs, overrides: list[dict]) -> MaterialInputs:
    """Replace the requested look values on each exact part and slot pair."""
    if not isinstance(overrides, list):
        raise MaterialContractError("look overrides: expected an array")

    targets = {(material.part, material.slot): material for material in inputs.slots}
    replacements = {}
    for index, row in enumerate(overrides):
        context = f"look override {index}"
        if not isinstance(row, dict):
            raise MaterialContractError(f"{context}: expected an object")
        if row.keys() - {"part", "slot", "tint", "roughness_bias"}:
            raise MaterialContractError(f"{context}: unknown fields")
        part = _name(row.get("part"), f"{context} part")
        slot = _name(row.get("slot"), f"{context} slot")
        key = part, slot
        context = f"{part}/{slot} look override"
        if key not in targets:
            raise MaterialContractError(f"{context}: unknown part or slot")
        if key in replacements:
            raise MaterialContractError(f"{context}: duplicate target")

        material = targets[key]
        changes = {}
        if "tint" in row:
            tint = row["tint"]
            if not isinstance(tint, list) or len(tint) != 3:
                raise MaterialContractError(f"{context} tint: expected an RGB array of length 3")
            changes["tint"] = tuple(_bounded_number(value, 0, 2, f"{context} tint") for value in tint)
        if "roughness_bias" in row:
            if material.workflow != "pbr":
                raise MaterialContractError(f"{context}: roughness_bias requires PBR")
            changes["roughness_bias"] = _bounded_number(row["roughness_bias"], -1, 1, f"{context} roughness_bias")
        if not changes:
            raise MaterialContractError(f"{context}: expected tint or roughness_bias")
        replacements[key] = replace(material, **changes)

    return replace(inputs, slots=tuple(
        replacements.get((material.part, material.slot), material) for material in inputs.slots
    ))


def _ue_name(prefix: str, label: str, identity: str) -> str:
    stem = re.sub(r"[^a-zA-Z0-9_]+", "_", label).strip("_")[:56]
    suffix = sha256(identity.encode()).hexdigest()[:32]
    return f"{prefix}_{stem}_{suffix}" if stem else f"{prefix}_{suffix}"


def material_recipe(inputs: MaterialInputs, *, namespace: str, azimuth: float) -> dict:
    """Build a pending Unreal recipe with structurally shared masters and namespaced instances."""
    if not isinstance(namespace, str) or not namespace.strip():
        raise MaterialContractError("namespace: expected a nonempty name")
    if type(azimuth) not in (int, float) or not abs(azimuth) <= float_info.max:
        raise MaterialContractError("azimuth: expected a finite angle in degrees")

    recipe = build_ue_recipe(inputs)
    materials = {(material.part, material.slot): material for material in inputs.slots}
    masters = {}
    for master, instance in zip(recipe["masters"], recipe["instances"], strict=True):
        del master["name"]
        if "opacity_mask_clip_value" in master:
            master["opacity_mask_clip_value"] = float(master["opacity_mask_clip_value"]) or 0.0
        signature = json.dumps(master, sort_keys=True)
        if signature not in masters:
            masters[signature] = {"name": _ue_name("M", master["workflow"], signature), **master}

        part, slot = instance["part"], instance["slot"]
        material = materials[part, slot]
        identity = namespace, inputs.asset_id, part, slot
        instance["name"] = _ue_name("MI", "_".join(identity), json.dumps(identity))
        instance["parent"] = masters[signature]["name"]
        instance["vectors"] = {"BaseColorTint": list(material.tint)}
        scalars = instance["scalars"]
        if material.workflow == "pbr":
            scalars["RoughnessBias"] = material.roughness_bias
        if "LightAzimuthDeg" in scalars:
            scalars["LightAzimuthDeg"] = material.light_azimuth(azimuth)

    recipe.update(schema="total.material.recipe/1", engine_status="pending", masters=list(masters.values()))
    return recipe
