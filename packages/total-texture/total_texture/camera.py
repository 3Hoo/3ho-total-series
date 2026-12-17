"""Orthographic transforms from canonical world meters to pixel XY and depth."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import product
from numbers import Integral

import numpy as np
from numpy.typing import ArrayLike, NDArray


def _camera_basis(toward_camera: tuple[int, int, int]) -> NDArray[np.float64]:
    forward = -np.asarray(toward_camera, dtype=np.float64)
    forward /= np.linalg.norm(forward)
    pole = toward_camera[2]
    up = np.array((0, pole, 0) if pole else (0, 0, 1), dtype=np.float64)
    return np.stack((np.cross(forward, up), -up, forward))


# Left and right name the sides of the asset in canonical coordinates.
_BASES = {
    view_id: _camera_basis(direction)
    for view_id, direction in (
        ("front", (0, -1, 0)),
        ("back", (0, 1, 0)),
        ("left", (1, 0, 0)),
        ("right", (-1, 0, 0)),
        ("top", (0, 0, 1)),
        ("bottom", (0, 0, -1)),
        ("front_left", (1, -1, 0)),
        ("front_right", (-1, -1, 0)),
        ("back_left", (1, 1, 0)),
        ("back_right", (-1, 1, 0)),
    )
}
_CONVENTIONS = {
    "schema": "total.texture.orthographic-view/1",
    "world": "blender_canonical_m",
    "pixel_origin": "top_left",
    "pixel_center": "integer",
    "depth": "camera_forward_m",
}


def _finite_array(value: ArrayLike, name: str) -> NDArray[np.float64]:
    array = np.asarray(value)
    if array.dtype.kind not in "iuf":
        raise ValueError(f"{name} must contain real numbers")
    with np.errstate(over="ignore", invalid="ignore"):
        array = array.astype(np.float64, copy=False)
    if not np.isfinite(array).all():
        raise ValueError(f"{name} must contain finite numbers")
    return array


def _positive_scalar(value: float, name: str) -> float:
    scalar = _finite_array(value, name)
    if scalar.ndim != 0 or scalar <= 0:
        raise ValueError(f"{name} must be a positive scalar")
    return float(scalar)


def _image_size(size: int) -> int:
    # Individual indices must be representable exactly in float64.
    if not isinstance(size, Integral) or not 2 <= size <= 2**53 + 1:
        raise ValueError("size must be an integer from 2 through 2**53 + 1")
    return int(size)


def _affine(
    linear: NDArray[np.float64], source: ArrayLike, target: ArrayLike
) -> NDArray[np.float64]:
    matrix = np.eye(4)
    matrix[:3, :3] = linear
    matrix[:3, 3] = np.asarray(target) - np.sum(linear * source, axis=1)
    return matrix


@dataclass(frozen=True)
class OrthographicView:
    """A square view centered on ``center``, at depth ``center_depth`` meters.

    Integer XY values are pixel centers. The homogeneous matrices multiply
    column vectors with final component 1 and use (x, y, depth) as image XYZ.
    """

    view_id: str
    size: int
    center: tuple[float, float, float]
    pixels_per_meter: float
    center_depth: float

    def __post_init__(self) -> None:
        if not isinstance(self.view_id, str) or self.view_id not in _BASES:
            raise ValueError("unknown view_id")
        center = _finite_array(self.center, "center")
        if center.shape != (3,):
            raise ValueError("center must have shape (3,)")
        object.__setattr__(self, "size", _image_size(self.size))
        object.__setattr__(self, "center", tuple(center.tolist()))
        for name in ("pixels_per_meter", "center_depth"):
            object.__setattr__(self, name, _positive_scalar(getattr(self, name), name))
        with np.errstate(over="ignore", invalid="ignore"):
            _finite_array(self.world_to_pixel_matrix, "world_to_pixel_matrix")
            _finite_array(self.pixel_to_world_matrix, "pixel_to_world_matrix")

    @property
    def pixel_center(self) -> float:
        return (self.size - 1) * 0.5

    @property
    def world_to_pixel_matrix(self) -> NDArray[np.float64]:
        scales = np.array((self.pixels_per_meter, self.pixels_per_meter, 1.0))
        image_center = (self.pixel_center, self.pixel_center, self.center_depth)
        return _affine(_BASES[self.view_id] * scales[:, None], self.center, image_center)

    @property
    def pixel_to_world_matrix(self) -> NDArray[np.float64]:
        scales = np.array((self.pixels_per_meter, self.pixels_per_meter, 1.0))
        image_center = (self.pixel_center, self.pixel_center, self.center_depth)
        return _affine(_BASES[self.view_id].T / scales, image_center, self.center)

    def world_to_pixel(
        self, points: ArrayLike
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Project world points of shape (..., 3) to unclipped XY and positive depth."""
        points = _finite_array(points, "points")
        if points.shape[-1:] != (3,):
            raise ValueError("points must have shape (..., 3)")
        with np.errstate(over="ignore", invalid="ignore"):
            local = (points - self.center) @ _BASES[self.view_id].T
            xy = local[..., :2] * self.pixels_per_meter + self.pixel_center
            depth = local[..., 2] + self.center_depth
        depth = _finite_array(depth, "depth")
        if np.any(depth <= 0):
            raise ValueError("points must be in front of the camera")
        return _finite_array(xy, "pixel coordinates"), depth

    def pixel_to_world(self, xy: ArrayLike, depth: ArrayLike) -> NDArray[np.float64]:
        """Unproject (..., 2) XY and matching (...) positive depths to world meters."""
        xy = _finite_array(xy, "xy")
        depth = _finite_array(depth, "depth")
        if xy.shape[-1:] != (2,) or depth.shape != xy.shape[:-1]:
            raise ValueError("xy and depth must have matching (..., 2) and (...) shapes")
        if np.any(depth <= 0):
            raise ValueError("depth must be positive")
        with np.errstate(over="ignore", invalid="ignore"):
            local_xy = (xy - self.pixel_center) / self.pixels_per_meter
            local_depth = (depth - self.center_depth)[..., None]
            local = np.concatenate((local_xy, local_depth), axis=-1)
            points = local @ _BASES[self.view_id] + self.center
        return _finite_array(points, "world coordinates")

    def to_dict(self) -> dict:
        """Return JSON-compatible camera parameters and both transform matrices."""
        return {
            **_CONVENTIONS,
            "view_id": self.view_id,
            "size": self.size,
            "center": list(self.center),
            "pixels_per_meter": self.pixels_per_meter,
            "center_depth": self.center_depth,
            "world_to_pixel_matrix": self.world_to_pixel_matrix.tolist(),
            "pixel_to_world_matrix": self.pixel_to_world_matrix.tolist(),
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> "OrthographicView":
        """Read a camera record and verify its conventions and matrices."""
        if not isinstance(data, Mapping) or any(
            data.get(key) != value for key, value in _CONVENTIONS.items()
        ):
            raise ValueError("unsupported orthographic view conventions")
        view = cls(
            view_id=data.get("view_id"),
            size=data.get("size"),
            center=data.get("center"),
            pixels_per_meter=data.get("pixels_per_meter"),
            center_depth=data.get("center_depth"),
        )
        for name in ("world_to_pixel_matrix", "pixel_to_world_matrix"):
            if not np.array_equal(_finite_array(data.get(name), name), getattr(view, name)):
                raise ValueError(f"{name} does not match the camera parameters")
        return view

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), allow_nan=False)

    @classmethod
    def from_json(cls, data: str) -> "OrthographicView":
        if not isinstance(data, str):
            raise ValueError("camera JSON must be a string")
        return cls.from_dict(json.loads(data))


