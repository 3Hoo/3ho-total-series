import argparse
from pathlib import Path
import sys
import numpy as np
import open3d as o3d
from scipy.ndimage import distance_transform_edt

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure import read

H, W = 97, 192


def domain():
    ph, th = np.meshgrid(
        np.linspace(-np.pi / 2, np.pi / 2, H),
        np.arange(W) * 2 * np.pi / W - np.pi,
        indexing="ij",
    )
    dirs = np.stack([np.cos(ph) * np.sin(th), -np.cos(ph) * np.cos(th), np.sin(ph)], -1)
    return th, ph, dirs.astype("f")


def fill(a, m):
    if not m.any():
        return np.zeros_like(a)
    # Periodic longitude: choose the closest valid sample across the rear seam as well.
    pad = W // 2
    p = np.pad(m, ((0, 0), (pad, pad)), mode="wrap")
    idx = distance_transform_edt(~p, return_distances=False, return_indices=True)
    return np.pad(a, ((0, 0), (pad, pad)), mode="wrap")[tuple(idx)][:, pad : pad + W]


def maskfield(m):
    if not m.any():
        return np.full(m.shape, -1, dtype="f")
    if m.all():
        return np.ones(m.shape, "f")
    pad = W // 2
    p = np.pad(m, ((0, 0), (pad, pad)), mode="wrap")
    s = distance_transform_edt(p) - distance_transform_edt(~p)
    return (s[:, pad : pad + W] / 16).clip(-1, 1).astype("f")


def run(folder, out, posterior=False):
    d = read(folder)
    v = d["vertices"]
    tr = d["tri"]
    roles = d["role"][d["face_idx"]]
    skin = np.unique(tr[roles == 0])
    c = (v[skin].min(0) + v[skin].max(0)) / 2
    if posterior:
        optic = v[np.unique(tr[np.isin(roles, [1, 2])])]
        rear = v[skin, 1].max()
        c[1] = max(c[1], float(optic[:, 1].max() + 0.12 * (rear - optic[:, 1].max())))
        assert c[1] > optic[:, 1].max()
    th, ph, dr = domain()
    dire = dr.reshape(-1, 3)
    n = len(dire)
    outer = np.c_[c + 3 * dire, -dire].astype("f")
    inner = np.c_[np.broadcast_to(c, dire.shape), dire].astype("f")
    masks = []
    far = []
    back = []
    motion = []
    valid = []
    for k, sel in enumerate(
        [
            roles == 0,
            np.isin(roles, [1, 2]),
            roles == 2,
            roles == 3,
            roles == 4,
            roles == 5,
        ]
    ):
        f = tr[sel]
        mt = np.zeros((n, 10, 3), "f")
        val = np.zeros((n, 10), bool)
        if len(f):
            scene = o3d.t.geometry.RaycastingScene(nthreads=4)
            scene.add_triangles(o3d.core.Tensor(v), o3d.core.Tensor(f.astype("uint32")))
            z = scene.cast_rays(o3d.core.Tensor(outer), nthreads=4)
            r = 3 - z["t_hit"].numpy()
            b = scene.cast_rays(o3d.core.Tensor(inner), nthreads=4)["t_hit"].numpy()
            m = np.isfinite(r) & (r > 0)
            ids = z["primitive_ids"].numpy()[m].astype("i")
            uv = z["primitive_uvs"].numpy()[m]
            bc = np.c_[1 - uv.sum(1), uv]
            mt[m] = np.einsum("nk,nkcj->ncj", bc, d["delta"][f[ids]])
            val[m] = (d["mask"][f[ids]] | (bc < 0.0001)[:, :, None]).all(1)
            r = np.where(m, r, 0)
            b = np.where(np.isfinite(b) & (b <= r), b, r)
        else:
            m = np.zeros(n, bool)
            r = b = np.zeros(n, "f")
        m = m.reshape(H, W)
        masks.append(m)
        far.append(fill(r.reshape(H, W), m))
        back.append(fill(b.reshape(H, W), m))
        motion.append(mt.reshape(H, W, 10, 3))
        valid.append(val.reshape(H, W, 10))
    aperture = masks[1] & ((~masks[0]) | (far[1] >= far[0] - 0.002))
    if posterior:
        # The exterior aperture is observed along camera rays, not along rays inside the head.
        line = np.linspace(-1.07, 1.07, 448, dtype="f")
        x, z = np.meshgrid(line, line)
        ray = np.stack(
            [
                x,
                np.full_like(x, -2),
                z,
                np.zeros_like(x),
                np.ones_like(x),
                np.zeros_like(x),
            ],
            -1,
        ).reshape(-1, 6)
        rayt = o3d.core.Tensor(ray)
        hits = []
        for select in (roles == 0, np.isin(roles, [1, 2])):
            scene = o3d.t.geometry.RaycastingScene(nthreads=4)
            scene.add_triangles(
                o3d.core.Tensor(v), o3d.core.Tensor(tr[select].astype("uint32"))
            )
            hits.append(scene.cast_rays(rayt, nthreads=4)["t_hit"].numpy())
        yes = np.isfinite(hits[1]) & (hits[1] < hits[0])
        p = ray[yes, :3] + ray[yes, 3:] * hits[1][yes, None] - c
        p /= np.linalg.norm(p, axis=1, keepdims=True)
        xx = (
            np.rint((np.arctan2(p[:, 0], -p[:, 1]) + np.pi) * W / (2 * np.pi)).astype(
                int
            )
            % W
        )
        yy = np.rint((np.arcsin(p[:, 2]) / np.pi + 0.5) * (H - 1)).astype(int)
        aperture = np.zeros((H, W), bool)
        aperture[yy, xx] = True
    mouth = masks[5] & ((~masks[0]) | (far[5] >= far[0] - 0.002))
    mf = [maskfield(m) for m in [*masks, aperture, mouth]]
    field = np.stack([*far, back[1], *mf], -1).astype("f")
    assert field.shape == (H, W, 15) and np.isfinite(field).all()
    np.savez_compressed(
        out,
        field=field.astype("f2"),
        center=c.astype("f"),
        motion=np.stack(motion).astype("f2"),
        valid=np.stack(valid),
        mode=np.int32(folder.name == "blender-studio-gabby-v3"),
    )
    print(
        folder.name,
        "eye+aperture rays",
        int(masks[1].sum()),
        int(aperture.sum()),
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("corpus", type=Path)
    p.add_argument("sheet", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--posterior", action="store_true")
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    for f in [*sorted(a.corpus.glob("*/target.npz")), a.sheet / "target.npz"]:
        run(f.parent, a.out / (f.parent.name + ".npz"), a.posterior)
