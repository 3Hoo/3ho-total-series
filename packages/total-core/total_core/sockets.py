"""Canonical coordinate frame, socket descriptors, drift metrics, and commercial license gates."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

CANONICAL_UP_AXIS = "+Z"
CANONICAL_FRONT_AXIS = "-Y"
CANONICAL_LEFT_AXIS = "+X"
CANONICAL_BOUNDS = (-1.0, 1.0)

NECK_SOCKET_VERTEX_COUNT = 16
CANONICAL_SCALE_M_PER_UNIT = 0.22 / 1.9048
CANONICAL_NECK_SOCKET_16V = np.array(
    [
        [0.0, -0.089326, -0.948492],
        [0.056946, -0.084463, -0.949137],
        [0.113430, -0.059446, -0.950730],
        [0.168387, -0.002651, -0.952380],
        [0.219924, 0.089279, -0.952098],
        [0.205949, 0.213248, -0.930079],
        [0.158210, 0.295734, -0.919609],
        [0.085640, 0.331604, -0.915295],
        [0.0, 0.338075, -0.914444],
        [-0.085640, 0.331604, -0.915295],
        [-0.158210, 0.295734, -0.919609],
        [-0.205949, 0.213248, -0.930079],
        [-0.219924, 0.089279, -0.952098],
        [-0.168387, -0.002651, -0.952380],
        [-0.113430, -0.059446, -0.950730],
        [-0.056946, -0.084463, -0.949137],
    ],
    dtype=np.float64,
)
ASSET_STATUSES = ("preview", "review_required", "rejected", "verified")
ENGINE_STATUSES = ("pending", "verified")

ALLOWED_COMMERCIAL_LICENSES = frozenset(
    {
        "CC0",
        "CC0-1.0",
        "MIT",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "GPL-3.0-CLI-ISOLATED",
        "ORIGINAL-COMMERCIAL",
        "SAM-License",
        "Meta-DINOv3-License",
    }
)


@dataclass(frozen=True)
class SocketSpec:
    name: str
    kind: Literal["ring", "point"]
    owner: str
    mate: str
    coords_xyz: np.ndarray
    vertex_indices: np.ndarray | None = None

    def to_manifest(self) -> dict:
        pts = np.asarray(self.coords_xyz, dtype=np.float64)
        out: dict = {
            "name": self.name,
            "kind": self.kind,
            "owner": self.owner,
            "mate": self.mate,
            "vertex_count": int(len(pts)) if pts.ndim == 2 else 1,
            "coords_xyz": np.round(pts, 6).tolist(),
        }
        if self.vertex_indices is not None:
            out["vertex_indices"] = [int(i) for i in np.asarray(self.vertex_indices, dtype=np.int32).ravel()]
        return out


@dataclass(frozen=True)
class ScalpSocketSpec:
    center_xyz: np.ndarray
    radii_xyz: np.ndarray
    hairline_ring_xyz: np.ndarray
    owner: str = "TotalHead.Skin"
    mate: str = "TotalHead.Hair"

    def to_manifest(self) -> dict:
        c = np.asarray(self.center_xyz, dtype=np.float64).reshape(3)
        r = np.asarray(self.radii_xyz, dtype=np.float64).reshape(3)
        ring = np.asarray(self.hairline_ring_xyz, dtype=np.float64)
        return {
            "owner": self.owner,
            "mate": self.mate,
            "center_canonical_xyz": np.round(c, 6).tolist(),
            "radii_canonical_xyz": np.round(r, 6).tolist(),
            "hairline_ring_count": int(len(ring)),
            "hairline_ring_canonical_xyz": np.round(ring, 6).tolist(),
        }


def canonical_frame_dict(scale_m_per_unit: float = 1.0, *, normalized_bounds: bool = True) -> dict:
    frame = {
        "up": CANONICAL_UP_AXIS,
        "front": CANONICAL_FRONT_AXIS,
        "left": CANONICAL_LEFT_AXIS,
        "scale_m_per_unit": float(scale_m_per_unit),
    }
    if normalized_bounds:
        frame["bounds"] = [float(CANONICAL_BOUNDS[0]), float(CANONICAL_BOUNDS[1])]
    return frame


def measure_socket_drift_mm(
    expected_xyz: np.ndarray,
    observed_xyz: np.ndarray,
    *,
    scale_m_per_unit: float = 1.0,
) -> float:
    a = np.asarray(expected_xyz, dtype=np.float64)
    b = np.asarray(observed_xyz, dtype=np.float64)
    if a.shape != b.shape:
        raise ValueError(f"Socket coordinate shape mismatch: {a.shape} vs {b.shape}")
    if a.size == 0:
        return 0.0
    diff = np.linalg.norm(a - b, axis=-1)
    return float(np.max(diff)) * float(scale_m_per_unit) * 1000.0


def validate_license_gate(license_id: str) -> None:
    norm = str(license_id).strip()
    if norm not in ALLOWED_COMMERCIAL_LICENSES:
        raise ValueError(
            f"License {norm!r} is not in ALLOWED_COMMERCIAL_LICENSES={sorted(ALLOWED_COMMERCIAL_LICENSES)}"
        )
