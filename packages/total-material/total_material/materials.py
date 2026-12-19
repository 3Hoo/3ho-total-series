"""Resolve material declarations on immutable glTF surface identities."""

from dataclasses import dataclass
from pathlib import Path

from total_core import validate_license_gate

from ._textures import SEMANTICS, MaterialContractError, TextureInput, read_set, surface_key, texture


@dataclass(frozen=True, slots=True)
class SlotMaterial:
    part: str
    slot: str
    workflow: str
    textures: tuple[TextureInput, ...]
    surface_id: str = ""
    material_index: int | None = None
    two_sided: bool = False
    alpha_cutoff: float | None = None
    preserve_custom_normals: bool = False
    normal_strength: float = 1.0
    tint: tuple[float, float, float] = (1., 1., 1.)
    roughness_bias: float = 0.
    face_yaw: float = 0.
    base_factor: tuple[float, ...] = (1., 1., 1., 1.)
    emissive_factor: tuple[float, ...] = (0., 0., 0.)
    roughness: float = 1.
    metallic: float = 1.
    ao_strength: float = 1.
    packed_ao: bool = False

    @property
    def key(self):
        return self.part, self.slot, self.surface_id

    def light_azimuth(self, degrees: float) -> float:
        if self.workflow == "npr_face" and self.face_yaw:
            return (degrees - self.face_yaw + 180) % 360 - 180
        return float(degrees)


@dataclass(frozen=True, slots=True)
class MaterialInputs:
    asset_id: str
    glb_sha256: str | None
    slots: tuple[SlotMaterial, ...]
    scene_index: int = 0
    source_license: str = ""


def _name(value, context):
    if not isinstance(value, str) or not value.strip():
        raise MaterialContractError(f"{context}: expected a nonempty name")
    return value


def _number(value, name, maximum=1):
    if type(value) not in (int, float) or not 0 <= value <= maximum:
        raise MaterialContractError(f"Invalid {name}")
    return float(value)


def _factor(value, size):
    if not isinstance(value, (tuple, list)) or len(value) != size:
        raise MaterialContractError("Invalid material factor")
    return tuple(_number(v, "color factor") for v in value)


def _embedded(material):
    pbr = material.get("pbrMetallicRoughness", {})
    return {k: v for k, v in (
        ("base_color", pbr.get("baseColorTexture")),
        ("normal", material.get("normalTexture")),
        ("orm", pbr.get("metallicRoughnessTexture")),
        ("ao", material.get("occlusionTexture")),
        ("emissive", material.get("emissiveTexture")),
    ) if v is not None}


