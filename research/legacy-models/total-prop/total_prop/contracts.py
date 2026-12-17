"""Contracts, schemas, and bundle validation for `models/total-prop`."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import Literal

from total_core.sockets import ENGINE_STATUSES, canonical_frame_dict, validate_license_gate

SCHEMA_PROP_ASSET = "total.prop.asset/1"
SCHEMA_PROP_BINDINGS = "total.prop.bindings/1"
PROP_PROFILES = ("moving_prop", "organic_prop", "item_weapon", "static_prop")
PropProfile = Literal["moving_prop", "organic_prop", "item_weapon", "static_prop"]


@dataclass(frozen=True)
class PropBuildConfig:
    case_id: str
    profile: PropProfile
    source_path: Path
    out_dir: Path
    license_id: str
    tex_size: int = 1024
    target_quads_total: int = 2400
    lod0_tris: int = 1800
    lod1_tris: int = 600
    shell_backend: Literal["blender_voxel", "meshlib"] = "blender_voxel"
    allow_meshlib: bool = False
    allow_flux2_klein: bool = False
    expected_source_sha256: str | None = None
    sockets: dict[str, list[float]] = field(default_factory=dict)

    def validate(self) -> None:
        if self.profile not in PROP_PROFILES:
            raise ValueError(f"Unsupported prop profile {self.profile!r}; expected one of {PROP_PROFILES}")
        if not isinstance(self.license_id, str) or not self.license_id.strip():
            raise ValueError("Explicit commercial-compatible license_id is required")
        validate_license_gate(self.license_id)
        if self.shell_backend == "meshlib" and self.allow_meshlib is not True:
            raise PermissionError(
                "MeshLib shell backend requires explicit allow_meshlib=True commercial confirmation; "
                "default is process-isolated 'blender_voxel'."
            )
        if not Path(self.source_path).is_file():
            raise FileNotFoundError(f"Prop source mesh not found: {self.source_path}")
        if self.tex_size < 256 or (self.tex_size & (self.tex_size - 1)) != 0:
            raise ValueError(f"tex_size must be a power-of-two >= 256, got {self.tex_size}")


def build_prop_asset_manifest(
    *,
    case_id: str,
    profile: str,
    license_id: str,
    source_sha256: str,
    parts: list[dict],
    sockets: dict[str, dict],
    quad_fraction: float,
    total_faces: int,
    total_tris: int,
    p95_over_d: float,
    canonical_bounds: dict | None = None,
    lods: dict[str, dict] | None = None,
    collision_meshes: list[str] | None = None,
) -> dict:
    validate_license_gate(license_id)
    frame = canonical_frame_dict(scale_m_per_unit=1.0, normalized_bounds=False)
    if canonical_bounds:
        frame.update(canonical_bounds)
    manifest = {
        "schema": SCHEMA_PROP_ASSET,
        "case_id": case_id,
        "profile": profile,
        "license": license_id,
        "source_sha256": source_sha256,
        "zero_master_reuse": True,
        "canonical_frame": frame,
        "parts": parts,
        "total_faces": int(total_faces),
        "total_tris": int(total_tris),
        "quad_fraction": float(quad_fraction),
        "p95_over_d": float(p95_over_d),
        "sockets": sockets,
        "lods": lods or {},
        "collision_meshes": collision_meshes or [],
    }
    validate_prop_asset_manifest(manifest)
    return manifest


def build_prop_bindings_manifest(
    *,
    profile: str,
    bones: list[str],
    actions: list[str],
    sockets: list[str],
    textures: dict[str, str],
    collision_meshes: list[str] | None = None,
    engine_status: str = "pending",
) -> dict:
    manifest = {
        "schema": SCHEMA_PROP_BINDINGS,
        "profile": profile,
        "rig_type": "static" if profile == "static_prop" else ("rigid_pivot" if profile in ("moving_prop", "item_weapon") else "articulated_chain"),
        "root_bone": "root" if bones else None,
        "bones": bones,
        "actions": actions,
        "sockets": sockets,
        "collision_meshes": collision_meshes or [],
        "uv": {"UV0": "non-overlapping packed corner UV"},
        "textures": textures,
        "material_model": "Substrate_PBR_MetalRough",
        "orm_channels": {"R": "AO", "G": "Roughness", "B": "Metallic"},
        "normal_space": "OpenGL_+Y_glTF (flip Green for UE DirectX -Y on import)",
        "unreal_import_notes": "Keep ORM and Normal as Linear/Non-Color (sRGB=False); BaseColor as sRGB.",
        "engine_status": engine_status,
    }
    validate_prop_bindings_manifest(manifest)
    return manifest


def _is_strict_int(val: object) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def validate_prop_asset_manifest(manifest: dict) -> None:
    if manifest.get("schema") != SCHEMA_PROP_ASSET:
        raise ValueError(f"Unexpected asset schema: {manifest.get('schema')!r}")
    profile = manifest.get("profile")
    if profile not in PROP_PROFILES:
        raise ValueError(f"Invalid profile: {profile!r}")
    validate_license_gate(manifest.get("license", ""))
    if manifest.get("zero_master_reuse") is not True:
        raise ValueError("TotalProp requires literal zero_master_reuse=True")
    src_sha = manifest.get("source_sha256")
    if not isinstance(src_sha, str) or len(src_sha) != 64 or any(c not in "0123456789abcdefABCDEF" for c in src_sha):
        raise ValueError(f"Valid 64-hex source_sha256 required, got {src_sha!r}")
    cf = manifest.get("canonical_frame")
    if not isinstance(cf, dict) or cf.get("up") != "+Z" or cf.get("front") != "-Y" or cf.get("left") != "+X":
        raise ValueError(f"Invalid canonical_frame in manifest: {cf!r}")
    parts = manifest.get("parts")
    if not parts:
        raise ValueError("Prop asset must list at least one part")
    qf = float(manifest.get("quad_fraction", float("nan")))
    if not math.isfinite(qf) or qf < 0.0 or qf > 1.0:
        raise ValueError(f"quad_fraction out of [0, 1]: {qf}")
    if profile in ("moving_prop", "organic_prop", "item_weapon") and qf < 1.0:
        raise ValueError(f"Hero/deforming prop requires quad_fraction=1.0, got {qf}")
    p95_limit = 0.012 if profile == "static_prop" else 0.015
    p95 = float(manifest.get("p95_over_d", float("nan")))
    if not math.isfinite(p95) or p95 < 0.0 or p95 > p95_limit:
        raise ValueError(f"Surface accuracy gate failed: p95_over_d={p95} exceeds {p95_limit}")
    for part in parts:
        nm = part.get("nonmanifold_edges")
        deg = part.get("degenerate_faces")
        if not (_is_strict_int(nm) and _is_strict_int(deg) and nm == 0 and deg == 0):
            raise ValueError(f"Part topology defect in manifest: {part}")
        pp95 = float(part.get("p95_over_d", float("nan")))
        if not math.isfinite(pp95) or pp95 < 0.0 or pp95 > p95_limit:
            raise ValueError(f"Part surface accuracy gate failed on {part.get('name')!r}: {pp95} > {p95_limit}")
        if profile in ("moving_prop", "organic_prop", "item_weapon") and part.get("face_arity") != 4:
            raise ValueError(f"Hero/deforming part must be all-quad (arity=4), got {part}")
    if profile == "static_prop":
        lods = manifest.get("lods")
        if not isinstance(lods, dict) or "LOD0" not in lods or "LOD1" not in lods:
            raise ValueError(f"Static prop manifest must declare LOD0 and LOD1, got {lods!r}")
        for lod_name, lod_info in lods.items():
            lp95 = float(lod_info.get("p95_over_d", float("nan")))
            if not math.isfinite(lp95) or lp95 < 0.0 or lp95 > 0.012:
                raise ValueError(f"Static {lod_name} surface accuracy gate failed: {lp95} > 0.012")


def validate_prop_bindings_manifest(manifest: dict) -> None:
    if manifest.get("schema") != SCHEMA_PROP_BINDINGS:
        raise ValueError(f"Unexpected bindings schema: {manifest.get('schema')!r}")
    if manifest.get("engine_status") not in ENGINE_STATUSES:
        raise ValueError(f"Invalid engine_status: {manifest.get('engine_status')!r}")
    textures = manifest.get("textures", {})
    for req in ("BaseColor.png", "Normal.png", "ORM.png"):
        if req not in textures:
            raise ValueError(f"Missing required PBR texture binding: {req}")
    if textures["Normal.png"] != "Non-Color" or textures["ORM.png"] != "Non-Color":
        raise ValueError("Normal.png and ORM.png must be tagged Non-Color")
    if manifest.get("profile") != "static_prop":
        bones = manifest.get("bones", [])
        if not bones or bones[0] != "root":
            raise ValueError("Rigged prop must declare single weightless 'root' as bones[0]")
