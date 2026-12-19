"""Material map conventions and source validation."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from total_core import validate_license_gate


class MaterialContractError(ValueError):
    """Material inputs disagree with the mesh or map contract."""


OPENGL = "OpenGL_+Y"
DIRECTX = "DirectX_-Y"
ORM_CHANNELS = (("R", "AO"), ("G", "Roughness"), ("B", "Metallic"))
SEMANTICS = ("base_color", "normal", "orm", "face_sdf", "ilm", "ao", "emissive", "alpha_mask")


@dataclass(frozen=True, slots=True)
class TextureInput:
    semantic: str
    uv_set: str
    path: str
    color_space: str
    source: str
    sha256: str
    licenses: tuple[str, ...]
    normal_space: str | None = None
    channels: tuple[tuple[str, str], ...] = ()


def checked_bytes(root, ref):
    path = root / ref["path"]
    data = path.read_bytes()
    if sha256(data).hexdigest() != ref["sha256"]:
        raise MaterialContractError(f"SHA-256 mismatch: {path.name}")
    return data


def texture(semantic, ref, uv, source, licenses, data, blobs):
    if semantic not in SEMANTICS or not licenses:
        raise MaterialContractError(f"Missing license or unknown texture {semantic}")
    for license_id in licenses:
        validate_license_gate(license_id, scope="asset_source")
    digest = sha256(data).hexdigest()
    if ref.get("sha256", digest) != digest:
        raise MaterialContractError(f"{semantic} SHA-256 mismatch")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        suffix = "png"
    elif data.startswith(b"\xff\xd8\xff"):
        suffix = "jpg"
    else:
        raise MaterialContractError(f"Expected a PNG or JPEG for {semantic}")
    space = "sRGB" if semantic in ("base_color", "emissive") else "linear"
    if ref.get("color_space", space) != space:
        raise MaterialContractError(f"{semantic} requires {space}")
    normal = ref.get("normal_space", OPENGL if semantic == "normal" else None)
    if (semantic == "normal" and normal not in (OPENGL, DIRECTX)) or (semantic != "normal" and normal is not None):
        raise MaterialContractError("Invalid normal convention")
    channels = ORM_CHANNELS if semantic == "orm" else ()
    if "channels" in ref and (not channels or ref["channels"] != dict(channels)):
        raise MaterialContractError("Invalid ORM channels")
    path = f"textures/{digest}.{suffix}"
    blobs.setdefault(path, data)
    return TextureInput(semantic, uv, path, space, source, digest, tuple(sorted(set(licenses))), normal, channels)


def read_set(path: Path, model):
    import json

    if path.is_dir():
        path /= "textures.json"
    raw = path.read_bytes()
    doc = json.loads(raw)
    if doc["schema"] != "total.texture.set/1" or doc["glb_sha256"] != model.sha256:
        raise MaterialContractError("Texture set GLB mismatch")
    source_license = doc["source_license"]
    validate_license_gate(source_license, scope="asset_source")
    surfaces = {surface_key(s): s for s in model.surfaces}
    maps = {}
    for ref in doc["maps"]:
        key = ref["surface_id"]
        semantic = ref["semantic"]
        if key not in surfaces or semantic not in SEMANTICS or semantic in maps.setdefault(key, {}):
            raise MaterialContractError("Unknown or duplicate surface map")
        surface = surfaces[key]
        if (ref["material_index"] != surface.material_index or ref["scene_index"] != model.scene_index
                or ref["uv_set"] not in surface.uv_sets):
            raise MaterialContractError("Texture set material, scene or UV mismatch")
        report = json.loads(checked_bytes(path.parent, ref["report"]))
        if (report["glb_sha256"] != model.sha256 or report.get("missing", 0) != 0
                or any(report[k] != ref[k] for k in ("scene_index", "surface_id", "material_index", "uv_set"))):
            raise MaterialContractError("Stale or incomplete texture report")
        if "observations" in report:
            observations = report["observations"]
            if len(observations) != 10 or len({r["view_id"] for r in observations}) != 10:
                raise MaterialContractError("Incomplete bake observations")
            licenses = [o["source_license"] for o in observations]
        else:
            licenses = report["source_licenses"]
        if not isinstance(licenses, list) or not licenses:
            raise MaterialContractError("Missing texture provenance")
        for license_id in licenses:
            validate_license_gate(license_id, scope="asset_source")
        maps[key][semantic] = (ref, checked_bytes(path.parent, ref), [source_license, *licenses])
    return maps, source_license, sha256(raw).hexdigest()


def surface_key(surface):
    key = surface.id
    return f"{key.node}:{key.mesh}:{key.primitive}"
