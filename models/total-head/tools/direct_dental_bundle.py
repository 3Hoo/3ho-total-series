"""Build a lean private inference kit and a separate set of inspected Blender predictions."""

import hashlib
import json
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "runs/direct/dental"


def write(name, files, notes):
    hashes = {}
    path = DEST / name
    with zipfile.ZipFile(
        path.with_suffix(".tmp"), "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3
    ) as z:
        for label, source in files.items():
            if (
                not source.resolve().is_relative_to(ROOT)
                or "data/raw" in source.as_posix()
            ):
                raise ValueError("Outside package scope")
            data = source.read_bytes()
            hashes[label] = hashlib.sha256(data).hexdigest()
            z.writestr(label, data)
        for label, data in notes.items():
            z.writestr(label, data)
        z.writestr("manifest.json", json.dumps(hashes, indent=2))
    with zipfile.ZipFile(path.with_suffix(".tmp")) as z:
        if z.testzip() or not all(
            hashlib.sha256(z.read(k)).hexdigest() == v for k, v in hashes.items()
        ):
            raise ValueError("Damaged package")
    path.with_suffix(".tmp").replace(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".zip.sha256").write_text(
        digest + "  " + path.name + "\n", encoding="ascii"
    )
    print(path, digest, path.stat().st_size)


def runtime(relief=False, tissue=False, framing=False):
    tissue = tissue or framing
    relief = relief or tissue
    names = [
        "total_head/__init__.py",
        "runs/direct/vincent/topology.npz",
        "runs/direct/portrait_v2/best.pt",
        "runs/direct/ring_policy/local.json",
        "runs/direct/dental/six/anatomy.npz",
    ]
    names.extend(
        "total_head/direct/" + k + ".py"
        for k in (
            "__init__",
            "portable",
            "transfer",
            "adaptive",
            "clearance",
            "evidence",
            "orbits",
            "strips",
            "mesh_io",
            "ring_policy",
            "lip_contact",
            "lid_mix",
            "fiducials",
            "dentition",
        )
    )
    names.extend(
        "tools/direct" + k + ".py" for k in ("", "_blend", "_parts", "_image_to_parts")
    )
    with np.load(DEST / "six/anatomy.npz", allow_pickle=False) as z:
        c = json.loads(z["credits"].item())
    if [item["source_sha256"][:8] for item in c] != [
        "4b616d0f",
        "80e0c2e8",
        "1c6663da",
        "99240161",
        "829517ec",
        "b4e939fe",
    ] or any(item["license"] != "CC-BY-4.0" for item in c):
        raise ValueError("Unreviewed credits")
    credits = "\n\n".join(
        "\n".join(item[k] for k in ("credit", "source_url", "license", "changes"))
        for item in c
    )
    credits += "\n\nCC BY 4.0 https://creativecommons.org/licenses/by/4.0/\nTotalHead Direct. Cross-rig proportion, landmark and control learning, conditional face subdivision, lip and dental corrections and semantic partition. DINOv2 is not redistributed. https://github.com/facebookresearch/dinov2\n"
    notes = """TotalHead Direct · 연구용 로컬 추론
Python 3.12, NumPy, SciPy, Pillow, Blender 5.2를 사용합니다. 이미지 인코더와 Blender는 별도입니다.
TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth가 필요합니다.
SHA256 36e4deffbaef061a2576705b0c36f93621e2ae20bf6274694821b0b492551b51
BLENDER_EXE로 실행 파일 위치를 지정하거나 --blender 옵션을 사용합니다.

python tools/direct_image_to_parts.py input.png --dental

runs/direct/parts/input 아래 head.blend와 parts.blend를 만듭니다. 입력 이름이 겹치면 runs 아래 새 출력 디렉터리를 --out으로 지정하세요.
Scene Custom Properties에서 제어합니다. Rig.Welded는 파츠 경계 법선을 전달하므로 숨김 상태로 둡니다.
표시색은 부위 확인용입니다. 원본 피부색·헤어·재질 복원은 지원하지 않습니다. 구강 접촉과 인물 유사도는 추가 검수가 필요합니다.
원작자 및 변경 기록은 CREDITS.txt와 각 head.json에 있습니다.
"""
    if relief:
        names.extend(
            [
                "total_head/direct/envelope.py",
                "total_head/direct/depth_signal.py",
                "runs/direct/envelope/relief/six/anatomy.npz",
            ]
        )
        notes += """
단면 보정 모델은 추가로 PyTorch, Transformers, safetensors와 Depth Anything V2 Small이 필요합니다.
이 PC에서 확인한 버전은 PyTorch 2.8, Transformers 5.2입니다.
hf download depth-anything/Depth-Anything-V2-Small-hf --revision 5426e4f0f36572d16453bbda7a8389317b1bef99 --local-dir data/raw/direct_depth --include "config.json" --include "model.safetensors"
기존 가중치 폴더를 TOTALHEAD_DEPTH_ROOT로 지정해도 됩니다.

python tools/direct_image_to_parts.py input.png --relief

--dental은 기존 6종 모델입니다. 두 방법을 비교할 때 --out runs/compare 처럼 다른 경로를 선택하세요.
"""
        credits += "Depth Anything V2 Small, Apache-2.0 https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf (external weights)\n"
    if tissue:
        names.extend(
            ["total_head/direct/tissue.py", "runs/direct/tissue/six/anatomy.npz"]
        )
        notes = (
            "피부 교차 보정 버전\npython tools/direct_image_to_parts.py input.png --tissue\n\n"
            + notes
        )
        credits += "Contact-aware displacement using the reviewed Vincent rig and sampled native controls.\n"
    if framing:
        names.extend(
            ["total_head/direct/framing.py", "runs/direct/framing/six/anatomy.npz"]
        )
        notes = (
            "TotalHead Direct / Metric projection experiment\npython tools/direct_image_to_parts.py input.png --framing\nUse square input with a visible face and neck. Compare --tissue in a separate output directory.\n\n"
            + notes
        )
        credits += (
            "Robust two-axis scale calibration from permitted production landmarks.\n"
        )
    write(
        "TotalHead_framing.zip"
        if framing
        else "TotalHead_tissue.zip"
        if tissue
        else "TotalHead_relief.zip"
        if relief
        else "TotalHead_local.zip",
        {k: ROOT / k for k in names},
        {"README.txt": notes, "CREDITS.txt": credits},
    )


