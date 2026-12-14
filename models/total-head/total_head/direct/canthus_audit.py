"""Audit from the preceding model's fixed approved image predictions."""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from .aperture import OUT as SRC
from .canthus import OUT, refine
from .cranial_fit import boundaries
from .mesh_io import export
from .transfer import read


def verify(m, b, f, l, tex, old, v, q, w, prior):
    i = j = h = offset = 0
    for (name, n, c), (old_name, n0, c0) in zip(m["parts"], old["parts"], strict=True):
        if old_name != name:
            raise ValueError("Changed part ordering")
        ids = f[j : j + c]
        if name in ("Lash.R", "Lash.L"):
            a = ids[ids[:, 3] >= 0]
            edges = np.vstack(
                [
                    ids[:, :2],
                    ids[:, 1:3],
                    a[:, 2:],
                    a[:, [3, 0]],
                    ids[ids[:, 3] < 0][:, [2, 0]],
                ]
            )
            g = coo_matrix((np.ones(len(edges)), edges.T), shape=(n, n))
            count, labels = connected_components(g, directed=False)
            if (
                count != 3
                or np.any(
                    labels[np.array(m["canthus"]["roots"][name[-1]])] != labels[0]
                )
                or (labels == labels[0]).sum() != 159
                or list(map(len, boundaries(ids))) != [58, 12, 12]
            ):
                raise ValueError("Detached lash roots")
        else:
            if not np.array_equal(
                ids[:c0], q[offset : offset + c0]
            ) or not np.array_equal(tex[j : j + c0], prior[offset : offset + c0]):
                raise ValueError("Changed original charts")
            if name not in ("Eye.L", "Eye.R", "Highlight.R") and not np.array_equal(
                b[:, i : i + n0], v[:, h : h + n0]
            ):
                raise ValueError("Unrelated deformation " + name)
            if name == "Skin":
                if list(map(len, boundaries(ids))) != [
                    32,
                    28,
                    28,
                ] or not np.array_equal(l[: len(w)], w):
                    raise ValueError("Broken skin rim")
                chart = tex[j + c0 : j + c][ids[c0:] >= 0]
                if (
                    chart[:, 0].min() < 1
                    or chart[:, 0].max() > 2
                    or chart[:, 1].min() <= 0.16
                    or chart[:, 1].max() >= 0.29
                ):
                    raise ValueError("UV packing")
        i += n
        j += c
        h += n0
        offset += c0


def run():
    keys = [k for k, v in read(SRC / "audit.json").items() if "error" not in v]
    if len(keys) != 48:
        raise ValueError("Changed population")
    dest = OUT / "validation"
    dest.mkdir(exist_ok=True, parents=True)
    samples = ("inspector_0", "source_0", "amarillo_front", "gabby_230")
    charts = {}
    for k in samples:
        with np.load(SRC / k / "head.npz") as z:
            charts[z["faces_local"].tobytes()] = z["uv"]

    def one(k):
        with np.load(SRC / "validation" / (k + ".npz")) as z:
            v = z["vertices"]
            q = z["faces"]
            w = z["lid"]
            old = json.loads(z["meta"].item())
        old["changes"] = ""
        if k in samples:
            old = read(SRC / k / "head.json")
            for label in (
                "pose",
                "stats",
                "status",
                "note",
                "mesh_triangle_equivalent",
                "mesh_budget_pass",
                "engine_status",
            ):
                old.pop(label, None)
            with np.load(SRC / k / "head.npz") as z:
                if not np.array_equal(z["control_vertices"], v) or not np.array_equal(
                    z["faces_local"], q
                ):
                    raise ValueError(k)
        old["_uv"] = charts[q.tobytes()]
        m, b, f, l = refine(old, v, q, w)
        verify(m, b, f, l, m["_uv"], old, v, q, w, old["_uv"])
        if k in samples:
            export(OUT / k, m, b[0], f, l, 0, b)
        meta = {
            key: m[key]
            for key in (
                "parts",
                "poses",
                "cranial",
                "oral",
                "aperture",
                "canthus",
                "skin_region",
            )
        }
        np.savez(
            dest / (k + ".npz"),
            vertices=b,
            faces=f,
            lid=l,
            uv=m["_uv"],
            meta=json.dumps(meta),
        )
        print(k, m["canthus"]["minimum_area_ratio"], flush=True)
        return k, m["canthus"]

    with ThreadPoolExecutor(3) as pool:
        report = dict(pool.map(one, keys))
    (OUT / "audit.json").write_text(json.dumps(report, indent=2), encoding="utf8")


if __name__ == "__main__":
    run()
