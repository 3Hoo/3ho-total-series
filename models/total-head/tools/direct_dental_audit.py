"""Root and crown contact accounting on the approved artist topology in Blender."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from direct_parts import partition

BASE = Path(__file__).resolve().parents[1] / "runs/direct"
V = BASE / "vincent"
OUT = BASE / "dental"
SOURCE = "4b616d0f39c1e9b7547218d481c2b3486562005b35594ab8488735d47b2b79c0"
ORIGINAL = "d0660eed32f21457f10db6093fd5bd7eb6a10ac07810a2ea12498c9a200145ec"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def triangles(q):
    quad = q[:, 3] >= 0
    return np.vstack([q[:, :3], q[quad][:, [0, 2, 3]]]), np.r_[
        np.arange(len(q)), np.flatnonzero(quad)
    ]


def tree(x, tri):
    return BVHTree.FromPolygons(x.tolist(), tri, all_triangles=True)


def reference():
    meta = read(V / "source.json")
    if meta["source_sha256"] != SOURCE or SOURCE in (
        BASE.parent / "evaluator_alignment_v1/split_snapshot.json"
    ).read_text(encoding="utf8"):
        raise ValueError("Unexpected or reserved rig")
    with np.load(V / "topology.npz", allow_pickle=False) as z:
        f, lid = z["faces"], z["lid"]
    if hashlib.sha256(f.astype("<i8").tobytes()).hexdigest() != ORIGINAL:
        raise ValueError("Changed connectivity")
    with np.load(V / "controls/rig_000.npz", allow_pickle=False) as z:
        if np.any(z["params"]):
            raise ValueError("Not the native rig")
        v = z["vertices"]
    return meta, v, f, lid


def analyze_row(t):
    # Tooth side walls form concentric bands around the eight-vertex root opening.
    if np.ptp(t // 41, axis=1).max() or t.min() != 0 or t.max() != 655:
        raise ValueError("Unexpected components")
    e = np.column_stack([t.ravel(), np.roll(t, -1, axis=1).ravel()])
    pairs, count = np.unique(np.sort(e, axis=1), axis=0, return_counts=True)
    boundary = np.unique(pairs[count == 1])
    if len(boundary) != 128 or not np.all(
        np.bincount(boundary // 41, minlength=16) == 8
    ):
        raise ValueError("Source root openings changed")
    level = np.full(656, 100)
    level[boundary] = 0
    for _ in range(8):
        i, j = e.T
        np.minimum.at(level, i, level[j] + 1)
    return level[t].min(1), t[:, 0] // 41


class Layout:
    def __init__(self, meta, f, lid):
        m = meta["parts"][0][2]
        self.names = np.empty(m, dtype="U16")
        for r, ids in partition(f[:m], lid, meta).items():
            self.names[ids] = [
                "skin",
                "lid",
                "lid",
                "lid",
                "lid",
                "upperLip",
                "lowerLip",
                "tongue",
                "lining",
            ][r]
        self.ids = {}
        self.geo = {}
        self.zone = {}
        self.index = {}
        i = j = 0
        for name, n, m in meta["parts"]:
            if name in ("Skin", "Teeth.Upper", "Teeth.Lower"):
                q = f[j : j + m]
                tr, labels = triangles(q)
                self.ids[name] = slice(i, i + n)
                self.geo[name] = (tr.tolist(), labels)
                if name.startswith("Teeth"):
                    self.zone[name], self.index[name] = analyze_row(q)
            i += n
            j += m

    def inspect(self, v):
        data = {k: tree(v[self.ids[k]], tri) for k, (tri, _) in self.geo.items()}
        result = Counter()
        for name in ("Teeth.Upper", "Teeth.Lower"):
            side = name.split(".")[1]
            tooth = data[name]
            skin = data["Skin"]
            label = self.geo[name][1]
            matches = {
                (self.geo["Skin"][1][i], label[j]) for i, j in skin.overlap(tooth)
            }
            for f, t in matches:
                result[f"{side}/{self.names[f]}/{self.zone[name][t]}"] += 1
            touching = {
                self.index[name][t] for f, t in matches if self.names[f] == "lining"
            }
            result[side + "/missing"] = 16 - len(touching)
            ids = self.index[name][label]
            result[side + "/adjacent"] = len(
                {
                    (label[i], label[j])
                    for i, j in tooth.overlap(tooth)
                    if ids[i] < ids[j]
                }
            )
        result["bite"] = len(data["Teeth.Upper"].overlap(data["Teeth.Lower"]))
        return result


def audit(folder):
    m = read(folder / "head.json")
    with np.load(folder / "head.npz", allow_pickle=False) as z:
        v = z["control_vertices"]
        layout = Layout(m, z["faces_local"], z["lid"])
    return {k: layout.inspect(x) for k, x in zip(m["poses"], v, strict=True)}


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    m, v, f, lid = reference()
    original = Layout(m, f, lid)
    groups = {
        "native": {k: original.inspect(x) for k, x in zip(m["poses"], v, strict=True)}
    }
    for folder in sys.argv[sys.argv.index("--") + 1 :]:
        path = Path(folder).resolve()
        groups[str(path.relative_to(BASE).as_posix())] = audit(path)
    for k, d in groups.items():
        print(k, dict(sorted(d["Neutral"].items())), flush=True)
    (OUT / "measurements.json").write_text(
        json.dumps(groups, indent=2), encoding="utf8"
    )
