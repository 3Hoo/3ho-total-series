"""Private offline transfer of the CPU runtime. Excludes every raw source and calibration example."""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "runs/direct/transfer/totalhead_portable.zip"


def build(policy=None,training=False):
    members = [
        "total_head/__init__.py",
        "total_head/direct/__init__.py",
        "total_head/direct/portable.py",
        "total_head/direct/transfer.py",
        "total_head/direct/evidence.py",
        "total_head/direct/mesh_io.py",
        "total_head/direct/adaptive.py",
        "total_head/direct/orbits.py",
        "total_head/direct/clearance.py",
        "total_head/direct/ring_policy.py",
        "total_head/direct/strips.py",
        "tools/direct.py",
        "tools/direct_blend.py",
        "tools/direct_check_stream.py",
        "tools/direct_memory.py",
        "runs/direct/portrait_v2/best.pt",
        "runs/direct/transfer_shape/anatomy.npz",
        "docs/cross_rig.md",
    ]
    extra = ""
    if policy:
        name = f"runs/direct/ring_policy/{policy}.json"
        members.extend([name, "docs/rings.md"])
        extra = f" --rings {name}"
    import numpy as np

    with np.load(
        ROOT / "runs/direct/transfer_shape/anatomy.npz", allow_pickle=False
    ) as z:
        meta = {"training_credits": json.loads(z["credits"].item())}
    if training:
        src=ROOT/"runs/direct"
        with np.load(src/"transfer_shape/train.npz",allow_pickle=False) as z:
            mask=z["groups"]==0
            ids=z["settings"][mask]
            if len(np.unique(ids))!=26 or ids.max()>=72:raise ValueError("Invalid training partition")
            np.savez(src/"ring_policy/partition.npz",groups=z["groups"][mask],settings=ids)
        members.extend(["tools/direct_ring_train.py","tools/direct_inventory.py","runs/direct/vincent/source.json","runs/direct/vincent/topology.npz","runs/direct/ring_policy/partition.npz"])
        members.extend([f"runs/direct/vincent/controls/rig_{i:03d}.npz" for i in sorted(set(ids)|set(range(72,84)))])
    credits = []
    for info in meta["training_credits"]:
        if info["license"] != "CC-BY-4.0" or info["family"] not in {
            "studio-vincent",
            "studio-charge",
            "blender-studio-settlers-gabby",
            "keiichiisozaki-komachi",
        }:
            raise ValueError("Source outside reviewed training set")
        credits.append(
            "\n".join(info[k] for k in ("credit", "source_url", "license", "changes"))
        )
    if len(credits) != 4:
        raise ValueError("Incomplete attribution")
    credits.append(
        "CC BY 4.0 https://creativecommons.org/licenses/by/4.0/\nCross-rig shape regression trained on derived production captures. DINOv2 weights are not distributed. https://github.com/facebookresearch/dinov2"
    )
    DEST.parent.mkdir(exist_ok=True, parents=True)
    hashes = {}
    with zipfile.ZipFile(
        DEST.with_suffix(".tmp"), "w", zipfile.ZIP_DEFLATED, compresslevel=2
    ) as z:
        for name in members:
            path = ROOT / name
            if not path.resolve().is_relative_to(ROOT):
                raise ValueError(path)
            with path.open("rb") as f:
                hashes[name] = hashlib.file_digest(f, "sha256").hexdigest()
            z.write(path, name)
        z.writestr("CREDITS.txt", "\n\n".join(credits))
        z.writestr(
            "README.txt",
            f"Python 3.12, numpy, Pillow, scipy. Set TOTALHEAD_DINO_ROOT to the directory containing checkpoints/dinov2_vitl14_reg4_pretrain.pth.\npython tools/direct.py portable input.png{extra} --pose Neutral --out runs/direct/demo\nblender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/direct_blend.py -- runs/direct/demo/input\nSee docs/cross_rig.md for limitations.\n",
        )
        z.writestr("SHA256.json", json.dumps(hashes, indent=2))
    with zipfile.ZipFile(DEST.with_suffix(".tmp")) as z:
        if z.testzip() is not None:
            raise ValueError("Broken archive")
        for name, digest in hashes.items():
            with z.open(name) as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                    raise ValueError(name)
    DEST.with_suffix(".tmp").replace(DEST)
    with DEST.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    DEST.with_suffix(".zip.sha256").write_text(
        digest + "  " + DEST.name + "\n", encoding="ascii"
    )
    print(DEST, digest, DEST.stat().st_size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--adaptive", choices=["crown", "local", "separated", "assembly", "best"]
    )
    parser.add_argument("--training",action="store_true")
    args = parser.parse_args()
    if args.adaptive:
        DEST = ROOT / "runs/direct/local_eval/totalhead_adaptive.zip"
    if args.training:
        if not args.adaptive:parser.error("--training requires --adaptive")
        DEST=DEST.with_name("totalhead_ring_training.zip")
    build(args.adaptive,args.training)
