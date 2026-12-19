"""Build JSON-serializable Unreal material recipes from normalized inputs."""

import hashlib
import json
import re

from ._textures import DIRECTX, OPENGL, MaterialContractError, TextureInput
from .materials import MaterialInputs


def _texture_recipe(texture: TextureInput) -> dict:
    srgb = texture.color_space == "sRGB"
    record = {
        "path": texture.path,
        "source": texture.source,
        "source_licenses": list(texture.licenses),
        "uv_set": texture.uv_set,
        "color_space": texture.color_space,
        "srgb": srgb,
        "compression": "TC_Default" if srgb else "TC_Masks",
    }
    if texture.sha256 is not None:
        record["sha256"] = texture.sha256
    if texture.channels:
        record["channels"] = dict(texture.channels)
    if texture.normal_space is not None:
        record.update(
            compression="TC_Normalmap",
            normal_space=texture.normal_space,
            target_normal_space=DIRECTX,
            flip_green_channel=texture.normal_space == OPENGL,
        )
    return record


def build_ue_recipe(inputs: MaterialInputs) -> dict:
    """Return in-memory M_/MI_ definitions, using source-relative texture references.

    flip_green_channel is a UE texture import setting. The texture reference
    always retains its original bytes and normal space.
    """
    recipe: dict = {"schema": "total.material.recipe/1", "asset_id": inputs.asset_id,
                    "scene_index": inputs.scene_index, "source_license": inputs.source_license}
    if inputs.glb_sha256 is not None:
        recipe["glb_sha256"] = inputs.glb_sha256
    masters = []
    instances = []
    names = set()
    for material in sorted(inputs.slots, key=lambda material: material.key):
        identity = (inputs.asset_id, *material.key)
        stem = re.sub(r"[^a-zA-Z0-9_]+", "_", "_".join(identity)).strip("_")[:80]
        suffix = hashlib.sha256(json.dumps(identity, ensure_ascii=True).encode("ascii")).hexdigest()[:12]
        name = f"{stem}_{suffix}" if stem else suffix
        if name.lower() in names:
            raise MaterialContractError(f"{material.part}/{material.slot}: duplicate recipe name")
        names.add(name.lower())
        master = {
            "name": f"M_{name}",
            "workflow": material.workflow,
            "shading_model": "MSM_DefaultLit" if material.workflow in ("pbr", "trim") else "MSM_Unlit",
            "blend_mode": "BLEND_Opaque",
            "two_sided": material.two_sided,
            "preserve_custom_normals": material.preserve_custom_normals,
        }
        if material.alpha_cutoff is not None:
            master.update(blend_mode="BLEND_Masked", opacity_mask_clip_value=material.alpha_cutoff)
        masters.append(master)

        scalars = {"RoughnessFactor": material.roughness, "MetallicFactor": material.metallic,
                   "OcclusionStrength": material.ao_strength}
        if material.normal_strength is not None:
            scalars["NormalStrength"] = material.normal_strength
        if material.workflow == "npr_face":
            scalars["LightAzimuthDeg"] = 38.0
        instances.append({
            "name": f"MI_{name}",
            "parent": master["name"],
            "surface_id": material.surface_id,
            "material_index": material.material_index,
            "packed_ao": material.packed_ao,
            "part": material.part,
            "slot": material.slot,
            "scalars": scalars,
            "vectors": {"BaseColorFactor": list(material.base_factor), "EmissiveFactor": list(material.emissive_factor)},
            "textures": {texture.semantic: _texture_recipe(texture) for texture in material.textures},
        })
    recipe.update(masters=masters, instances=instances)
    return recipe
