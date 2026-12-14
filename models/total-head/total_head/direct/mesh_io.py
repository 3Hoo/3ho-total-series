"""Mesh validation and Blender exchange, also usable in low-memory evaluation."""

import json

import numpy as np


def partition(meta, v, f):
    i = j = 0
    for name, n, m in meta["parts"]:
        x, t = v[i : i + n], f[j : j + m]
        if len(x) != n or len(t) != m or not np.isfinite(x).all():
            raise ValueError(name)
        if m:
            if (t[:, :3] < 0).any() or (t[:, 3] < -1).any() or (t >= n).any():
                raise ValueError(f"Invalid local pointer in {name}")
            if (np.diff(np.sort(t, axis=1), axis=1) == 0).any() or len(
                np.unique(t[t >= 0])
            ) != n:
                raise ValueError(f"Repeated corner or isolated vertex in {name}")
            if len(np.unique(np.sort(t, axis=1), axis=0)) != m:
                raise ValueError(f"Duplicate face in {name}")
        elif sum(meta["curves"][name]) != n:
            raise ValueError(f"Invalid strand counts in {name}")
        yield name, x, t, i
        i += n
        j += m
    if i != len(v) or j != len(f):
        raise ValueError("Unassigned elements")


def normals(v, t):
    q = t.copy()
    q[q[:, 3] < 0, 3] = q[q[:, 3] < 0, 0]
    a, b, c, d = v[q].transpose(1, 0, 2)
    return np.cross(c - a, d - b)


def topology_stats(x, t):
    normals_ = normals(x, t)
    quads = t[:, 3] >= 0
    edges = np.concatenate(
        [t[:, :2], t[:, 1:3], t[quads, 2:4], t[quads][:, [3, 0]], t[~quads][:, [2, 0]]]
    )
    _, cnt = np.unique(np.sort(edges, 1), axis=0, return_counts=True)
    return {
        "quads": int(quads.sum()),
        "triangles": int((~quads).sum()),
        "boundary": int((cnt == 1).sum()),
        "nonmanifold": int((cnt > 2).sum()),
        "degenerate": int((np.linalg.norm(normals_, axis=-1) < 1e-12).sum()),
    }


def validate_prediction(meta, v, f, lid, pose, controls):
    if len(controls) != len(meta["poses"]) or not np.array_equal(controls[pose], v):
        raise ValueError("Inconsistent active control")
    if any(meta.get("orientation_outliers_by_control", [])):
        raise ValueError("Predicted controls exceed training orientation bounds")
    groups = list(partition(meta, v, f))
    stats = {name: topology_stats(x, t) for name, x, t, _ in groups if len(t)}
    if any(s["degenerate"] or s["nonmanifold"] for s in stats.values()):
        raise ValueError(f"Nonmanifold or collapsed faces: {stats}")
    if lid is not None and (not np.isfinite(lid).all() or (lid.max(0) < 0.5).any()):
        raise ValueError("Missing lid controls")
    triangles = sum(2 * s["quads"] + s["triangles"] for s in stats.values())
    within_budget = (
        1700 <= stats["Skin"]["quads"] <= 3600 and 4500 <= triangles <= 13500
    )
    if not np.isfinite(controls).all() or np.abs(controls).max() > 1.005:
        raise ValueError("Control vertices outside canonical bounds")
    for name, x, t, start in groups:
        if not len(t):
            continue
        for control in controls:
            area = normals(control[start : start + len(x)], t)
            if (np.linalg.norm(area, axis=1) < 1e-12).any():
                raise ValueError(f"Collapsed pose on {name}")
    return groups, stats, triangles, within_budget


def export(path, meta, v, f, lid, pose, controls):
    groups, stats, triangles, within_budget = validate_prediction(
        meta, v, f, lid, pose, controls
    )
    meta = meta.copy()
    uv = meta.pop("_uv", None)
    if uv is not None and (uv.shape != (*f.shape, 2) or not np.isfinite(uv).all()):
        raise ValueError("Corner UV prediction invalid")
    path.mkdir(parents=True, exist_ok=True)
    with (path / "head.obj").open("w", encoding="utf8") as out:
        print("#", meta["credit"], meta["source_url"], file=out)
        print("#", meta["changes"], file=out)
        for source in meta.get("training_credits", []):
            print(
                "#", source["credit"], source["license"], source["source_url"], file=out
            )
        vt = 1
        if uv is not None:
            # Only write valid UV corners. Corneas in the native Vincent release have no UV layer.
            mask = f >= 0
            offset = 0
            for name, _, count in meta["parts"]:
                if name in meta.get("uv_missing", []):
                    mask[offset : offset + count] = False
                offset += count
            np.savetxt(out, uv[mask], fmt="vt %.9g %.9g")
        for name, x, t, start in groups:
            print("o", name, file=out)
            np.savetxt(out, x, fmt="v %.9g %.9g %.9g")
            if not len(t):
                for count in meta["curves"][name]:
                    print("l", *range(start + 1, start + 1 + count), file=out)
                    start += count
                continue
            current = None
            if name == "Skin" and lid is not None:
                mask = (t >= 0)[..., None]
                weights = (lid[t] * mask).sum(1) / mask.sum(1)
            for i, row in enumerate(t):
                group = name
                if name == "Skin" and lid is not None and weights[i].max() > 0.35:
                    group = meta["lid_groups"][int(weights[i].argmax())]
                if current != group:
                    print("g", group, file=out)
                    current = group
                ids = row[row >= 0] + start + 1
                if uv is not None and name not in meta.get("uv_missing", []):
                    print(
                        "f", *(f"{val}/{vt + k}" for k, val in enumerate(ids)), file=out
                    )
                    vt += len(ids)
                else:
                    print("f", *ids, file=out)
    radius = meta.pop("_radius", None)
    np.savez_compressed(
        path / "head.npz",
        vertices=v,
        faces_local=f,
        **({} if radius is None else {"radius": radius}),
        control_vertices=controls,
        **({} if uv is None else {"uv": uv}),
        **({} if lid is None else {"lid": lid}),
    )
    doc = dict(
        meta,
        pose=meta["poses"][pose],
        stats=stats,
        mesh_triangle_equivalent=triangles,
        mesh_budget_pass=within_budget,
        status="partial_assembly"
        if meta.get("scope")
        else ("review_required" if within_budget else "over_budget"),
        engine_status="pending",
        note="Network prediction. Part-local indices, -1 triangle padding. Curve lengths in metadata. Canonical coordinates.",
    )
    (path / "head.json").write_text(json.dumps(doc, indent=2), encoding="utf8")


def global_faces(parts, faces):
    result = []
    start = offset = 0
    for _, nv, nf in parts:
        t = faces[start : start + nf].copy()
        t[t[:, 3] < 0, 3] = t[t[:, 3] < 0, 0]
        result.append(t + offset)
        start += nf
        offset += nv
    if start != len(faces):
        raise ValueError("Face count mismatch")
    return np.concatenate(result)
