"""Inspect existing control-cage strips using just the standard library."""

import array
import ast
import json
import struct
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def read_array(path, key):
    with zipfile.ZipFile(path) as z, z.open(key + ".npy") as f:
        if f.read(8) != b"\x93NUMPY\x01\x00":
            raise ValueError("Unsupported npy version")
        meta = ast.literal_eval(
            f.read(struct.unpack("<H", f.read(2))[0]).decode("ascii")
        )
        if meta["fortran_order"] or sys.byteorder != "little":
            raise ValueError("Expected C-order little-endian")
        data = array.array(
            {"<i8": "q", "<f4": "f", "<i4": "i", "<f8": "d"}[meta["descr"]]
        )
        while chunk := f.read(65536):
            data.frombytes(chunk)
        return data, meta["shape"]


def main():
    from total_head.direct.strips import chart, directional

    folder = ROOT / "runs/direct/vincent"
    source = json.loads((folder / "source.json").read_text(encoding="utf8"))
    faces, _ = read_array(folder / "topology.npz", "faces")
    regions, shape = read_array(folder / "topology.npz", "lid")
    _, nv, nf = source["parts"][0]
    assert shape[0] == nv
    states, _ = read_array(folder / "controls" / "rig_000.npz", "vertices")
    pts, groups, _, charts = chart(states, nv, faces, nf)
    print("closed simple quad strips", len(groups))
    for i, (ring, quads) in enumerate(zip(groups, charts, strict=True)):
        ratio = sum(directional(pts, q)[0] for q in quads) / len(ring)
        if ratio < 0.18:
            continue
        parts = [
            name
            for i, name in enumerate(source["lid_groups"])
            if any(regions[e * shape[1] + i] > 0.35 for edge in ring for e in edge)
        ]
        from total_head.direct.ring_policy import effect

        _, _, valid, dev = effect(pts, quads)
        center = [
            round(sum(pts[a][j] + pts[b][j] for a, b in ring) / len(ring) / 2, 3)
            for j in range(3)
        ]
        print(
            i, center, len(ring), round(ratio, 3), ",".join(parts), valid, round(dev, 5)
        )


if __name__ == "__main__":
    main()
