"""Track B: Vectorized RotSprite rotation and hierarchical modular 2D socket rig."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

import numpy as np

from total_pixel.frames import Frame, FrameSet, ProjectionSpec


def _epx_scale2x(arr: np.ndarray) -> np.ndarray:
    """Vectorized EPX / Scale2x 2x pixel-art upscaler preserving exact palette colors."""
    h, w = arr.shape[:2]
    padded = np.pad(arr, ((1, 1), (1, 1)) + ((0, 0),) * (arr.ndim - 2), mode="edge")
    p = padded[1 : h + 1, 1 : w + 1]
    a = padded[0:h, 1 : w + 1]  # up
    b = padded[1 : h + 1, 2 : w + 2]  # right
    c = padded[1 : h + 1, 0:w]  # left
    d = padded[2 : h + 2, 1 : w + 1]  # down

    if arr.ndim == 3:
        def eq(x: np.ndarray, y: np.ndarray) -> np.ndarray:
            return np.all(x == y, axis=-1)
    else:
        def eq(x: np.ndarray, y: np.ndarray) -> np.ndarray:
            return x == y

    ca = eq(c, a) & (~eq(c, d)) & (~eq(a, b))
    ab = eq(a, b) & (~eq(a, c)) & (~eq(b, d))
    dc = eq(d, c) & (~eq(d, b)) & (~eq(c, a))
    bd = eq(b, d) & (~eq(b, a)) & (~eq(d, c))

    out = np.empty((h * 2, w * 2) + arr.shape[2:], dtype=arr.dtype)
    if arr.ndim == 3:
        out[0::2, 0::2] = np.where(ca[:, :, None], a, p)
        out[0::2, 1::2] = np.where(ab[:, :, None], b, p)
        out[1::2, 0::2] = np.where(dc[:, :, None], c, p)
        out[1::2, 1::2] = np.where(bd[:, :, None], d, p)
    else:
        out[0::2, 0::2] = np.where(ca, a, p)
        out[0::2, 1::2] = np.where(ab, b, p)
        out[1::2, 0::2] = np.where(dc, c, p)
        out[1::2, 1::2] = np.where(bd, d, p)
    return out


def _rotate_nearest_same_canvas(
    arr: np.ndarray,
    angle_rad: float,
    pivot_xy: tuple[float, float],
    fill: Any,
) -> np.ndarray:
    """Inverse-mapped nearest-neighbor rotation preserving exact values."""
    h, w = arr.shape[:2]
    px, py = pivot_xy
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = xx - px
    dy = yy - py
    cos_a = math.cos(-angle_rad)
    sin_a = math.sin(-angle_rad)
    sx = np.rint(cos_a * dx - sin_a * dy + px).astype(np.int32)
    sy = np.rint(sin_a * dx + cos_a * dy + py).astype(np.int32)
    inside = (sx >= 0) & (sx < w) & (sy >= 0) & (sy < h)

    out = np.empty_like(arr)
    out[...] = fill
    if inside.any():
        out[inside] = arr[sy[inside], sx[inside]]
    return out


def rotsprite_rotate(
    rgba: np.ndarray,
    angle_deg: float,
    pivot: tuple[float, float] | None = None,
    aux_maps: dict[str, np.ndarray] | None = None,
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Rotate sprite using 4x EPX/Scale2x RotSprite with synchronized auxiliary map warping.

    Preserves hard alpha and exact input palette colors with zero interpolation blur.
    """
    arr = np.asarray(rgba, dtype=np.uint8)
    h, w = arr.shape[:2]
    pv = pivot if pivot is not None else ((w - 1) * 0.5, (h - 1) * 0.5)

    # Normalize angle close to zero -> direct copy
    norm_deg = angle_deg % 360.0
    if abs(norm_deg) < 1e-4 or abs(norm_deg - 360.0) < 1e-4:
        aux_copy = {k: v.copy() for k, v in (aux_maps or {}).items()}
        return arr.copy(), aux_copy

    rad = math.radians(angle_deg)
    # Upscale 2x twice (4x total) via EPX/Scale2x
    up = _epx_scale2x(_epx_scale2x(arr))
    up_pv = (pv[0] * 4.0 + 1.5, pv[1] * 4.0 + 1.5)
    rot_up = _rotate_nearest_same_canvas(up, rad, up_pv, (0, 0, 0, 0))
    rot_1x = rot_up[1::4, 1::4][:h, :w].copy()

    # Warp auxiliary maps strictly with identical 1x nearest-neighbor inverse mapping
    out_aux: dict[str, np.ndarray] = {}
    for k, aux in (aux_maps or {}).items():
        fill: Any = (128, 128, 255) if (aux.ndim == 3 and k == "normal_3d") else (0 if aux.ndim == 2 else (0,) * aux.shape[2])
        out_aux[k] = _rotate_nearest_same_canvas(np.asarray(aux, dtype=np.uint8), rad, pv, fill)

    return rot_1x, out_aux


