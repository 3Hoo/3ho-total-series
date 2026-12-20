"""Landmark-driven semantic surface stroke generator for Pisciasa-style Stage 2 retopology.

Converts minimal 2D ortho `(u, v)` or 3D surface landmarks for facial masks, chest/navel
torso windows, and bent/oblique hinge joints (knees, A-pose/T-pose elbows) into clean,
cross-verified `SemanticStrokeSet` polylines projected onto arbitrary highpoly meshes.

This module uses only pure permissive libraries (`numpy`, `scipy`, `trimesh`) and contains
no GPL solver imports or personal paths.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import trimesh


def _unit(v: np.ndarray) -> np.ndarray:
    arr = np.asarray(v, dtype=float)
    n = np.linalg.norm(arr, axis=-1, keepdims=True)
    return arr / np.where(n > 1e-20, n, 1.0)


def catmull_rom(points: Sequence[Sequence[float]] | np.ndarray, closed: bool = False, per_seg: int = 8) -> np.ndarray:
    """Evaluate a smooth Catmull-Rom spline passing through `points`."""
    pts = np.asarray(points, dtype=float)
    if len(pts) < 3:
        return pts.copy()
    p = np.vstack([pts[-1], pts, pts[:2]]) if closed else np.vstack([pts[0], pts, pts[-1]])
    out = []
    for k in range(1, len(p) - 2):
        a, b, c, d = p[k - 1], p[k], p[k + 1], p[k + 2]
        for t in np.linspace(0.0, 1.0, per_seg, endpoint=False):
            out.append(
                0.5
                * (
                    2.0 * b
                    + (c - a) * t
                    + (2.0 * a - 5.0 * b + 4.0 * c - d) * t * t
                    + (3.0 * b - a - 3.0 * c + d) * (t**3)
                )
            )
    if not closed:
        out.append(pts[-1])
    return np.asarray(out, dtype=float)


def resample_polyline(points: Sequence[Sequence[float]] | np.ndarray, count: int) -> np.ndarray:
    """Resample an open polyline into `count` equal arc-length segments (`count + 1` points)."""
    pts = np.asarray(points, dtype=float)
    if len(pts) <= 1 or count < 1:
        return pts.copy()
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    arc = np.concatenate([[0.0], np.cumsum(seg)])
    if arc[-1] <= 1e-12:
        return np.repeat(pts[:1], count + 1, axis=0)
    targets = np.linspace(0.0, arc[-1], count + 1)
    return np.column_stack([np.interp(targets, arc, pts[:, k]) for k in range(pts.shape[1])])


@dataclass(frozen=True)
class OrthoViewFrame:
    """Orthographic camera frame matching 0..1 `(u, v)` image space (origin top-left)."""

    center: tuple[float, float, float]
    right: tuple[float, float, float]
    up: tuple[float, float, float]
    forward: tuple[float, float, float]
    ortho_scale: float
    depth: float = 5.0

    def ray_for_uv(self, u: float, v: float) -> tuple[np.ndarray, np.ndarray]:
        c = np.asarray(self.center, dtype=float)
        r = _unit(np.asarray(self.right, dtype=float))
        up = _unit(np.asarray(self.up, dtype=float))
        fwd = _unit(np.asarray(self.forward, dtype=float))
        origin = c + r * ((u - 0.5) * self.ortho_scale) + up * ((0.5 - v) * self.ortho_scale) - fwd * self.depth
        return origin, fwd


@dataclass
class SemanticStroke:
    """A single projected surface stroke ready for downstream Stage 2 quad patch solving."""

    name: str
    role: str  # e.g. "inner_loop", "outer_loop", "crease", "mask_border", "axial_rail", "ring_port", "bridge"
    zone: str  # "face", "torso", or joint_name ("knee_L", "elbow_L", ...)
    points: np.ndarray  # (N, 3)
    normals: np.ndarray  # (N, 3)
    closed: bool = False
    mirror_x: bool = False
    kind: str = "drawn"  # "drawn" | "copy"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "role": self.role,
            "zone": self.zone,
            "points": np.round(self.points, 6).tolist(),
            "normals": np.round(self.normals, 6).tolist(),
            "closed": self.closed,
            "mirror_x": self.mirror_x,
            "kind": self.kind,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SemanticStroke:
        return cls(
            name=str(data["name"]),
            role=str(data["role"]),
            zone=str(data["zone"]),
            points=np.asarray(data["points"], dtype=float),
            normals=np.asarray(data["normals"], dtype=float),
            closed=bool(data.get("closed", False)),
            mirror_x=bool(data.get("mirror_x", False)),
            kind=str(data.get("kind", "drawn")),
        )


@dataclass
class SemanticStrokeSet:
    """Collection of strokes for one semantic region/zone."""

    zone: str
    edge_length: float
    strokes: list[SemanticStroke] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "zone": self.zone,
            "edge_length": float(self.edge_length),
            "strokes": [s.to_dict() for s in self.strokes],
            "metadata": self.metadata,
        }

    def to_json(self, path: str | Path | None = None) -> str:
        text = json.dumps(self.to_dict(), indent=2)
        if path is not None:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return text

    @classmethod
    def from_json(cls, source: str | Path) -> SemanticStrokeSet:
        p = Path(source)
        raw = p.read_text(encoding="utf-8") if p.exists() and p.is_file() else str(source)
        data = json.loads(raw)
        return cls(
            zone=str(data["zone"]),
            edge_length=float(data["edge_length"]),
            strokes=[SemanticStroke.from_dict(item) for item in data["strokes"]],
            metadata=dict(data.get("metadata", {})),
        )


@dataclass
class FaceLandmarks:
    """Anatomical landmarks for the anatomical left (+X) half + midline of a head mesh.

    Each field is `(x, y, z)` or `(x, z)` (if length 2, `y` is resolved via front raycast).
    """

    eye_inner: tuple[float, ...]
    eye_outer: tuple[float, ...]
    eye_upper: tuple[float, ...]
    eye_lower: tuple[float, ...]
    brow_peak: tuple[float, ...]
    nose_bridge: tuple[float, ...]
    nose_tip: tuple[float, ...]
    nostril_wing: tuple[float, ...]
    mouth_center: tuple[float, ...]
    mouth_corner: tuple[float, ...]
    upper_lip: tuple[float, ...]
    lower_lip: tuple[float, ...]
    chin: tuple[float, ...]
    # Optional outer mask bounds (derived proportionally from eye/brow/chin if omitted)
    cheek_outer: tuple[float, ...] | None = None
    jaw_corner: tuple[float, ...] | None = None
    forehead_top: tuple[float, ...] | None = None


@dataclass
class TorsoLandmarks:
    """Anatomical landmarks for an anterior torso mask (`navel` + optional `breasts`)."""

    navel: tuple[float, ...]
    waist_z: float
    waist_half_width: float
    hip_half_width: float
    pelvis_bottom_z: float
    underbust_z: float
    # Optional Chest + Breast concentric loops
    sternum_top_z: float | None = None
    breast_apex: tuple[float, ...] | None = None  # (+X apex x, y, z or x, z)
    breast_radius_x: float | None = None
    breast_radius_z: float | None = None
    chest_half_width: float | None = None


@dataclass
class HingeJointLandmarks:
    """3D centerline + bending hint for any hinge joint (`knee` or oblique `elbow`)."""

    joint_name: str
    proximal: tuple[float, float, float]
    joint: tuple[float, float, float]
    distal: tuple[float, float, float]
    extensor_hint: tuple[float, float, float]  # e.g. (0, -1, 0) for knee patella; (0, +1, 0) for elbow olecranon
    cap_rx_angle: float = 0.44  # half angular span of inner extensor oval (radians)
    cloop_angle: float = 0.86  # half angular span of outer C-loop (radians)
    inner_axial_half: float = 0.14  # fraction of proximal->distal span for inner oval
    cloop_axial_half: float = 0.29  # fraction of proximal->distal span for outer C-loop
    mirror_x: bool = True


class MeshSurface:
    """Surface closest-point, smooth barycentric normal, and section query wrapper."""

    def __init__(self, mesh: trimesh.Trimesh) -> None:
        self.mesh = mesh
        _ = self.mesh.vertex_normals
        self.prox = trimesh.proximity.ProximityQuery(self.mesh)
        edges = self.mesh.edges_sorted
        uniq, cnts = np.unique(edges, axis=0, return_counts=True)
        self.open_boundary_verts = self.mesh.vertices[np.unique(uniq[cnts == 1])] if len(uniq) else np.zeros((0, 3))

    @classmethod
    def from_obj(cls, path: str | Path) -> MeshSurface:
        mesh = trimesh.load(path, force="mesh", process=False)
        return cls(mesh)

    def nearest(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        pts = np.asarray(points, dtype=float).reshape(-1, 3)
        if len(pts) == 0:
            return pts.copy(), pts.copy()
        closest, _, tri_id = self.prox.on_surface(pts)
        tris = self.mesh.faces[tri_id]
        tri_pts = self.mesh.vertices[tris]
        bary = trimesh.triangles.points_to_barycentric(tri_pts, closest)
        vnorms = self.mesh.vertex_normals[tris]
        normals = _unit((vnorms * bary[..., None]).sum(axis=1))
        return np.asarray(closest, dtype=float), np.asarray(normals, dtype=float)

    def ray_cast(self, origins: np.ndarray, directions: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        ori = np.asarray(origins, dtype=float).reshape(-1, 3)
        dirs = _unit(np.asarray(directions, dtype=float).reshape(-1, 3))
        locs, idx_ray, idx_tri = self.mesh.ray.intersects_location(ori, dirs, multiple_hits=False)
        out_pts = np.full((len(ori), 3), np.nan, dtype=float)
        out_norms = np.full((len(ori), 3), np.nan, dtype=float)
        if len(locs):
            tris = self.mesh.faces[idx_tri]
            tri_pts = self.mesh.vertices[tris]
            bary = trimesh.triangles.points_to_barycentric(tri_pts, locs)
            vnorms = self.mesh.vertex_normals[tris]
            norms = _unit((vnorms * bary[..., None]).sum(axis=1))
            out_pts[idx_ray] = locs
            out_norms[idx_ray] = norms
        return out_pts, out_norms

    def front_project_xz(self, pts_xz: np.ndarray, ray_y_start: float | None = None) -> np.ndarray:
        """Ray-project 2D `(x, z)` points straight from `-Y` onto the front mesh surface."""
        arr = np.asarray(pts_xz, dtype=float).reshape(-1, 2)
        y0 = float(self.mesh.bounds[0][1] - 1.0) if ray_y_start is None else float(ray_y_start)
        origins = np.column_stack([arr[:, 0], np.full(len(arr), y0), arr[:, 1]])
        dirs = np.broadcast_to(np.array([[0.0, 1.0, 0.0]]), origins.shape).copy()
        hits, _ = self.ray_cast(origins, dirs)
        miss = np.isnan(hits[:, 0])
        if miss.any():
            fallback, _ = self.nearest(np.column_stack([arr[miss, 0], np.full(int(miss.sum()), float(self.mesh.bounds[0][1])), arr[miss, 1]]))
            hits[miss] = fallback
        return hits

    def make_stroke(
        self,
        name: str,
        role: str,
        zone: str,
        pts_3d: np.ndarray,
        closed: bool = False,
        smooth: bool = True,
        spacing: float = 0.01,
        mirror_x: bool = False,
        per_seg: int = 8,
    ) -> list[SemanticStroke]:
        """Resample 3D points smoothly onto the surface and optionally emit an X-mirrored copy."""
        pts = np.asarray(pts_3d, dtype=float).reshape(-1, 3)
        if smooth and len(pts) >= 3:
            pts = catmull_rom(pts, closed=closed, per_seg=per_seg)
        dense_in = np.vstack([pts, pts[:1]]) if closed else pts
        total_len = float(np.linalg.norm(np.diff(dense_in, axis=0), axis=1).sum())
        n_samp = max(2, int(round(total_len / max(spacing, 1e-5))))
        dense = resample_polyline(dense_in, n_samp)
        if closed:
            dense = dense[:-1]
        on_surf, norms = self.nearest(dense)

        if mirror_x and float(np.abs(on_surf[:, 0]).max()) < spacing * 0.6:
            p0 = on_surf.copy()
            p0[:, 0] = 0.0
            p0, n0 = self.nearest(p0)
            p0[:, 0] = 0.0
            n0[:, 0] = 0.0
            return [SemanticStroke(name=name, role=role, zone=zone, points=p0, normals=_unit(n0), closed=closed, mirror_x=False, kind="drawn")]

        out = [SemanticStroke(name=name, role=role, zone=zone, points=on_surf, normals=norms, closed=closed, mirror_x=mirror_x, kind="drawn")]
        if mirror_x:
            m_pts = on_surf.copy()
            m_pts[:, 0] *= -1.0
            m_pts, m_norms = self.nearest(m_pts)
            out.append(SemanticStroke(name=f"{name}_mirror", role=role, zone=zone, points=m_pts, normals=m_norms, closed=closed, mirror_x=False, kind="copy"))
        return out

    def local_ring_slice(
        self,
        origin: np.ndarray,
        axis_tangent: np.ndarray,
        ref_u: np.ndarray,
        spacing: float,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Extract the closed cross-section ring closest to `origin` along plane normal `axis_tangent`.

        Returns `(ring_points, ring_normals, section_centroid)`. Selecting strictly the nearest
        connected loop prevents arm slices from ever grabbing the adjacent torso wall.
        """
        o = np.asarray(origin, dtype=float)
        t = _unit(np.asarray(axis_tangent, dtype=float))
        sec = self.mesh.section(plane_origin=o, plane_normal=t)
        if sec is None or not sec.discrete:
            raise RuntimeError(f"No cross-section found near {o.tolist()}")

        best_poly = None
        best_dist = math.inf
        for poly in sec.discrete:
            c = poly.mean(axis=0)
            d = float(np.linalg.norm(c - o))
            if d < best_dist:
                best_dist = d
                best_poly = poly
        assert best_poly is not None
        if np.linalg.norm(best_poly[0] - best_poly[-1]) < 1e-5:
            best_poly = best_poly[:-1]

        center = best_poly.mean(axis=0)
        u = _unit(np.asarray(ref_u, dtype=float) - np.dot(ref_u, t) * t)
        v = np.cross(t, u)
        angles = np.arctan2((best_poly - center) @ v, (best_poly - center) @ u)
        dtheta = np.diff(np.unwrap(np.append(angles, angles[0])))
        if dtheta.sum() < 0:
            best_poly = best_poly[::-1]
            angles = angles[::-1]
        start_idx = int(np.argmin(np.abs((angles + math.pi) % (2.0 * math.pi) - math.pi)))
        best_poly = np.roll(best_poly, -start_idx, axis=0)

        closed_pts = np.vstack([best_poly, best_poly[:1]])
        total_len = float(np.linalg.norm(np.diff(closed_pts, axis=0), axis=1).sum())
        dense = resample_polyline(closed_pts, max(16, int(round(total_len / max(spacing, 1e-5)))))[:-1]
        pts, norms = self.nearest(dense)
        return pts, norms, center


