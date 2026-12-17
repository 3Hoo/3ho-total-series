from collections.abc import Mapping
from dataclasses import dataclass, replace
import hashlib
from pathlib import Path
import re


class MaterialContractError(ValueError):
    """A producer manifest, slot contract, or texture override is inconsistent."""


@dataclass(frozen=True, slots=True)
class TextureInput:
    """A texture reference relative to its producer or override manifest directory."""

    semantic: str
    uv_set: str
    path: str
    color_space: str
    source: str
    sha256: str | None = None
    normal_space: str | None = None
    channels: tuple[tuple[str, str], ...] = ()


OPENGL = "OpenGL_+Y"
DIRECTX = "DirectX_-Y"
ORM_CHANNELS = (("R", "AO"), ("G", "Roughness"), ("B", "Metallic"))


def sha256_digest(value: object, context: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise MaterialContractError(f"{context}: expected a SHA-256 hex digest")
    return value.lower()


def color_space(value: object, semantic: str, context: str) -> str:
    label = value.lower() if isinstance(value, str) else None
    expected = "sRGB" if semantic == "base_color" else "linear"
    allowed = ("srgb",) if expected == "sRGB" else ("linear", "non-color")
    if label not in allowed:
        raise MaterialContractError(f"{context}: {semantic} requires {expected} color_space")
    return expected


def normal_space(value: object, context: str) -> str:
    label = value.lower() if isinstance(value, str) else None
    if label in ("opengl_+y", "opengl_+y_gltf",
                 "opengl_+y_gltf (flip green for ue directx -y on import)"):
        return OPENGL
    if label == "directx_-y":
        return DIRECTX
    raise MaterialContractError(f"{context}: normal_space must be {OPENGL} or {DIRECTX}")


def validate_orm_channels(value: object, context: str) -> None:
    expected = dict(ORM_CHANNELS)
    if not isinstance(value, Mapping) or value != expected:
        raise MaterialContractError(f"{context}: expected exactly {expected}")


def relative_path(value: object, context: str) -> str:
    if not isinstance(value, str) or re.search(r'[<>:"\\|?*\x00-\x1f]', value):
        raise MaterialContractError(f"{context}: expected a portable relative texture path")
    for component in value.split("/"):
        if (not component or component.endswith((".", " "))
                or re.fullmatch(r"CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]",
                                component.partition(".")[0].rstrip(" "), re.IGNORECASE)):
            raise MaterialContractError(f"{context}: invalid relative texture path {value!r}")
    return value


def override_texture(row: Mapping, original: TextureInput, root: Path,
                     hashes: dict[Path, str], context: str) -> TextureInput:
    semantic = original.semantic
    if semantic == "orm" and "channels" in row:
        validate_orm_channels(row["channels"], f"{context} channels")
    space = color_space(row.get("color_space"), semantic, context)
    normal = None
    if semantic == "normal":
        normal = normal_space(row.get("normal_space"), context)
    elif "normal_space" in row:
        raise MaterialContractError(f"{context}: normal_space only applies to normal maps")

    path = relative_path(row.get("path"), context)
    digest = sha256_digest(row.get("sha256"), f"{context} texture sha256")
    try:
        resolved = (root / path).resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise MaterialContractError(f"{context}: texture must be a file inside the manifest directory")
        if resolved not in hashes:
            with resolved.open("rb") as stream:
                hashes[resolved] = hashlib.file_digest(stream, "sha256").hexdigest()
    except (OSError, RuntimeError) as error:
        raise MaterialContractError(f"{context}: cannot read texture {path!r}") from error
    if hashes[resolved] != digest:
        raise MaterialContractError(f"{context}: SHA-256 mismatch for texture {path!r}")
    return replace(original, path=path, color_space=space, source="override", sha256=digest, normal_space=normal)
