"""Normalize the standalone Prop, Head, and Body producer manifest pairs."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
import re

from ._textures import (
    OPENGL,
    ORM_CHANNELS,
    MaterialContractError,
    TextureInput,
    color_space,
    normal_space,
    override_texture,
    relative_path,
    sha256_digest,
    validate_orm_channels,
)


@dataclass(frozen=True, slots=True)
class SlotSpec:
    """Authoritative named slot and available UV attributes for one part.

    Use TEXCOORD_n, UV0, or the Head BakeUV alias for UV attributes. Non-skin Head slots may specify
    texture_uv when their material uses UV0 instead of the BakeUV default.
    """

    part: str
    slot: str
    uv_sets: tuple[str, ...]
    texture_uv: str | None = None


@dataclass(frozen=True, slots=True)
class SlotMaterial:
    part: str
    slot: str
    workflow: str
    textures: tuple[TextureInput, ...]
    two_sided: bool = False
    alpha_cutoff: float | None = None
    preserve_custom_normals: bool = False
    normal_strength: float | None = None
    tint: tuple[float, float, float] = (1.0, 1.0, 1.0)
    roughness_bias: float = 0.0
    face_yaw: float = 0.0

    def light_azimuth(self, degrees: float) -> float:
        if self.workflow == "npr_face" and self.face_yaw:
            return (degrees - self.face_yaw + 180) % 360 - 180
        return float(degrees)


@dataclass(frozen=True, slots=True)
class MaterialInputs:
    asset_id: str
    glb_sha256: str | None
    slots: tuple[SlotMaterial, ...]


_SCHEMAS = {
    "total.prop.asset/1": ("total.prop.bindings/1", "prop"),
    "total.head.asset_m7/1": ("total.head.bindings_m7/1", "head"),
    "total.body.asset/1": ("total.body.bindings/1", "body"),
}
_PBR_MAPS = {"base_color": "BaseColor.png", "normal": "Normal.png", "orm": "ORM.png"}
_BODY_NPR_MAPS = {
    "base_color": "BaseColor.png", "normal": "Normal.png", "ao": "AO.png", "ilm": "ILM_Mask_Map.png",
}
_HEAD_PARTS = ("Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral", "Hair")
_CHANNELS = {
    "orm": ORM_CHANNELS,
    "face_sdf": (("R", "+X"), ("G", "-X")),
}
_UV0, _UV1 = "TEXCOORD_0", "TEXCOORD_1"


def _object(value: object, context: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise MaterialContractError(f"{context}: expected an object")
    return value


def _name(value: object, context: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise MaterialContractError(f"{context}: expected a nonempty name")
    return value


def _uv(value: object, context: str, *, head: bool) -> str:
    if value == "UV0":
        return _UV0
    if head and value == "BakeUV":
        return _UV1
    if isinstance(value, str) and re.fullmatch(r"TEXCOORD_(0|[1-9][0-9]*)", value):
        return value
    raise MaterialContractError(f"{context}: invalid UV set {value!r}")


def _slot_material(kind: str, bindings: Mapping, textures: Mapping, asset_textures: Mapping | None,
                   hashes: Mapping, spec: SlotSpec) -> SlotMaterial:
    context = f"{spec.part}/{spec.slot}"
    uv_set = _UV0
    workflow = "pbr"
    filenames = _PBR_MAPS
    two_sided = False
    alpha_cutoff = None
    strength = 1.0
    if kind == "head":
        uv_set = _UV1
        workflow = "npr_unlit"
        strength = None
        if spec.part not in _HEAD_PARTS:
            raise MaterialContractError(f"{context}: unsupported Head part")
        filenames = {"base_color": f"{spec.part}.png"}
        if spec.part == "Skin":
            workflow = "npr_face"
            filenames.update(face_sdf="FaceSDF_Map.png", ilm="ILM_Mask_Map.png")
        elif spec.texture_uv is not None:
            uv_set = _uv(spec.texture_uv, context, head=True)
            if uv_set not in (_UV0, _UV1):
                raise MaterialContractError(f"{context}: Head uses UV0 or BakeUV")
        if spec.part == "Eyebrow_Eyelash":
            alpha_cutoff = 0.5
        elif spec.part == "Hair":
            two_sided = bindings["unreal_npr"]["hair_two_sided"]
    elif kind == "body" and bindings["material_track"] == "npr_anime":
        workflow = "npr_body"
        filenames = _BODY_NPR_MAPS
        strength = 0.35

    if spec.texture_uv is not None and _uv(spec.texture_uv, context, head=kind == "head") != uv_set:
        raise MaterialContractError(f"{context}: source material requires {uv_set}")
    if isinstance(spec.uv_sets, str) or not isinstance(spec.uv_sets, (tuple, list)):
        raise MaterialContractError(f"{context}: expected a sequence of UV attributes")
    if uv_set not in {_uv(name, context, head=kind == "head") for name in spec.uv_sets}:
        raise MaterialContractError(f"{context}: missing required UV set {uv_set}")

    inputs = []
    for semantic, filename in filenames.items():
        if filename not in textures:
            raise MaterialContractError(f"{context}: missing required map {filename}")
        space = color_space(textures[filename], semantic, context)
        if asset_textures is not None:
            if filename not in asset_textures:
                raise MaterialContractError(f"{context}: asset manifest is missing required map {filename}")
            color_space(asset_textures[filename], semantic, f"{context} asset {filename}")
        digest = sha256_digest(hashes[filename], f"{context} {filename}") if filename in hashes else None
        normal = OPENGL if semantic == "normal" else None
        inputs.append(TextureInput(semantic, uv_set, filename, space, "producer", digest, normal,
                                   _CHANNELS.get(semantic, ())))
    return SlotMaterial(spec.part, spec.slot, workflow, tuple(inputs), two_sided, alpha_cutoff,
                        kind == "head", strength)


def _read_overrides(texture_set: Mapping, directory: str | Path | None, digest: str | None,
                    slots: tuple[SlotMaterial, ...], *, head: bool) -> dict:
    if texture_set.get("schema") != "total.texture.set/1":
        raise MaterialContractError("expected texture set schema total.texture.set/1")
    if not digest or sha256_digest(texture_set.get("glb_sha256"), "texture set glb_sha256") != digest:
        raise MaterialContractError("texture set glb_sha256 must match the source GLB SHA-256")
    rows = texture_set.get("maps")
    if not isinstance(rows, list):
        raise MaterialContractError("texture set maps must be an array")
    if directory is None:
        raise MaterialContractError("texture_set_dir must be the texture manifest's directory")
    try:
        root = Path(directory).resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise MaterialContractError("cannot resolve texture_set_dir") from error
    if not root.is_dir():
        raise MaterialContractError("texture_set_dir must be a directory")

    targets = {(slot.part, slot.slot): {tex.semantic: tex for tex in slot.textures} for slot in slots}
    replacements = {}
    hashes: dict[Path, str] = {}
    for row in rows:
        row = _object(row, "texture set map")
        part = _name(row.get("part"), "texture set part")
        slot = _name(row.get("slot"), f"{part} texture set slot")
        semantic = _name(row.get("semantic"), f"{part}/{slot} texture set semantic")
        context = f"{part}/{slot} ({semantic})"
        key = part, slot, semantic
        if (part, slot) not in targets:
            raise MaterialContractError(f"{context}: unknown part or slot")
        original = targets[(part, slot)].get(semantic)
        if original is None:
            raise MaterialContractError(f"{context}: semantic is outside the slot map contract")
        if semantic in ("face_sdf", "ilm"):
            raise MaterialContractError(f"{context}: producer-authored map must be preserved")
        if _uv(row.get("uv_set"), context, head=head) != original.uv_set:
            raise MaterialContractError(f"{context}: expected map UV set {original.uv_set}")
        if key in replacements:
            raise MaterialContractError(f"{context}: duplicate texture override")
        replacements[key] = override_texture(row, original, root, hashes, context)
    return replacements


def normalize_materials(
    asset: Mapping,
    bindings: Mapping,
    slots: Iterable[SlotSpec],
    *,
    glb_sha256: str | None = None,
    texture_set: Mapping | None = None,
    texture_set_dir: str | Path | None = None,
) -> MaterialInputs:
    """Return validated, ordered material inputs from decoded producer manifests.

    Supply all renderable part/slot pairs. An explicit GLB digest, when available,
    must agree with the asset manifest. Overrides require either digest and use
    manifest-relative paths. Map semantics are the TextureInput.semantic values.
    FaceSDF and ILM remain producer-authored. PBR uses packed ORM for AO,
    roughness, and metallic. Producer maps are metadata references and override
    files are hash-checked.
    """
    asset = _object(asset, "asset")
    bindings = _object(bindings, "bindings")
    schema = _name(asset.get("schema"), "asset schema")
    if schema not in _SCHEMAS:
        raise MaterialContractError(f"unsupported asset schema {schema!r}")
    bindings_schema, kind = _SCHEMAS[schema]
    if bindings.get("schema") != bindings_schema:
        raise MaterialContractError(f"expected bindings schema {bindings_schema}")
    asset_id = _name(asset.get("case_id"), "asset case_id")

    parts = asset.get("parts")
    if not isinstance(parts, list) or not parts:
        raise MaterialContractError("asset parts must be a nonempty array")
    names = [_name(_object(part, "asset part").get("name") if kind == "prop" else part, "asset part")
             for part in parts]
    if len(set(names)) != len(names):
        raise MaterialContractError("duplicate asset part")
    by_key = {}
    for spec in slots:
        if not isinstance(spec, SlotSpec):
            raise MaterialContractError("expected SlotSpec entries")
        part = _name(spec.part, "slot part")
        slot = _name(spec.slot, f"{part} slot")
        if part not in names or (part, slot) in by_key:
            raise MaterialContractError(f"{part}/{slot}: unknown part or duplicate slot")
        by_key[part, slot] = spec
    missing = set(names) - {part for part, _ in by_key}
    if missing:
        raise MaterialContractError(f"missing slots for asset parts: {', '.join(sorted(missing))}")

    hashes = _object(asset.get("sha256", {}), "asset sha256")
    declared_digest = hashes.get("head.glb") if kind == "head" else asset.get("glb_sha256")
    if declared_digest is not None:
        declared_digest = sha256_digest(declared_digest, "asset GLB SHA-256")
    digest = declared_digest
    if glb_sha256 is not None:
        digest = sha256_digest(glb_sha256, "source GLB SHA-256")
        if declared_digest is not None and digest != declared_digest:
            raise MaterialContractError("source GLB SHA-256 conflicts with asset manifest")

    contexts = ", ".join(f"{part}/{slot}" for part, slot in sorted(by_key))
    textures = _object(bindings.get("textures"), f"{contexts} textures")
    asset_textures = _object(asset["textures"], f"{contexts} asset textures") if "textures" in asset else None
    for path in textures:
        relative_path(path, f"{contexts} textures")
    if kind == "prop":
        if (asset.get("profile") != bindings.get("profile")
                or bindings.get("material_model") != "Substrate_PBR_MetalRough"):
            raise MaterialContractError(f"{contexts}: conflicting Prop profile or PBR metadata")
        validate_orm_channels(bindings.get("orm_channels"), f"{contexts} Prop bindings orm_channels")
        if "UV0" not in _object(bindings.get("uv"), contexts):
            raise MaterialContractError(f"{contexts}: Prop bindings must declare UV0")
    elif kind == "body":
        track = bindings.get("material_track")
        if track not in ("npr_anime", "pbr_realistic") or asset.get("material_track") != track:
            raise MaterialContractError(f"{contexts}: unsupported or conflicting Body material_track")
        for name, manifest in (("asset", asset), ("bindings", bindings)):
            if "orm_channels" in manifest:
                validate_orm_channels(manifest["orm_channels"], f"{contexts} Body {name} orm_channels")
    else:
        npr = _object(bindings.get("unreal_npr"), contexts)
        if (bindings.get("materials") != "KHR_materials_unlit" or npr.get("shading_model") != "MSM_Unlit"
                or npr.get("recompute_normals") is not False
                or any(npr.get(f"{name}_srgb") is not False or npr.get(f"{name}_compression") != "TC_Masks"
                       for name in ("sdf", "ilm"))
                or ("Hair" in names and not isinstance(npr.get("hair_two_sided"), bool))):
            raise MaterialContractError(f"{contexts}: conflicting Head NPR settings")
        if _object(bindings.get("uv"), contexts).get("BakeUV") != _UV1:
            raise MaterialContractError(f"{contexts}: Head bindings must declare BakeUV as {_UV1}")
    if kind == "prop" or (kind == "body" and "normal_space" in bindings):
        if normal_space(bindings.get("normal_space"), contexts) != OPENGL:
            raise MaterialContractError(f"{contexts}: producer normal maps must use {OPENGL}")

    materials = tuple(_slot_material(kind, bindings, textures, asset_textures, hashes, spec)
                      for _, spec in sorted(by_key.items()))
    if texture_set is not None:
        overrides = _read_overrides(_object(texture_set, "texture set"), texture_set_dir, digest,
                                    materials, head=kind == "head")
        materials = tuple(replace(material, textures=tuple(
            overrides.get((material.part, material.slot, texture.semantic), texture)
            for texture in material.textures
        )) for material in materials)
    elif texture_set_dir is not None:
        raise MaterialContractError("texture_set_dir requires a texture_set")
    return MaterialInputs(asset_id, digest, materials)