def build_views(
    bounds_min: ArrayLike, bounds_max: ArrayLike, size: int
) -> tuple[OrthographicView, ...]:
    """Fit ten square views to a canonical meter AABB with a shared scale."""
    size = _image_size(size)
    lower = _finite_array(bounds_min, "bounds_min")
    upper = _finite_array(bounds_max, "bounds_max")
    if lower.shape != (3,) or upper.shape != (3,):
        raise ValueError("bounds must each have shape (3,)")
    with np.errstate(over="ignore", invalid="ignore"):
        extent = upper - lower
    if not np.isfinite(extent).all() or np.any(extent <= 0):
        raise ValueError("bounds must have finite, positive extents on all axes")

    center = lower + extent * 0.5
    offsets = np.array(list(product(*zip(lower - center, upper - center))))
    with np.errstate(over="ignore", invalid="ignore"):
        projected = np.stack([offsets @ basis.T for basis in _BASES.values()])
        # Leave a few ULPs at the frame edge for projection roundoff.
        pixel_radius = (size - 1) * 0.5 * (1 - 8 * np.finfo(np.float64).eps)
        pixels_per_meter = pixel_radius / np.max(np.abs(projected[..., :2]))
        center_depth = 2 * np.max(np.abs(projected[..., 2]))
    return tuple(
        OrthographicView(view_id, size, tuple(center), pixels_per_meter, center_depth)
        for view_id in _BASES
    )
