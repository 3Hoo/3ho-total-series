"""Read-only intake. No remeshing, welding, synthetic labels or generated assets."""

import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
GABBY = ROOT.parent / "rig-graph-head/runs/sheet-eye-intake"
SHA = "80e0c2e8a7d97746bfa192104f07d36caecd32ff4bfc423f2a7ddbefacc065c4"
POSES = (
    "Neutral",
    "Blink_L",
    "Blink_R",
    "BrowUp_L",
    "BrowUp_R",
    "JawOpen",
    "Smile_L",
    "Smile_R",
    "LookLeft",
    "LookRight",
    "LookUp",
    "LookDown",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def validate_sources(sources):
    """Check admission metadata before reading geometry. Preserve the local no-train split."""
    seen = set()
    for m in sources:
        family = m["family"]
        if family in seen:
            raise ValueError(
                f"Repeated family {family}, group views in one training pack"
            )
        seen.add(family)
        if family in {
            "studio-sprite-fright",
            "studio-rain",
            "studio-snow",
            "amarillo-blender-chan-original",
            "coloso_park_stylec",
        }:
            raise ValueError(f"Reserved family {family}")
        if (
            m["license"] not in {"CC0-1.0", "MIT", "CC-BY-4.0"}
            or not m.get("credit")
            or not m.get("source_url")
        ):
            raise ValueError(f"Training rights not established for {family}")
        admitted = {
            "keiichiisozaki-komachi": "99240161060510cbefaa03e19b63ab28c3bd23356316c0edfb493b39a65a6cc1",
            "blender-studio-settlers-gabby": SHA,
            "studio-vincent": "4b616d0f39c1e9b7547218d481c2b3486562005b35594ab8488735d47b2b79c0",
            "studio-charge": "1c6663da0a2e9d6822978467c244e9186edc76083bae2414e02f9e695e711f7b",
        }
        if family in admitted:
            if m["source_sha256"] != admitted[family]:
                raise ValueError("Changed production source")
        elif not (
            m.get("production_review")
            and m.get("training_rights_evidence")
            and m.get("split") == "train"
        ):
            raise ValueError("Additional sources need quality and usage evidence")
        if not m["train"] or set(m["train"]) & set(m["view_dev"]):
            raise ValueError("Missing or overlapping views")
        if m["poses"][0] != "Neutral" or m["parts"][0][0] != "Skin":
            raise ValueError("Expected neutral pose and skin first")


def rgb(path):
    with Image.open(path) as im:
        a = np.array(im.convert("RGB").resize((192, 192), Image.Resampling.LANCZOS))
    return torch.from_numpy(a).permute(2, 0, 1).float() / 127.5 - 1


def prepare_gabby(mid=False):
    report = read_json(GABBY / "intake-report.json")
    case = GABBY / report["accepted"]["case_path"]
    review = GABBY / "review" / case.name
    info = read_json(case / "case.json")
    tech = read_json(review / "technical.json")
    approval = read_json(review / "approval.json")
    with (GABBY / report["accepted"]["source_path"]).open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if (
        digest != SHA
        or tech["sha256"] != SHA
        or any(
            x["source_sha256"] != SHA or x["license"] != "CC-BY-4.0"
            for x in (info, approval, report["accepted"])
        )
        or info["qualification"] != "reviewed and accepted"
        or approval["qualification"] != info["qualification"]
    ):
        raise ValueError("Source or admission changed")
    with (
        np.load(case / "target.npz", allow_pickle=False) as z,
        np.load(case / "target_extra.npz", allow_pickle=False) as e,
    ):
        v, f = z["vertices"], z["faces"]
        delta = np.concatenate([z["delta"][:, :2], e["delta"][:, :2]], axis=1)
        masks = np.concatenate([z["mask"][:, :2], e["mask"][:, :2]], axis=1)
        if not np.array_equal(masks, np.any(delta != 0, axis=-1)):
            raise ValueError("Unsupported movements")
    names = {
        "GEO-Head": "Skin",
        "GEO-Nose": "Nose",
        "GEO-Freckles": "Freckles",
        "GEO-Eyebrows": "Brow",
        "CUR-mouth": "Mouth",
        **{
            f"CUR-{src}.{side}": f"{dst}.{side}"
            for side in "LR"
            for src, dst in (("eye_white", "Eye"), ("eyelash", "Lash"))
        },
    }
    out = ROOT / "runs/direct" / ("gabby_mid" if mid else "gabby")
    if mid:
        with np.load(out / "native.npz", allow_pickle=False) as cage:
            native = cage["vertices"]
            for key, interval in zip(cage["names"], cage["ranges"], strict=True):
                spec = tech["native_surfaces"][key]
                if not key.startswith("CUR-eyelash"):
                    a, b = spec["range_vertex"]
                    ref = np.concatenate([v[None], v[None] + delta.transpose(1, 0, 2)])
                    if not np.allclose(
                        ref[:, a:b], native[:, slice(*interval)], atol=3e-6
                    ):
                        raise ValueError(f"Non-lash drift on {key}")
                spec["range_vertex"] = interval
            v = native[0]
            delta = (native[1:] - v).transpose(1, 0, 2)
            f = cage["faces"]
            if 2 * len(f) - np.sum(f[:, 3] < 0) > 13500:
                raise ValueError("Triangle-equivalent budget exceeded")
    slots = {}
    for key, spec in tech["native_surfaces"].items():
        idx = np.arange(*spec["range_vertex"])
        name = names[key]
        if name == "Brow":
            slots["Brow.L"] = idx[v[idx, 0] > 0]
            slots["Brow.R"] = idx[v[idx, 0] < 0]
        else:
            slots[name] = idx
    center = (v.max(0) + v.min(0)) / 2
    scale = np.ptp(v, axis=0).max() / 2
    all_v = (
        np.concatenate([v[None], v[None] + delta.transpose(1, 0, 2)]) - center
    ) / scale
    parts, ordered, local = [], [], []
    for name, idx in slots.items():
        remap = np.full(len(v) + 1, -1, dtype=np.int64)
        remap[idx] = np.arange(len(idx))
        faces = f[np.isin(f[:, 0], idx)]
        if not len(faces) or not np.array_equal(remap[faces] < 0, faces < 0):
            raise ValueError(f"Invalid slot boundary {name}")
        parts.append((name, len(idx), len(faces)))
        ordered.append(all_v[:, idx])
        local.append(remap[faces])
    if sum(map(len, local)) != len(f) or not np.array_equal(
        np.sort(np.concatenate(list(slots.values()))), np.arange(len(v))
    ):
        raise ValueError("Incomplete partition")
    train = [case / f"view-{s}.png" for s in ("front", "left", "right")]
    train += [
        review / f"pose-{s}.png" for s in ("blink.L", "blink.R", "brow.L", "brow.R")
    ]
    dev = [case / "view-profile.png"]
    out.mkdir(exist_ok=True, parents=True)
    meta = {
        k: info[k]
        for k in ("id", "family", "source_sha256", "source_url", "license", "credit")
    }
    meta.update(
        parts=parts,
        center=center.tolist(),
        scale=float(scale),
        poses=POSES[:5],
        train=[p.name for p in train],
        view_dev=[p.name for p in dev],
        changes="Canonical normalization, anatomical brow split, local indices, native control sampling. No independent lid.",
    )
    if mid:
        meta["changes"] += " Native lash cage before subdivision."
    np.savez_compressed(
        out / "pack.npz",
        vertices=np.concatenate(ordered, 1),
        faces=np.concatenate(local),
        images=torch.stack([rgb(p) for p in train + dev]).numpy(),
        labels=np.array([0, 0, 0, 1, 2, 3, 4, 0], dtype=np.int64),
    )
    (out / "source.json").write_text(json.dumps(meta, indent=2), encoding="utf8")
    print(meta)


def prepare_einar():
    out = ROOT / "runs/direct/einar"
    meta = read_json(out / "native.json")
    if (
        meta["source_sha256"]
        != "1c6663da0a2e9d6822978467c244e9186edc76083bae2414e02f9e695e711f7b"
    ):
        raise ValueError("Source mismatch")
    train = ["N_0.png", "N_33.png", "N_-33.png", "L_0.png", "R_0.png"]
    dev = ["N_64.png"]
    meta.update(train=train, view_dev=dev)
    images = torch.stack([rgb(out / p) for p in train + dev])
    with np.load(out / "native.npz", allow_pickle=False) as z:
        vertices = z["vertices"]
        start = 0
        for name, n, nf in meta["parts"]:
            v = vertices[:, start : start + n]
            if name.endswith((".L", ".R")) and (
                abs(v[0, :, 2].mean()) > 0.55
                or np.sign(v[0, :, 0].mean()) != (1 if name.endswith(".L") else -1)
            ):
                raise ValueError(f"Misaligned {name}")
            start += n
        if not np.isfinite(vertices).all() or abs(vertices).max() > 1.00001:
            raise ValueError("Invalid coordinates")
        for idx in (1, 2):
            dz = (vertices[idx] - vertices[0])[: len(z["lid"]), 2]
            if dz[z["lid"][:, 2 * (idx - 1)] > 0.5].mean() >= -0.005:
                raise ValueError("Missing upper lid motion")
        if "radius" in z:
            meta["radius_count"] = len(z["radius"])
            out = out.parent / "einar_groom"
            out.mkdir(exist_ok=True)
        np.savez_compressed(
            out / "pack.npz",
            **z,
            images=images.numpy(),
            labels=np.array([0, 0, 0, 1, 2, 0], np.int64),
        )
    (out / "source.json").write_text(json.dumps(meta), encoding="utf8")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--einar", action="store_true")
    parser.add_argument("--mid", action="store_true")
    args = parser.parse_args()
    if args.einar:
        prepare_einar()
    else:
        prepare_gabby(args.mid)
