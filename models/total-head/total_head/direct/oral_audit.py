"""Compare with ocular controls and rebuild original production rig exports."""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .mesh_io import export
from .ocular import OUT as SRC
from .oral import OUT, fit
from .transfer import read


def run():
    dest = OUT / "validation"
    dest.mkdir(parents=True, exist_ok=True)

    def apply(key):
        with np.load(SRC / "validation" / (key + ".npz")) as z:
            v = z["vertices"]
            f = z["faces"]
            l = z["lid"]
            meta = json.loads(z["meta"].item())
        review = key in {"source_0", "inspector_0", "gabby_230", "amarillo_front"}
        if review:
            meta = read(SRC / key / "head.json")
            for k in (
                "pose",
                "stats",
                "status",
                "note",
                "mesh_triangle_equivalent",
                "mesh_budget_pass",
                "engine_status",
            ):
                meta.pop(k, None)
            with np.load(SRC / key / "head.npz") as z:
                if not all(
                    np.array_equal(z[k], b)
                    for k, b in [
                        ("control_vertices", v),
                        ("faces_local", f),
                        ("lid", l),
                    ]
                ):
                    raise ValueError(key)
                meta["_uv"] = z["uv"]
        else:
            meta["changes"] = ""
        m, a, t, w = fit(meta, v, f, l)
        n = m["parts"][0][1]
        start = n + m["parts"][1][1]
        end = start + m["parts"][2][1]
        if (
            not np.array_equal(a[:, end:], v[:, end:])
            or not np.array_equal(a[:, n:start], v[:, n:start])
            or not np.array_equal(a[3, :n], v[3, :n])
        ):
            raise ValueError("Modified non-target controls")
        if (
            not np.array_equal(a[:, start:end, :2], v[:, start:end, :2])
            or np.ptp(a[:, start:end, 2] - v[:, start:end, 2]) > 2e-7
        ):
            raise ValueError("Arch distorted")
        if review:
            export(OUT / key, m, a[0], t, w, 0, a)
        label = {
            k: m[k]
            for k in ("parts", "poses", "skin_region", "cranial", "ocular", "oral")
        }
        np.savez(
            dest / (key + ".npz"), vertices=a, faces=t, lid=w, meta=json.dumps(label)
        )
        print(key, m["oral"]["arch_lift"], flush=True)
        return m["oral"]

    keys = list(read(SRC / "audit.json"))
    with ThreadPoolExecutor(max_workers=3) as pool:
        stats = dict(zip(keys, pool.map(apply, keys), strict=True))
    (OUT / "audit.json").write_text(json.dumps(stats, indent=2), encoding="utf8")


if __name__ == "__main__":
    run()