def project_uv_landmarks(
    surface: MeshSurface,
    uv_landmarks: dict[str, tuple[float, float]],
    frame: OrthoViewFrame,
) -> dict[str, tuple[float, float, float]]:
    """Project named 2D `(u, v)` ortho clicks onto 3D surface coordinates."""
    names = list(uv_landmarks.keys())
    origins = []
    dirs = []
    for k in names:
        u, v = uv_landmarks[k]
        o, d = frame.ray_for_uv(u, v)
        origins.append(o)
        dirs.append(d)
    hits, _ = surface.ray_cast(np.asarray(origins), np.asarray(dirs))
    out: dict[str, tuple[float, float, float]] = {}
    for idx, k in enumerate(names):
        if np.isnan(hits[idx, 0]):
            raise ValueError(f"Landmark {k!r} UV={uv_landmarks[k]} missed target mesh")
        out[k] = (float(hits[idx, 0]), float(hits[idx, 1]), float(hits[idx, 2]))
    return out


def _lm_xz(pt: Sequence[float]) -> tuple[float, float]:
    return (float(pt[0]), float(pt[2])) if len(pt) == 3 else (float(pt[0]), float(pt[1]))


def generate_face_strokes(
    surface: MeshSurface,
    landmarks: FaceLandmarks,
    edge_length: float,
) -> SemanticStrokeSet:
    """Build Pisciasa-style symmetric Face Mask strokes from minimal `FaceLandmarks`.

    Automatically derives proportional orbital rings, 4-way radial bridges, nasolabial
    smile fold, concentric lips, and neck-safe chin boundary across realistic or stylized heads.
    """
    sp = edge_length * 0.25
    strokes: list[SemanticStroke] = []

    ei_x, ei_z = _lm_xz(landmarks.eye_inner)
    eo_x, eo_z = _lm_xz(landmarks.eye_outer)
    eu_x, eu_z = _lm_xz(landmarks.eye_upper)
    el_x, el_z = _lm_xz(landmarks.eye_lower)
    bp_x, bp_z = _lm_xz(landmarks.brow_peak)
    _, nb_z = _lm_xz(landmarks.nose_bridge)
    _, nt_z = _lm_xz(landmarks.nose_tip)
    nw_x, nw_z = _lm_xz(landmarks.nostril_wing)
    _, mc_z = _lm_xz(landmarks.mouth_center)
    mo_x, mo_z = _lm_xz(landmarks.mouth_corner)
    _, ul_z = _lm_xz(landmarks.upper_lip)
    _, ll_z = _lm_xz(landmarks.lower_lip)
    _, ch_z = _lm_xz(landmarks.chin)

    # Protect against cutting too close to a pre-existing bottom neck opening on bust heads
    z_min_mesh = float(surface.mesh.bounds[0][2])
    if len(surface.open_boundary_verts) > 0:
        bottom_bnd = surface.open_boundary_verts[surface.open_boundary_verts[:, 2] < (ch_z + 0.05)]
        if len(bottom_bnd) >= 12:
            neck_z = float(np.median(bottom_bnd[:, 2]))
            safe_ch_z = neck_z + max(1.65 * edge_length, 0.06)
            if ch_z < safe_ch_z:
                ch_z = min(ll_z - 1.2 * edge_length, safe_ch_z)

    eye_cx = 0.5 * (ei_x + eo_x)
    eye_cz = 0.5 * (ei_z + eo_z)
    eye_rx = 0.5 * max(0.02, eo_x - ei_x)
    eye_rz = 0.5 * max(0.015, eu_z - el_z)

    # Proportional orbital goggle ring (clamped safely away from X=0 midline and brow peak)
    pad_x = max(edge_length * 0.75, eye_rx * 0.36)
    pad_z = max(edge_length * 0.70, eye_rz * 0.42)
    orb_in_x = max(0.28 * ei_x, min(ei_x - edge_length * 0.55, ei_x - pad_x))
    orb_in_x = max(0.035, orb_in_x)
    orb_out_x = eo_x + pad_x
    orb_top_z = min(bp_z - edge_length * 0.65, eu_z + pad_z)
    orb_bot_z = el_z - pad_z

    face_w = orb_out_x * 1.18
    if landmarks.cheek_outer is not None:
        co_x, co_z = _lm_xz(landmarks.cheek_outer)
    else:
        co_x, co_z = face_w, 0.5 * (orb_bot_z + nt_z)

    if landmarks.jaw_corner is not None:
        jw_x, jw_z = _lm_xz(landmarks.jaw_corner)
    else:
        jw_x, jw_z = co_x * 0.80, mc_z - 0.02 * (eu_z - ch_z)

    if landmarks.forehead_top is not None:
        _, fh_z = _lm_xz(landmarks.forehead_top)
    else:
        fh_z = bp_z + max(2.8 * edge_length, 0.28 * (bp_z - ch_z))

    brow_mid_z = 0.5 * (bp_z + nb_z) + 0.35 * (bp_z - nb_z)
    temple_x, temple_z = max(co_x * 0.96, orb_out_x + 0.8 * edge_length), bp_z + 0.02 * (fh_z - bp_z)
    cheek_band_z = 0.5 * (orb_bot_z + nw_z)
    cheek_band_mid_z = 0.5 * (nb_z + nt_z)

    # Nasolabial & Mouth outer ring geometry scaled from mouth width and chin space
    mouth_span_x = max(mo_x, edge_length * 1.5)
    mouth_out_x = mouth_span_x + max(edge_length * 0.65, 0.28 * mouth_span_x)
    mouth_h_up = max(0.015, ul_z - mc_z)
    mouth_h_dn = max(0.015, mc_z - ll_z)
    mouth_out_top_z = ul_z + max(edge_length * 0.45, 0.55 * mouth_h_up)
    mouth_out_bot_z = ll_z - max(edge_length * 0.45, 0.55 * mouth_h_dn)

    naso_top_z = 0.5 * (nt_z + mouth_out_top_z) + 0.35 * (nt_z - mouth_out_top_z)
    naso_top_x = max(nw_x + edge_length * 0.55, mouth_out_x * 0.56)
    naso_mid_x = max(mouth_out_x + edge_length * 0.65, min(jw_x - edge_length * 0.75, mouth_out_x * 1.28))
    naso_bot_z = max(ch_z + edge_length * 0.75, 0.45 * ch_z + 0.55 * mouth_out_bot_z)
    chin_fold_x = 0.52 * naso_mid_x

    def add_front(name: str, role: str, pts_xz: list[tuple[float, float]], closed: bool = False, mirror: bool = True, smooth: bool = True):
        pts3 = surface.front_project_xz(np.asarray(pts_xz, dtype=float))
        strokes.extend(surface.make_stroke(name, role, "face", pts3, closed=closed, smooth=smooth, spacing=sp, mirror_x=mirror))

    # 1. Centerline spine X=0
    spine_zs = sorted({fh_z, brow_mid_z, eye_cz, cheek_band_mid_z, nt_z, naso_top_z, mouth_out_top_z, ul_z, mc_z, ll_z, mouth_out_bot_z, naso_bot_z, ch_z}, reverse=True)
    add_front("face_midline", "midline", [(0.0, z) for z in spine_zs], closed=False, mirror=False, smooth=False)

    # 2. Outer Face Mask Border
    add_front(
        "face_mask_outer",
        "mask_border",
        [
            (0.0, fh_z),
            (0.42 * temple_x, fh_z * 0.98 + 0.02 * temple_z),
            (0.78 * temple_x, 0.65 * fh_z + 0.35 * temple_z),
            (temple_x, temple_z),
            (co_x, co_z),
            (0.5 * (co_x + jw_x), 0.5 * (co_z + jw_z)),
            (jw_x, jw_z),
            (0.62 * jw_x, 0.45 * jw_z + 0.55 * ch_z),
            (chin_fold_x, 0.15 * jw_z + 0.85 * ch_z),
            (0.0, ch_z),
        ],
        closed=False,
        mirror=True,
        smooth=True,
    )

    # 3. Eye Inner Loop (closed)
    add_front(
        "eye_inner",
        "inner_loop",
        [
            (ei_x, ei_z),
            (0.5 * (ei_x + eu_x), 0.3 * ei_z + 0.7 * eu_z),
            (eu_x, eu_z),
            (0.5 * (eo_x + eu_x), 0.3 * eo_z + 0.7 * eu_z),
            (eo_x, eo_z),
            (0.5 * (eo_x + el_x), 0.3 * eo_z + 0.7 * el_z),
            (el_x, el_z),
            (0.5 * (ei_x + el_x), 0.3 * ei_z + 0.7 * el_z),
        ],
        closed=True,
        mirror=True,
        smooth=True,
    )

    # 4. Eye Outer Orbital Loop (closed)
    add_front(
        "eye_outer",
        "outer_loop",
        [
            (orb_in_x, eye_cz),
            (0.55 * orb_in_x + 0.45 * eu_x, 0.3 * eye_cz + 0.7 * orb_top_z),
            (eu_x, orb_top_z),
            (0.55 * orb_out_x + 0.45 * eu_x, 0.3 * eye_cz + 0.7 * orb_top_z),
            (orb_out_x, 0.5 * (eo_z + eye_cz)),
            (0.55 * orb_out_x + 0.45 * el_x, 0.3 * eye_cz + 0.7 * orb_bot_z),
            (el_x, orb_bot_z),
            (0.55 * orb_in_x + 0.45 * el_x, 0.3 * eye_cz + 0.7 * orb_bot_z),
        ],
        closed=True,
        mirror=True,
        smooth=True,
    )

    # 5. Symmetric 4-way Eye Radial Bridges + Brow + Under-Eye Cheekbone Rib
    add_front("eye_bridge_inner", "bridge", [(0.0, eye_cz), (orb_in_x, eye_cz), (ei_x, ei_z)], closed=False, mirror=True, smooth=False)
    add_front("eye_bridge_outer", "bridge", [(eo_x, eo_z), (orb_out_x, 0.5 * (eo_z + eye_cz)), (co_x, co_z)], closed=False, mirror=True, smooth=False)
    add_front("brow_ridge", "crease", [(0.0, brow_mid_z), (0.5 * bp_x, 0.4 * brow_mid_z + 0.6 * bp_z), (eu_x, bp_z), (temple_x, temple_z)], closed=False, mirror=True, smooth=True)
    # Match vertical bridge onto brow & forehead
    fore_top_x = 0.96 * eu_x
    fore_top_z = fh_z * 0.985 + 0.015 * temple_z
    add_front("eye_bridge_top", "bridge", [(fore_top_x, fore_top_z), (eu_x, bp_z), (eu_x, orb_top_z), (eu_x, eu_z)], closed=False, mirror=True, smooth=False)
    add_front("eye_bridge_bot", "bridge", [(el_x, el_z), (el_x, orb_bot_z), (el_x, cheek_band_z)], closed=False, mirror=True, smooth=False)

    # 6. Under-Eye / Cheekbone Rib
    add_front("cheek_band", "bridge", [(0.0, cheek_band_mid_z), (naso_top_x, cheek_band_z), (el_x, cheek_band_z), (0.5 * (el_x + co_x), 0.5 * (cheek_band_z + co_z)), (co_x, co_z)], closed=False, mirror=True, smooth=True)

    # 7. Nasolabial Smile Loop + Jaw/Cheek/Chin links
    add_front(
        "nasolabial",
        "crease",
        [
            (0.0, naso_top_z),
            (naso_top_x, naso_top_z - 0.02 * (nt_z - mc_z)),
            (0.5 * (naso_top_x + naso_mid_x), 0.5 * (naso_top_z + mc_z)),
            (naso_mid_x, mc_z),
            (0.5 * (naso_mid_x + chin_fold_x), 0.45 * mc_z + 0.55 * naso_bot_z),
            (chin_fold_x, naso_bot_z),
            (0.0, naso_bot_z),
        ],
        closed=False,
        mirror=True,
        smooth=True,
    )
    add_front("naso_to_cheek", "bridge", [(naso_top_x, cheek_band_z), (naso_top_x, 0.5 * (cheek_band_z + naso_top_z)), (naso_top_x, naso_top_z - 0.02 * (nt_z - mc_z))], closed=False, mirror=True, smooth=False)
    add_front("naso_to_jaw", "bridge", [(naso_mid_x, mc_z), (0.5 * (naso_mid_x + jw_x), 0.5 * (mc_z + jw_z)), (jw_x, jw_z)], closed=False, mirror=True, smooth=False)
    add_front("naso_to_chin", "bridge", [(chin_fold_x, naso_bot_z), (chin_fold_x, 0.5 * (naso_bot_z + ch_z)), (chin_fold_x, 0.15 * jw_z + 0.85 * ch_z)], closed=False, mirror=True, smooth=False)

    # 8. Concentric Mouth Loops + Slit
    add_front("mouth_outer_up", "outer_loop", [(0.0, mouth_out_top_z), (0.52 * mouth_out_x, 0.85 * mouth_out_top_z + 0.15 * mc_z), (0.86 * mouth_out_x, 0.5 * (mouth_out_top_z + mc_z)), (mouth_out_x, mc_z)], closed=False, mirror=True, smooth=True)
    add_front("mouth_outer_dn", "outer_loop", [(mouth_out_x, mc_z), (0.85 * mouth_out_x, 0.5 * (mouth_out_bot_z + mc_z)), (0.50 * mouth_out_x, 0.85 * mouth_out_bot_z + 0.15 * mc_z), (0.0, mouth_out_bot_z)], closed=False, mirror=True, smooth=True)
    add_front("mouth_slit", "bridge", [(0.0, mc_z), (mo_x, mc_z), (mouth_out_x, mc_z), (naso_mid_x, mc_z)], closed=False, mirror=True, smooth=False)
    add_front("mouth_inner_up", "inner_loop", [(0.0, ul_z), (0.55 * mo_x, 0.78 * ul_z + 0.22 * mc_z), (mo_x, mc_z)], closed=False, mirror=True, smooth=True)
    add_front("mouth_inner_dn", "inner_loop", [(mo_x, mc_z), (0.55 * mo_x, 0.78 * ll_z + 0.22 * mc_z), (0.0, ll_z)], closed=False, mirror=True, smooth=True)

    return SemanticStrokeSet(
        zone="face",
        edge_length=edge_length,
        strokes=strokes,
        metadata={
            "chin_z_used": round(ch_z, 5),
            "z_min_mesh": round(z_min_mesh, 5),
            "eye_center_xz": [round(eye_cx, 4), round(eye_cz, 4)],
            "eye_rx_rz": [round(eye_rx, 4), round(eye_rz, 4)],
            "mouth_corner_xz": [round(mo_x, 4), round(mc_z, 4)],
        },
    )


