"""Phase 2 Post-AR UV Seam Prediction + Blender LSCM Unwrap + UV Checkerboard Audit."""

from __future__ import annotations

import argparse
import heapq
import json
import math
import subprocess
import sys
import tempfile
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import torch
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from total_head.ar.symmetry import mirror_half_to_full  # noqa: E402
from total_head.contracts import fit_canonical_box  # noqa: E402
from total_head.geometry import faces_to_padded_quads, load_obj_mesh  # noqa: E402
from total_head.uv.edge_gnn import UVSeamEdgeGNN, build_edge_graph  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())


def load_head_mesh_for_uv(mesh_path: Path) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Load (vertices, faces, face_parts) from TotalHead-AR .npz, ar_corpus .npz, or .obj."""
    suf = mesh_path.suffix.lower()
    if suf == ".obj":
        v, rf, fp, _ = load_obj_mesh(mesh_path)
        box = fit_canonical_box(v, margin=1.05)
        return box.to_canonical(v).astype(np.float32), faces_to_padded_quads(rf), fp.astype(np.uint8)

    d = dict(np.load(mesh_path, allow_pickle=False))
    if "vertices" in d and "faces" in d and "face_parts" in d:
        return d["vertices"].astype(np.float32), d["faces"].astype(np.int32), d["face_parts"].astype(np.uint8)
    if "half_verts" in d and "half_faces" in d and "half_parts" in d:
        return mirror_half_to_full(d["half_verts"], d["half_faces"], d["half_parts"], seam_tol=0.004)
    raise KeyError(f"Expected vertices/faces/face_parts or half_* keys in {mesh_path}")


def _face_charts_from_seams(
    num_faces: int,
    edge_face_pairs: np.ndarray,
    sel: np.ndarray,
) -> Tuple[List[int], List[List[int]]]:
    """Compute connected face charts partitioned by active seam edges."""
    num_faces = int(np.asarray(num_faces).item())
    adj: List[List[int]] = [[] for _ in range(num_faces)]
    for ei, (fa, fb) in enumerate(edge_face_pairs):
        if fa >= 0 and fb >= 0 and not bool(sel[ei]):
            ia, ib = int(fa), int(fb)
            adj[ia].append(ib)
            adj[ib].append(ia)
    chart_of = [-1] * num_faces
    charts: List[List[int]] = []
    for fi in range(num_faces):
        if chart_of[fi] >= 0:
            continue
        cid = len(charts)
        comp: List[int] = []
        q = deque([fi])
        chart_of[fi] = cid
        while q:
            cur = q.popleft()
            comp.append(cur)
            for nb in adj[cur]:
                if chart_of[nb] < 0:
                    chart_of[nb] = cid
                    q.append(nb)
        charts.append(comp)
    return chart_of, charts


def _prune_interior_spurs(
    edges: np.ndarray,
    is_interior_vert: np.ndarray,
    sel: np.ndarray,
    max_spur_len: int = 3,
) -> np.ndarray:
    """Iteratively remove short interior dead-end seam chains without touching boundary-anchored seams."""
    n_v = len(is_interior_vert)
    sel = sel.copy().astype(bool)
    v_edges: List[List[Tuple[int, int]]] = [[] for _ in range(n_v)]
    for ei, (a, b) in enumerate(edges):
        ia, ib = int(a), int(b)
        v_edges[ia].append((ib, ei))
        v_edges[ib].append((ia, ei))

    def _deg() -> np.ndarray:
        d = np.zeros(n_v, dtype=np.int32)
        for a, b in edges[sel]:
            d[int(a)] += 1
            d[int(b)] += 1
        return d

    for _ in range(max_spur_len):
        deg = _deg()
        removed = False
        for v in range(n_v):
            if deg[v] == 1 and bool(is_interior_vert[v]):
                chain: List[int] = []
                cur = v
                seen_v = {v}
                hit_boundary = False
                for _step in range(max_spur_len + 1):
                    inc = [(nb, ei) for nb, ei in v_edges[cur] if sel[ei] and nb not in seen_v]
                    if not inc:
                        break
                    nb, ei = inc[0]
                    chain.append(ei)
                    seen_v.add(nb)
                    if not bool(is_interior_vert[nb]):
                        hit_boundary = True
                        break
                    if deg[nb] >= 3:
                        cur = nb
                        break
                    cur = nb
                if chain and len(chain) <= max_spur_len and (not hit_boundary) and bool(is_interior_vert[cur]) and deg[cur] <= 2:
                    sel[chain] = False
                    removed = True
        if not removed:
            break
    return sel


def _close_and_prune_seam_graph(
    edges: np.ndarray,
    probs: np.ndarray,
    front_visibility: np.ndarray,
    is_interior_vert: np.ndarray,
    sel: np.ndarray,
    max_hops: int = 6,
    min_bridge_prob: float = 0.18,
    max_spur_len: int = 3,
) -> np.ndarray:
    """Prune stray spurs, close dangling seam gaps via min-cost shortest paths, and re-prune residual spurs."""
    n_v = len(is_interior_vert)
    sel = _prune_interior_spurs(edges, is_interior_vert, sel, max_spur_len=min(2, max_spur_len))

    v_edges: List[List[Tuple[int, int]]] = [[] for _ in range(n_v)]
    for ei, (a, b) in enumerate(edges):
        ia, ib = int(a), int(b)
        v_edges[ia].append((ib, ei))
        v_edges[ib].append((ia, ei))

    def _deg() -> np.ndarray:
        d = np.zeros(n_v, dtype=np.int32)
        for a, b in edges[sel]:
            d[int(a)] += 1
            d[int(b)] += 1
        return d

    # Connect dangling interior deg-1 vertices to nearest seam junction, dangling endpoint, or mesh boundary
    deg = _deg()
    dangling = [v for v in range(n_v) if deg[v] == 1 and bool(is_interior_vert[v])]
    costs = (1.0 - probs) + 0.6 * front_visibility
    for start_v in dangling:
        if _deg()[start_v] != 1:
            continue
        cur_deg = _deg()
        dist = {start_v: 0.0}
        hops = {start_v: 0}
        prev: Dict[int, Tuple[int, int]] = {}
        pq = [(0.0, start_v)]
        found_target: Optional[int] = None
        while pq:
            d_u, u = heapq.heappop(pq)
            if d_u > dist.get(u, 1e9):
                continue
            h_u = hops[u]
            if u != start_v and h_u >= 1:
                if (not is_interior_vert[u]) or (cur_deg[u] == 1 and h_u >= 1) or (cur_deg[u] >= 2 and h_u >= 2):
                    found_target = u
                    break
            if h_u >= max_hops:
                continue
            for nb, ei in v_edges[u]:
                if sel[ei]:
                    continue
                step_c = float(costs[ei])
                nd = d_u + step_c
                if nd < dist.get(nb, 1e9):
                    dist[nb] = nd
                    hops[nb] = h_u + 1
                    prev[nb] = (u, ei)
                    heapq.heappush(pq, (nd, nb))
        if found_target is not None:
            path_edges = []
            cur = found_target
            while cur != start_v:
                p_u, pei = prev[cur]
                path_edges.append(pei)
                cur = p_u
            if path_edges and float(probs[path_edges].mean()) >= min_bridge_prob:
                sel[path_edges] = True

    return _prune_interior_spurs(edges, is_interior_vert, sel, max_spur_len=max_spur_len)


def _split_overwrapped_hero_chart(
    skin_v_canon: np.ndarray,
    skin_f: np.ndarray,
    edge_face_pairs: np.ndarray,
    edge_feats: np.ndarray,
    probs: np.ndarray,
    sym_edge_idx: np.ndarray,
    sel: np.ndarray,
) -> np.ndarray:
    """Insert a symmetric low-visibility coronal/ear min-cut if a single UV chart wraps front face and back skull."""
    num_faces = len(skin_f)
    if num_faces == 0:
        return sel
    valid = skin_f >= 0
    safe_f = np.maximum(skin_f, 0)
    pts = skin_v_canon[safe_f] * valid[:, :, None]
    cnt = np.maximum(valid.sum(axis=1, keepdims=True), 1)
    f_cent = pts.sum(axis=1) / cnt

    front_core = (f_cent[:, 1] < -0.22) & (np.abs(f_cent[:, 0]) < 0.45) & (f_cent[:, 2] > -0.45)
    back_core = (f_cent[:, 1] > 0.22) & (f_cent[:, 2] > -0.45)

    _, charts = _face_charts_from_seams(num_faces, edge_face_pairs, sel)
    if not charts:
        return sel
    hero_c = max(range(len(charts)), key=lambda cid: int(front_core[charts[cid]].sum()))
    hero_faces = charts[hero_c]
    n_front_h = int(front_core[hero_faces].sum())
    n_back_h = int(back_core[hero_faces].sum())
    n_back_tot = max(int(back_core.sum()), 1)
    if not (n_front_h >= 8 and n_back_h >= 8 and (n_back_h / n_back_tot) > 0.30):
        return sel

    local = {fi: idx for idx, fi in enumerate(hero_faces)}
    k_nodes = len(hero_faces)
    src = k_nodes
    snk = k_nodes + 1
    n_nodes = k_nodes + 2

    fv = edge_feats[:, 17] if edge_feats.shape[1] > 17 else np.zeros(len(probs), dtype=np.float32)
    ym = edge_feats[:, 1]
    cap = 0.04 + 1.2 * ((1.0 - probs) ** 2) + 4.0 * fv + 0.8 * np.abs(ym - 0.06)
    if len(sym_edge_idx) == len(cap) and float((sym_edge_idx >= 0).mean()) > 0.85:
        m_cap = cap[np.maximum(sym_edge_idx, 0)]
        cap = np.where(sym_edge_idx >= 0, 0.5 * (cap + m_cap), cap)

    adj: List[List[List]] = [[] for _ in range(n_nodes)]

    def _add_edge(u: int, v: int, c_uv: float, c_vu: float = 0.0) -> None:
        adj[u].append([v, c_uv, len(adj[v])])
        adj[v].append([u, c_vu, len(adj[u]) - 1])

    for fi in hero_faces:
        if front_core[fi]:
            _add_edge(src, local[fi], 1e6, 0.0)
        elif back_core[fi]:
            _add_edge(local[fi], snk, 1e6, 0.0)

    for ei, (fa, fb) in enumerate(edge_face_pairs):
        if not bool(sel[ei]) and fa >= 0 and fb >= 0:
            la = local.get(int(fa))
            lb = local.get(int(fb))
            if la is not None and lb is not None and la != lb:
                c = float(cap[ei])
                _add_edge(la, lb, c, c)

    # Dinic max-flow to find exact minimum cut separating front_core from back_core
    level = [-1] * n_nodes

    def _bfs() -> bool:
        for i in range(n_nodes):
            level[i] = -1
        level[src] = 0
        q = deque([src])
        while q:
            u = q.popleft()
            for v, c_rem, _ in adj[u]:
                if c_rem > 1e-9 and level[v] < 0:
                    level[v] = level[u] + 1
                    q.append(v)
        return level[snk] >= 0

    def _dfs(u: int, pushed: float, ptr: List[int]) -> float:
        if pushed <= 1e-9 or u == snk:
            return pushed
        while ptr[u] < len(adj[u]):
            edge = adj[u][ptr[u]]
            v, c_rem, rev = edge
            if level[v] == level[u] + 1 and c_rem > 1e-9:
                tr = _dfs(v, min(pushed, c_rem), ptr)
                if tr > 1e-9:
                    edge[1] -= tr
                    adj[v][rev][1] += tr
                    return tr
            ptr[u] += 1
        return 0.0

    old_lim = sys.getrecursionlimit()
    try:
        if n_nodes + 64 > old_lim:
            sys.setrecursionlimit(n_nodes + 64)
        while _bfs():
            ptr = [0] * n_nodes
            while _dfs(src, 1e9, ptr) > 1e-9:
                pass
    finally:
        sys.setrecursionlimit(old_lim)

    reachable = [False] * n_nodes
    reachable[src] = True
    q = deque([src])
    while q:
        u = q.popleft()
        for v, c_rem, _ in adj[u]:
            if c_rem > 1e-9 and not reachable[v]:
                reachable[v] = True
                q.append(v)

    sel_out = sel.copy().astype(bool)
    for ei, (fa, fb) in enumerate(edge_face_pairs):
        if not sel_out[ei] and fa >= 0 and fb >= 0:
            la = local.get(int(fa))
            lb = local.get(int(fb))
            if la is not None and lb is not None and reachable[la] != reachable[lb]:
                sel_out[ei] = True
    return sel_out


def _merge_tiny_uv_islands(
    num_faces: int,
    edge_face_pairs: np.ndarray,
    probs: np.ndarray,
    sel: np.ndarray,
    min_island_faces: Optional[int] = None,
) -> np.ndarray:
    """Dissolve interior seam borders around tiny UV fragments into lowest-confidence neighbor chart."""
    num_faces = int(np.asarray(num_faces).item())
    if num_faces == 0:
        return sel
    if min_island_faces is None:
        min_island_faces = 5 if num_faces >= 20 else min(4, max(1, num_faces // 5))
    sel = sel.copy().astype(bool)

    for _ in range(64):
        chart_of, charts = _face_charts_from_seams(num_faces, edge_face_pairs, sel)
        pair_edges: Dict[Tuple[int, int], List[int]] = {}
        adj_c: Dict[int, set] = {}
        for ei, (fa, fb) in enumerate(edge_face_pairs):
            if sel[ei] and fa >= 0 and fb >= 0:
                ca, cb = chart_of[int(fa)], chart_of[int(fb)]
                if ca != cb:
                    k = (min(ca, cb), max(ca, cb))
                    pair_edges.setdefault(k, []).append(ei)
                    adj_c.setdefault(ca, set()).add(cb)
                    adj_c.setdefault(cb, set()).add(ca)

        tiny = sorted(
            [c for c, flist in enumerate(charts) if len(flist) < min_island_faces and adj_c.get(c)],
            key=lambda c: len(charts[c]),
        )
        if not tiny:
            break
        merged = set()
        changed = False
        for c in tiny:
            if c in merged:
                continue
            cand = [nb for nb in adj_c[c] if nb not in merged]
            if not cand:
                continue
            best_nb = min(
                cand,
                key=lambda nb: (float(probs[pair_edges[(min(c, nb), max(c, nb))]].mean()), -len(charts[nb])),
            )
            for ei in pair_edges[(min(c, best_nb), max(c, best_nb))]:
                sel[ei] = False
            merged.add(c)
            merged.add(best_nb)
            changed = True
        if not changed:
            break
    return sel


def _ensure_closed_components_have_seams(
    num_faces: int,
    edges: np.ndarray,
    edge_face_pairs: np.ndarray,
    probs: np.ndarray,
    sel: np.ndarray,
) -> np.ndarray:
    """Ensure every closed 3D mesh component (>=4 faces) retains a connected seam chain so LSCM does not shatter it."""
    num_faces = int(np.asarray(num_faces).item())
    if num_faces == 0:
        return sel
    sel_out = sel.copy().astype(bool)
    zero_seams = np.zeros(len(edge_face_pairs), dtype=bool)
    comp_of, comps = _face_charts_from_seams(num_faces, edge_face_pairs, zero_seams)

    has_boundary = [False] * len(comps)
    comp_seams = [0] * len(comps)
    comp_interior_edges: List[List[int]] = [[] for _ in range(len(comps))]
    for ei, (fa, fb) in enumerate(edge_face_pairs):
        ifa, ifb = int(fa), int(fb)
        if (ifa >= 0 and ifb < 0) or (ifb >= 0 and ifa < 0):
            has_boundary[comp_of[ifa if ifa >= 0 else ifb]] = True
        elif ifa >= 0 and ifb >= 0:
            c = comp_of[ifa]
            comp_interior_edges[c].append(ei)
            if sel_out[ei]:
                comp_seams[c] += 1

    for cid, flist in enumerate(comps):
        if has_boundary[cid] or len(flist) < 4 or comp_seams[cid] >= 2:
            continue
        cand_edges = comp_interior_edges[cid]
        if not cand_edges:
            continue
        best_e = max(cand_edges, key=lambda ei: float(probs[ei]))
        sel_out[best_e] = True
        chosen = {best_e}
        chain_verts = {int(edges[best_e, 0]), int(edges[best_e, 1])}
        target_len = max(3, min(12, len(flist) // 5))
        while len(chosen) < target_len:
            nxt = [
                ei for ei in cand_edges
                if ei not in chosen and (int(edges[ei, 0]) in chain_verts or int(edges[ei, 1]) in chain_verts)
            ]
            if not nxt:
                break
            pick = max(nxt, key=lambda ei: float(probs[ei]))
            chosen.add(pick)
            sel_out[pick] = True
            chain_verts.add(int(edges[pick, 0]))
            chain_verts.add(int(edges[pick, 1]))
    return sel_out


def predict_skin_uv_seams(
    ckpt_path: Path,
    verts: np.ndarray,
    faces: np.ndarray,
    face_parts: np.ndarray,
    thresh: Optional[float] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """Predict artist-aligned closed-loop Skin (part == 0) seam edges `(S, 2)` indexing into global `verts`."""
    skin_mask = face_parts == 0
    if not np.any(skin_mask):
        return np.zeros((0, 2), dtype=np.int32), np.zeros((0,), dtype=np.float32)

    sub_f = faces[skin_mask]
    used = np.unique(sub_f[sub_f >= 0])
    rm = {int(ov): i for i, ov in enumerate(used)}
    skin_v = verts[used]
    skin_f = np.full_like(sub_f, -1)
    for ri, row in enumerate(sub_f):
        for ci, x in enumerate(row):
            if x >= 0:
                skin_f[ri, ci] = rm[int(x)]

    box = fit_canonical_box(skin_v, margin=1.05)
    skin_v_canon = box.to_canonical(skin_v)
    g = build_edge_graph(skin_v_canon, skin_f)
    edges_local = g["edges"]
    if len(edges_local) == 0:
        return np.zeros((0, 2), dtype=np.int32), np.zeros((0,), dtype=np.float32)

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    net = UVSeamEdgeGNN(**ck["config"]).to(dev).eval()
    net.load_state_dict(ck["model"])
    th = float(ck.get("thresh", 0.55)) if thresh is None else float(thresh)

    with torch.no_grad():
        logits = net(
            torch.from_numpy(g["edge_feats"]).to(dev),
            torch.from_numpy(g["adj_src"]).to(dev),
            torch.from_numpy(g["adj_dst"]).to(dev),
        )
        probs = torch.sigmoid(logits).cpu().numpy()

    # Bilateral symmetry probability blending when Skin is globally symmetric across X=0
    sym_idx = g["sym_edge_idx"]
    valid_sym = sym_idx >= 0
    if float(valid_sym.mean()) > 0.85:
        p_mir = np.where(valid_sym, probs[np.maximum(sym_idx, 0)], probs)
        probs = 0.65 * probs + 0.35 * p_mir

    sel = probs >= th
    front_vis = g["edge_feats"][:, 17] if g["edge_feats"].shape[1] > 17 else np.zeros_like(probs)
    sel = _close_and_prune_seam_graph(
        edges_local,
        probs,
        front_vis,
        g["is_interior_vert"],
        sel,
        max_hops=6,
        min_bridge_prob=0.18,
        max_spur_len=3,
    )
    sel = _split_overwrapped_hero_chart(
        skin_v_canon,
        skin_f,
        g["edge_face_pairs"],
        g["edge_feats"],
        probs,
        sym_idx,
        sel,
    )
    sel = _merge_tiny_uv_islands(
        g["num_faces"],
        g["edge_face_pairs"],
        probs,
        sel,
    )
    sel = _prune_interior_spurs(edges_local, g["is_interior_vert"], sel, max_spur_len=4)
    sel = _ensure_closed_components_have_seams(
        g["num_faces"],
        edges_local,
        g["edge_face_pairs"],
        probs,
        sel,
    )

    # Guarantee minimum cut seams when a difficult geometry yields too few edges
    min_seams = min(max(12, int(0.03 * len(probs))), len(probs))
    if int(sel.sum()) < min_seams:
        mid_y = g["edge_feats"][:, 1]
        score = probs + 0.15 * (mid_y > -0.15).astype(np.float32)
        top_idx = np.argsort(-score)[:min_seams]
        sel[top_idx] = True

    seam_local = edges_local[sel]
    seam_global = np.stack([used[seam_local[:, 0]], used[seam_local[:, 1]]], axis=1).astype(np.int32) if len(seam_local) else np.zeros((0, 2), dtype=np.int32)
    return seam_global, probs


def unwrap_mesh_with_blender(
    verts: np.ndarray,
    faces: np.ndarray,
    face_parts: np.ndarray,
    seam_edges: np.ndarray,
    out_dir: Path,
    stem: str,
    render_checker: bool = True,
) -> Dict:
    """Apply predicted seams to Skin in Blender 5.2, run LSCM unwrap, pack islands, project secondary parts, and audit."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="uv_unwrap_"))
    in_npz = tmp / "mesh.npz"
    np.savez_compressed(
        in_npz,
        vertices=verts.astype(np.float32),
        faces=faces.astype(np.int32),
        face_parts=face_parts.astype(np.uint8),
        seam_edges=seam_edges.astype(np.int32),
    )
    out_blend = (out_dir / f"{stem}_uv.blend").resolve()
    out_glb = (out_dir / f"{stem}_uv.glb").resolve()
    stats_json = (out_dir / f"{stem}_uv_stats.json").resolve()
    shots_dir = (tmp / "shots").resolve()
    shots_dir.mkdir(exist_ok=True)

    bscript = f"""
import bpy, bmesh, json, math
import numpy as np
from pathlib import Path
from mathutils import Vector
from collections import deque

d = np.load({str(in_npz)!r})
verts = d["vertices"].astype(np.float32)
faces = d["faces"]
fp = d["face_parts"]
seams = d["seam_edges"]
seam_set = {{(min(int(a), int(b)), max(int(a), int(b))) for a, b in seams}}

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
part_names = [(0, "Skin"), (1, "Eye_L"), (2, "Eye_R"), (3, "Brow_Lash"), (4, "Oral")]
objs = []
skin_obj = None

for pid, pname in part_names:
    mask = fp == pid
    if not mask.any(): continue
    sub_f = faces[mask]
    used = np.unique(sub_f[sub_f >= 0])
    rm = {{int(ov): i for i, ov in enumerate(used)}}
    polys = [[rm[int(x)] for x in row if x >= 0] for row in sub_f]
    me = bpy.data.meshes.new(pname)
    me.from_pydata(verts[used].tolist(), [], polys)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    if not me.uv_layers:
        me.uv_layers.new(name="UVMap")
    o = bpy.data.objects.new(pname, me)
    sc.collection.objects.link(o)
    objs.append((pid, o))

    if pid == 0:
        skin_obj = o
        bm = bmesh.new(); bm.from_mesh(me)
        bm.verts.index_update()
        local_to_global = [int(x) for x in used]
        marked = 0
        for e in bm.edges:
            ga = local_to_global[int(e.verts[0].index)]
            gb = local_to_global[int(e.verts[1].index)]
            k = (min(ga, gb), max(ga, gb))
            if k in seam_set:
                e.seam = True
                marked += 1
        bm.to_mesh(me); bm.free()

        bpy.context.view_layer.objects.active = o
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.unwrap(method="CONFORMAL", margin=0.025)
        bpy.ops.uv.average_islands_scale()
        bpy.ops.object.mode_set(mode="OBJECT")

        # Align Front-Face Hero Island upright (+Z -> +V) and apply 1.25x hero texel priority before packing
        bm_u = bmesh.new(); bm_u.from_mesh(me)
        bm_u.faces.ensure_lookup_table()
        uv_l = bm_u.loops.layers.uv.active
        f_keys = []
        u2f = {{}}
        for fi, f in enumerate(bm_u.faces):
            ks = [(round(l[uv_l].uv.x, 4), round(l[uv_l].uv.y, 4)) for l in f.loops]
            f_keys.append(ks)
            for k in ks:
                u2f.setdefault(k, []).append(fi)
        isl_of = [-1] * len(bm_u.faces)
        isl_faces = []
        for fi in range(len(bm_u.faces)):
            if isl_of[fi] >= 0: continue
            cid = len(isl_faces)
            comp = []
            q = deque([fi]); isl_of[fi] = cid
            while q:
                cur = q.popleft(); comp.append(cur)
                for k in f_keys[cur]:
                    for nb in u2f.get(k, ()):
                        if isl_of[nb] < 0:
                            isl_of[nb] = cid; q.append(nb)
            isl_faces.append(comp)
        if isl_faces:
            best_cid = max(
                range(len(isl_faces)),
                key=lambda cid: sum(
                    1 for fi in isl_faces[cid]
                    if bm_u.faces[fi].calc_center_median().y < -0.25 and abs(bm_u.faces[fi].calc_center_median().x) < 0.45
                ),
            )
            hero_set = set(isl_faces[best_cid])
            hero_loops = [l for fi in hero_set for l in bm_u.faces[fi].loops]
            if hero_loops:
                cu = sum(l[uv_l].uv.x for l in hero_loops) / len(hero_loops)
                cv = sum(l[uv_l].uv.y for l in hero_loops) / len(hero_loops)
                sum_du, sum_dv = 0.0, 0.0
                for fi in hero_set:
                    ls = list(bm_u.faces[fi].loops)
                    for i in range(len(ls)):
                        l0, l1 = ls[i], ls[(i + 1) % len(ls)]
                        dz = float(l1.vert.co.z - l0.vert.co.z)
                        if abs(dz) > 0.35 * max((l1.vert.co - l0.vert.co).length, 1e-6):
                            sgn = 1.0 if dz > 0 else -1.0
                            sum_du += sgn * float(l1[uv_l].uv.x - l0[uv_l].uv.x)
                            sum_dv += sgn * float(l1[uv_l].uv.y - l0[uv_l].uv.y)
                ang = math.atan2(sum_du, sum_dv) if (abs(sum_du) + abs(sum_dv)) > 1e-6 else 0.0
                ca, sa = math.cos(ang), math.sin(ang)
                for l in hero_loops:
                    du = (l[uv_l].uv.x - cu) * 1.45
                    dv = (l[uv_l].uv.y - cv) * 1.45
                    l[uv_l].uv = (cu + ca * du - sa * dv, cv + sa * du + ca * dv)
        bm_u.to_mesh(me); bm_u.free()

        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.pack_islands(margin=0.025, rotate=False)
        bpy.ops.object.mode_set(mode="OBJECT")
    else:
        # Clean deterministic orthographic XZ UV projection into [0.05, 0.95] per secondary part
        bm = bmesh.new(); bm.from_mesh(me)
        uv_lay = bm.loops.layers.uv.verify()
        xs = [v.co.x for v in bm.verts]; zs = [v.co.z for v in bm.verts]
        x0, x1 = min(xs), max(xs); z0, z1 = min(zs), max(zs)
        dx = max(x1 - x0, 1e-5); dz = max(z1 - z0, 1e-5)
        for f in bm.faces:
            for l in f.loops:
                u = 0.05 + 0.90 * ((l.vert.co.x - x0) / dx)
                v_uv = 0.05 + 0.90 * ((l.vert.co.z - z0) / dz)
                l[uv_lay].uv = (u, v_uv)
        bm.to_mesh(me); bm.free()

stats = {{"skin_seams_marked": 0, "skin_uv_islands": 0, "skin_flipped_uv_faces": 0, "skin_zero_uv_faces": 0, "skin_faces": 0, "face_texel_ratio": 1.0}}
if skin_obj is not None:
    bm = bmesh.new(); bm.from_mesh(skin_obj.data)
    uv_lay = bm.loops.layers.uv.active
    stats["skin_seams_marked"] = sum(1 for e in bm.edges if e.seam)
    stats["skin_faces"] = len(bm.faces)
    face_uv_keys = []
    uv_to_faces = {{}}
    hero_dens, other_dens = [], []
    for fi, f in enumerate(bm.faces):
        pts = [(l[uv_lay].uv.x, l[uv_lay].uv.y) for l in f.loops]
        area2 = sum(pts[i][0]*pts[(i+1)%len(pts)][1] - pts[(i+1)%len(pts)][0]*pts[i][1] for i in range(len(pts)))
        if abs(area2) < 1e-8:
            stats["skin_zero_uv_faces"] += 1
        elif area2 < 0.0:
            stats["skin_flipped_uv_faces"] += 1
        a3 = max(float(f.calc_area()), 1e-8)
        dens = abs(area2 * 0.5) / a3
        cm = f.calc_center_median()
        if cm.y < -0.25 and abs(cm.x) < 0.45:
            hero_dens.append(dens)
        else:
            other_dens.append(dens)
        keys = [(round(px, 4), round(py, 4)) for px, py in pts]
        face_uv_keys.append(keys)
        for k in keys:
            uv_to_faces.setdefault(k, []).append(fi)
    if hero_dens and other_dens:
        stats["face_texel_ratio"] = round(float(np.mean(hero_dens) / max(np.mean(other_dens), 1e-8)), 4)
    visited = set()
    islands = 0
    for fi in range(len(bm.faces)):
        if fi in visited: continue
        islands += 1
        q = deque([fi]); visited.add(fi)
        while q:
            cur = q.popleft()
            for k in face_uv_keys[cur]:
                for nb in uv_to_faces.get(k, ()):
                    if nb not in visited:
                        visited.add(nb); q.append(nb)
    stats["skin_uv_islands"] = islands
    bm.free()

Path({str(stats_json)!r}).write_text(json.dumps(stats, indent=2), encoding="utf-8")
bpy.ops.wm.save_as_mainfile(filepath={str(out_blend)!r})
bpy.ops.export_scene.gltf(filepath={str(out_glb)!r}, export_format="GLB", export_apply=False)

if {bool(render_checker)!r}:
    sc.render.engine = "BLENDER_EEVEE"
    sc.eevee.taa_render_samples = 12
    sc.render.resolution_x = 256
    sc.render.resolution_y = 256
    sc.render.image_settings.file_format = "PNG"
    w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
    w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
    for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 85.0), ("Back", (0.0, 2.5, 1.5), 140.0)]:
        ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
        lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
        lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
    cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 55.0
    cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

    chk = bpy.data.materials.new("UV_Checker"); chk.use_nodes = True
    nt = chk.node_tree; nt.nodes.clear()
    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    tex_chk = nt.nodes.new("ShaderNodeTexChecker")
    tex_chk.inputs["Scale"].default_value = 24.0
    tex_chk.inputs["Color1"].default_value = (0.90, 0.88, 0.84, 1.0)
    tex_chk.inputs["Color2"].default_value = (0.22, 0.36, 0.62, 1.0)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    nt.links.new(tc.outputs["UV"], tex_chk.inputs["Vector"])
    nt.links.new(tex_chk.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])

    if skin_obj is not None:
        skin_obj.data.materials.clear()
        skin_obj.data.materials.append(chk)

    for sname, yaw in [("Front", 0.0), ("3Q", 36.0), ("Side", 90.0), ("Back", 175.0)]:
        rad = math.radians(yaw)
        cam_o.location = (3.0 * math.sin(rad), -3.0 * math.cos(rad), 0.05)
        cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = str(Path({str(shots_dir)!r}) / f"{{sname}}.png")
        bpy.ops.render.render(write_still=True)
"""
    spy = tmp / "unwrap.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True)

    stats = json.loads(stats_json.read_text(encoding="utf-8"))
    if render_checker:
        views = ["Front", "3Q", "Side", "Back"]
        sz = 256
        strip = Image.new("RGB", (len(views) * sz, sz), (18, 20, 24))
        draw = ImageDraw.Draw(strip)
        for c, vname in enumerate(views):
            im = Image.open(shots_dir / f"{vname}.png").convert("RGB")
            strip.paste(im, (c * sz, 0))
            draw.rectangle([c * sz + 4, 4, c * sz + 220, 22], fill=(0, 0, 0))
            lbl = f"{stem} | {vname}" if c == 0 else f"{vname} | isl={stats['skin_uv_islands']} flip={stats['skin_flipped_uv_faces']}"
            draw.text((c * sz + 8, 6), lbl[:34], fill=(240, 240, 240))
        stats["checker_png"] = str((out_dir / f"{stem}_uv_checker.png").resolve())
        strip.save(stats["checker_png"])
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", type=Path, required=True)
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--thresh", type=float, default=None)
    ap.add_argument("--no-render", action="store_true")
    args = ap.parse_args()

    v, f, fp = load_head_mesh_for_uv(args.input)
    seams, _ = predict_skin_uv_seams(args.ckpt, v, f, fp, thresh=args.thresh)
    stats = unwrap_mesh_with_blender(
        v, f, fp, seams, args.out_dir, args.input.stem, render_checker=not args.no_render
    )
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
