"""Canonical contracts, coordinate transforms, and standard channels for TotalHead."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

import numpy as np

# Archetype modes:
#   0 = anime_sheet (Akane CC0 quad head + separated multi-layer/curved sheet eyes)
#   1 = stylized_globe (ICT-FaceKit MIT / Blender Studio quad head + separated 3D eyeballs)
ARCHETYPES: Tuple[str, ...] = ("anime_sheet", "stylized_globe")
ARCHETYPE_TO_ID: Dict[str, int] = {name: i for i, name in enumerate(ARCHETYPES)}

# Semantic part labels per vertex/face:
PART_LABELS: Tuple[str, ...] = (
    "skin",        # 0: face + cranium + neck skin
    "eye_left",    # 1: left eyeball / left eye sheet layers
    "eye_right",   # 2: right eyeball / right eye sheet layers
    "brow_lash",   # 3: eyebrows and eyelashes
    "oral",        # 4: teeth, gums, tongue, inner mouth
    "other",       # 5: accessories/other head-attached parts
)
PART_TO_ID: Dict[str, int] = {name: i for i, name in enumerate(PART_LABELS)}

# Standard expression channels (subset shared across ICT-FaceKit, Akane, Broadside/VRM, Blender Studio):
EXPR_CHANNELS: Tuple[str, ...] = (
    "blink_l",
    "blink_r",
    "jaw_open",
    "smile_l",
    "smile_r",
    "brow_up",
    "look_left",
    "look_right",
    "look_up",
    "look_down",
)
EXPR_TO_ID: Dict[str, int] = {name: i for i, name in enumerate(EXPR_CHANNELS)}

# Ordered 3D facial boundary landmarks (subset of 68 iBUG / VRM facial contours):
#   upper_lid_l (9), lower_lid_l (9), upper_lid_r (9), lower_lid_r (9),
#   brow_l (5), brow_r (5), mouth_outer (12) => 58 canonical 3D boundary points.
NUM_LANDMARK_PTS = 58
LANDMARK_SLICES: Dict[str, slice] = {
    "upper_lid_l": slice(0, 9),
    "lower_lid_l": slice(9, 18),
    "upper_lid_r": slice(18, 27),
    "lower_lid_r": slice(27, 36),
    "brow_l": slice(36, 41),
    "brow_r": slice(41, 46),
    "mouth_outer": slice(46, 58),
}

# Standard multi-view camera angles (yaw degrees in Blender: 0 = front looking from -Y toward +Y)
CANONICAL_YAWS_DEG: Tuple[float, ...] = (0.0, -35.0, 35.0, -70.0, 70.0)


@dataclass(frozen=True)
class CanonicalBox:
    """Stores invertible normalization transform between world meters and [-1, 1]^3 canonical frame."""

    center: np.ndarray  # (3,) float32
    scale: float        # scalar half-extent

    def to_canonical(self, pts: np.ndarray) -> np.ndarray:
        return ((pts - self.center[None, :]) / np.float32(self.scale)).astype(np.float32)

    def to_world(self, pts_canon: np.ndarray) -> np.ndarray:
        return (pts_canon * np.float32(self.scale) + self.center[None, :]).astype(np.float32)


def fit_canonical_box(vertices: np.ndarray, margin: float = 1.05) -> CanonicalBox:
    """Fit a uniform-scale canonical bounding box in Blender (+Z up, -Y front, +X anatomical left)."""
    lo = vertices.min(axis=0)
    hi = vertices.max(axis=0)
    center = ((lo + hi) * 0.5).astype(np.float32)
    half_ext = float(np.max(hi - lo) * 0.5 * margin)
    return CanonicalBox(center=center, scale=max(half_ext, 1e-6))


def ict_to_blender(pts: np.ndarray) -> np.ndarray:
    """Convert ICT-FaceKit coordinates (+Y up, +Z front, +X anatomical left) to Blender (+Z up, -Y front, +X left)."""
    out = np.empty_like(pts, dtype=np.float32)
    out[..., 0] = pts[..., 0]
    out[..., 1] = -pts[..., 2]
    out[..., 2] = pts[..., 1]
    return out


def gltf_to_blender(pts: np.ndarray) -> np.ndarray:
    """Convert raw glTF/VRM coordinates (+Y up, +Z front, -X anatomical left) to Blender (+Z up, -Y front)."""
    out = np.empty_like(pts, dtype=np.float32)
    out[..., 0] = pts[..., 0]
    out[..., 1] = -pts[..., 2]
    out[..., 2] = pts[..., 1]
    return out
