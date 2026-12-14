"""Komachi facial assembly, from the artist's public CC BY GLB. Preserve native boundaries."""

import functools
import json
import operator

import numpy as np

from .artist import RELEASES, ArtistSource
from .data import ROOT, rgb
from .infer import topology_stats

CODE = "0e89f327"
OUT = ROOT / "runs/direct/komachi"
NAMES = {
    20: {0: "Skin", 1: "Teeth.Upper", 2: "Teeth.Lower", 3: "Tongue"},
    21: {
        "Brow.R": [4],
        "Brow.L": [19],
        "Eye.R": [2],
        "Eye.L": [18],
        "Iris.R": [7, 10],
        "Iris.L": [23, 25],
        "Highlight.R": [8, 11, 12, 13, 15, 17],
        "Highlight.L": [24, 26, 27, 29, 30],
        "Lash.R": [0, 1, 3, 5, 6, 9, 14, 16],
        "Lash.L": [20, 21, 22, 28, 31, 32, 33, 34],
    },
}
ANGLES = [0, -18, 18, -34, 34, -50, 50, -64, 64]


def pair_faces(v, t, uv):
    """Only rejoin adjacent authored primitive rows sharing a reverse edge and UVs.
    Use that edge as diagonal 0-2 so splitting reproduces the exact GLB triangles.
    """
    result = []
    tex = []
    i = 0
    while i < len(t):
        a = t[i].tolist()
        tri = a + [-1]
        coords = np.vstack([uv[i], uv[i, 2]])
        if i + 1 < len(t):
            b = t[i + 1].tolist()
            common = set(a) & set(b)
            if len(common) == 2 and all(
                np.array_equal(uv[i, a.index(k)], uv[i + 1, b.index(k)]) for k in common
            ):
                j = next(q for q, k in enumerate(a) if k not in common)
                l = next(q for q, k in enumerate(b) if k not in common)
                q = [a[j - 1], a[j], a[(j + 1) % 3], b[l]]
                if q[0] == b[(l + 1) % 3] and q[2] == b[l - 1]:
                    p = v[q]
                    e = np.roll(p, -1, axis=0) - p
                    n = np.cross(e, np.roll(e, -1, axis=0))
                    if np.min(n @ n.sum(0)) > 0:
                        tri = q
                        coords = np.stack(
                            [uv[i, j - 1], uv[i, j], uv[i, (j + 1) % 3], uv[i + 1, l]]
                        )
                        i += 1
        result.append(tri)
        tex.append(coords)
        i += 1
    return np.asarray(result), np.asarray(tex)


def verify_split(t, uv, q, corners):
    idx = 0
    for row, tex in zip(q, corners, strict=True):
        for k in [[0, 1, 2], [0, 2, 3]] if row[-1] >= 0 else [[0, 1, 2]]:
            order = np.roll(np.arange(3), -int(np.flatnonzero(t[idx] == row[0])[0]))
            if not np.array_equal(row[k], t[idx, order]) or not np.array_equal(
                tex[k], uv[idx, order]
            ):
                raise ValueError("Lost original winding or UV")
            idx += 1
    if idx != len(t):
        raise ValueError("Triangle count mismatch")


