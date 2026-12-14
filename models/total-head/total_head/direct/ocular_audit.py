"""Reuse only verified parent predictions and check all preserved corner UV coordinates."""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .cranial_fit import boundaries
from .mesh_io import export
from .ocular import BASE, OUT, seat
from .transfer import read

SRC = BASE / "cranial"


def run():
    inventory = read(SRC / "audit.json")
    views = {
        "source_0",
        "amarillo_front",
        "inspector_0",
        next(k for k, r in inventory.items() if r.get("review")),
    }
    validation = OUT / "validation"
    validation.mkdir(exist_ok=True, parents=True)
    charts = {}
    for view in views:
        with np.load(SRC / view / "head.npz") as z:
            charts[z["faces_local"].tobytes()] = z["uv"]

    def one(key):
        with np.load(SRC / "validation" / (key + ".npz")) as z:
            v = z["vertices"]
            f = z["faces"]
            l = z["lid"]
            m = json.loads(z["meta"].item())
        if key in views:
            m = read(SRC / key / "head.json")
            for k in (
                "pose",
                "stats",
                "status",
                "note",
                "mesh_triangle_equivalent",
                "mesh_budget_pass",
                "engine_status",
            ):
                m.pop(k, None)
            with np.load(SRC / key / "head.npz") as z:
                if not np.array_equal(z["control_vertices"], v) or not np.array_equal(
                    z["faces_local"], f
                ):
                    raise ValueError(key)
                m["_uv"] = z["uv"]
        else:
            m.update(
                source_sha256="99240161060510cbefaa03e19b63ab28c3bd23356316c0edfb493b39a65a6cc1",
                materials=[20] * 4 + [21] * 10,
                changes="",
            )
            m["_uv"] = charts[f.tobytes()]
        meta, a, t, weights = seat(m, v, f, l)
        n = m["parts"][0][1]
        allowed = np.zeros((12, n), bool)
        allowed[1] = l[:, :2].max(1) > 0.5
        allowed[2] = l[:, 2:4].max(1) > 0.5
        if not np.array_equal(
            a[:, :n][~allowed], v[:, :n][~allowed]
        ) or not np.array_equal(l, weights):
            raise ValueError("Changed skin outside the blink boundary")
        meta["ocular"]["lid_change"] = float(abs(a[:, :n] - v[:, :n]).max())
        if len(t) != len(f) or a.shape[1] != v.shape[1] + 12:
            raise ValueError("Changed budget")
        j = 0
        for name, _, count in meta["parts"]:
            if name.startswith(("Eye.", "Lash.Lower.")):
                expected = 25 if name.startswith("Lash.Lower.") else 28
                if list(map(len, boundaries(t[j : j + count]))) != [expected]:
                    raise ValueError("Irregular boundary")
            j += count

        def rows(texture):
            return np.sort(
                np.ascontiguousarray(texture)
                .reshape(len(texture), -1)
                .view("V32")
                .ravel()
            )

        if not np.array_equal(rows(meta["_uv"]), rows(m["_uv"])):
            raise ValueError("Changed corner charts")
        if key in views:
            export(OUT / key, meta, a[0], t, weights, 0, a)
        label = {
            k: meta[k] for k in ("parts", "poses", "skin_region", "cranial", "ocular")
        }
        np.savez(
            validation / (key + ".npz"),
            vertices=a,
            faces=t,
            lid=weights,
            meta=json.dumps(label),
        )
        print(key, meta["ocular"]["minimum_area_ratio"], flush=True)
        return meta["ocular"]

    valid = [k for k, r in inventory.items() if "error" not in r]
    with ThreadPoolExecutor(max_workers=3) as workers:
        results = dict(zip(valid, workers.map(one, valid), strict=True))
    (OUT / "audit.json").write_text(json.dumps(results, indent=2), encoding="utf8")


if __name__ == "__main__":
    run()
