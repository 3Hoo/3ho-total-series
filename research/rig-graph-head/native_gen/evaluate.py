import argparse
import json
from pathlib import Path
import sys
import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate import restore, decode
from codec import sha
from surface_metrics import compare_surface


def target(d):
    fan = np.diff(d["start"])
    anchor = np.repeat(np.arange(len(fan)), fan)[:, None]
    rel = d["rel"]
    return dict(
        vertices=d["v"],
        faces=np.c_[anchor, np.where(rel > 0, anchor + rel, -1)],
        role=d["role"],
        delta=d["d"],
        mask=d["m"],
    )


def audit(p):
    v = p["vertices"]
    f = p["faces"]
    edges = []
    areas = []
    for n in (3, 4):
        rows = f[f[:, 3] < 0, :3] if n == 3 else f[f[:, 3] >= 0]
        if not len(rows):
            continue
        seg = np.stack([rows, np.roll(rows, -1, axis=1)], axis=-1).reshape(-1, 2)
        edges.append(seg)
        vec = v[rows]
        ar = (
            np.linalg.norm(
                np.cross(vec[:, 1] - vec[:, 0], vec[:, 2] - vec[:, 0]), axis=1
            )
            / 2
        )
        if n == 4:
            ar += (
                np.linalg.norm(
                    np.cross(vec[:, 2] - vec[:, 0], vec[:, 3] - vec[:, 0]), axis=1
                )
                / 2
            )
        areas.append(ar)
    directed = np.concatenate(edges) if edges else np.empty((0, 2), int)
    edges, inv, cnt = np.unique(
        np.sort(directed, axis=1), axis=0, return_inverse=True, return_counts=True
    )
    used = np.unique(edges)
    n = len(v)
    components, idx = connected_components(
        coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), shape=(n, n)),
        directed=False,
    )
    bal = np.bincount(
        inv,
        weights=np.where(directed[:, 0] < directed[:, 1], 1, -1),
        minlength=len(edges),
    )
    return dict(
        vertices=n,
        faces=len(f),
        used_vertex_fraction=len(used) / n,
        boundary_fraction=float(np.mean(cnt == 1)) if len(edges) else None,
        nonmanifold_edge_fraction=float(np.mean(cnt > 2)) if len(edges) else None,
        inconsistent_winding_edges=int(np.sum((cnt == 2) & (bal != 0))),
        components_including_loose=int(components),
        largest_component_fraction=float(np.bincount(idx).max() / n),
        zero_area_faces=int((np.concatenate(areas) < 1e-11).sum()) if areas else 0,
        triangles=int((f[:, 3] < 0).sum()),
        quads=int((f[:, 3] >= 0).sum()),
        role_faces=np.bincount(p["role"], minlength=7).tolist(),
    )


def compare(p, t):
    if p["delta"].shape[1] != t["delta"].shape[1]:
        raise ValueError("incompatible checkpoint and target pose schemas")
    a = p["vertices"]
    b = t["vertices"]
    ab, ij = cKDTree(b).query(a)
    ba, ji = cKDTree(a).query(b)
    m = t["mask"]
    ds = []
    for k in range(t["delta"].shape[1]):
        active = m[:, k] & (np.linalg.norm(t["delta"][:, k], axis=1) > 1e-4)
        if np.any(active):
            truth = t["delta"][:, k]
            pred = p["delta"][ji, k] * p["mask"][ji, k, None]
            errors = np.linalg.norm(truth - pred, axis=1)
            known = m[:, k]
            ds.append(
                dict(
                    active=int(active.sum()),
                    known=int(known.sum()),
                    active_delta_mean_l2=float(errors[active].mean()),
                    active_no_motion_mean_l2=float(
                        np.linalg.norm(truth[active], axis=1).mean()
                    ),
                    known_delta_mean_l2=float(errors[known].mean()),
                    known_no_motion_mean_l2=float(
                        np.linalg.norm(truth[known], axis=1).mean()
                    ),
                )
            )
        else:
            ds.append(None)
    return dict(
        **compare_surface(p, t),
        symmetric_vertex_distance=float(0.5 * (ab.mean() + ba.mean())),
        target_to_pred_p95=float(np.quantile(ba, 0.95)),
        vertex_count_relative_error=float(abs(len(a) - len(b)) / len(b)),
        pose_proxy=ds,
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("pack", type=Path)
    p.add_argument("checkpoint", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    meta = json.loads((a.pack / "manifest.json").read_text("utf8"))
    net = restore(a.checkpoint)
    banks = {
        c["id"]: (
            np.load(a.pack / c["id"] / "tokens.npy"),
            target(dict(np.load(a.pack / c["id"] / "native.npz"))),
        )
        for c in meta["cases"]
    }
    train = [c["id"] for c in meta["cases"] if c["split"] == "train"]
    average_input = np.stack([banks[c][0].astype("f").mean(0) for c in train]).mean(0)
    average_head = decode(net, average_input)
    result = []
    for c in meta["cases"]:
        cid = c["id"]
        tokens, t = banks[cid]
        truth = audit(t)
        records = []
        for i, tok in enumerate(tokens):
            gen = decode(net, tok)
            gs = audit(gen)
            metric = compare(gen, t)
            candidates = [
                (tr, ti) for tr in train if tr != cid for ti in range(len(banks[tr][0]))
            ]
            q = tok.astype("f").mean(0)
            sim = lambda x: (
                np.dot(q, x) / (max(1e-8, np.linalg.norm(q) * np.linalg.norm(x)))
            )
            tr, ti = (
                max(
                    candidates,
                    key=lambda k: sim(banks[k[0]][0][k[1]].astype("f").mean(0)),
                )
                if candidates
                else (None, None)
            )
            baseline = compare(banks[tr][1], t) if tr else None
            records.append(
                dict(
                    view=i,
                    image_sha256=c["views"][i]["sha256"],
                    geometry=gs,
                    topology_screen=(
                        "reject"
                        if not gs["faces"]
                        or gs["nonmanifold_edge_fraction"]
                        or gs["inconsistent_winding_edges"]
                        or gs["used_vertex_fraction"] < 0.98
                        else "requires_motion_and_artist_review"
                    ),
                    **metric,
                    proposed=int(gen["proposed_faces"]),
                    in_range_distinct=int(gen["in_range_distinct_faces"]),
                    retrieved_from=tr,
                    retrieval=baseline,
                )
            )
            if i == 0:
                np.savez_compressed(a.out / (cid + ".npz"), **gen)
        result.append(
            dict(
                case=cid,
                family=c["family"],
                split=c["split"],
                native=truth,
                train_mean_image_control=compare(average_head, t),
                views=records,
            )
        )
        print(
            cid,
            c["split"],
            "symmetric vertex distance",
            np.mean([r["symmetric_vertex_distance"] for r in records]),
            flush=True,
        )
    out = {
        "checkpoint_sha256": sha(a.checkpoint),
        "manifest_sha256": sha(a.pack / "manifest.json"),
        "decoder": "prior mean, greedy categorical, counts predicted from RGB only",
        "distances": "canonical units: longest target bbox side = 2; no ICP; NN displacements are a proxy, not facial action or correspondences",
        "cases": result,
    }
    (a.out / "metrics.json").write_text(json.dumps(out, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