@dataclass(frozen=True)
class SocketSpec:
    """Named attachment point in a part's local pixel coordinates."""

    name: str
    xy: tuple[float, float]


@dataclass
class PartSpec:
    """Reusable Lineless pixel-art part with local pivot, owner/mate sockets, and auxiliary maps."""

    name: str
    rgba: np.ndarray
    pivot: tuple[float, float]
    sockets: dict[str, tuple[float, float]] = field(default_factory=dict)
    height: np.ndarray | None = None
    part_id_value: int = 1
    part_id_map: np.ndarray | None = None
    emit: np.ndarray | None = None
    z_order: int = 0

    def aux_maps(self) -> dict[str, np.ndarray]:
        h, w = self.rgba.shape[:2]
        pid = self.part_id_map if self.part_id_map is not None else np.where(self.rgba[:, :, 3] > 0, self.part_id_value, 0).astype(np.uint8)
        maps: dict[str, np.ndarray] = {"part_id": pid}
        if self.height is not None:
            maps["height"] = self.height
        if self.emit is not None:
            maps["emit"] = self.emit
        return maps


@dataclass
class RigNode:
    """Node in a modular 2D socket tree."""

    slot: str
    part_name: str
    parent_slot: str | None = None
    parent_socket: str | None = None
    child_socket: str | None = None
    z_offset: int = 0


@dataclass
class RigPose:
    """Single-frame pose driving root translation and per-slot rotation/offset."""

    root_offset: tuple[float, float] = (0.0, 0.0)
    angles_deg: dict[str, float] = field(default_factory=dict)
    offsets: dict[str, tuple[float, float]] = field(default_factory=dict)
    flip_x: dict[str, bool] = field(default_factory=dict)
    ms: int = 100
    pivot: tuple[int, int] | None = None


def _blit_layer(
    dst_rgba: np.ndarray,
    dst_pid: np.ndarray,
    dst_height: np.ndarray,
    dst_emit: np.ndarray,
    src_rgba: np.ndarray,
    src_aux: dict[str, np.ndarray],
    x0: int,
    y0: int,
) -> None:
    dh, dw = dst_rgba.shape[:2]
    sh, sw = src_rgba.shape[:2]
    dx0 = max(0, x0)
    dy0 = max(0, y0)
    dx1 = min(dw, x0 + sw)
    dy1 = min(dh, y0 + sh)
    if dx1 <= dx0 or dy1 <= dy0:
        return
    sx0 = dx0 - x0
    sy0 = dy0 - y0
    sx1 = sx0 + (dx1 - dx0)
    sy1 = sy0 + (dy1 - dy0)

    patch = src_rgba[sy0:sy1, sx0:sx1]
    opaque = patch[:, :, 3] >= 128
    if not opaque.any():
        return

    dst_slice = dst_rgba[dy0:dy1, dx0:dx1]
    dst_slice[opaque] = patch[opaque]
    dst_slice[opaque, 3] = 255

    pid_patch = src_aux.get("part_id")
    if pid_patch is not None:
        ps = pid_patch[sy0:sy1, sx0:sx1]
        dst_pid[dy0:dy1, dx0:dx1][opaque] = ps[opaque]

    h_patch = src_aux.get("height")
    if h_patch is not None:
        hs = h_patch[sy0:sy1, sx0:sx1]
        dst_height[dy0:dy1, dx0:dx1][opaque] = hs[opaque]

    e_patch = src_aux.get("emit")
    if e_patch is not None:
        es = e_patch[sy0:sy1, sx0:sx1]
        dst_emit[dy0:dy1, dx0:dx1][opaque] = es[opaque]


def _rotate_vec(dx: float, dy: float, angle_deg: float) -> tuple[float, float]:
    rad = math.radians(angle_deg)
    c, s = math.cos(rad), math.sin(rad)
    return (c * dx - s * dy, s * dx + c * dy)


