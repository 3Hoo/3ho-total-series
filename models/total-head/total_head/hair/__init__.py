"""Separated 3-mode Hair slot (`auto_hairdeck`, `external_glb`, `none`) attached to TotalHead scalp socket."""

from total_head.hair.hair_slot import (
    DEFAULT_HAIRDECK_MODELS,
    DEFAULT_HAIRDECK_NODE_DIR,
    PreparedHairSlot,
    audit_hair_manifold,
    build_comfy_hairdeck_cmd,
    build_hair_slot,
    compute_scalp_socket,
    mesh_hairdeck_card_manifold,
)

__all__ = [
    "DEFAULT_HAIRDECK_MODELS",
    "DEFAULT_HAIRDECK_NODE_DIR",
    "PreparedHairSlot",
    "audit_hair_manifold",
    "build_comfy_hairdeck_cmd",
    "build_hair_slot",
    "compute_scalp_socket",
    "mesh_hairdeck_card_manifold",
]
