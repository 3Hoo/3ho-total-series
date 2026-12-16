"""Milestone 7: Zero-master procedural curve-strip and port-locked cross-field retopology.

Contract `SkinProceduralM7` (dict returned by `procedural_skin.build_procedural_skin_m7`):
- `v`: float64[V, 3] canonical [-1, 1]^3 vertices (+Z up, -Y front, +X anatomical left).
- `f`: int32[F, 4] 100% all-quad faces (CCW outward winding).
- `inside`: bool[F] True on hidden interior oral pocket / deep eyelid shelf quads.
- `cuff`: int32[C] sorted unique vertex indices belonging to interior cuffs.
- `neck`: int32[16] 16-vertex TotalBody neck socket ring ordered CCW from -90 deg front-center.
- `eyes`: list[dict] (len N >= 0; supports N=1, 2, 3, ...):
    - `name`: str ("eye_l", "eye_r", "eye_c", ...)
    - `side`: str ("L", "R", or "C")
    - `upper_lid`: int32[U] (U >= 9, endpoints shared with `lower_lid`)
    - `lower_lid`: int32[L] (L >= 9, `upper_lid[0] == lower_lid[0]`, `upper_lid[-1] == lower_lid[-1]`)
    - `rings`: int32[R, P] (R >= 3, P = U + L - 2 concentric outward Orbicularis rings; `rings[0]` = margin)
    - `cuff_rings`: int32[Rc, P] (Rc >= 1 inward waterline/eyelid thickness rings)
    - `eyeball_center_3d`: float64[3]
    - `eyeball_radius`: float
    - `iris_center_3d`: float64[3]
    - `iris_forward_dir_3d`: float64[3]
    - `iris_radius`: float
    - `pupil_radius`: float
    - `eye_rgba`: uint8[H, W, 4] | None
    - `lash_upper_ctrl_3d`, `lash_upper_width`: float64[4, 3] | None, float64[4] | None
    - `lash_lower_ctrl_3d`, `lash_lower_width`: float64[4, 3] | None, float64[4] | None
    - `brow_ctrl_3d`, `brow_width`: float64[4, 3] | None, float64[4] | None
- `mouths`: list[dict] (len M >= 0):
    - `name`: str ("mouth_0")
    - `upper_lip`: int32[13] (-X corner to +X corner)
    - `lower_lip`: int32[13] (-X corner to +X corner, sharing corners with `upper_lip` -> 24-port loop)
    - `rings`: int32[R, 24] (R >= 3 concentric outward Orbicularis Oris rings)
    - `cuff_rings`: int32[Rc, 24] (Rc >= 4 inward oral mucosal pocket rings)
- `seam_hint_edges`: int32[Es, 2] optional recommended UV seam edges on (v, f).
- `upper_lip`, `lower_lip`: aliases to `mouths[0]["upper_lip"]` / `mouths[0]["lower_lip"]` when M >= 1.
"""

SCHEMA_SKIN_PROCEDURAL_M7 = "total.head.skin_procedural_m7/1"


def validate_skin_procedural_m7(g: dict) -> None:
    import numpy as np

    v = np.asarray(g["v"], dtype=np.float64)
    f = np.asarray(g["f"], dtype=np.int32)
    inside = np.asarray(g["inside"], dtype=bool)
    neck = np.asarray(g["neck"], dtype=np.int32)
    if v.ndim != 2 or v.shape[1] != 3 or not np.isfinite(v).all():
        raise ValueError("Invalid vertices `v` in SkinProceduralM7")
    if f.ndim != 2 or f.shape[1] != 4 or len(f) == 0:
        raise ValueError("`f` must be a non-empty [F, 4] all-quad array")
    if f.min() < 0 or f.max() >= len(v):
        raise ValueError("Face vertex index out of bounds")
    if inside.shape != (len(f),):
        raise ValueError("`inside` mask shape mismatch")
    if neck.ndim != 1 or len(neck) < 8 or (len(neck) % 2) != 0 or len(np.unique(neck)) != len(neck):
        raise ValueError("`neck` must contain an even count >= 8 of unique socket vertex indices")
    for eye in g.get("eyes", ()):
        u = np.asarray(eye["upper_lid"], dtype=np.int32)
        l = np.asarray(eye["lower_lid"], dtype=np.int32)
        rings = np.asarray(eye["rings"], dtype=np.int32)
        if u[0] != l[0] or u[-1] != l[-1]:
            raise ValueError(f"Eye {eye.get('name')} lid corners must share endpoints")
        p = len(u) + len(l) - 2
        if rings.ndim != 2 or rings.shape[1] != p or rings.shape[0] < 2:
            raise ValueError(f"Eye {eye.get('name')} rings shape {rings.shape} != [R>=2, {p}]")
    for mouth in g.get("mouths", ()):
        u = np.asarray(mouth["upper_lip"], dtype=np.int32)
        l = np.asarray(mouth["lower_lip"], dtype=np.int32)
        rings = np.asarray(mouth["rings"], dtype=np.int32)
        if u[0] != l[0] or u[-1] != l[-1]:
            raise ValueError(f"Mouth {mouth.get('name')} corners must share endpoints")
        p = len(u) + len(l) - 2
        if rings.ndim != 2 or rings.shape[1] != p or rings.shape[0] < 2:
            raise ValueError(f"Mouth {mouth.get('name')} rings shape {rings.shape} != [R>=2, {p}]")
