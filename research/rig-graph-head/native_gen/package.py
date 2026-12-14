import argparse
import hashlib
from pathlib import Path
import json
import zipfile


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run", type=Path)
    p.add_argument("corpus", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--adapter", type=Path)
    p.add_argument("--studio", type=Path)
    p.add_argument("--anime", type=Path)
    p.add_argument("--source-index", type=Path)
    a = p.parse_args()
    root = Path(__file__).resolve().parent
    files = {}
    add = lambda name, path: files.update({name: Path(path)})
    meta = json.loads((a.run / "pack/manifest.json").read_text("utf8"))
    dupes = set()
    for f in root.iterdir():
        if f.is_file() and f.suffix in (".py", ".json", ".ps1", ".md"):
            add("native_gen/" + f.name, f)
    for c in meta["cases"]:
        s = c["id"]
        assert s not in dupes
        dupes.add(s)
        for f in (a.run / "pack" / s).iterdir():
            add("pack/" + s + "/" + f.name, f)
        for f in (a.corpus / s).iterdir():
            if f.is_file():
                add("corpus/" + s + "/" + f.name, f)
    add("study.md", root.parent / "study.md")
    add("corpus/index.json", a.corpus / "index.json")
    add("pack/manifest.json", a.run / "pack/manifest.json")
    for f in (a.run / "model").iterdir():
        if f.is_file():
            add("model/" + f.name, f)
    for name in ("eval-001", "eval-012"):
        for f in (a.run / name).iterdir():
            add(name + "/" + f.name, f)
    for name in (
        "summary.json",
        "tables.md",
        "figure.png",
        "paper.md",
        "paper.pdf",
        "paper.html",
    ):
        add(name, a.run / name)
    if a.adapter:
        for file in (
            "base/last.pt",
            "base/config.json",
            "adapt/adapter.pt",
            "adapt/config.json",
            "adapt/history.jsonl",
            "base-eval/metrics.json",
            "adapt-eval/metrics.json",
        ):
            add("style_trial/" + file, a.adapter / file)
    if a.studio:
        for f in a.studio.iterdir():
            if f.is_file() and f.suffix in (".ps1", ".py", ".json", ".md"):
                add("source_recipes/studio/" + f.name, f)
        for c in meta["cases"]:
            f = a.studio / "sources" / (c["id"] + ".html")
            if f.exists():
                add("source_recipes/studio/sources/" + f.name, f)
    if a.source_index:
        add("source_receipts.json", a.source_index)
    if a.anime:
        for rel in (
            "blender_chan_intake.py",
            "intake-report.json",
            "sources/blender-chan.html",
            "review/amarillo-blender-chan/technical.json",
            "review/amarillo-blender-chan/approval.json",
        ):
            add("source_recipes/anime/" + rel, a.anime / rel)
    credits = [
        f"{c['id']} — {c['credit']} — {c['license']} — {c['source_url']}"
        for c in meta["cases"]
    ]
    notice = (
        "NativeHead local research bundle. Artist source assets are not created by the neural model. Derived portraits, native polygon/pose extraction, normalization and cached image tokens. No ownership of source artwork is asserted. CC BY 4.0: https://creativecommons.org/licenses/by/4.0/ . CC0: https://creativecommons.org/publicdomain/zero/1.0/ .\n\n"
        + "\n".join(credits)
        + "\n\nFailed topology screen: checkpoints and diagnostic predictions are not production rigs. No original Blender scene files, DINOv2 weights, private evaluation or commercial third-party dependency packages included.\n"
    )
    steps = "Tested on Windows + RTX 5070 Ti, Python 3.12.10, torch 2.8.0+cu128. Linux 3090 not tested. Tested NumPy 2.3.2, SciPy 1.17.1 and Pillow 12.2.0. Encoder source revision 7764ea0f912e53c92e82eb78a2a1631e92725fc8. Training from cached image tokens needs no DINO checkout or download. From bundle root:\n\npython native_gen/train.py pack rerun --epochs 12 --batch 12 --seed 7143\npython native_gen/evaluate.py pack rerun/epoch-001.pt new-eval-001\npython native_gen/evaluate.py pack rerun/last.pt new-eval-012\n\nTo infer from a new RGB, acquire the official Apache-2.0 DINOv2 code and dinov2_vitl14_reg4_pretrain.pth, then supply --dino-src and --weights to native_gen/generate.py, followed by checkpoint RGB output.npz. See native_gen/prepare.py for expected SHA-256. pack/manifest.json records original-machine source image paths; the portable copies are corpus/<id>/view-*.png. Training and numeric evaluation do not need those absolute paths. style_trial/adapt/adapter.pt can ONLY be attached to style_trial/base/last.pt; not the primary multi-source checkpoint.\n"
    hashes = {}
    with zipfile.ZipFile(
        a.out, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2, allowZip64=True
    ) as z:
        for name, path in sorted(files.items()):
            b = path.read_bytes()
            if name in ("paper.md", "paper.html"):
                b = b.replace(b"../../native_gen/", b"native_gen/").replace(
                    b"../../study.md", b"study.md"
                )
            z.writestr(name, b)
            hashes[name] = hashlib.sha256(b).hexdigest()
        for name, s in [("ATTRIBUTION.txt", notice), ("REPRODUCE.txt", steps)]:
            z.writestr(name, s)
            hashes[name] = hashlib.sha256(s.encode()).hexdigest()
        z.writestr("SHA256SUMS.json", json.dumps(hashes, indent=2))
    with zipfile.ZipFile(a.out) as z:
        for name, h in hashes.items():
            assert hashlib.sha256(z.read(name)).hexdigest() == h
    print(
        "verified",
        len(hashes),
        "entries;",
        a.out.stat().st_size,
        "bytes;",
        hashlib.sha256(a.out.read_bytes()).hexdigest(),
    )


if __name__ == "__main__":
    main()
