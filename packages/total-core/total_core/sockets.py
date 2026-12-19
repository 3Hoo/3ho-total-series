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
MIN_RING_SOCKET_VERTICES = 8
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

PRODUCTION_CORE_LICENSES = frozenset(
    {
        "MIT",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "GPL-3.0-CLI-ISOLATED",
    }
)
PUBLIC_DOMAIN_ASSET_LICENSES = frozenset({"CC0", "CC0-1.0"})
FIRST_PARTY_SHOWCASE_LICENSES = frozenset({"ORIGINAL-COMMERCIAL"})
ASSET_SOURCE_LICENSES = (
    PRODUCTION_CORE_LICENSES
    | PUBLIC_DOMAIN_ASSET_LICENSES
    | FIRST_PARTY_SHOWCASE_LICENSES
)
EVAL_AUXILIARY_OPEN_LICENSES = frozenset({"ISC"})
COMPONENT_MODEL_LICENSES = frozenset({"SAM-License", "Meta-DINOv3-License"})
ALLOWED_COMMERCIAL_LICENSES = (
    ASSET_SOURCE_LICENSES
    | EVAL_AUXILIARY_OPEN_LICENSES
    | COMPONENT_MODEL_LICENSES
)


def _require_strict_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ValueError(f"{name} must be an integer (not bool/float/str), got {value!r}")
    return int(value)


def _validate_endpoints(owner: str, mate: str) -> None:
    if not all(isinstance(s, str) and s.strip() for s in (owner, mate)) or owner.strip() == mate.strip():
        raise ValueError("Socket owner and mate must be distinct nonempty names")


@dataclass(frozen=True)
class SocketSpec:
    name: str
    kind: Literal["ring", "point"]
    owner: str
    mate: str
    coords_xyz: np.ndarray
    vertex_indices: np.ndarray | None = None

    def to_manifest(self) -> dict:
        _validate_endpoints(self.owner, self.mate)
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
    owner: str
    mate: str

    def to_manifest(self) -> dict:
        _validate_endpoints(self.owner, self.mate)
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


def compute_canonical_normalization(vertices_m: np.ndarray) -> dict:
    pts = np.asarray(vertices_m, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] != 3 or len(pts) == 0 or not np.all(np.isfinite(pts)):
        raise ValueError(f"vertices_m must be a non-empty finite (V, 3) array, got shape={pts.shape}")
    lo = pts.min(axis=0)
    hi = pts.max(axis=0)
    center = 0.5 * (lo + hi)
    half_ext = max(float(np.max(hi - lo) * 0.5), 1.0e-6)
    return {
        "center_m": [round(float(x), 6) for x in center],
        "half_extent_m": round(half_ext, 6),
        "aabb_min_m": [round(float(x), 6) for x in lo],
        "aabb_max_m": [round(float(x), 6) for x in hi],
    }


def canonical_frame_dict(
    scale_m_per_unit: float = 1.0,
    *,
    normalized_bounds: bool = True,
    normalization: dict | None = None,
) -> dict:
    frame: dict = {
        "up": CANONICAL_UP_AXIS,
        "front": CANONICAL_FRONT_AXIS,
        "left": CANONICAL_LEFT_AXIS,
        "scale_m_per_unit": float(scale_m_per_unit),
    }
    if normalized_bounds:
        frame["bounds"] = [float(CANONICAL_BOUNDS[0]), float(CANONICAL_BOUNDS[1])]
    if normalization is not None:
        frame["delivery_space"] = "world_meters"
        frame["unit_cube_bounds"] = [float(CANONICAL_BOUNDS[0]), float(CANONICAL_BOUNDS[1])]
        frame["normalization"] = dict(normalization)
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


def validate_even_socket_ring(
    coords_xyz: np.ndarray,
    *,
    min_vertices: int = MIN_RING_SOCKET_VERTICES,
    expected_vertices: int | None = None,
) -> np.ndarray:
    min_n = _require_strict_int(min_vertices, "min_vertices")
    exp_n = _require_strict_int(expected_vertices, "expected_vertices") if expected_vertices is not None else None
    pts = np.asarray(coords_xyz, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] != 3 or not np.all(np.isfinite(pts)):
        raise ValueError(f"Socket ring must be a finite (N, 3) array, got shape={pts.shape}")
    n = int(pts.shape[0])
    if n < min_n or (n % 2) != 0:
        raise ValueError(f"Socket ring vertex count must be even >= {min_n}, got {n}")
    if exp_n is not None and n != exp_n:
        raise ValueError(f"Socket ring vertex count mismatch: expected {exp_n}, got {n}")
    return pts.copy()


