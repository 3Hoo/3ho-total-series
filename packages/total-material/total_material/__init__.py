"""Part-level material definitions for Total Series."""

from ._textures import MaterialContractError, TextureInput
from .materials import MaterialInputs, SlotMaterial, SlotSpec, normalize_materials
from .recipe import build_ue_recipe
from .look import apply_look, material_recipe

__all__ = [
    "MaterialContractError",
    "MaterialInputs",
    "SlotMaterial",
    "SlotSpec",
    "TextureInput",
    "apply_look",
    "build_ue_recipe",
    "material_recipe",
    "normalize_materials",
]
