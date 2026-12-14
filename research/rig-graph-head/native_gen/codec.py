import hashlib
import json
from pathlib import Path

import numpy as np

BLOCK = 128
RADIX = 64
MAX_FAN = 128
ROLES = ("skin", "globe_sclera", "iris", "brow", "lash", "mouth", "other")
POSES = (
    "blink.L",
    "blink.R",
    "jaw_open",
    "smile",
    "brow.L",
    "brow.R",
    "look_left",
    "look_right",
    "look_up",
    "look_down",
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical(vertices, faces, role, delta, mask):
    v = np.asarray(vertices, dtype=np.float32)
    f = np.asarray(faces)
    labels = np.asarray(role)
    assert v.ndim == 2 and v.shape[1] == 3 and 4 <= len(v) < RADIX**3
    assert f.ndim == 2 and f.shape[1] == 4 and np.issubdtype(f.dtype, np.integer)
    assert np.all(f[:, :3] >= 0) and np.all(f[:, 3] >= -1) and f.max() < len(v)
    assert (
        labels.shape == (len(f),)
        and np.issubdtype(labels.dtype, np.integer)
        and labels.min() >= 0
        and labels.max() < len(ROLES)
    )
    assert (
        delta.shape == (len(v), len(POSES), 3)
        and mask.dtype == np.bool_
        and mask.shape == (len(v), len(POSES))
    )
    assert np.isfinite(v).all() and np.isfinite(delta).all()
    low, high = v.min(0), v.max(0)
    center = (high + low) / 2
    scale = float(np.max(high - low) / 2)
    assert scale > 0
    v = (v - center) / scale
    fixed = np.rint((v + 1) * 0.5 * 1023).clip(0, 1023).astype(np.int64)
    morton = np.zeros(len(v), dtype=np.int64)
    for bit in range(10):
        for axis in range(3):
            morton |= ((fixed[:, axis] >> bit) & 1) << (bit * 3 + axis)
    order = np.lexsort((np.arange(len(v)), v[:, 0], v[:, 1], v[:, 2], morton))
    inv = np.argsort(order)
    rotated = np.full(f.shape, -1, np.int32)
    for n in (3, 4):
        ix = np.flatnonzero((f[:, 3] < 0) if n == 3 else (f[:, 3] >= 0))
        if not len(ix):
            continue
        row = inv[f[ix, :n]]
        assert np.all(np.diff(np.sort(row, axis=1), axis=1) > 0), (
            "repeated vertex ID in native polygon"
        )
        rotated[ix, :n] = np.take_along_axis(
            row, (row.argmin(1)[:, None] + np.arange(n)) % n, axis=1
        )
    seq = np.lexsort((rotated[:, 3], rotated[:, 2], rotated[:, 1], rotated[:, 0]))
    rotated = rotated[seq]
    labels = labels[seq]
    fan = np.bincount(rotated[:, 0], minlength=len(v))
    assert fan.max() <= MAX_FAN, ("unrepresentable fan", fan.max())
    start = np.r_[0, np.cumsum(fan)].astype(np.int32)
    # Absolute min-ID anchor and cyclic rotation preserve winding even at coincident UV seam vertices.
    rel = np.where(rotated[:, 1:] >= 0, rotated[:, 1:] - rotated[:, :1], -1).astype(
        np.int32
    )
    replay = np.c_[
        np.repeat(np.arange(len(v)), fan), np.where(rel > 0, rotated[:, :1] + rel, -1)
    ]
    assert np.array_equal(replay, rotated)
    for n in (3, 4):
        sel = np.flatnonzero((replay[:, 3] == -1) if n == 3 else (replay[:, 3] >= 0))
        row = f[seq[sel], :n]
        new = order[replay[sel, :n]]
        assert np.all(
            np.any(
                np.stack(
                    [np.all(new == np.roll(row, i, axis=1), axis=1) for i in range(n)]
                ),
                axis=0,
            )
        )
    return dict(
        v=v[order],
        d=delta[order].astype("f") / scale,
        m=mask[order],
        start=start,
        rel=rel,
        role=labels.astype(np.uint8),
        center=center,
        scale=np.float32(scale),
        source_order=order.astype("i"),
    )


def read_case(folder):
    folder = Path(folder)
    meta = json.loads((folder / "case.json").read_text(encoding="utf-8-sig"))
    for k in ("id", "family", "license", "source_url", "source_sha256", "credit"):
        assert meta.get(k), (folder, k)
    target = folder / "target.npz"
    views = sorted(folder.glob("view-*.png"))
    assert views
    a = dict(np.load(target, allow_pickle=False))
    n = len(a["vertices"])
    extra = folder / "target_extra.npz"
    ext = (
        dict(np.load(extra, allow_pickle=False))
        if extra.exists()
        else dict(delta=np.zeros((n, 6, 3), np.float32), mask=np.zeros((n, 6), bool))
    )
    assert (
        a["delta"].shape == (n, 4, 3)
        and a["mask"].shape == (n, 4)
        and ext["delta"].shape == (n, 6, 3)
        and ext["mask"].shape == (n, 6)
        and ext["mask"].dtype == a["mask"].dtype == np.bool_
    )
    for k in ("delta", "mask"):
        a[k] = np.concatenate([a[k], ext[k]], axis=1)
    meta["extra_target_sha256"] = sha(extra) if extra.exists() else None
    pack = canonical(
        **{k: a[k] for k in ("vertices", "faces", "role", "delta", "mask")}
    )
    return meta, pack, views
