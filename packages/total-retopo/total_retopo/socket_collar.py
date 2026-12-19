"""Open-boundary socket loop extractor and pure-quad collar adapter (M -> N even vertices)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from total_core.sockets import MIN_RING_SOCKET_VERTICES, NECK_SOCKET_VERTEX_COUNT, validate_even_socket_ring
from total_retopo._blender import run_blender_script

_COLLAR_BMESH_LIB = '''
import json
from pathlib import Path
import bmesh
import bpy
from mathutils import Vector

def load_obj_bm(path: Path) -> bmesh.types.BMesh:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=str(path), forward_axis="Y", up_axis="Z")
    bm = bmesh.new()
    for o in bpy.data.objects:
        if o.type == "MESH":
            bm.from_mesh(o.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    return bm

def save_bm_obj(bm: bmesh.types.BMesh, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    mesh = bpy.data.meshes.new("CollarMesh")
    bm.to_mesh(mesh)
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    obj = bpy.data.objects.new("CollarMesh", mesh)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.wm.obj_export(
        filepath=str(out_path),
        export_selected_objects=True,
        export_triangulated_mesh=False,
        export_materials=False,
        export_uv=False,
        export_normals=False,
        forward_axis="Y",
        up_axis="Z",
    )

def find_boundary_loops(bm: bmesh.types.BMesh) -> list[list[bmesh.types.BMVert]]:
    boundary_edges = [e for e in bm.edges if e.is_boundary]
    adj: dict[int, list[bmesh.types.BMVert]] = {}
    vmap: dict[int, bmesh.types.BMVert] = {}
    for e in boundary_edges:
        v0, v1 = e.verts[0], e.verts[1]
        adj.setdefault(v0.index, []).append(v1)
        adj.setdefault(v1.index, []).append(v0)
        vmap[v0.index] = v0
        vmap[v1.index] = v1

    visited_edges: set[tuple[int, int]] = set()
    loops: list[list[bmesh.types.BMVert]] = []
    for v_idx in list(adj.keys()):
        for nb in adj[v_idx]:
            ek = (min(v_idx, nb.index), max(v_idx, nb.index))
            if ek in visited_edges:
                continue
            loop = [vmap[v_idx]]
            curr = nb
            visited_edges.add(ek)
            closed = False
            while True:
                if curr.index == loop[0].index:
                    closed = True
                    break
                loop.append(curr)
                nxt_cands = [
                    w for w in adj.get(curr.index, [])
                    if (min(curr.index, w.index), max(curr.index, w.index)) not in visited_edges
                ]
                if not nxt_cands:
                    break
                nxt = nxt_cands[0]
                visited_edges.add((min(curr.index, nxt.index), max(curr.index, nxt.index)))
                curr = nxt
            if closed and len(loop) >= 4:
                loops.append(loop)
    return loops

def order_loop_ccw_from_front(verts: list[bmesh.types.BMVert]) -> list[bmesh.types.BMVert]:
    pts = [v.co.copy() for v in verts]
    center = sum(pts, Vector((0.0, 0.0, 0.0))) / len(pts)
    area2 = 0.0
    for i in range(len(pts)):
        p = pts[i] - center
        q = pts[(i + 1) % len(pts)] - center
        area2 += p.x * q.y - q.x * p.y
    ordered = list(verts)
    if area2 < 0:
        ordered.reverse()
    best_i = min(
        range(len(ordered)),
        key=lambda i: (abs(ordered[i].co.x - center.x) + max(0.0, ordered[i].co.y - center.y), ordered[i].co.y),
    )
    return ordered[best_i:] + ordered[:best_i]

def pick_socket_loop(bm: bmesh.types.BMesh, end: str) -> list[bmesh.types.BMVert]:
    cands = [lp for lp in find_boundary_loops(bm) if len(lp) >= 8]
    if not cands:
        raise RuntimeError("No closed boundary loop >= 8 vertices found")
    mean_z = lambda lp: sum(v.co.z for v in lp) / len(lp)
    chosen = min(cands, key=mean_z) if end == "min_z" else max(cands, key=mean_z)
    return order_loop_ccw_from_front(chosen)

def resample_closed_loop_n(loop: list[bmesh.types.BMVert], n: int, enforce_x_sym: bool = True) -> list[list[float]]:
    pts = [v.co.copy() for v in loop]
    m = len(pts)
    cum = [0.0]
    for i in range(m):
        cum.append(cum[-1] + (pts[(i + 1) % m] - pts[i]).length)
    total = cum[-1]

    def eval_at(s: float) -> Vector:
        s = s % total
        for i in range(m):
            if cum[i] <= s <= cum[i + 1]:
                seg = cum[i + 1] - cum[i]
                t = (s - cum[i]) / seg if seg > 1e-12 else 0.0
                return pts[i].lerp(pts[(i + 1) % m], t)
        return pts[0].copy()

    out = [eval_at(total * k / n) for k in range(n)]
    if enforce_x_sym and n % 2 == 0:
        out[0].x = 0.0
        out[n // 2].x = 0.0
        for k in range(1, n // 2):
            a, b = out[k], out[n - k]
            ax = 0.5 * (abs(a.x) + abs(b.x))
            ay = 0.5 * (a.y + b.y)
            az = 0.5 * (a.z + b.z)
            out[k] = Vector((ax, ay, az))
            out[n - k] = Vector((-ax, ay, az))
    return [[round(float(p.x), 6), round(float(p.y), 6), round(float(p.z), 6)] for p in out]

def mesh_stats(bm: bmesh.types.BMesh) -> dict:
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    n_f = len(bm.faces)
    n_q = sum(1 for f in bm.faces if len(f.verts) == 4)
    n_t = sum(1 for f in bm.faces if len(f.verts) == 3)
    n_ng = sum(1 for f in bm.faces if len(f.verts) > 4)
    bnd = sum(1 for e in bm.edges if e.is_boundary)
    nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
    loops = find_boundary_loops(bm)
    return {
        "verts": len(bm.verts),
        "faces": n_f,
        "quads": n_q,
        "tris": n_t,
        "ngons": n_ng,
        "quad_pct": round(100.0 * n_q / n_f, 2) if n_f else 0.0,
        "boundary_edges": bnd,
        "non_manifold_edges": nm,
        "boundary_loop_lengths": [len(lp) for lp in loops],
    }

def _choose_symmetric_slots(n: int, k: int) -> list[int]:
    selected: set[int] = set()
    pairs_needed = k // 2
    half_slots = list(range(1, n // 2))
    if pairs_needed > 0 and half_slots:
        for idx in range(pairs_needed):
            pos = int(round((idx + 0.5) * len(half_slots) / pairs_needed - 0.5))
            pos = max(0, min(len(half_slots) - 1, pos))
            best = min(half_slots, key=lambda s: (s in selected, abs(s - half_slots[pos])))
            selected.add(best)
            selected.add(n - best)
    while len(selected) < k:
        if 0 not in selected:
            selected.add(0)
        elif (n // 2) not in selected:
            selected.add(n // 2)
        else:
            for s in half_slots:
                if s not in selected:
                    selected.add(s)
                    if len(selected) < k:
                        selected.add(n - s)
                    break
    return sorted(selected)

def _relax_loop_inward(loop: list[bmesh.types.BMVert], frac: float = 0.45, smooth_next_ring: bool = False) -> None:
    loop_set = set(loop)
    ring1_verts: set[bmesh.types.BMVert] = set()
    offsets: list[Vector] = []
    for v in loop:
        nbs = [e.other_vert(v) for e in v.link_edges if e.other_vert(v) not in loop_set]
        ring1_verts.update(nbs)
        if nbs:
            avg_nb = sum((nb.co for nb in nbs), Vector((0.0, 0.0, 0.0))) / len(nbs)
            offsets.append((avg_nb - v.co) * frac)
        else:
            offsets.append(Vector((0.0, 0.0, 0.0)))
    for v, off in zip(loop, offsets):
        v.co += off
    if smooth_next_ring and ring1_verts:
        # Gentle 1-ring relaxation inward to eliminate steep compression folds when M > 2*N
        next_offsets: dict[bmesh.types.BMVert, Vector] = {}
        for v in ring1_verts:
            if v.is_boundary:
                continue
            nbs = [e.other_vert(v) for e in v.link_edges if e.other_vert(v) not in loop_set]
            if nbs:
                avg_nb = sum((nb.co for nb in nbs), Vector((0.0, 0.0, 0.0))) / len(nbs)
                next_offsets[v] = (avg_nb - v.co) * 0.30
        for v, off in next_offsets.items():
            v.co += off

def _add_collar_layer(bm: bmesh.types.BMesh, top_loop: list[bmesh.types.BMVert], target_pts: list[Vector], smooth_next_ring: bool = False) -> list[bmesh.types.BMVert]:
    m = len(top_loop)
    n = len(target_pts)
    best_loop = top_loop
    best_sc = 1e18
    for rev in (False, True):
        base = list(reversed(top_loop)) if rev else list(top_loop)
        for shift in range(m):
            cand = base[shift:] + base[:shift]
            sc = (cand[0].co - target_pts[0]).length + (cand[max(1, len(cand) // 4)].co - target_pts[n // 4]).length
            if sc < best_sc:
                best_sc = sc
                best_loop = cand
    top_loop = best_loop

    if (m - n) % 2 != 0:
        idx_back = m // 2
        t_a, t_b = top_loop[idx_back], top_loop[(idx_back + 1) % m]
        bmesh.ops.pointmerge(bm, verts=[t_a, t_b], merge_co=0.5 * (t_a.co + t_b.co))
        top_loop = [v for v in top_loop if v.is_valid]
        m = len(top_loop)

    _relax_loop_inward(top_loop, frac=0.45, smooth_next_ring=smooth_next_ring)
    bot_loop = [bm.verts.new(p.copy()) for p in target_pts]

    if m == n:
        for i in range(n):
            bm.faces.new((top_loop[i], top_loop[(i + 1) % n], bot_loop[(i + 1) % n], bot_loop[i]))
        return bot_loop

    if m > n:
        k = (m - n) // 2
        if k > n:
            raise RuntimeError(f"M={m} too large for single-layer collar to N={n}")
        reduce_slots = set(_choose_symmetric_slots(n, k))
        t_idx = 0
        for s in range(n):
            b0, b1 = bot_loop[s], bot_loop[(s + 1) % n]
            if s in reduce_slots:
                t0 = top_loop[t_idx % m]
                t1 = top_loop[(t_idx + 1) % m]
                t2 = top_loop[(t_idx + 2) % m]
                t3 = top_loop[(t_idx + 3) % m]
                t_idx += 3
                mid_b = 0.5 * (b0.co + b1.co)
                mv = bm.verts.new(0.55 * t2.co + 0.45 * mid_b)
                if abs(t2.co.x) < 1e-3 and abs(mid_b.x) < 1e-3:
                    mv.co.x = 0.0
                bm.faces.new((t0, t1, mv, b0))
                bm.faces.new((t1, t2, t3, mv))
                bm.faces.new((mv, t3, b1, b0))
            else:
                t0 = top_loop[t_idx % m]
                t1 = top_loop[(t_idx + 1) % m]
                t_idx += 1
                bm.faces.new((t0, t1, b1, b0))
        return bot_loop

    k = (n - m) // 2
    if k > m:
        raise RuntimeError(f"M={m} too small for single-layer expansion to N={n}")
    expand_slots = set(_choose_symmetric_slots(m, k))
    b_idx = 0
    for s in range(m):
        t0, t1 = top_loop[s], top_loop[(s + 1) % m]
        if s in expand_slots:
            b0 = bot_loop[b_idx % n]
            b1 = bot_loop[(b_idx + 1) % n]
            b2 = bot_loop[(b_idx + 2) % n]
            b3 = bot_loop[(b_idx + 3) % n]
            b_idx += 3
            mid_t = 0.5 * (t0.co + t1.co)
            mv = bm.verts.new(0.45 * mid_t + 0.55 * b2.co)
            if abs(mid_t.x) < 1e-3 and abs(b2.co.x) < 1e-3:
                mv.co.x = 0.0
            bm.faces.new((t0, mv, b1, b0))
            bm.faces.new((mv, b3, b2, b1))
            bm.faces.new((t0, t1, b3, mv))
        else:
            b0 = bot_loop[b_idx % n]
            b1 = bot_loop[(b_idx + 1) % n]
            b_idx += 1
            bm.faces.new((t0, t1, b1, b0))
    return bot_loop
'''


def extract_socket_loop(
    input_obj: str | Path,
    end: str,
    *,
    vertex_count: int = NECK_SOCKET_VERTEX_COUNT,
    enforce_x_sym: bool = True,
    out_json: str | Path | None = None,
    blender_bin: Path | None = None,
    timeout_s: int = 60,
) -> dict[str, Any]:
    """Extract an evenly resampled canonical boundary socket ring (`N >= 8` even) from an open OBJ."""
    if end not in ("min_z", "max_z"):
        raise ValueError(f"end must be 'min_z' or 'max_z', got {end!r}")
    if vertex_count < MIN_RING_SOCKET_VERTICES or vertex_count % 2 != 0:
        raise ValueError(f"vertex_count must be an even integer >= {MIN_RING_SOCKET_VERTICES}, got {vertex_count}")

    src = Path(input_obj)
    out_p = Path(out_json) if out_json is not None else None
    script = f"""{_COLLAR_BMESH_LIB}
