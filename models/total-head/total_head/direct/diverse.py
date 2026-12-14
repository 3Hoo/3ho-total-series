"""CC BY game-character reference views for cross-rig proportion supervision."""

import hashlib
import json
import struct

import numpy as np

from .artist import ArtistSource
from .transfer import BASE, read

ROOT = BASE.parents[1]
OUT = BASE / "diverse"
SOURCES = {
    "inspector": (
        "8a911a4788444d3eabbf7543c3642315",
        "829517ec9ff8ef556a7eebd3f1111b05b8176f1ad31ba3dceb626e7119a343b5",
        "titi_156",
        "anime_rig",
        (0, 1, 2, 3),
    ),
    "sam": (
        "96ed8b025c8441ce94c6c96f5a4aeb21",
        "b4e939feda5ac1d714b3cc7eadd0c7bf4e217255b29d0e6f16924bf972c7163d",
        "XelaDoesArt",
        "game_stylized_rig",
        (0, 1, 5, 6, 7),
    ),
}


class Reference(ArtistSource):
    def __init__(self, name):
        uid, sha, user, category, self.meshes = SOURCES[name]
        inventory = (
            (BASE.parent / "evaluator_alignment_v1/split_snapshot.json")
            .read_text(encoding="utf8")
            .lower()
        )
        if uid[:8] in inventory or sha in inventory:
            raise ValueError("Reserved identity")
        root = ROOT / "data/raw"
        d = read(root / "direct_license" / (uid[:8] + ".json"))
        raw = root / "partcrafter_expansion"
        row = read(raw / "provenance.json")[uid]
        if (
            d["uid"] != uid
            or d["user"]["username"] != user
            or not d["isDownloadable"]
            or d["license"]["url"].replace("http:", "https:")
            != "https://creativecommons.org/licenses/by/4.0/"
            or row["license"] != "by"
            or row["viewerUrl"] != "https://sketchfab.com/3d-models/" + uid
            or any(
                "noai" in k.lower()
                for k in row["tags"] + [t["name"] for t in d["tags"]]
            )
        ):
            raise ValueError("Terms changed")
        data = (raw / "glbs" / category / (uid + ".glb")).read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("Unreviewed asset")
        magic, version, total, size, typ = struct.unpack_from("<4sIIII", data)
        if (magic, version, total, typ) != (b"glTF", 2, len(data), 0x4E4F534A):
            raise ValueError("Invalid container")
        self.j = json.loads(data[20 : 20 + size])
        self.b = memoryview(data)[28 + size :]
        info = self.j["asset"]["extras"]
        if (
            info["source"] != d["viewerUrl"]
            or not info["source"].endswith(uid)
            or not info["license"].startswith("CC-BY-4.0 ")
            or not info["author"].endswith("(https://sketchfab.com/" + user + ")")
        ):
            raise ValueError("Invalid embedded credit")
        self.name = name
        self.meta = {
            "credit": info["title"] + " by " + info["author"] + ", CC BY 4.0",
            "source_url": info["source"],
            "license": "CC-BY-4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "source_sha256": sha,
            "family": user + "-" + name,
            "changes": "Bind-pose head framing, UV color render and anatomical measurements only.",
        }

    def pieces(self, mesh):
        for k, v, f, uv, _ in self.components(mesh, native=True):
            if self.name == "sam":
                v = v[:, [0, 2, 1]].copy()
                v[:, 1] *= -1
            yield k, v, f, uv


ANGLES = (0, -14, 14, -28, 28, -40, 40)


def extract():
    for name in SOURCES:
        src = Reference(name)
        folder = OUT / name
        folder.mkdir(parents=True, exist_ok=True)
        groups = {}
        for m in src.meshes:
            (primitive,) = src.j["meshes"][m]["primitives"]
            mat = src.j["materials"][primitive["material"]]
            tex = mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]
            image = src.j["images"][src.j["textures"][tex]["source"]]
            buf = src.j["bufferViews"][image["bufferView"]]
            offset = buf.get("byteOffset", 0)
            (folder / f"{m}.png").write_bytes(
                src.b[offset : offset + buf["byteLength"]]
            )
            for key, v, f, uv in src.pieces(m):
                groups[m, key] = v, f, uv
        if name == "inspector":
            surface = (0, 7)
            eyes = [(2, 2), (2, 0)]
            brows = [(0, 20), (0, 10)]
            lips = np.concatenate([groups[0, k][0] for k in (15, 16)])
        else:
            surface = (0, 0)
            eyes = [(7, 1), (7, 0)]
            brows = [(6, 1), (6, 0)]
            # Central lip fissure in the authored rest coordinates.
            s = groups[surface][0]
            lips = s[
                (abs(s[:, 0] - 0.0011) < 0.004)
                & (abs(s[:, 2] - 1.3933) < 0.0002)
                & (s[:, 1] < -0.18)
            ]
            if len(lips) != 1:
                raise ValueError("Lip landmark no longer unique")
        skin, _triangles, _ = groups[surface]
        center = (skin.min(0) + skin.max(0)) * 0.5
        scale = float(np.ptp(skin, axis=0).max() * 0.5)

        def norm(x, origin=center, unit=scale):
            return (x - origin) / unit

        marks = np.stack(
            [norm(groups[k][0]).mean(0) for k in eyes + brows] + [norm(lips).mean(0)]
        )
        keys = [surface, *eyes, *brows]
        pieces = [*keys, *(k for k in groups if k not in keys)]
        parts = [[m, k, len(groups[m, k][0]), len(groups[m, k][1])] for m, k in pieces]
        np.savez(
            folder / "native.npz",
            v=np.concatenate([norm(groups[k][0]) for k in pieces]),
            f=np.concatenate([groups[k][1] for k in pieces]),
            uv=np.concatenate([groups[k][2] for k in pieces]),
            marks=marks,
            lips=norm(lips),
        )
        meta = dict(
            src.meta,
            center=center.tolist(),
            scale=scale,
            parts=parts,
            angles=ANGLES,
            complete_scalp=name == "sam",
        )
        (folder / "native.json").write_text(json.dumps(meta, indent=2), encoding="utf8")


if __name__ == "__main__":
    extract()
