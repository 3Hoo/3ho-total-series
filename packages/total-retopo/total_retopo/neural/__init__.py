"""Neural cross-field, adaptive density, hard-edge & loop-cue predictors for Stage 2 retopology."""

from total_retopo.neural.features import (
    ALLOWED_LICENSES,
    build_point_features,
    canonicalize_points,
    compute_normal_aware_curvature,
    compute_tangent_frame,
    extract_artist_targets,
    is_license_allowed,
    normal_aware_knn_indices,
    read_cross_field,
    rosy_to_tangent_dirs,
    sample_surface_biased,
    write_cross_field,
    write_density,
    write_guide_curves,
)
from total_retopo.neural.hf_dataset import (
    HFShardedRetopoDataset,
    curate_folder_to_hf_shards,
    upload_shard_to_hf,
)


def _lazy_torch_imports():
    from total_retopo.neural.model import MultiViewDINOv2Fusion, UnifiedRetopoNet

    return UnifiedRetopoNet, MultiViewDINOv2Fusion


__all__ = [
    "ALLOWED_LICENSES",
    "HFShardedRetopoDataset",
    "build_point_features",
    "canonicalize_points",
    "compute_normal_aware_curvature",
    "compute_tangent_frame",
    "curate_folder_to_hf_shards",
    "extract_artist_targets",
    "is_license_allowed",
    "normal_aware_knn_indices",
    "read_cross_field",
    "rosy_to_tangent_dirs",
    "sample_surface_biased",
    "upload_shard_to_hf",
    "write_cross_field",
    "write_density",
    "write_guide_curves",
]
