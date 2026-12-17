"""Compatibility API for the TotalMaterial preview backend."""

from total_material import (
    MaterialContractError,
    MaterialInputs,
    SlotMaterial,
    SlotSpec,
    TextureInput,
    build_ue_recipe,
    normalize_materials,
)

__all__ = [
    "MaterialContractError",
    "MaterialInputs",
    "SlotMaterial",
    "SlotSpec",
    "TextureInput",
    "build_ue_recipe",
    "normalize_materials",
]
