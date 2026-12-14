import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

BASE = "https://raw.githubusercontent.com/ibrews/VitruvianGodot/8b643c3e72f39cb2f775ddeeac1612f70a9e1606/"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("case_json", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    m = json.loads(a.case_json.read_text("utf8"))
    a.out.mkdir(parents=True, exist_ok=True)
    files = [
        ("godot_project/vitruvian_head.glb", "source-head.glb", m["source_sha256"]),
        (
            "NOTICE.md",
            "NOTICE.md",
            "1f0203c80876f83f1a83ca397ff9919bfa1705bbaf95caa86d0cf6699d68326d",
        ),
    ]
    files.extend(("godot_project/" + k, k, v) for k, v in m["texture_sha256"].items())
    for remote, local, sha in files:
        assert Path(local).name == local
        dst = a.out / local
        if dst.exists():
            assert hashlib.sha256(dst.read_bytes()).hexdigest() == sha
            continue
        with urlopen(BASE + remote, timeout=60) as f:
            blob = f.read()
        assert hashlib.sha256(blob).hexdigest() == sha
        with dst.open("xb") as f:
            f.write(blob)


if __name__ == "__main__":
    main()
