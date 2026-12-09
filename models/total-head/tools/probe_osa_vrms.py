"""Quick probe of ToxSam OpenSourceAvatars VRM collections (100Avatars CC0 & VIPE Heroes CC-BY)."""
import json
import struct
import urllib.request
from pathlib import Path

OUT = Path("models/total-head/data/raw/osa_probe")
OUT.mkdir(parents=True, exist_ok=True)


def fetch(url: str) -> bytes:
    url = url.replace("https://dweb.link/ipfs/", "https://gateway.pinata.cloud/ipfs/")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=30).read()


def main():
    vipe_raw = fetch("https://raw.githubusercontent.com/ToxSam/open-source-avatars/main/data/avatars/vipe-heroes-genesis.json")
    vipe = json.loads(vipe_raw)
    print("VIPE total:", len(vipe))
    for idx in [0, 10, 50, 100]:
        a = vipe[idx]
        p = OUT / f"vipe_{idx}.vrm"
        if not p.exists():
            p.write_bytes(fetch(a["model_file_url"]))
        b = p.read_bytes()
        clen, _ = struct.unpack("<I4s", b[12:20])
        j = json.loads(b[20:20 + clen])
        vrm = j.get("extensions", {}).get("VRM", {})
        bgs = [g.get("name") for g in vrm.get("blendShapeMaster", {}).get("blendShapeGroups", [])]
        meshes = [(m.get("name"), len(m["primitives"]), [len(pr.get("targets", [])) for pr in m["primitives"]]) for m in j.get("meshes", [])]
        print(f"vipe_{idx}: {a.get('name')} bytes={len(b)} lic={vrm.get('meta', {}).get('licenseName')} meshes={meshes} bgs={bgs[:12]}")


if __name__ == "__main__":
    main()