def capture():
    src = ArtistSource(CODE)
    OUT.mkdir(exist_ok=True, parents=True)
    surfaces = {}
    for mesh in src.meshes:
        comps = {k: (v, t, uv) for k, v, t, uv, _ in src.components(mesh)}
        groups = (
            {label: [k] for k, label in NAMES[20].items()} if mesh == 20 else NAMES[21]
        )
        if sorted(functools.reduce(operator.iadd, groups.values(), [])) != sorted(
            comps
        ):
            raise ValueError("Unreviewed component")
        for name, indices in groups.items():
            vv, ff, uu = [], [], []
            for idx in indices:
                v, t, uv = comps[idx]
                q, c = pair_faces(v, t, uv)
                verify_split(t, uv, q, c)
                offset = sum(map(len, vv))
                ff.append(np.where(q < 0, -1, q + offset))
                vv.append(v)
                uu.append(c)
            surfaces[name] = (
                np.concatenate(vv),
                np.concatenate(ff),
                np.concatenate(uu),
                mesh,
            )
        material = src.j["materials"][
            src.j["meshes"][mesh]["primitives"][0]["material"]
        ]
        tex = src.j["textures"][
            material["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        ]
        im = src.j["images"][tex["source"]]
        view = src.j["bufferViews"][im["bufferView"]]
        a = view.get("byteOffset", 0)
        (OUT / f"material_{mesh}.png").write_bytes(src.b[a : a + view["byteLength"]])
    parts = [(k, len(v), len(f)) for k, (v, f, u, _) in surfaces.items()]
    stats = {k: topology_stats(v, f) for k, (v, f, u, _) in surfaces.items()}
    for name, s in stats.items():
        if s["nonmanifold"] or s["degenerate"]:
            raise ValueError((name, s))
    v = np.concatenate([p[0] for p in surfaces.values()])
    f = np.concatenate([p[1] for p in surfaces.values()])
    uv = np.concatenate([p[2] for p in surfaces.values()])
    center = (v.max(0) + v.min(0)) / 2
    scale = np.ptp(v, axis=0).max() / 2
    uv[:, :, 1] = 1 - uv[:, :, 1]
    meta = {
        "id": "komachi",
        "family": "keiichiisozaki-komachi",
        "source_sha256": RELEASES[CODE][1],
        "license": "CC-BY-4.0",
        "credit": "小倉小町 by keiichiisozaki, CC BY 4.0",
        "source_url": src.j["asset"]["extras"]["source"],
        "poses": ["Neutral"],
        "parts": parts,
        "center": center.tolist(),
        "scale": float(scale),
        "angles": ANGLES,
        "materials": [p[3] for p in surfaces.values()],
        "stats": stats,
        "scope": "Facial assembly. Native hair seam and neck open. Static geometry only.",
        "changes": "Head-only partition, glTF bind coordinates to Blender axes, normalized. Adjacent triangle pairs reconstructed with original corner UVs. Pose animation excluded.",
    }
    (OUT / "intake.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf8"
    )
    np.savez_compressed(
        OUT / "intake.npz", vertices=((v - center) / scale)[None], faces=f, uv=uv
    )
    print(
        parts,
        stats["Skin"],
        "triangles",
        sum(s["quads"] * 2 + s["triangles"] for s in stats.values()),
    )


def eyelid_groups(v, f):
    # Ordered 28-edge ocular rings, split into upper/lower arcs at the canthi.
    edges = []
    for row in f:
        q = row[row >= 0]
        edges.extend(zip(q, np.roll(q, -1), strict=True))
    e, count = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
    adjacency = {}
    for a, b in e[count == 1]:
        adjacency.setdefault(a, []).append(b)
        adjacency.setdefault(b, []).append(a)
    weights = np.zeros((len(v), 4), np.float32)
    rings = {}
    while adjacency:
        start = min(adjacency)
        loop = [start]
        prev = None
        while True:
            links = adjacency.pop(loop[-1])
            if len(links) != 2:
                raise ValueError("Ambiguous boundary vertex")
            nxt = next(k for k in links if k != prev)
            if nxt == start:
                break
            prev = loop[-1]
            loop.append(nxt)
        if len(loop) != 28:
            continue
        side = "L" if v[loop, 0].mean() > 0 else "R"
        loop = np.roll(loop, -v[loop, 0].argmin()).tolist()
        end = int(v[loop, 0].argmax())
        arcs = sorted(
            [loop[: end + 1], [loop[0]] + loop[: end - 1 : -1]],
            key=lambda ids: -v[ids, 2].mean(),
        )
        for k, ids in enumerate(arcs):
            weights[ids, k + (0 if side == "L" else 2)] = 1.0
        rings[side] = arcs
    if set(rings) != {"L", "R"} or not np.all((weights > 0).sum(0) > 5):
        raise ValueError("Missing eye boundary")
    return weights


def admit():
    ArtistSource(CODE)
    meta = json.loads((OUT / "intake.json").read_text(encoding="utf8"))
    with np.load(OUT / "intake.npz", allow_pickle=False) as z:
        _, n, m = meta["parts"][0]
        lid = eyelid_groups(z["vertices"][0, :n], z["faces"][:m])
        names = [f"view_{a}.png" for a in ANGLES]
        images = np.stack([rgb(OUT / name).numpy() for name in names])
        np.savez_compressed(
            OUT / "pack.npz",
            **z,
            images=images,
            lid=lid,
            labels=np.zeros(len(images), np.int64),
        )
    meta.update(
        train=names[:-2],
        view_dev=names[-2:],
        split="train",
        corner_uv=True,
        production_review="Artist assembly, 0/34/64/135 degree inspection, 14 native layered slots and 12146 triangles. Partial surface only, hair boundary is open.",
        training_rights_evidence="Sketchfab downloadable CC BY 4.0 release, artist and embedded attribution matched. No NoAI tag.",
        lid_groups=["Lid.Upper.L", "Lid.Lower.L", "Lid.Upper.R", "Lid.Lower.R"],
    )
    (OUT / "source.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf8"
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--admit", action="store_true")
    if parser.parse_args().admit:
        admit()
    else:
        capture()
