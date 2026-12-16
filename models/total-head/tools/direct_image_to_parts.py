"""One portrait to an editable Blender rig, with a welded and a separated edition."""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "runs/direct"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("image", type=Path)
    p.add_argument(
        "--blender",
        default=shutil.which("blender")
        or os.environ.get("BLENDER_EXE")
        or str(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin()),
    )
    p.add_argument("--out", type=Path, default=RUN / "parts")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--anatomy", type=Path)
    group.add_argument(
        "--brow",
        action="store_true",
        help="Predict editable brow contours and forehead motion on the sagittal rig.",
    )
    group.add_argument(
        "--sagittal",
        action="store_true",
        help="Fit the nose, lips and chin in three predicted views on the orbital rig.",
    )
    group.add_argument(
        "--orbital",
        action="store_true",
        help="Predict eye spacing and size in a head-width frame and fit the welded rig.",
    )
    group.add_argument(
        "--canthus",
        action="store_true",
        help="Join the lash roots and fit the lower eyelid margins on the complete layered rig.",
    )
    group.add_argument(
        "--aperture",
        action="store_true",
        help="Adjust the eyelid opening and tilt using the visible eye regions.",
    )
    group.add_argument(
        "--profile",
        action="store_true",
        help="Fit a predicted curve of face widths across 33 heights on the full rig.",
    )
    group.add_argument(
        "--contour",
        action="store_true",
        help="Predict jaw, cheek and ear proportions for the complete layered head.",
    )
    group.add_argument(
        "--oral",
        action="store_true",
        help="Layered eyes, resting lip seam and fitted dental arch with contact checks.",
    )
    group.add_argument(
        "--ocular",
        action="store_true",
        help="Complete anime head with separated lower lashes and eye depth fitting.",
    )
    group.add_argument(
        "--cranial",
        action="store_true",
        help="Layered anime rig with learned scalp and three native neck strips.",
    )
    group.add_argument(
        "--anime",
        action="store_true",
        help="Layered anime face rig with open hair and neck seams.",
    )
    group.add_argument(
        "--framing",
        action="store_true",
        help="Estimate camera-aware metric eye spacing and eye-to-mouth separation before assembly.",
    )
    group.add_argument(
        "--tissue",
        action="store_true",
        help="Use the depth-conditioned model with pose-aware skin clearance.",
    )
    group.add_argument(
        "--relief",
        action="store_true",
        help="Use depth-conditioned head support prediction.",
    )
    group.add_argument(
        "--dental",
        action="store_true",
        help="Use the six-family model with pairwise tooth clearance.",
    )
    p.add_argument("--pose", default="Neutral")
    args = p.parse_args()
    img = args.image.resolve(strict=True)
    legacy = RUN / "transfer_shape/anatomy.npz"
    dental = RUN / "dental/six/anatomy.npz"
    full = (
        args.cranial
        or args.ocular
        or args.oral
        or args.contour
        or args.profile
        or args.aperture
        or args.canthus
        or args.orbital
        or args.sagittal
        or args.brow
    )
    if args.anime or full:
        args.anatomy = RUN / "anime_rig/six/model.npz"
    elif args.framing:
        args.anatomy = RUN / "framing/six/anatomy.npz"
    elif args.tissue:
        args.anatomy = RUN / "tissue/six/anatomy.npz"
    elif args.relief:
        args.anatomy = RUN / "envelope/relief/six/anatomy.npz"
    elif args.anatomy is None:
        args.anatomy = dental if args.dental or not legacy.exists() else legacy
    print("Anatomy", args.anatomy, flush=True)
    folder = args.out.resolve() / img.stem
    if not folder.is_relative_to((ROOT / "runs").resolve()) or folder.exists():
        raise ValueError(
            f"Use an unused output under this model's runs directory: {folder}"
        )
    blender = shutil.which(args.blender)
    if not blender:
        raise FileNotFoundError(args.blender)
    threads = (
        "2"
        if args.contour
        or args.profile
        or args.aperture
        or args.canthus
        or args.orbital
        or args.sagittal
        or args.brow
        else "4"
    )
    env = dict(os.environ, OPENBLAS_NUM_THREADS=threads, OMP_NUM_THREADS=threads)
    subprocess.run(
        [
            sys.executable,
            "tools/direct.py",
            "cranial" if full else "sheet" if args.anime else "portable",
            img,
            "--anatomy",
            args.anatomy.resolve(strict=True),
            *(["--ocular"] if args.ocular else []),
            *(["--oral"] if args.oral else []),
            *(["--contour"] if args.contour else []),
            *(["--profile"] if args.profile else []),
            *(["--aperture"] if args.aperture else []),
            *(["--canthus"] if args.canthus else []),
            *(["--orbital"] if args.orbital else []),
            *(["--sagittal"] if args.sagittal else []),
            *(["--brow"] if args.brow else []),
            "--pose",
            args.pose,
            *(
                []
                if args.anime or full
                else ["--rings", RUN / "ring_policy/local.json"]
            ),
            "--out",
            folder.parent,
        ],
        cwd=ROOT,
        env=env,
        check=True,
    )
    for tool, opts in [("direct_blend", []), ("direct_parts", ["--preview"])]:
        subprocess.run(
            [
                blender,
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "-P",
                f"tools/{tool}.py",
                "--",
                *opts,
                folder,
            ],
            cwd=ROOT,
            env=env,
            check=True,
        )
    for filename in ("parts.json", "parts.blend", "parts.png", "head.blend"):
        print((folder / filename).resolve(strict=True))


if __name__ == "__main__":
    main()
