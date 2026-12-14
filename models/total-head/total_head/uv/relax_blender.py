"""Bounded SLIM pass on the inherited, corner-domain Skin UV."""

from collections import defaultdict

import numpy as np

from tools import eval_stage1 as ev


def area_stretch(x, uv):
    edges = x[:, 1:] - x[:, :1]
    basis = uv[:, 1:] - uv[:, :1]
    sigma = np.linalg.svd(np.linalg.solve(basis, edges), compute_uv=False)
    return sigma[:, 0] / np.maximum(sigma[:, 1], 1e-12)


def reject(before, after, pins, td0, td):
    a, b = ev.uv_signed_area(before), ev.uv_signed_area(after)
    return {
        "new_uv_flips": int(np.count_nonzero(a * b < 0)),
        "new_zero_uv": int(np.count_nonzero((abs(a) > 1e-12) & (abs(b) <= 1e-12))),
        "boundary_drift": float(np.max(abs(before[pins] - after[pins]), initial=0)),
        "density_loss": bool(td + 1e-8 < td0),
        "nonfinite": not np.isfinite(after).all() or not np.isfinite(td),
    }


def bake_chart(obj):
    """Separate overlapping mirror charts on a secondary UV set, not the rig UV."""
    import bpy

    me = obj.data
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    original = me.uv_layers.active
    edges = defaultdict(list)
    for p in me.polygons:
        ls = list(p.loop_indices)
        under_jaw = p.center.z < -0.50 and p.center.y > -0.23
        for i, j in zip(ls, ls[1:] + ls[:1], strict=True):
            a, b = me.loops[i].vertex_index, me.loops[j].vertex_index
            pair = [original.data[v].uv[:] for v in ([i, j] if a < b else [j, i])]
            edges[min(a, b), max(a, b)].append((pair, under_jaw))
    for e in me.edges:
        pair = edges[tuple(sorted(e.vertices))]
        e.use_seam = bool(
            len(pair) != 2
            or pair[0][1] != pair[1][1]
            or np.max(abs(np.array(pair[0][0]) - pair[1][0])) > ev.TOL
        )
    me.uv_layers.new(name="BakeUV")
    me.uv_layers.active_index = 1
    bpy.context.scene.tool_settings.use_uv_select_sync = True
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.pin(clear=True)
        bpy.ops.uv.unwrap(
            method="MINIMUM_STRETCH",
            fill_holes=True,
            iterations=20,
            no_flip=True,
            margin=0.004,
            correct_aspect=False,
        )
        bpy.ops.uv.pack_islands(rotate=True, margin=0.004, margin_method="ADD", shape_method="CONVEX")
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
    chart = np.array([t.uv[:] for t in me.uv_layers.active.data]).reshape(-1, 4, 2)
    return convex_quads(chart)


def convex_quads(chart):
    uv, idx = np.unique(chart.reshape(-1, 2), axis=0, return_inverse=True)
    rows = idx.reshape(-1, 4)
    tri = np.concatenate([np.roll(rows, j, axis=1)[:, :3] for j in range(4)])
    for _ in range(50):
        area = ev.uv_signed_area(uv[tri])
        if area.min() > 1e-9:
            return uv[rows].astype(np.float32)
        for i in np.flatnonzero(area <= 1e-9):
            a, b, d = tri[i]
            tangent = uv[d] - uv[a]
            normal = tangent[[1, 0]] * [1, -1]
            distance = np.linalg.norm(normal)
            uv[b] += normal / distance * (0.015 * distance - 2 * area[i] / distance)
    raise ValueError("Unresolved folded bake chart")