def _resolve(model, surface, declaration, staged, root, license_id, map_license, blobs):
    index = surface.material_index
    mat = model.materials[index] if index is not None else {}
    key = surface_key(surface)
    pbr = mat.get("pbrMetallicRoughness", {})
    if mat.get("alphaMode") == "BLEND":
        raise MaterialContractError("Translucent surfaces require a blend workflow")
    unlit = "KHR_materials_unlit" in mat.get("extensions", {})
    params = dict(workflow="npr_unlit" if unlit else "pbr", two_sided=mat.get("doubleSided", False),
                  alpha_cutoff=mat.get("alphaCutoff", .5) if mat.get("alphaMode") == "MASK" else None,
                  preserve_custom_normals=surface.normals is not None,
                  normal_strength=mat.get("normalTexture", {}).get("scale", 1.),
                  roughness=pbr.get("roughnessFactor", 1.), metallic=pbr.get("metallicFactor", 1.),
                  ao_strength=mat.get("occlusionTexture", {}).get("strength", 1.),
                  base_factor=pbr.get("baseColorFactor", [1.] * 4),
                  emissive_factor=mat.get("emissiveFactor", [0.] * 3))
    entries = {k: ("glb", ref) for k, ref in _embedded(mat).items()}
    default_uv = None
    factors = set()
    for origin, layer in declaration:
        if not isinstance(layer, dict) or layer.keys() - (params.keys() | {"textures", "uv_set"}):
            raise MaterialContractError(f"Invalid {origin} material declaration")
        if "uv_set" in layer:
            default_uv = layer["uv_set"]
            if default_uv not in surface.uv_sets:
                raise MaterialContractError(f"{key}: missing {default_uv}")
        factors.update(layer.keys() & params.keys())
        for name in layer.keys() & params.keys():
            params[name] = layer[name]
        textures = layer.get("textures", {})
        if not isinstance(textures, dict):
            raise MaterialContractError("Expected a texture dictionary")
        for semantic, value in textures.items():
            if semantic not in SEMANTICS:
                raise MaterialContractError(f"Unknown map {semantic}")
            if value is None:
                entries.pop(semantic, None)
            else:
                entries[semantic] = origin, value
                if semantic == "base_color" and "base_factor" not in factors:
                    params["base_factor"] = [1., 1., 1., params["base_factor"][3]]
                if semantic == "emissive" and "emissive_factor" not in factors:
                    params["emissive_factor"] = [1.] * 3
                if semantic == "orm":
                    if "ao" not in textures and entries.get("ao", (None,))[0] == "glb":
                        entries.pop("ao")
                    for field in ("roughness", "metallic"):
                        if field not in factors:
                            params[field] = 1.
    workflow = params["workflow"]
    if workflow not in ("pbr", "trim", "npr_body", "npr_face", "npr_unlit"):
        raise MaterialContractError("Unknown workflow")
    required = {"npr_face": {"face_sdf", "ilm"}, "npr_body": {"ilm"}}.get(workflow, set())
    if required - entries.keys():
        raise MaterialContractError(f"Missing maps for {workflow}: {sorted(required - entries.keys())}")
    for field in ("two_sided", "preserve_custom_normals"):
        if type(params[field]) is not bool:
            raise MaterialContractError(f"Invalid {field}")
    if "alpha_mask" in entries and params["alpha_cutoff"] is None:
        params["alpha_cutoff"] = .5
    if params["alpha_cutoff"] is not None:
        params["alpha_cutoff"] = _number(params["alpha_cutoff"], "alpha_cutoff")
    for field in ("roughness", "metallic", "ao_strength", "normal_strength"):
        params[field] = _number(params[field], field, 100 if field == "normal_strength" else 1)
    params["base_factor"] = _factor(params["base_factor"], 4)
    params["emissive_factor"] = _factor(params["emissive_factor"], 3)
    maps = []
    for semantic in SEMANTICS:
        if semantic not in entries:
            continue
        origin, value = entries[semantic]
        if origin == "glb":
            if value.get("extensions"):
                raise MaterialContractError("Unsupported texture transform")
            ref = {}
            uv = f"TEXCOORD_{value.get('texCoord', 0)}"
            data = model.images[model.textures[value["index"]]["source"]]
            licenses = [license_id]
        elif origin == "stage3":
            ref, data, licenses = staged[semantic]
            uv = ref["uv_set"]
        else:
            ref = value if isinstance(value, dict) else {"path": value}
            uv = ref.get("uv_set", default_uv or "TEXCOORD_0")
            licenses = [ref.get("source_license", map_license)]
            validate_license_gate(licenses[0], scope="asset_source")
            data = (root / ref["path"]).read_bytes()
        if uv not in surface.uv_sets:
            raise MaterialContractError(f"{key}: missing {uv} for {semantic}")
        maps.append(texture(semantic, ref, uv, origin, licenses, data, blobs))
    packed = "orm" in entries and entries["orm"][0] != "glb" and "ao" not in entries
    return SlotMaterial(surface.node_name or key, mat.get("name") or f"material:{index}",
                        textures=tuple(maps), surface_id=key, material_index=index, packed_ao=packed, **params)


def normalize_materials(model, *, asset_id, source_license=None, spec=None, root=Path("."), texture_set=None):
    spec = {} if spec is None else spec
    if not isinstance(spec, dict) or spec.keys() - {"defaults", "slots", "surfaces", "map_license"}:
        raise MaterialContractError("Invalid material spec")
    by_slot, by_surface = spec.get("slots", {}), spec.get("surfaces", {})
    if not isinstance(by_slot, dict) or not isinstance(by_surface, dict):
        raise MaterialContractError("Expected slot and surface dictionaries")
    slots = {model.select(slots=[name])[0].material_index: layer for name, layer in by_slot.items()}
    if by_surface.keys() - {surface_key(s) for s in model.surfaces}:
        raise MaterialContractError("Unknown surface")
    stage, digest = {}, None
    if texture_set is not None:
        stage, license_id, digest = read_set(Path(texture_set), model)
        if source_license is not None and license_id != source_license:
            raise MaterialContractError("Conflicting GLB licenses")
        source_license = license_id
    validate_license_gate(source_license, scope="asset_source")
    materials, blobs = [], {}
    for surface in model.surfaces:
        key = surface_key(surface)
        maps = stage.get(key, {})
        layers = [("defaults", spec.get("defaults", {})), ("slot", slots.get(surface.material_index, {})),
                  ("stage3", {"textures": maps}), ("surface", by_surface.get(key, {}))]
        materials.append(_resolve(model, surface, layers, maps, root, source_license, spec.get("map_license"), blobs))
    return MaterialInputs(asset_id, model.sha256, tuple(materials), model.scene_index, source_license), blobs, digest