def generate_torso_strokes(
    surface: MeshSurface,
    landmarks: TorsoLandmarks,
    edge_length: float,
) -> SemanticStrokeSet:
    """Build Pisciasa-style Abdomen/Navel (+ optional Chest/Breast concentric) Torso strokes."""
    sp = edge_length * 0.25
    strokes: list[SemanticStroke] = []

    nx, nz = _lm_xz(landmarks.navel)
    wz = float(landmarks.waist_z)
    ww = float(landmarks.waist_half_width)
    hw = float(landmarks.hip_half_width)
    pz = float(landmarks.pelvis_bottom_z)
    uz = float(landmarks.underbust_z)

    include_breasts = landmarks.breast_apex is not None and landmarks.sternum_top_z is not None
    if include_breasts:
        assert landmarks.breast_apex is not None and landmarks.sternum_top_z is not None
        bx, bz = _lm_xz(landmarks.breast_apex)
        brx = float(landmarks.breast_radius_x or max(2.2 * edge_length, 0.55 * (ww - 0.02)))
        brz = float(landmarks.breast_radius_z or max(2.0 * edge_length, 0.72 * (bz - uz)))
        st_z = float(landmarks.sternum_top_z)
        cw = float(landmarks.chest_half_width or max(ww * 1.15, bx + brx + 0.9 * edge_length))
    else:
        bx, bz, brx, brz, st_z, cw = 0.0, uz, 0.0, 0.0, uz, ww

    def add_front(name: str, role: str, pts_xz: list[tuple[float, float]], closed: bool = False, mirror: bool = True, smooth: bool = True):
        pts3 = surface.front_project_xz(np.asarray(pts_xz, dtype=float))
        strokes.extend(surface.make_stroke(name, role, "torso", pts3, closed=closed, smooth=smooth, spacing=sp, mirror_x=mirror))

    # Proportional navel & outer abdominal oval
    rn_x = max(edge_length * 1.4, 0.22 * ww)
    rn_z = max(edge_length * 1.5, 0.14 * (uz - pz))
    ra_x = max(rn_x + edge_length * 1.8, 0.58 * ww)
    ra_top_z = min(uz - edge_length * 1.5, 0.45 * uz + 0.55 * wz)
    ra_bot_z = max(pz + edge_length * 1.8, nz - 0.58 * (nz - pz))

    # 1. Centerline spine X=0
    spine_zs = [uz, ra_top_z, nz + rn_z, nz, nz - rn_z, ra_bot_z, pz]
    if include_breasts:
        spine_zs = [st_z, bz, *spine_zs]
    add_front("torso_midline", "midline", [(0.0, z) for z in sorted(set(spine_zs), reverse=True)], closed=False, mirror=False, smooth=False)

    # 2. Underbust boundary + Abdomen side frame -> Pelvis V-bottom
    ub_end_x = max(ww * 1.04, bx + brx * 0.9 if include_breasts else ww * 1.04)
    if include_breasts:
        add_front("underbust_line", "crease", [(0.0, uz), (bx, uz), (ub_end_x, uz)], closed=False, mirror=True, smooth=False)
    else:
        add_front("underbust_line", "mask_border", [(0.0, uz), (0.55 * ub_end_x, uz + 0.002), (ub_end_x, uz)], closed=False, mirror=True, smooth=True)

    add_front(
        "abdomen_outer_side",
        "mask_border",
        [
            (ub_end_x, uz),
            (ww, wz),
            (0.5 * (ww + hw), 0.5 * (wz + nz)),
            (hw, 0.55 * nz + 0.45 * pz),
            (0.58 * hw, 0.28 * nz + 0.72 * pz),
            (0.0, pz),
        ],
        closed=False,
        mirror=True,
        smooth=True,
    )

    # 3. Inner Navel Oval & Outer Abdominal Oval
    add_front("navel_inner", "inner_loop", [(0.0, nz + rn_z), (0.72 * rn_x, nz + 0.68 * rn_z), (rn_x, nz), (0.72 * rn_x, nz - 0.68 * rn_z), (0.0, nz - rn_z)], closed=False, mirror=True, smooth=True)
    add_front("abdomen_outer_oval", "outer_loop", [(0.0, ra_top_z), (0.68 * ra_x, 0.75 * ra_top_z + 0.25 * nz), (ra_x, nz), (0.72 * ra_x, 0.72 * ra_bot_z + 0.28 * nz), (0.0, ra_bot_z)], closed=False, mirror=True, smooth=True)

    # 4. Navel horizontal crease & upper/lower corner bridges
    lat_mid_x = 0.55 * ww + 0.45 * hw
    add_front("navel_horizontal", "crease", [(0.0, nz), (rn_x, nz), (ra_x, nz), (lat_mid_x, nz)], closed=False, mirror=True, smooth=False)
    abd_up_x = 0.68 * ra_x
    abd_up_z = 0.75 * ra_top_z + 0.25 * nz
    if include_breasts:
        add_front("abdomen_upper_diag", "bridge", [(abd_up_x, abd_up_z), (0.5 * (abd_up_x + bx), 0.5 * (abd_up_z + uz)), (bx, uz)], closed=False, mirror=True, smooth=False)
    else:
        add_front("abdomen_upper_diag", "bridge", [(abd_up_x, abd_up_z), (0.5 * (abd_up_x + ub_end_x), 0.5 * (abd_up_z + uz)), (ub_end_x, uz)], closed=False, mirror=True, smooth=False)
    add_front("abdomen_lower_diag", "bridge", [(0.72 * ra_x, 0.72 * ra_bot_z + 0.28 * nz), (0.5 * (0.72 * ra_x + hw), 0.5 * (0.72 * ra_bot_z + 0.28 * nz + 0.55 * nz + 0.45 * pz)), (hw, 0.55 * nz + 0.45 * pz)], closed=False, mirror=True, smooth=False)

    # 5. Optional Upper Chest & Concentric Breast Loops (with 4-way radial bridges)
    if include_breasts:
        in_rx = max(edge_length * 0.9, 0.42 * brx)
        in_rz = max(edge_length * 0.9, 0.42 * brz)
        out_rx = max(in_rx + edge_length * 1.1, brx)
        out_rz = max(in_rz + edge_length * 1.1, brz)
        b_in_x = max(0.024, bx - out_rx)
        b_out_x = min(cw - edge_length * 0.75, bx + out_rx)
        b_top_z = min(st_z - edge_length * 0.85, bz + out_rz)
        b_bot_z = max(uz + edge_length * 0.65, bz - out_rz)

        add_front(
            "chest_outer_frame",
            "mask_border",
            [
                (0.0, st_z),
                (0.55 * bx, st_z - 0.004),
                (bx, st_z - 0.008),
                (cw, st_z - 0.015),
                (0.5 * (cw + ub_end_x), 0.5 * (st_z + uz)),
                (ub_end_x, uz),
            ],
            closed=False,
            mirror=True,
            smooth=True,
        )
        add_front(
            "breast_inner",
            "inner_loop",
            [(bx - in_rx, bz), (bx, bz + in_rz), (bx + in_rx, bz), (bx, bz - in_rz)],
            closed=True,
            mirror=True,
            smooth=True,
        )
        add_front(
            "breast_outer",
            "outer_loop",
            [(b_in_x, bz), (bx, b_top_z), (b_out_x, bz), (bx, b_bot_z)],
            closed=True,
            mirror=True,
            smooth=True,
        )
        # 4-way radial bridges keeping chest completely clean (0 isolated loops!)
        add_front("breast_bridge_med", "bridge", [(0.0, bz), (b_in_x, bz), (bx - in_rx, bz)], closed=False, mirror=True, smooth=False)
        add_front("breast_bridge_lat", "bridge", [(bx + in_rx, bz), (b_out_x, bz), (0.5 * (cw + ub_end_x), bz)], closed=False, mirror=True, smooth=False)
        add_front("breast_bridge_top", "bridge", [(bx, st_z - 0.008), (bx, b_top_z), (bx, bz + in_rz)], closed=False, mirror=True, smooth=False)
        add_front("breast_bridge_bot", "bridge", [(bx, bz - in_rz), (bx, b_bot_z), (bx, uz)], closed=False, mirror=True, smooth=False)

    return SemanticStrokeSet(
        zone="torso",
        edge_length=edge_length,
        strokes=strokes,
        metadata={
            "include_breasts": include_breasts,
            "navel_xz": [round(nx, 4), round(nz, 4)],
            "underbust_z": round(uz, 4),
        },
    )


