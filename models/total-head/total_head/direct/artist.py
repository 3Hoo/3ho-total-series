"""Read pinned CC BY releases at the original accessor precision, with no Blender scene side effects."""

import hashlib
import json
import struct

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from .data import ROOT, read_json

RELEASES = {
    "51dc4733": (
        "51dc47334dee42b9bb8e53ee07aa8006",
        "8248e00d3b382f3cdf42ece190ac3c858afb6288107cc0de4bd1da8642d658cf",
        (0, 1),
    ),
    "0e89f327": (
        "0e89f32791b6411287922b9d62f45e3c",
        "99240161060510cbefaa03e19b63ab28c3bd23356316c0edfb493b39a65a6cc1",
        (20, 21),
    ),
}


class ArtistSource:
    def __init__(self, short):
        uid, sha, self.meshes = RELEASES[short]
        self.meta = read_json(ROOT / f"data/raw/direct_review/{short}.json")
        if (
            self.meta["uid"] != uid
            or self.meta["user"]["username"] != "keiichiisozaki"
            or not self.meta["license"]["url"].endswith("/by/4.0/")
            or not self.meta["isDownloadable"]
            or "noai" in {t["name"].lower() for t in self.meta["tags"]}
        ):
            raise ValueError("Publisher or terms changed")
        split = (
            (ROOT / "runs/evaluator_alignment_v1/split_snapshot.json")
            .read_text(encoding="utf8")
            .lower()
        )
        if short in split or sha in split:
            raise ValueError("Reserved release")
        data = (
            ROOT / f"data/raw/objaverse_rigged/glbs/anime_rig/{uid}.glb"
        ).read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("Unexpected file hash")
        magic, version, total, size, typ = struct.unpack_from("<4sIIII", data)
        if (magic, version, total, typ) != (b"glTF", 2, len(data), 0x4E4F534A):
            raise ValueError("Not GLB 2.0")
        self.j = json.loads(data[20 : 20 + size])
        extras = self.j["asset"]["extras"]
        if (
            not extras["source"].endswith(uid)
            or not extras["license"].startswith("CC-BY-4.0 ")
            or not extras["author"].startswith("keiichiisozaki ")
        ):
            raise ValueError("GLB attribution mismatch")
        self.b = memoryview(data)[28 + size :]

    def accessor(self, key):
        ac = self.j["accessors"][key]
        view = self.j["bufferViews"][ac["bufferView"]]
        if "sparse" in ac or view["buffer"] != 0:
            raise ValueError("Unsupported buffer")
        dt = np.dtype(
            {5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[ac["componentType"]]
        )
        n = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[ac["type"]]
        offset = view.get("byteOffset", 0) + ac.get("byteOffset", 0)
        return np.ndarray(
            (ac["count"], n),
            dt,
            self.b,
            offset,
            strides=(view.get("byteStride", n * dt.itemsize), dt.itemsize),
        ).copy()

    def components(self, mesh, *, native=False):
        if mesh not in self.meshes:
            raise ValueError("Not selected for head intake")
        p = self.j["meshes"][mesh]["primitives"][0]
        xyz = self.accessor(p["attributes"]["POSITION"])
        uv = self.accessor(p["attributes"]["TEXCOORD_0"])
        tri = self.accessor(p["indices"]).reshape(-1, 3).astype(np.int64)
        morphs = [self.accessor(x["POSITION"]) for x in p.get("targets", [])]
        if not native and mesh in (20, 21):
            xyz = xyz[:, [0, 2, 1]].copy()
            xyz[:, 1] *= -1
        # Rejoin UV splits only when positions and every morph agree exactly.
        _, idx, inv = np.unique(
            np.concatenate([xyz, *morphs], axis=1),
            axis=0,
            return_index=True,
            return_inverse=True,
        )
        f = inv.ravel()[tri]
        edges = coo_matrix(
            (np.ones(f.size), (f.ravel(), np.roll(f, -1, axis=1).ravel())),
            shape=(len(idx),) * 2,
        )
        _, lab = connected_components(edges, directed=False)
        for label in np.unique(lab):
            ids = np.flatnonzero(lab == label)
            sel = lab[f[:, 0]] == label
            v = xyz[idx[ids]]
            if not native and mesh < 2 and v[:, 2].max() < 1.425:
                continue
            m = np.asarray([x[idx[ids]] for x in morphs])
            yield int(label), v, np.searchsorted(ids, f[sel]), uv[tri[sel]], m


if __name__ == "__main__":
    for code in RELEASES:
        source = ArtistSource(code)
        for mesh in source.meshes:
            print(code, mesh)
            for k, v, t, u, m in source.components(mesh):
                delta = np.linalg.norm(m, axis=2).max(1) if m.size else np.zeros(0)
                if len(t) > 5:
                    print(
                        k,
                        len(v),
                        len(t),
                        np.round(v.min(0), 3),
                        np.round(v.max(0), 3),
                        np.flatnonzero(delta > 1e-4),
                    )