def resample_canonical_socket_ring(
    ring_xyz: np.ndarray,
    vertex_count: int,
    *,
    mirror_x: bool = True,
) -> np.ndarray:
    n_target = _require_strict_int(vertex_count, "vertex_count")
    if n_target < MIN_RING_SOCKET_VERTICES or (n_target % 2) != 0:
        raise ValueError(f"Target socket ring count must be even >= {MIN_RING_SOCKET_VERTICES}, got {n_target}")
    src = np.asarray(ring_xyz, dtype=np.float64)
    if src.ndim != 2 or src.shape[1] != 3 or not np.all(np.isfinite(src)) or len(src) < 4:
        raise ValueError(f"Source socket polyline must be finite (M, 3) with M >= 4, got shape={src.shape}")
    if len(src) == n_target:
        pts = src.copy()
    else:
        closed = np.vstack([src, src[:1]])
        seg = np.linalg.norm(np.diff(closed, axis=0), axis=1)
        total = float(seg.sum())
        if total < 1.0e-12:
            raise ValueError("Degenerate zero-perimeter socket ring")
        s = np.concatenate([[0.0], np.cumsum(seg) / total])
        u = np.linspace(0.0, 1.0, n_target, endpoint=False)
        pts = np.column_stack([np.interp(u, s, closed[:, k]) for k in range(3)])
    if mirror_x:
        reflect = np.array([-1.0, 1.0, 1.0], dtype=np.float64)
        mid = n_target // 2
        pts[0, 0] = 0.0
        pts[mid, 0] = 0.0
        for i in range(1, mid):
            j = n_target - i
            avg = 0.5 * (pts[i] + pts[j] * reflect)
            pts[i] = avg
            pts[j] = avg * reflect
    return pts


def canonical_neck_socket_ring(vertex_count: int = NECK_SOCKET_VERTEX_COUNT) -> np.ndarray:
    n = _require_strict_int(vertex_count, "vertex_count")
    if n == NECK_SOCKET_VERTEX_COUNT:
        return CANONICAL_NECK_SOCKET_16V.copy()
    return resample_canonical_socket_ring(CANONICAL_NECK_SOCKET_16V, n, mirror_x=True)


