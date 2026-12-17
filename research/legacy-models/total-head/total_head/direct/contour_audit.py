"""Rebuild the approved 51 views from paired features, retaining failures and all control keys."""

import json
from concurrent.futures import ThreadPoolExecutor
from itertools import chain

import numpy as np

from .audit_sheet import examples
from .contour import OUT, build
from .cranial_audit import heldout
from .mesh_io import export, validate_prediction
from .transfer import BASE, read


def run(root=OUT, assembler=build):
    models = {}
    for name in ("six", "without_inspector"):
        with (
            np.load(BASE / "anime_rig" / name / "model.npz") as src,
            np.load(OUT / name / "model.npz") as net,
        ):
            models[name] = (dict(src), dict(net))
        if root != OUT:
            with np.load(BASE / "profile_fit" / name / "model.npz") as section:
                models[name] += (dict(section),)
            if root.name == "aperture":
                with (
                    np.load(root / name / "model.npz") as eye,
                    np.load(root / name / "local.npz") as local,
                ):
                    models[name] += ({**eye, **local},)
    data = {}
    for file in ["completion", "policy"]:
        with np.load(BASE / "cranial" / (file + ".npz")) as z:
            data.update(dict(z))
    prior = read(BASE / "cranial/audit.json")
    dest = root / "validation"
    dest.mkdir(exist_ok=True, parents=True)

    def one(row):
        key, x, credit = row
        fold = "without_inspector" if key.startswith("inspector") else "six"
        model, net, *extra = models[fold]
        if key.startswith(("inspector", "amarillo")) and any(
            c["source_sha256"] == credit["source_sha256"]
            for c in json.loads(net["credits"].item())
        ):
            raise ValueError("Evaluation leakage")
        try:
            m, a, f, l = assembler(x, model, data, net, *extra)
        except ValueError as exc:
            print(key, str(exc), flush=True)
            return key, {"error": str(exc)}
        m.update(
            input_credit=credit["credit"],
            input_source=credit["source_url"],
            input_license=credit["license"],
        )
        if not validate_prediction(m, a[0], f, l, 0, a)[3]:
            raise ValueError("Mesh budget")
        with np.load(BASE / "oral/validation" / (key + ".npz")) as old:
            if not np.array_equal(f, old["faces"]) or not np.array_equal(l, old["lid"]):
                raise ValueError("Differing topology " + key)
        if key in ("source_0", "amarillo_front", "inspector_0", "gabby_230"):
            with np.load(BASE / "oral" / key / "head.npz") as z:
                if not np.array_equal(z["uv"], m["_uv"]):
                    raise ValueError("Chart mismatch")
            export(root / key, m, a[0], f, l, 0, a)
        label = {
            i: m[i]
            for i in (
                "parts",
                "skin_region",
                "poses",
                "sheet_fit",
                "cranial",
                "ocular",
                "oral",
                "contour",
            )
        }
        if "profile_fit" in m:
            label["profile_fit"] = m["profile_fit"]
        if "aperture" in m:
            label["aperture"] = m["aperture"]
        np.savez(
            dest / (key + ".npz"), vertices=a, faces=f, lid=l, meta=json.dumps(label)
        )
        print(key, m["sheet_fit"]["gain"], flush=True)
        return key, {
            "fold": fold,
            "minimum_area_ratio": m["oral"]["minimum_area_ratio"],
            "gain": m["sheet_fit"]["gain"],
            "smile": m["cranial"]["smile_scale"],
        }

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = dict(pool.map(one, chain(examples(), heldout())))
    (root / "audit.json").write_text(json.dumps(results, indent=2), encoding="utf8")
    if results.keys() != prior.keys() or any(
        r.get("error") != prior[k].get("error") for k, r in results.items()
    ):
        raise ValueError("Different rejections")


if __name__ == "__main__":
    run()