def review():
    files = {}
    for name in ("sam", "inspector", "jay", "rex", "phil", "ellie", "victoria"):
        held = name in ("sam", "inspector")
        folder = DEST / (
            "without_" + name + "/unseen" if held else "six/" + name + "_front"
        )
        checks = json.loads((folder / "parts.json").read_text())
        if (
            checks["states"] != 24
            or not checks["exact_uv"]
            or checks["max_normal_vector_error"] > 1.0e-3
            or checks["max_seam_gap"] > 1.0e-6
        ):
            raise ValueError(name)
        for k in (
            "parts.blend",
            "head.blend",
            "head.json",
            "parts.png",
            "parts.json",
            "regions.json",
            "roundtrip.json",
            "driver_replay.json",
        ):
            files[name + "/" + k] = folder / k
        if held:
            for k in ("new_jaw", "new_arch", "prior_jaw", "prior_arch", "aligned"):
                files[name + "/" + k + ".png"] = folder / (k + ".png")
    for k in (
        "comparison.json",
        "stress.json",
        "review.html",
        "held.json",
        "contacts.json",
        "learning.json",
        "six/audit.json",
    ):
        files[k] = DEST / k
    write(
        "TotalHead_dental_review.zip",
        files,
        {
            "README.txt": "TotalHead Direct / Blender 5.2. Research review. Edit Scene Custom Properties to pose parts.blend (17 visible objects plus a hidden normals source). head.blend is the connected edition. Images show Vincent review materials, not generated textures. CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ Original Blender Studio Vincent. All source credits and modifications are recorded in head.json. Teeth and lining contacts remain.\n"
        },
    )


if __name__ == "__main__":
    import sys

    if "--review" not in sys.argv:
        runtime("--relief" in sys.argv, "--tissue" in sys.argv, "--framing" in sys.argv)
    if "--runtime" not in sys.argv:
        review()