def relax(obj, master_xyz):
    import bpy

    me = obj.data
    me.calc_loop_triangles()
    uv = me.uv_layers.active
    before = np.array([u.uv[:] for u in uv.data], np.float32)
    xyz = np.array([v.co[:] for v in me.vertices])
    loops = np.array([t.loops[:] for t in me.loop_triangles])
    tris = np.array([t.vertices[:] for t in me.loop_triangles])
    owner = np.array([t.polygon_index for t in me.loop_triangles])
    ref = before[loops].astype(float)
    xyz_tri = xyz[tris]
    old = area_stretch(master_xyz[tris], ref)
    initial = area_stretch(xyz_tri, ref)
    mid = xyz_tri[:, :, 1].mean(1)
    front = mid < (mid.min() + mid.max()) / 2

    def density(u):
        return ev.texel_ratio(xyz_tri, u, [front, ~front])

    incidence = defaultdict(list)
    for face in me.polygons:
        ls = list(face.loop_indices)
        for i, j in zip(ls, ls[1:] + ls[:1], strict=True):
            a, b = me.loops[i].vertex_index, me.loops[j].vertex_index
            incidence[min(a, b), max(a, b)].append((face.index, [i, j] if a < b else [j, i]))
    blocked = set()
    graph = defaultdict(set)
    sign = np.sign(ev.uv_signed_area(ref)[::2])
    for edge, rows in incidence.items():
        if len(rows) == 2:
            (f, i), (g, j) = rows
            if sign[f] == sign[g] and np.allclose(before[i], before[j], atol=ev.TOL, rtol=0):
                graph[f].add(g)
                graph[g].add(f)
                continue
        blocked.add(edge)
    pinned = {v for edge in blocked for v in edge}
    active = set()
    visited = set()
    islands = 0
    for face in range(len(me.polygons)):
        if face in visited:
            continue
        stack = [face]
        group = set()
        while stack:
            j = stack.pop()
            if j not in group:
                group.add(j)
                stack.extend(graph[j] - group)
        visited.update(group)
        mask = np.isin(owner, list(group))
        if np.quantile(initial[mask] / old[mask], 0.95) > 1.08:
            active.update(group)
            islands += 1
    pins = np.ones(len(before), bool)
    for j in active:
        for k in me.polygons[j].loop_indices:
            pins[k] = me.loops[k].vertex_index in pinned
    td = density(ref)
    info = {
        "selected_islands": islands,
        "pinned_loops": int(pins.sum()),
        "TD_before": td,
        "master_rest_TD": ev.texel_ratio(master_xyz[tris], ref, [front, ~front]),
        "method": "MINIMUM_STRETCH",
    }
    if not pins.all():
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        for edge in me.edges:
            edge.use_seam = tuple(sorted(edge.vertices)) in blocked
        bpy.context.scene.tool_settings.use_uv_select_sync = True
        uv.pin_ensure()
        uv.pin.foreach_set("value", pins)
        bpy.ops.object.mode_set(mode="EDIT")
        try:
            bpy.ops.mesh.select_all(action="SELECT")
            status = bpy.ops.uv.unwrap(
                method="MINIMUM_STRETCH", iterations=15, no_flip=True, correct_aspect=False, margin=0
            )
            if "FINISHED" not in status:
                raise RuntimeError(str(status))
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")
    uv = me.uv_layers.active
    trial = np.array([u.uv[:] for u in uv.data], np.float32)
    changed = trial[loops].astype(float)
    ratio = density(changed) if np.isfinite(trial).all() else 0.0
    reasons = reject(ref, changed, pins[loops], td, ratio)
    src = ev.topology(tris, np.zeros(len(tris)), ref)
    dst = ev.topology(tris, np.zeros(len(tris)), changed)
    reasons["seam_changes"] = len(src["seams"] ^ dst["seams"])
    if not any(reasons.values()) and not pins.all():
        reasons["stretch_not_improved"] = bool(
            np.mean(np.log(area_stretch(xyz_tri, changed))) >= np.mean(np.log(initial))
        )
    rollback = any(reasons.values())
    result = before if rollback else trial
    uv.data.foreach_set("uv", result.ravel())
    if rollback and not np.array_equal(np.array([d.uv[:] for d in uv.data]), before):
        raise ValueError("Lossy UV rollback")
    info.update(
        rollback=rollback,
        trial=reasons,
        TD_after=density(result[loops]),
        changed_loops=int(np.count_nonzero(np.any(result != before, axis=1))),
    )
    return result.reshape(-1, 4, 2), info