def resolve_neck_socket_from_manifest(
    asset_manifest: dict, *, expected_endpoints: tuple[str, str] | None = None
) -> tuple[str, dict, np.ndarray, float]:
    sockets = asset_manifest.get("sockets")
    if not isinstance(sockets, dict) or not sockets:
        raise ValueError("asset_manifest is missing non-empty 'sockets' mapping")
    neck_keys = [
        k for k in sorted(sockets.keys()) if k == "neck" or (k.startswith("neck_") and k.endswith("v"))
    ]
    if len(neck_keys) == 0:
        raise ValueError(f"No neck socket entry found in asset_manifest sockets={sorted(sockets.keys())}")
    if len(neck_keys) > 1:
        raise ValueError(f"Ambiguous multiple neck socket entries in asset_manifest: {neck_keys}")
    key = neck_keys[0]
    if not isinstance(sockets[key], dict):
        raise ValueError(f"Neck socket {key!r} must be a mapping")
    sock = dict(sockets[key])

    expected_n: int | None = None
    if key.startswith("neck_") and key.endswith("v"):
        suffix = key[5:-1]
        if not suffix.isdigit():
            raise ValueError(f"Malformed neck socket key {key!r}")
        expected_n = int(suffix)
    if "vertex_count" in sock:
        declared_n = _require_strict_int(sock["vertex_count"], f"{key}.vertex_count")
        if expected_n is not None and declared_n != expected_n:
            raise ValueError(f"Neck socket key {key!r} conflicts with vertex_count={declared_n}")
        expected_n = declared_n
    ring_counts = asset_manifest.get("ring_counts")
    if isinstance(ring_counts, dict) and "neck" in ring_counts:
        rc_n = _require_strict_int(ring_counts["neck"], "ring_counts.neck")
        if expected_n is not None and rc_n != expected_n:
            raise ValueError(f"Neck socket count {expected_n} conflicts with ring_counts.neck={rc_n}")
        expected_n = rc_n
    if "neck_vertex_count" in asset_manifest:
        nvc = _require_strict_int(asset_manifest["neck_vertex_count"], "neck_vertex_count")
        if expected_n is not None and nvc != expected_n:
            raise ValueError(f"Neck socket count {expected_n} conflicts with neck_vertex_count={nvc}")
        expected_n = nvc

    endpoints = sock.get("owner"), sock.get("mate")
    _validate_endpoints(*endpoints)
    if expected_endpoints is not None and endpoints != expected_endpoints:
        raise ValueError(f"Neck socket {key!r} must connect {expected_endpoints!r}, got {endpoints!r}")

    reps: list[tuple[str, np.ndarray, float]] = []
    frame = asset_manifest.get("canonical_frame", {})
    if "coords_world_xyz" in sock:
        raw_w = validate_even_socket_ring(np.asarray(sock["coords_world_xyz"], dtype=np.float64), expected_vertices=expected_n)
        expected_n = len(raw_w)
        reps.append(("coords_world_xyz", raw_w, 1.0))
    if "coords_xyz" in sock:
        raw_x = validate_even_socket_ring(np.asarray(sock["coords_xyz"], dtype=np.float64), expected_vertices=expected_n)
        expected_n = len(raw_x)
        sc_x = float(frame.get("scale_m_per_unit", 1.0))
        if not np.isfinite(sc_x) or sc_x <= 0.0:
            raise ValueError(f"Neck socket {key!r} has invalid non-positive scale={sc_x!r}")
        reps.append(("coords_xyz", raw_x * sc_x, sc_x))
    if "coords_canonical_xyz" in sock:
        raw_c = validate_even_socket_ring(np.asarray(sock["coords_canonical_xyz"], dtype=np.float64), expected_vertices=expected_n)
        expected_n = len(raw_c)
        sc_c = float(
            asset_manifest.get(
                "scale_m_per_canon",
                frame.get("scale_m_per_unit", CANONICAL_SCALE_M_PER_UNIT),
            )
        )
        if not np.isfinite(sc_c) or sc_c <= 0.0:
            raise ValueError(f"Neck socket {key!r} has invalid non-positive scale={sc_c!r}")
        reps.append(("coords_canonical_xyz", raw_c * sc_c, sc_c))

    if not reps:
        raise ValueError(f"Neck socket {key!r} is missing coordinate array")

    _, world, scale = reps[0]
    for rname, rworld, _ in reps[1:]:
        if not np.allclose(world, rworld, atol=5.0e-4):
            max_diff_mm = float(np.max(np.linalg.norm(world - rworld, axis=1)) * 1000.0)
            raise ValueError(
                f"Neck socket {key!r} has conflicting coordinate arrays ({reps[0][0]} vs {rname}, max_diff={max_diff_mm:.3f}mm)"
            )

    for idx_field in ("vertex_indices", "skin_vertex_indices"):
        if idx_field in sock:
            raw_idxs = sock[idx_field]
            if not isinstance(raw_idxs, (list, tuple, np.ndarray)):
                raise ValueError(f"Neck socket {key!r} {idx_field} must be a sequence")
            idxs = [_require_strict_int(i, f"{key}.{idx_field}") for i in raw_idxs]
            if len(idxs) != len(world) or len(set(idxs)) != len(world) or any(i < 0 for i in idxs):
                raise ValueError(f"Neck socket {key!r} has inconsistent {idx_field} (len={len(idxs)} vs {len(world)})")

    return key, sock, world, scale


def validate_license_gate(
    license_id: str,
    *,
    scope: Literal["any", "asset_source", "production_core"] = "any",
) -> None:
    norm = str(license_id).strip()
    if scope == "production_core":
        allowed = PRODUCTION_CORE_LICENSES
    elif scope == "asset_source":
        allowed = ASSET_SOURCE_LICENSES
    elif scope == "any":
        allowed = ALLOWED_COMMERCIAL_LICENSES
    else:
        raise ValueError(f"Unknown license scope {scope!r}")
    if norm not in allowed:
        raise ValueError(f"License {norm!r} is not permitted under scope={scope!r} (allowed={sorted(allowed)})")
