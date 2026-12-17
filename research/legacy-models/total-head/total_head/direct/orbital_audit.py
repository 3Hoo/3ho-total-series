"""Replay fixed predictions from the two prior assemblies on the same licensed inputs."""

import json
from concurrent.futures import ThreadPoolExecutor
from itertools import chain

import numpy as np

from .aperture import predict
from .audit_sheet import examples
from .cranial_audit import heldout
from .mesh_io import export
from .orbital import OUT, refine
from .transfer import BASE, read


def run(output=OUT):
    sagittal = output.name == "sagittal"
    brow = output.name == "brow"
    if brow:
        from .brow import predict as estimate
        from .brow import refine as adjust
    elif sagittal:
        from .sagittal import predict as estimate
        from .sagittal import refine as adjust
    else:
        adjust, estimate = refine, predict
    previous = BASE / ("sagittal" if brow else "orbital" if sagittal else "canthus")
    accepted = read(previous / "audit.json")
    dest = output / "validation"
    dest.mkdir(exist_ok=True, parents=True)
    models = {}
    for fold in ("six", "without_inspector"):
        with (
            np.load(output / fold / "model.npz") as z,
            np.load(BASE / "aperture" / fold / "model.npz") as old,
        ):
            if z["credits"].item() != old["credits"].item():
                raise ValueError("Different fold")
            models[fold] = dict(z)
        if brow:
            for key, stage in [("eye", "aperture"), ("brow", "brow")]:
                with np.load(BASE / stage / fold / "local.npz") as local:
                    models[fold][key] = local["detector"]
    samples = ("inspector_0", "source_0", "amarillo_front", "gabby_230")

    def one(row):
        k, x, source = row
        if k not in accepted:
            return None
        fold = "without_inspector" if k.startswith("inspector_") else "six"
        model = models[fold]
        if k.startswith(("inspector", "amarillo")) and any(
            c["source_sha256"] == source["source_sha256"]
            for c in json.loads(model["credits"].item())
        ):
            raise ValueError("Evaluation leakage")
        with (
            np.load(previous / "validation" / (k + ".npz")) as z,
            np.load(BASE / "aperture/validation" / (k + ".npz")) as old,
        ):
            m = json.loads(z["meta"].item())
            a, f, l, uv, raw = (
                z["vertices"],
                z["faces"],
                z["lid"],
                z["uv"],
                old["vertices"],
            )
            if (
                m["canthus"] != accepted[k]
                or not (sagittal or brow)
                and not np.array_equal(raw[:, :2358], a[:, :2358])
            ):
                raise ValueError("Wrong assembly")
        if k in samples:
            m = read(previous / k / "head.json")
            for field in (
                "pose",
                "stats",
                "status",
                "note",
                "mesh_triangle_equivalent",
                "mesh_budget_pass",
                "engine_status",
            ):
                m.pop(field, None)
        m["_uv"] = uv
        target = estimate(x, model)
        if brow:
            meta, b, g, w = adjust(m, a, f, l, target)
            i = j = p = 0
            for (name, n, c), (name2, n2, c2) in zip(
                m["parts"], meta["parts"], strict=True
            ):
                is_brow = name.startswith("Brow.")
                if name != name2 or n2 != n + 4 * int(is_brow) or c != c2:
                    raise ValueError("Unexpected layout")
                if is_brow:
                    if (g[p : p + c] < 0).any():
                        raise ValueError("Missing brow quad")
                elif not np.array_equal(a[:, i : i + n], b[:, j : j + n]):
                    raise ValueError("Non-brow motion")
                keep = slice(p + 4 * int(is_brow), p + c)
                if not np.array_equal(g[keep], f[keep]) or not np.array_equal(
                    meta["_uv"][keep], uv[keep]
                ):
                    raise ValueError("Unrelated UV or topology change")
                i += n
                j += n2
                p += c
            if not np.array_equal(l, w):
                raise ValueError("Lid drift")
        elif sagittal:
            meta, b, g, w = adjust(m, a, f, l, target)
            if not np.array_equal(b[:, :, [0, 2]], a[:, :, [0, 2]]):
                raise ValueError("Planar drift")
        else:
            meta, b, g, w = adjust(m, a, f, l, raw, target)
        if not brow and not all(
            np.array_equal(i, j) for i, j in ((g, f), (w, l), (meta["_uv"], uv))
        ):
            raise ValueError("Layout drift")
        if k in samples:
            export(output / k, meta, b[0], g, w, 0, b)
        detail = {
            i: meta[i]
            for i in (
                "parts",
                "poses",
                "cranial",
                "oral",
                "aperture",
                "canthus",
                "orbital",
                *(["sagittal"] if sagittal or brow else []),
                *(["brow"] if brow else []),
                "skin_region",
            )
        }
        np.savez(
            dest / (k + ".npz"),
            vertices=b,
            faces=g,
            lid=w,
            uv=meta["_uv"],
            meta=json.dumps(detail),
        )
        print(
            k,
            meta[output.name]["gain"],
            meta["orbital"]["tip_recovery"],
            meta[output.name].get("last_rejection" if brow else "previous_rejection"),
            flush=True,
        )
        return k, meta["canthus"]

    with ThreadPoolExecutor(3) as pool:
        report = dict(r for r in pool.map(one, chain(examples(), heldout())) if r)
    if report.keys() != accepted.keys() or len(report) != 48:
        raise ValueError("Incomplete population")
    (output / "audit.json").write_text(json.dumps(report, indent=2), encoding="utf8")


if __name__ == "__main__":
    run()
