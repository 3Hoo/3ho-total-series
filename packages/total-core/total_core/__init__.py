"""Shared canonical coordinate and socket contracts for the 3ho-total-series monorepo."""

from __future__ import annotations

CANONICAL_UP_AXIS = "+Z"
CANONICAL_FRONT_AXIS = "-Y"
CANONICAL_LEFT_AXIS = "+X"
CANONICAL_BOUNDS = (-1.0, 1.0)

NECK_SOCKET_VERTEX_COUNT = 16
ASSET_STATUSES = ("preview", "review_required", "rejected", "verified")

__all__ = [
    "ASSET_STATUSES",
    "CANONICAL_BOUNDS",
    "CANONICAL_FRONT_AXIS",
    "CANONICAL_LEFT_AXIS",
    "CANONICAL_UP_AXIS",
    "NECK_SOCKET_VERTEX_COUNT",
]