bm = load_obj_bm(Path(r"{src}"))
loop = pick_socket_loop(bm, {end!r})
pts = resample_closed_loop_n(loop, {vertex_count!r}, enforce_x_sym={bool(enforce_x_sym)!r})
bm.free()
payload = {{
    "vertex_count": {vertex_count!r},
    "end": {end!r},
    "raw_loop_verts": len(loop),
    "coords_xyz": pts,
}}
print("EXTRACT_SOCK", json.dumps(payload))
"""
    res = run_blender_script(script, blender_bin=blender_bin, timeout_s=timeout_s, marker="EXTRACT_SOCK")
    data = dict(res["data"])
    data["time_s"] = res["time_s"]
    validate_even_socket_ring(data["coords_xyz"])
    if out_p is not None:
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(data, indent=2), encoding="utf-8")
        data["out_json"] = str(out_p)
    return data


def _load_target_coords(target_spec: dict[str, Any] | str | Path) -> list[list[float]]:
    if isinstance(target_spec, (str, Path)):
        raw = json.loads(Path(target_spec).read_text(encoding="utf-8"))
    else:
        raw = target_spec
    if "coords_xyz" in raw:
        pts = raw["coords_xyz"]
    elif "locked_loops" in raw and raw["locked_loops"]:
        pts = raw["locked_loops"][0]["ports"]
    elif "coords_canonical_xyz" in raw:
        pts = raw["coords_canonical_xyz"]
    else:
        raise KeyError("target_spec must contain 'coords_xyz', 'coords_canonical_xyz', or 'locked_loops[0].ports'")
    validate_even_socket_ring(pts)
    return [[float(c[0]), float(c[1]), float(c[2])] for c in pts]


def adapt_socket_collar(
    input_obj: str | Path,
    end: str,
    target_spec: dict[str, Any] | str | Path,
    output_obj: str | Path,
    *,
    blender_bin: Path | None = None,
    timeout_s: int = 90,
) -> dict[str, Any]:
    """Adapt an open boundary loop (`M` verts) to exact `N` socket vertices with a pure-quad collar (`0.0mm` drift)."""
    if end not in ("min_z", "max_z"):
        raise ValueError(f"end must be 'min_z' or 'max_z', got {end!r}")
    target_pts_list = _load_target_coords(target_spec)
    src = Path(input_obj)
    dst = Path(output_obj)

    script = f"""{_COLLAR_BMESH_LIB}
