"""Independent topology, UV, correspondence and motion checks on the full head."""

import hashlib
import json

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from .audit_sheet import examples
from .cranial import BASE, OUT, complete, normalize, seam_indices
from .cranial_fit import boundaries
from .mesh_io import export, normals, validate_prediction
from .transfer import read


def check(m, x, f, l, old):
    _, nv, nf = m["parts"][0]
    q = f[:nf]
    c = m["cranial"]
    rings = boundaries(q)
    if list(map(len, rings)) != [32, 28, 28] or set(rings[0]) != set(c["neck_socket"]):
        raise ValueError("Unexpected skin boundary")
    if not np.array_equal(
        x[:, rings[0]], np.broadcast_to(x[0, rings[0]], x[:, rings[0]].shape)
    ):
        raise ValueError("Neck base moved")
    poly = q.copy()
    poly[poly[:, 3] < 0, 3] = poly[poly[:, 3] < 0, 0]
    edges = np.stack([poly, np.roll(poly, 1, axis=1)], axis=-1).reshape(-1, 2)
    edges = edges[edges[:, 0] != edges[:, 1]]
    graph = coo_matrix((np.ones(len(edges)), edges.T), shape=(nv, nv))
    if connected_components(graph, directed=False)[0] != 1:
        raise ValueError("Disconnected scalp")
    euler = nv - len(np.unique(np.sort(edges, axis=1), axis=0)) + nf
    if euler != -1:
        raise ValueError("Unexpected skin genus")
    v0 = old["vertices"].copy()
    if c["smile_scale"] < 1.0:
        v0[4:6] = v0[0] + (v0[4:6] - v0[0]) * c["smile_scale"]
    extra = nf - 2392
    if not np.array_equal(np.delete(f, np.s_[2392:nf], axis=0), old["faces"]):
        raise ValueError("Original faces changed")
    orig = np.delete(x, np.s_[2358:nv], axis=1) * c["divisor"] + np.array(c["origin"])
    drift = float(abs(orig - v0).max())
    if drift > 2.0e-6:
        raise ValueError("Original registration changed")
    if not np.array_equal(l[:2358], old["lid"]):
        raise ValueError("Control masks changed")
    tex = m["_uv"][2392:nf]
    if tex.min(0)[:, 0].min() <= 1.0 or tex.max(0)[:, 0].max() >= 2.0:
        raise ValueError("Invalid tile")
    area = []
    for j in ((0, 1, 2), (0, 2, 3)):
        a, b, d = tex[:, j].transpose(1, 0, 2)
        area.append(np.linalg.det(np.stack([b - a, d - a], axis=1)))
    if np.min(area) <= 0.0:
        raise ValueError("UV flip")
    coords = x[:, q[2392:]]
    de = np.roll(coords, -1, axis=2) - coords
    lengths = np.linalg.norm(de, axis=3)
    local = np.cross(de, np.roll(de, -1, axis=2))
    dots = (normalize(local) * normalize(local.sum(2))[:, :, None]).sum(-1)
    if not np.isfinite(dots).all() or dots.min() <= 0:
        raise ValueError("Reversed new corner")
    sel = seam_indices(q[:2392], np.array(c["scalp_rim"]))
    n = normalize(normals(x[0], q))
    theta = np.rad2deg(np.arccos((n[sel] * n[2392:2448]).sum(1).clip(-1, 1)))
    stats = validate_prediction(m, x[0], f, l, 0, x)
    if not stats[3]:
        raise ValueError("Budget")
    return {
        "skin_quads": stats[1]["Skin"]["quads"],
        "added_quads": extra,
        "triangles": stats[2],
        "euler": euler,
        "boundaries": list(map(len, rings)),
        "max_coordinate_drift": drift,
        "min_uv_determinant": float(np.min(area)),
        "min_corner_cosine": float(dots.min()),
        "max_edge_ratio": float((lengths.max(2) / lengths.min(2)).max()),
        "rim_degrees": np.percentile(theta, [50, 90, 100]).tolist(),
        "actions": c["topology_policy"]["inserted"],
        "clipped_components": c["clipped"],
        "smile_scale": c["smile_scale"],
        "minimum_area_ratio": c["minimum_area_ratio"],
    }


def heldout():
    from .portable import ENCODER

    root = BASE / "identity_clean"
    info = read(BASE / "gabby_mid/source.json")
    if read(root / "capture.json")["source"] != info["source_sha256"]:
        raise ValueError("Unmatched capture")
    for i in range(224, 256):
        stem = f"frame_{i:04d}"
        with np.load(root / "patches" / (stem + ".npz")) as z:
            if (
                z["sha"].item()
                != hashlib.sha256((root / (stem + ".png")).read_bytes()).hexdigest()
                or z["encoder"].item() != ENCODER
            ):
                raise ValueError("Unmatched image")
            yield "gabby_" + str(i), z["patches"], info


def run():
    from itertools import chain

    from .sheet import generate

    prior = {r["key"]: r for r in read(BASE / "anime_rig/audit.json")["rows"]}
    models = {}
    for fold in ("six", "without_inspector"):
        with np.load(BASE / "anime_rig" / fold / "model.npz", allow_pickle=False) as z:
            models[fold] = dict(z)
    data = {}
    for file in ("completion", "policy"):
        with np.load(OUT / (file + ".npz"), allow_pickle=False) as z:
            data.update(dict(z))
    validation = OUT / "validation"
    validation.mkdir(exist_ok=True)
    rows = {}
    saved = False
    for k, x, credit in chain(examples(), heldout()):
        supplemental = k.startswith("gabby_")
        fold = "six" if supplemental else prior[k]["fold"]
        try:
            m, a, f, l = complete(x, models[fold], data)
        except ValueError as exc:
            if (
                supplemental
                and not str(exc).startswith("Unreliable eye or lip")
                or not supplemental
                and str(exc) != prior[k].get("error")
            ):
                raise
            rows[k] = {"error": str(exc)}
            continue
        m.update(
            input_credit=credit["credit"],
            input_source=credit["source_url"],
            input_license=credit["license"],
        )
        if supplemental:
            _, a0, f0, l0 = generate(x, models[fold])
            row = check(m, a, f, l, {"faces": f0, "vertices": a0, "lid": l0})
        else:
            with np.load(
                BASE / "anime_rig/validation" / (k + ".npz"), allow_pickle=False
            ) as old:
                row = check(m, a, f, l, {**old, "lid": models[fold]["lid"]})
        if not np.array_equal(
            np.delete(m["_uv"], np.s_[2392 : m["parts"][0][2]], axis=0),
            models[fold]["uv"],
        ):
            raise ValueError("Original UVs changed")
        rows[k] = row
        print(k, row["actions"], row["rim_degrees"], row["max_edge_ratio"], flush=True)
        meta = {i: m[i] for i in ("parts", "skin_region", "poses", "cranial")}
        np.savez(
            validation / (k + ".npz"), vertices=a, faces=f, lid=l, meta=json.dumps(meta)
        )
        if k in ("source_0", "inspector_0", "amarillo_front"):
            export(OUT / k, m, a[0], f, l, 0, a)
        if supplemental and not saved and len(row["actions"]) == 1:
            export(OUT / k, m, a[0], f, l, 0, a)
            row["review"] = True
            saved = True
    if set(rows) != set(prior) | {f"gabby_{i}" for i in range(224, 256)}:
        raise ValueError("Unexpected inventory")
    (OUT / "audit.json").write_text(json.dumps(rows, indent=2), encoding="utf8")


if __name__ == "__main__":
    run()
