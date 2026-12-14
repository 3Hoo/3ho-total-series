"""Write editable components and morph controls only for structurally admissible predictions."""

import argparse
from pathlib import Path
import sys
import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codec import POSES, ROLES


def connected(vertices, faces):
    n = len(vertices)
    owner = np.arange(n)
    used = np.zeros(n, bool)
    edges = {}

    def root(i):
        while i != owner[i]:
            owner[i] = owner[owner[i]]
            i = owner[i]
        return i

    for row in faces:
        r = row[row >= 0]
        assert len(r) in (3, 4) and r.max() < n and len(set(r)) == len(r)
        used[r] = True
        for a, b in zip(r, np.roll(r, -1)):
            a, b = int(a), int(b)
            owner[root(a)] = root(b)
            lo, hi = sorted((a, b))
            edges.setdefault((lo, hi), []).append(a == lo)
    if not len(edges) or used.mean() < 0.98:
        raise ValueError("not exported: missing faces or excessive loose vertices")
    if any(len(v) > 2 or (len(v) == 2 and v[0] == v[1]) for v in edges.values()):
        raise ValueError("not exported: nonmanifold or inconsistent winding")
    return np.array([root(i) for i in range(n)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("prediction", type=Path)
    ap.add_argument("out", type=Path)
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    assert not a.out.exists() and a.out.suffix == ".blend"
    p = dict(np.load(a.prediction))
    v = p["vertices"]
    f = p["faces"]
    regions = p["role"]
    d = p["delta"]
    active = p["mask"]
    assert (
        len(d) == len(v)
        and d.shape[2] == 3
        and np.isfinite(v).all()
        and np.isfinite(d).all()
    )
    comp = connected(v, f)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mats = [bpy.data.materials.new(k) for k in ROLES]
    facecomp = comp[f[:, 0]]
    controls = bpy.data.objects.new("Face controls", None)
    bpy.context.scene.collection.objects.link(controls)
    for j, name in enumerate(POSES[: d.shape[1]]):
        controls[name] = 0.0
        controls.id_properties_ui(name).update(min=0.0, max=1.0)
    for i, c in enumerate(np.unique(facecomp)):
        subset = np.flatnonzero(facecomp == c)
        rows = f[subset]
        idx = np.unique(rows[rows >= 0])
        ids = np.searchsorted(idx, rows.clip(0))
        faces = [r[k >= 0].tolist() for r, k in zip(ids, rows)]
        name = ROLES[int(np.bincount(regions[subset]).argmax())] + f".{i:04}"
        me = bpy.data.meshes.new(name)
        me.from_pydata(v[idx], [], faces)
        me.update()
        assert not me.validate()
        ob = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        for mat in mats:
            me.materials.append(mat)
        me.polygons.foreach_set("material_index", regions[subset].astype("i"))
        keys = False
        for j, keyname in enumerate(POSES[: d.shape[1]]):
            local = active[idx, j]
            if not np.any(local):
                continue
            if not keys:
                ob.shape_key_add(name="Basis")
                keys = True
            key = ob.shape_key_add(name=keyname, from_mix=False)
            key.data.foreach_set(
                "co", (v[idx] + d[idx, j] * local[:, None]).astype("f").ravel()
            )
            driver = key.driver_add("value").driver
            var = driver.variables.new()
            var.name = "weight"
            var.targets[0].id = controls
            var.targets[0].data_path = f'["{keyname}"]'
            driver.expression = "weight"
    bpy.ops.wm.save_as_mainfile(filepath=str(a.out.resolve()))


if __name__ == "__main__":
    main()