bm = load_obj_bm(Path(r"{src}"))
pre_stats = mesh_stats(bm)
target_pts = [Vector(p) for p in {target_pts_list!r}]
n = len(target_pts)
loop = pick_socket_loop(bm, {end!r})
m_raw = len(loop)

drifts_mm = [min((v.co - tp).length for tp in target_pts) * 1000.0 for v in loop]
raw_max_drift_mm = round(max(drifts_mm), 3) if drifts_mm else 0.0
raw_mean_drift_mm = round(sum(drifts_mm) / len(drifts_mm), 3) if drifts_mm else 0.0

cur_loop = loop
layers_added = 0
smooth_extra = m_raw > 2 * n
while len(cur_loop) > 3 * n:
    mid_n = max(n, (len(cur_loop) // 3 + 1) // 2 * 2)
    if mid_n % 2 != 0:
        mid_n += 1
    inter_pts = []
    for k in range(mid_n):
        f_idx = k * n / mid_n
        i0 = int(f_idx) % n
        i1 = (i0 + 1) % n
        inter_pts.append(target_pts[i0].lerp(target_pts[i1], f_idx - int(f_idx)))
    cur_loop = _add_collar_layer(bm, cur_loop, inter_pts, smooth_next_ring=smooth_extra)
    layers_added += 1

if len(cur_loop) == n and layers_added == 0:
    best_loop = cur_loop
    best_sc = 1e18
    for rev in (False, True):
        base = list(reversed(cur_loop)) if rev else list(cur_loop)
        for shift in range(n):
            cand = base[shift:] + base[:shift]
            sc = sum((cand[i].co - target_pts[i]).length for i in range(n))
            if sc < best_sc:
                best_sc = sc
                best_loop = cand
    for v, tp in zip(best_loop, target_pts):
        v.co = tp.copy()
    mode = "direct_snap_m_eq_n"
else:
    cur_loop = _add_collar_layer(bm, cur_loop, target_pts, smooth_next_ring=smooth_extra)
    layers_added += 1
    mode = f"pure_quad_collar_{{m_raw}}_to_{{n}}_layers{{layers_added}}"

bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
post_stats = mesh_stats(bm)
final_loop = pick_socket_loop(bm, {end!r})
final_drifts_mm = [min((v.co - tp).length for tp in target_pts) * 1000.0 for v in final_loop]
save_bm_obj(bm, Path(r"{dst}"))
bm.free()

print("ADAPT_SOCK", json.dumps({{
    "mode": mode,
    "raw_neck_verts": m_raw,
    "target_neck_verts": n,
    "final_neck_verts": len(final_loop),
    "raw_max_drift_mm": raw_max_drift_mm,
    "raw_mean_drift_mm": raw_mean_drift_mm,
    "final_max_drift_mm": round(max(final_drifts_mm), 4) if final_drifts_mm else 0.0,
    "pre_stats": pre_stats,
    "post_stats": post_stats,
}}))
"""
    res = run_blender_script(script, blender_bin=blender_bin, timeout_s=timeout_s, marker="ADAPT_SOCK")
    report = dict(res["data"])
    report["time_s"] = res["time_s"]
    report["output"] = str(dst)
    return report


__all__ = ["adapt_socket_collar", "extract_socket_loop"]
