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