def _parallel_transport_frame(
    proximal: np.ndarray,
    joint: np.ndarray,
    distal: np.ndarray,
    extensor_hint: np.ndarray,
    n_samples: int = 33,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Compute smooth centerline `C(s)` and parallel-transported orthonormal frames `(T, U, V)`.

    `U(s)` aligns with `extensor_hint` (theta=0), `V(s) = T(s) x U(s)`.
    """
    pts = catmull_rom(np.vstack([proximal, joint, distal]), closed=False, per_seg=max(4, n_samples // 2))
    c = resample_polyline(pts, n_samples - 1)
    d = np.gradient(c, axis=0)
    t_arr = _unit(d)

    hint = _unit(np.asarray(extensor_hint, dtype=float))
    u0 = hint - np.dot(hint, t_arr[0]) * t_arr[0]
    if np.linalg.norm(u0) < 1e-6:
        fallback = np.array([0.0, 1.0, 0.0]) if abs(t_arr[0, 1]) < 0.9 else np.array([1.0, 0.0, 0.0])
        u0 = fallback - np.dot(fallback, t_arr[0]) * t_arr[0]
    u0 = _unit(u0)

    u_arr = np.zeros_like(t_arr)
    v_arr = np.zeros_like(t_arr)
    u_arr[0] = u0
    v_arr[0] = _unit(np.cross(t_arr[0], u0))
    for i in range(1, len(c)):
        axis = np.cross(t_arr[i - 1], t_arr[i])
        sin_a = float(np.linalg.norm(axis))
        if sin_a > 1e-8:
            k = axis / sin_a
            cos_a = float(np.clip(np.dot(t_arr[i - 1], t_arr[i]), -1.0, 1.0))
            u_prev = u_arr[i - 1]
            # Rodrigues rotation
            u_rot = u_prev * cos_a + np.cross(k, u_prev) * sin_a + k * np.dot(k, u_prev) * (1.0 - cos_a)
            u_arr[i] = _unit(u_rot - np.dot(u_rot, t_arr[i]) * t_arr[i])
        else:
            u_arr[i] = _unit(u_arr[i - 1] - np.dot(u_arr[i - 1], t_arr[i]) * t_arr[i])
        v_arr[i] = _unit(np.cross(t_arr[i], u_arr[i]))
    return c, t_arr, u_arr, v_arr


def generate_hinge_joint_strokes(
    surface: MeshSurface,
    landmarks: HingeJointLandmarks,
    edge_length: float,
) -> SemanticStrokeSet:
    """Build Pisciasa-style Hinge Joint (C/D-loop extensor cap + flexor crease) strokes
    along an arbitrary 3D bent/oblique limb centerline (`knee` or A-pose/T-pose `elbow`).
    """
    sp = edge_length * 0.25
    zone = landmarks.joint_name
    prox = np.asarray(landmarks.proximal, dtype=float)
    jnt = np.asarray(landmarks.joint, dtype=float)
    dist = np.asarray(landmarks.distal, dtype=float)
    hint = np.asarray(landmarks.extensor_hint, dtype=float)

    c_pts, t_arr, u_arr, v_arr = _parallel_transport_frame(prox, jnt, dist, hint, n_samples=33)

    # Refine centerline at 5 key stations using actual cross-section centroids so rays stay dead-center inside limb
    station_s = np.array([0.0, 0.25, 0.50, 0.75, 1.0])
    refined_c = []
    for s in station_s:
        idx = min(len(c_pts) - 1, max(0, int(round(s * (len(c_pts) - 1)))))
        try:
            _, _, real_c = surface.local_ring_slice(c_pts[idx], t_arr[idx], u_arr[idx], sp)
            refined_c.append(real_c)
        except RuntimeError:
            refined_c.append(c_pts[idx])
    c_refined = resample_polyline(catmull_rom(np.asarray(refined_c), closed=False, per_seg=8), 32)
    s_grid = np.linspace(0.0, 1.0, len(c_refined))

    def frame_at(s: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        sc = float(np.clip(s, 0.0, 1.0))
        c = np.array([np.interp(sc, s_grid, c_refined[:, k]) for k in range(3)])
        u = _unit(np.array([np.interp(sc, s_grid, u_arr[:, k]) for k in range(3)]))
        v = _unit(np.array([np.interp(sc, s_grid, v_arr[:, k]) for k in range(3)]))
        return c, u, v

    def cast_tube(theta: float, s: float) -> np.ndarray:
        c, u, v = frame_at(s)
        ray_dir = math.cos(theta) * u + math.sin(theta) * v
        hits, _ = surface.ray_cast(c[None], ray_dir[None])
        if not np.isnan(hits[0, 0]):
            return hits[0]
        return c + ray_dir * 0.04

    def tube_curve(thetas_s: list[tuple[float, float]], closed: bool = False, smooth: bool = True) -> np.ndarray:
        arr = np.asarray(thetas_s, dtype=float)
        if smooth and len(arr) >= 3:
            arr3 = np.column_stack([arr, np.zeros(len(arr))])
            arr = catmull_rom(arr3, closed=closed, per_seg=8)[:, :2]
        return np.asarray([cast_tube(float(th), float(s)) for th, s in arr], dtype=float)

    strokes: list[SemanticStroke] = []

    # 1. Proximal & Distal closed cross-section boundary rings (local nearest component only!)
    p0, n0, _ = surface.local_ring_slice(c_refined[0], t_arr[0], u_arr[0], sp)
    p1, n1, _ = surface.local_ring_slice(c_refined[-1], t_arr[-1], u_arr[-1], sp)
    strokes.append(SemanticStroke(f"{zone}_ring_prox", "ring_port", zone, p0, n0, closed=True))
    strokes.append(SemanticStroke(f"{zone}_ring_dist", "ring_port", zone, p1, n1, closed=True))

    # 2. Four axial quadrant rails: Extensor (0), Side+ (+pi/2), Flexor (pi), Side- (-pi/2)
    s_rail = [0.0, 0.25, 0.50, 0.75, 1.0]
    for rname, th in (("extensor", 0.0), ("side_pos", math.pi / 2), ("flexor", math.pi), ("side_neg", -math.pi / 2)):
        pts = tube_curve([(th, s) for s in s_rail], closed=False, smooth=True)
        strokes.extend(surface.make_stroke(f"{zone}_rail_{rname}", "axial_rail", zone, pts, closed=False, smooth=False, spacing=sp))

    # 3. Flexor crease band (continuous unwrapped angles pi/2 -> 3*pi/2 through pi on the flexor side!)
    flex_pts = tube_curve(
        [(math.pi / 2, 0.5), (3 * math.pi / 4, 0.5), (math.pi, 0.5), (5 * math.pi / 4, 0.5), (3 * math.pi / 2, 0.5)],
        closed=False,
        smooth=True,
    )
    strokes.extend(surface.make_stroke(f"{zone}_flexor_crease", "crease", zone, flex_pts, closed=False, smooth=False, spacing=sp))

    # 4. Extensor inner cap oval & outer C-loop
    dth_in = landmarks.cap_rx_angle
    ds_in = landmarks.inner_axial_half
    dth_out = landmarks.cloop_angle
    ds_out = landmarks.cloop_axial_half

    in_pts = tube_curve(
        [
            (0.0, 0.5 - ds_in),
            (0.72 * dth_in, 0.5 - 0.68 * ds_in),
            (dth_in, 0.5),
            (0.72 * dth_in, 0.5 + 0.68 * ds_in),
            (0.0, 0.5 + ds_in),
            (-0.72 * dth_in, 0.5 + 0.68 * ds_in),
            (-dth_in, 0.5),
            (-0.72 * dth_in, 0.5 - 0.68 * ds_in),
        ],
        closed=True,
        smooth=True,
    )
    strokes.extend(surface.make_stroke(f"{zone}_cap_inner", "inner_loop", zone, in_pts, closed=True, smooth=False, spacing=sp))

    out_pts = tube_curve(
        [
            (0.0, 0.5 - ds_out),
            (0.72 * dth_out, 0.5 - 0.68 * ds_out),
            (dth_out, 0.5),
            (0.72 * dth_out, 0.5 + 0.68 * ds_out),
            (0.0, 0.5 + ds_out),
            (-0.72 * dth_out, 0.5 + 0.68 * ds_out),
            (-dth_out, 0.5),
            (-0.72 * dth_out, 0.5 - 0.68 * ds_out),
        ],
        closed=True,
        smooth=True,
    )
    strokes.extend(surface.make_stroke(f"{zone}_cap_cloop", "outer_loop", zone, out_pts, closed=True, smooth=False, spacing=sp))

    # 5. Horizontal extensor spokes sampled smoothly in (theta, 0.5) along the curved surface
    def arc_thetas(a: float, b: float, n: int = 8) -> list[tuple[float, float]]:
        return [(float(th), 0.5) for th in np.linspace(a, b, n)]

    for sname, pairs in (
        ("spoke_pos_out", arc_thetas(math.pi / 2, dth_out, 8)),
        ("spoke_pos_in", arc_thetas(dth_out, dth_in, 6)),
        ("spoke_neg_out", arc_thetas(-math.pi / 2, -dth_out, 8)),
        ("spoke_neg_in", arc_thetas(-dth_out, -dth_in, 6)),
        ("spoke_center_pos", arc_thetas(0.0, dth_in, 6)),
        ("spoke_center_neg", arc_thetas(0.0, -dth_in, 6)),
    ):
        spts = tube_curve(pairs, closed=False, smooth=False)
        strokes.extend(surface.make_stroke(f"{zone}_{sname}", "bridge", zone, spts, closed=False, smooth=False, spacing=sp))

    return SemanticStrokeSet(
        zone=zone,
        edge_length=edge_length,
        strokes=strokes,
        metadata={
            "mirror_x": landmarks.mirror_x,
            "proximal": c_refined[0].round(5).tolist(),
            "joint": c_refined[len(c_refined) // 2].round(5).tolist(),
            "distal": c_refined[-1].round(5).tolist(),
        },
    )
