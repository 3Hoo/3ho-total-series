"""Bind verified native controls and audit data into a self-contained 3D inspection page."""

import base64
import json
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parents[1] / "runs/direct"
OUT = BASE / "local_eval"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def encode(a):
    return base64.b64encode(np.ascontiguousarray(a).tobytes()).decode("ascii")


def pack(name, summary):
    folder = OUT / name
    meta = read(folder / "head.json")
    replay = read(folder / "driver_replay.json")
    checks = read(folder / "roundtrip.json")
    contacts = read(folder / "contacts.json")
    if (
        len(replay) != 45
        or max(replay.values()) > 2e-6
        or len(checks) != 9
        or any(g["max_error"] > 1e-6 for g in checks.values())
    ):
        raise ValueError(name)
    if any(
        contacts[k]
        for k in ("lost_pairs", "added_pairs", "new_contacts", "lost_contacts")
    ):
        raise ValueError("Changed strip contacts")
    for group in (
        "Teeth.Upper/Teeth.Lower",
        "Cornea.L/Cornea.R",
        "Eye.L/Eye.R",
        "Eye.L/Cornea.R",
        "Eye.R/Cornea.L",
    ):
        if contacts["after_counts"].get(group):
            raise ValueError("Clearance failure")
    for filename in ("head.blend", "isotropic.blend", "isotropic.png", "head.obj"):
        if not (folder / filename).is_file():
            raise FileNotFoundError(filename)
    with np.load(folder / "head.npz", allow_pickle=False) as z:
        v = z["control_vertices"]
        f = z["faces_local"].copy()
        w = z["lid"].copy()
    i = j = 0
    colors = {
        "Skin": [0.87, 0.72, 0.6],
        "Brow": [0.27, 0.19, 0.16],
        "Eye": [0.8, 0.85, 0.83],
        "Cornea": [0.8, 0.89, 0.88],
        "Teeth": [0.96, 0.9, 0.8],
    }
    color = []
    lines = set()
    tri = []
    new = set()
    extra = meta["ring_policy"]["added"]
    for key, n, m in meta["parts"]:
        tint = np.tile(np.array(colors[key.split(".")[0]], np.float32), (n, 1))
        if key == "Skin":
            area = np.array(
                [
                    [0.22, 0.67, 0.71],
                    [0.34, 0.5, 0.74],
                    [0.22, 0.67, 0.71],
                    [0.34, 0.5, 0.74],
                    [0.78, 0.38, 0.34],
                    [0.72, 0.33, 0.3],
                    [0.66, 0.24, 0.29],
                ]
            )
            label = w.argmax(1)
            amount = w.max(1)[:, None].clip(0, 0.86)
            tint = tint * (1.0 - amount) + area[label] * amount
        for face in f[j : j + m]:
            ids = (face[face >= 0] + i).tolist()
            tri.append(ids[:3])
            if len(ids) == 4:
                tri.append([ids[0], ids[2], ids[3]])
            for a, b in zip(ids, ids[1:] + ids[:1], strict=True):
                pair = (min(a, b), max(a, b))
                if key == "Skin" and min(pair) >= n - extra:
                    new.add(pair)
                else:
                    lines.add(pair)
        color.extend(tint)
        i += n
        j += m
    if len(new) != extra:
        raise ValueError("Incomplete new loops")
    row = next(r for r in summary if r["name"] == name)
    if name.startswith("frame_"):
        src = "../vincent/" + name + ".png"
    else:
        src = (
            "../../../research/rig-graph-head/data/paired-native-v1/"
            + name.split("_")[0]
            + "-v1/view-front.png"
        )
    if not (OUT / src).is_file():
        raise FileNotFoundError(src)
    return {
        "folder": name,
        "label": name.replace("_front", "").title()
        if not name.startswith("frame_")
        else "Vincent " + name[-4:],
        "input": src,
        "poses": meta["poses"],
        "activation": meta["pose"],
        "predicted": meta["predicted_pose"],
        "quads": meta["stats"]["Skin"]["quads"],
        "triangles": meta["mesh_triangle_equivalent"],
        "added": extra,
        "loops": row["loops"],
        "credit": meta.get("input_credit", meta["credit"]),
        "url": meta.get("input_source", meta["source_url"]),
        "v": encode(v.astype("<f4")),
        "c": encode(np.asarray(color, "<f4")),
        "f": encode(np.array(tri, "<u2")),
        "wire": encode(np.array(sorted(lines), "<u2")),
        "edits": encode(np.array(sorted(new), "<u2")),
    }


def main():
    frames = [
        "jay_front",
        "ellie_front",
        "rex_front",
        "phil_front",
        "victoria_front",
        "frame_0255",
        "frame_0279",
        "frame_0268",
    ]
    info = read(OUT / "local.json")
    payload = [pack(name, info["rows"]) for name in frames]
    page = Path(__file__).with_name("direct_ring_view.html").read_text(encoding="utf8")
    (OUT / "review.html").write_text(
        page.replace(
            "/*MESHES*/[]",
            json.dumps(payload, ensure_ascii=False).replace("</", "<\\/"),
        ),
        encoding="utf8",
    )
    print(OUT / "review.html", len(frames))


if __name__ == "__main__":
    main()
