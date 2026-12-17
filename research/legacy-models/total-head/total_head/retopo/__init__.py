"""Track 2B v2 Retopology package: Stage 1B PartSegGNN, feature-loop thinning, and QuadWild/QuadriFlow remeshing."""

from .facial_cards import build_ribbon_card_from_3d_curve, generate_facial_cards_from_contours
from .facial_contours import extract_2d_facial_contours, project_2d_contours_to_3d
from .part_seg_gnn import (
    FACE_FEAT_DIM,
    NUM_HEAD_PARTS,
    PartSegGNN,
    build_face_graph,
    predict_head_parts,
)
from .template_fit import (
    build_uniform_laplacian,
    classify_skin_stiffness_zones,
    extend_bottom_neck_loops,
    fit_multipart_archetype_to_target,
    strip_floating_skin_debris,
    tps_warp_3d,
)

__all__ = [
    "FACE_FEAT_DIM",
    "NUM_HEAD_PARTS",
    "PartSegGNN",
    "build_face_graph",
    "predict_head_parts",
    "build_uniform_laplacian",
    "classify_skin_stiffness_zones",
    "extend_bottom_neck_loops",
    "fit_multipart_archetype_to_target",
    "strip_floating_skin_debris",
    "tps_warp_3d",
    "extract_2d_facial_contours",
    "project_2d_contours_to_3d",
    "build_ribbon_card_from_3d_curve",
    "generate_facial_cards_from_contours",
]
