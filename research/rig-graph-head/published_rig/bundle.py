import argparse
import hashlib
import json
import os
from pathlib import Path
import zipfile


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    a = p.parse_args()
    root = Path(__file__).resolve().parents[1]
    files = {}
    runs = root / "runs"
    final = runs / "atlas-head-final"
    pack = runs / "native-head-film-anime/pack"
    sheet = runs / "sheet-eye-intake/cases/blender-studio-gabby-v3"
    cases = json.loads((pack / "manifest.json").read_text("utf8"))["cases"]
    src = Path(
        os.environ.get(
            "ATLAS_SRC",
            str(Path(os.environ["LOCALAPPDATA"]) / "3ho-model-cache/AtlasNet"),
        )
    )
    add = lambda k, f: files.update({k: Path(f)})
    for f in (root / "published_rig").iterdir():
        if f.suffix in (".py", ".ps1", ".md"):
            add("published_rig/" + f.name, f)
    for f in ("prepare", "codec", "evaluate", "surface_metrics", "generate", "model"):
        add("native_gen/" + f + ".py", root / "native_gen" / (f + ".py"))
    add("third_party/AtlasNet/model/model_blocks.py", src / "model/model_blocks.py")
    add("third_party/AtlasNet/LICENSE", src / "LICENSE")
    add("weights/epoch-48.pt", runs / "atlas-face-balanced/epoch-48.pt")
    add("weights/epoch-01.pt", runs / "atlas-face-balanced/epoch-01.pt")
    add("weights/orbit.npz", final / "orbit.npz")
    add("history.jsonl", runs / "atlas-face-balanced/train.jsonl")
    add("pack/manifest.json", pack / "manifest.json")
    for c in cases + [json.loads((sheet / "case.json").read_text("utf8"))]:
        n = c["id"]
        srcdir = (
            sheet
            if n == "blender-studio-gabby-v3"
            else root / "data/paired-native-film-anime" / n
        )
        for f in srcdir.iterdir():
            if f.is_file() and (f.suffix in (".npz", ".png") or f.name == "case.json"):
                add("corpus/" + n + "/" + f.name, f)
        if (pack / n / "tokens.npy").exists():
            add("pack/" + n + "/tokens.npy", pack / n / "tokens.npy")
    for f in (runs / "chart-head-targets-post").iterdir():
        if f.suffix in (".npz", ".npy"):
            add("targets/" + f.name, f)
    for n in ("rain-v4", "amarillo-blender-chan", "gabby-front", "gabby-profile"):
        for f in (final / n).iterdir():
            if f.is_file():
                add("outputs/" + n + "/" + f.name, f)
    for n in ("chart-blink.mp4", "heads.png", "chart-motion-review.png"):
        add("outputs/" + n, final / n)
    for n in ("paper.pdf", "paper.md"):
        add(n, runs / "published-head-study" / n)
    docs = [
        "NativeHead local research checkpoint, not an accepted production rig. Exact forward needs only DINO (Apache 2.0) plus the RGB image; no base mesh or source identity selection. Official DINOv2 repo revision 7764ea0f912e53c92e82eb78a2a1631e92725fc8 and official dinov2_vitl14_reg4_pretrain.pth are not bundled. ENVIRONMENT.md describes independent experimental baselines and external deps; only the final chart method is packaged for direct use here.",
        "Windows PowerShell from extracted folder (use a fresh output). Python 3.12 / torch 2.8.0 CUDA, numpy, Pillow, scipy, open3d, scikit-image, numba. Linux 3090 not verified.",
        "$env:ATLAS_SRC = (Resolve-Path third_party/AtlasNet).Path",
        "python published_rig/infer_head.py weights/epoch-48.pt weights/orbit.npz corpus/rain-v4/view-front.png reproduced-head --dino-src <local-DINO-code> --weights <local-DINO-weights>",
        "Refit the neural decoder from preprocessed training tensors without downloading DINO:",
        "python published_rig/atlas.py pack targets new-training --rank 4 --epochs 48",
        "Refit the small-part relative contour model:",
        "python published_rig/periorbit.py fit corpus corpus/blender-studio-gabby-v3 targets/gabby-tokens.npy pack new-orbit.npz",
        "Source credit, license, and modifications (portraits, head extraction, supervised chart/pose data) are in corpus/<id>/case.json and below. Do not infer rights to any other assets. Private Witch, Akane, and non-commercial model bundles are excluded.",
        "CC BY 4.0: https://creativecommons.org/licenses/by/4.0/   CC0: https://creativecommons.org/publicdomain/zero/1.0/",
    ] + [
        f"{c['id']}: {c['credit']} | {c['license']} | {c['source_url']}"
        for c in cases + [json.loads((sheet / "case.json").read_text("utf8"))]
    ]
    checks = {}
    with zipfile.ZipFile(
        a.out, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
    ) as z:
        for k, f in sorted(files.items()):
            b = f.read_bytes()
            z.writestr(k, b)
            checks[k] = hashlib.sha256(b).hexdigest()
        text = "\n\n".join(docs).encode()
        z.writestr("START.txt", text)
        checks["START.txt"] = hashlib.sha256(text).hexdigest()
        z.writestr("SHA256SUMS.json", json.dumps(checks, indent=2))
    with zipfile.ZipFile(a.out) as z:
        for k, h in checks.items():
            assert hashlib.sha256(z.read(k)).hexdigest() == h
    print(
        len(checks),
        "files verified;",
        a.out.stat().st_size,
        "bytes;",
        hashlib.sha256(a.out.read_bytes()).hexdigest(),
    )


if __name__ == "__main__":
    main()