class ModularRig2D:
    """Hierarchical socket-based 2D rig supporting live part swapping and RotSprite pose baking."""

    def __init__(self, parts: dict[str, PartSpec], nodes: list[RigNode]) -> None:
        self.parts = dict(parts)
        self.nodes = {n.slot: n for n in nodes}
        self._order = [n.slot for n in nodes]
        for n in nodes:
            if n.part_name not in self.parts:
                raise KeyError(f"rig node {n.slot!r} references missing part {n.part_name!r}")
            if n.parent_slot is not None and n.parent_slot not in self.nodes:
                raise KeyError(f"rig node {n.slot!r} references missing parent slot {n.parent_slot!r}")

    def swap_part(self, slot: str, new_part: PartSpec) -> None:
        """Swap the part bound to a slot without touching rig hierarchy or animations."""
        if slot not in self.nodes:
            raise KeyError(f"unknown rig slot: {slot!r}")
        self.parts[new_part.name] = new_part
        old = self.nodes[slot]
        self.nodes[slot] = RigNode(
            slot=old.slot,
            part_name=new_part.name,
            parent_slot=old.parent_slot,
            parent_socket=old.parent_socket,
            child_socket=old.child_socket,
            z_offset=old.z_offset,
        )

    def render_frame(
        self,
        pose: RigPose,
        width: int,
        height: int,
        pivot: tuple[int, int],
    ) -> Frame:
        world_pos: dict[str, tuple[float, float]] = {}
        world_angle: dict[str, float] = {}

        def resolve(slot: str) -> tuple[tuple[float, float], float]:
            if slot in world_pos:
                return world_pos[slot], world_angle[slot]
            node = self.nodes[slot]
            part = self.parts[node.part_name]
            local_ang = float(pose.angles_deg.get(slot, 0.0))
            ox, oy = pose.offsets.get(slot, (0.0, 0.0))
            if node.parent_slot is None:
                wp = (pivot[0] + pose.root_offset[0] + ox, pivot[1] + pose.root_offset[1] + oy)
                wa = local_ang
            else:
                parent_wp, parent_wa = resolve(node.parent_slot)
                parent_part = self.parts[self.nodes[node.parent_slot].part_name]
                if node.parent_socket and node.parent_socket in parent_part.sockets:
                    psx, psy = parent_part.sockets[node.parent_socket]
                else:
                    psx, psy = parent_part.pivot
                rdx, rdy = _rotate_vec(psx - parent_part.pivot[0], psy - parent_part.pivot[1], parent_wa)
                anchor_x = parent_wp[0] + rdx + ox
                anchor_y = parent_wp[1] + rdy + oy
                wa = parent_wa + local_ang
                if node.child_socket and node.child_socket in part.sockets:
                    csx, csy = part.sockets[node.child_socket]
                    cdx, cdy = _rotate_vec(csx - part.pivot[0], csy - part.pivot[1], wa)
                    wp = (anchor_x - cdx, anchor_y - cdy)
                else:
                    wp = (anchor_x, anchor_y)
            world_pos[slot] = wp
            world_angle[slot] = wa
            return wp, wa

        for slot in self._order:
            resolve(slot)

        draw_order = sorted(
            self._order,
            key=lambda s: self.parts[self.nodes[s].part_name].z_order + self.nodes[s].z_offset,
        )

        canvas = np.zeros((height, width, 4), dtype=np.uint8)
        pid_map = np.zeros((height, width), dtype=np.uint8)
        h_map = np.zeros((height, width), dtype=np.uint8)
        e_map = np.zeros((height, width), dtype=np.uint8)

        for slot in draw_order:
            node = self.nodes[slot]
            part = self.parts[node.part_name]
            wp, wa = world_pos[slot], world_angle[slot]

            rgba = part.rgba
            aux = part.aux_maps()
            pv = part.pivot
            if pose.flip_x.get(slot, False):
                rgba = rgba[:, ::-1].copy()
                aux = {k: v[:, ::-1].copy() for k, v in aux.items()}
                pv = (rgba.shape[1] - 1 - pv[0], pv[1])

            # Pad part canvas before rotation so long weapons/capes never clip at arbitrary angles.
            if abs(wa % 360.0) > 1e-3:
                sh, sw = rgba.shape[:2]
                pad = math.ceil(math.hypot(sw, sh) * 0.65)
                rgba = np.pad(rgba, ((pad, pad), (pad, pad), (0, 0)), mode="constant", constant_values=0)
                aux = {
                    k: np.pad(v, ((pad, pad), (pad, pad)) + ((0, 0),) * (v.ndim - 2), mode="constant", constant_values=0)
                    for k, v in aux.items()
                }
                pv = (pv[0] + pad, pv[1] + pad)

            rot_rgba, rot_aux = rotsprite_rotate(rgba, wa, pivot=pv, aux_maps=aux)
            x0 = int(round(wp[0] - pv[0]))
            y0 = int(round(wp[1] - pv[1]))
            _blit_layer(canvas, pid_map, h_map, e_map, rot_rgba, rot_aux, x0, y0)

        has_height = any(self.parts[self.nodes[s].part_name].height is not None for s in draw_order)
        has_emit = any(self.parts[self.nodes[s].part_name].emit is not None for s in draw_order)
        return Frame(
            base=canvas,
            height=h_map if has_height else None,
            part_id=pid_map,
            emit=e_map if has_emit else None,
            ms=pose.ms,
            pivot=pose.pivot,
            meta={"slots": {s: self.nodes[s].part_name for s in draw_order}},
        )

    def render_frameset(
        self,
        poses: list[RigPose],
        width: int,
        height: int,
        pivot: tuple[int, int],
        tags: dict[str, tuple[int, int]] | None = None,
        projection: ProjectionSpec | None = None,
    ) -> FrameSet:
        frames = [self.render_frame(p, width, height, pivot) for p in poses]
        return FrameSet(
            frames=frames,
            width=width,
            height=height,
            pivot=pivot,
            tags=dict(tags) if tags else {},
            projection=projection,
        )
