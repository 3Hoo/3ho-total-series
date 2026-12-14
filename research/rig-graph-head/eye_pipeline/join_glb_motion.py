import argparse
import json
from pathlib import Path
import struct


def join(src, dst):
    buf = src.read_bytes()
    magic, version, size, length, kind = struct.unpack_from("<4sIIII", buf)
    assert magic == b"glTF" and version == 2 and size == len(buf) and kind == 0x4E4F534A
    doc = json.loads(buf[20 : 20 + length])
    clip = {"name": "Witch eye performance", "samplers": [], "channels": []}
    seen = set()
    for anim in doc["animations"]:
        base = len(clip["samplers"])
        clip["samplers"].extend(anim["samplers"])
        for ch in anim["channels"]:
            key = (ch["target"]["node"], ch["target"]["path"])
            assert key not in seen and key[1] == "weights"
            seen.add(key)
            clip["channels"].append(ch | {"sampler": base + ch["sampler"]})
    assert seen
    doc["animations"] = [clip]
    payload = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
    payload += b" " * (-len(payload) % 4)
    tail = buf[20 + length :]
    with dst.open("xb") as f:
        f.write(
            struct.pack(
                "<4sIIII",
                magic,
                version,
                20 + len(payload) + len(tail),
                len(payload),
                kind,
            )
        )
        f.write(payload)
        f.write(tail)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("src", type=Path)
    p.add_argument("dst", type=Path)
    a = p.parse_args()
    join(a.src, a.dst)
