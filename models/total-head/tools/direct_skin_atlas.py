"""Collect potential skin contact pairs exclusively from the admitted native training keys."""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_dental_audit import BASE, Layout, V, read, reference, tree

OUT = BASE / "tissue"


def capture():
    meta, base, f, lid = reference()
    table = Layout(meta, f, lid)
    tris, owner = table.geo["Skin"]
    t = np.array(tris)
    with np.load(BASE / "transfer_shape/train.npz", allow_pickle=False) as z:
        indices = np.unique(z["settings"][z["groups"] == 0]).tolist()
    if indices != read(BASE / "ring_policy/local.json")["train"] or max(indices) >= 72:
        raise ValueError("Train split mismatch")
    impacts = set()
    for k in indices:
        with np.load(V / "controls" / f"rig_{k:03d}.npz", allow_pickle=False) as z:
            states = z["vertices"][:, :2924]
        for j in [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]:
            b = tree(states[j], tris)
            impacts.update(
                (i, r)
                for i, r in b.overlap(b)
                if owner[i] < owner[r] and set(tris[i]).isdisjoint(tris[r])
            )
    # Include local neighbors of the affected triangles. They can enter contact
    # when deforming a face or resolving a different collision.
    vertex = [set() for _ in range(2924)]
    for i, tri in enumerate(tris):
        for j in tri:
            vertex[j].add(i)
    ring = [set.union(*(vertex[j] for j in tri)) for tri in tris]
    ring = [set.union(*(ring[v] for v in neighbors)) for neighbors in ring]
    contacts = {
        tuple(sorted((i, j)))
        for a, b in impacts
        for i in ring[a]
        for j in ring[b]
        if owner[i] != owner[j] and set(tris[i]).isdisjoint(tris[j])
    }
    ij = np.array(sorted(contacts), np.int32)
    walls = np.array([22, 25, 35, 662, 665, 676, 1278, 1282, *range(2888, 2900)])
    inner = t[np.isin(owner, walls)]
    gum = t[
        (table.names[owner] == "lining") & (owner <= 1300) & (lid[t, 4].min(1) < 0.5)
    ]
    face = f[:2908]
    edge = np.unique(
        np.vstack(
            [np.column_stack((p, np.roll(p, 1))) for q in face for p in [q[q >= 0]]]
        ),
        axis=0,
    )
    OUT.mkdir(exist_ok=True, parents=True)
    np.savez(
        OUT / "atlas.npz",
        skin_tri=t,
        skin_candidate=ij,
        skin_owner=owner,
        skin_regions=table.names,
        skin_rest=base[:6, :2924],
        skin_edge=edge,
        skin_wall=inner,
        skin_gum=gum,
        skin_train=indices,
        skin_source=meta["source_sha256"],
    )
    print("training", len(indices), "impacts", len(impacts), "candidates", len(ij))
    (OUT / "atlas.json").write_text(
        json.dumps(
            {
                "training_ids": indices,
                "impacts": len(impacts),
                "candidate_count": len(ij),
                "source": meta["source_sha256"],
            },
            indent=2,
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    capture()
