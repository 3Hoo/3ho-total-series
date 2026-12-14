"""Intent prediction and training package for TotalHead (total.head.intent/1)."""

from .geometry_ops import (
    MasterGeometryContext,
    compute_uv_hilbert_order,
    derive_vertex_primary_slot,
    extract_undirected_edges,
    triangulate_quad_faces_with_uv,
)
from .losses_v2 import (
    active_expression_and_contact_loss,
    calibrated_vertex_shape_loss,
    occlusion_masked_curve_projection_loss,
    uv_differential_loss,
)
from .model_v2 import (
    TotalHeadIntentNet,
    build_intent_packet_from_output,
    build_weak_perspective_camera_matrices,
    project_canonical_points_to_px,
)

__all__ = [
    "MasterGeometryContext",
    "TotalHeadIntentNet",
    "active_expression_and_contact_loss",
    "build_intent_packet_from_output",
    "build_weak_perspective_camera_matrices",
    "calibrated_vertex_shape_loss",
    "compute_uv_hilbert_order",
    "derive_vertex_primary_slot",
    "extract_undirected_edges",
    "occlusion_masked_curve_projection_loss",
    "project_canonical_points_to_px",
    "triangulate_quad_faces_with_uv",
    "uv_differential_loss",
]
