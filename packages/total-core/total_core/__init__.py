"""Shared canonical coordinate, socket, geometry, port-quadloom, and LSCM UV core."""

from __future__ import annotations

from total_core.sockets import (
    ALLOWED_COMMERCIAL_LICENSES,
    ASSET_STATUSES,
    CANONICAL_BOUNDS,
    CANONICAL_FRONT_AXIS,
    CANONICAL_LEFT_AXIS,
    CANONICAL_NECK_SOCKET_16V,
    CANONICAL_SCALE_M_PER_UNIT,
    CANONICAL_UP_AXIS,
    ENGINE_STATUSES,
    NECK_SOCKET_VERTEX_COUNT,
    ScalpSocketSpec,
    SocketSpec,
    canonical_frame_dict,
    measure_socket_drift_mm,
    validate_license_gate,
)

__all__ = [
    "ALLOWED_COMMERCIAL_LICENSES",
    "ASSET_STATUSES",
    "CANONICAL_BOUNDS",
    "CANONICAL_FRONT_AXIS",
    "CANONICAL_LEFT_AXIS",
    "CANONICAL_NECK_SOCKET_16V",
    "CANONICAL_SCALE_M_PER_UNIT",
    "CANONICAL_UP_AXIS",
    "ENGINE_STATUSES",
    "NECK_SOCKET_VERTEX_COUNT",
    "ScalpSocketSpec",
    "SocketSpec",
    "canonical_frame_dict",
    "measure_socket_drift_mm",
    "validate_license_gate",
]
