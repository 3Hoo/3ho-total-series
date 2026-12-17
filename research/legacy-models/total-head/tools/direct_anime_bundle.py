"""Build and independently run the standalone layered-face branch on one actual portrait."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
from direct_dental_bundle import write

from total_head.direct.sheet import ENCODER, OUT
from total_head.direct.transfer import BASE, read

STAGES = (
    "anime",
    "cranial",
    "ocular",
    "oral",
    "contour",
    "profile",
    "aperture",
    "canthus",
    "orbital",
    "sagittal",
    "brow",
)


def selected():
    return next((mode for mode in reversed(STAGES) if "--" + mode in sys.argv), "anime")


def runtime():
    mode = selected()
    enabled = STAGES[: STAGES.index(mode) + 1]
    items = ["total_head/__init__.py", "runs/direct/anime_rig/six/model.npz"]
    items.extend(
        "total_head/direct/" + name + ".py"
        for name in (
            "__init__",
            "sheet",
            "mesh_io",
            "portable",
            "transfer",
            "evidence",
            "fiducials",
            "framing",
            "lid_mix",
            "tissue",
            "lip_contact",
        )
    )
    items.extend(
        "tools/direct" + name + ".py"
        for name in ("", "_image_to_parts", "_blend", "_parts")
    )
    with np.load(OUT / "six/model.npz", allow_pickle=False) as z:
        credits = json.loads(z["credits"].item())
    if len(credits) != 6 or any(c["license"] != "CC-BY-4.0" for c in credits):
        raise ValueError("License mismatch")
    note = "\n\n".join(
        "\n".join(c[k] for k in ("credit", "source_url", "changes")) for c in credits
    )
    note += "\n\nCC BY 4.0 https://creativecommons.org/licenses/by/4.0/\nDerived Komachi layered geometry, modified tongue, animation controls, new part boundaries, calibrated image metrics. DINOv2 by Meta is external. https://github.com/facebookresearch/dinov2\n"
    setup = f"""TotalHead Direct · 애니메풍 얼굴 모듈
python tools/direct_image_to_parts.py input.png --anime

정면 또는 약한 사선의 정사각형 얼굴 이미지를 권장합니다. 헤어와 연결할 뒷면이 열려 있습니다.
Python 3.12, NumPy, SciPy, Pillow, Blender 5.2를 사용했습니다. 다른 추론 모드는 별도 ZIP이 필요합니다.
TOTALHEAD_DINO_ROOT 아래 checkpoints/dinov2_vitl14_reg4_pretrain.pth가 필요합니다.
SHA-256 {ENCODER}
BLENDER_EXE 또는 --blender 옵션에 Blender 경로를 설정할 수 있습니다.
runs/direct/parts/input에 연결본 head.blend와 21개 부위로 나눈 parts.blend를 만듭니다. Scene의 Custom Properties로 표정을 조절하세요. 숨긴 Rig.Welded는 경계 법선에 필요합니다.
새 출력은 --out runs/other 처럼 별도 경로를 사용하세요. 모델은 정준 좌표와 UV, 제어망을 출력합니다. 헤어와 원본 색상·재질은 포함하지 않습니다. 후두부와 목을 마감하지 않은 실험용 얼굴 모듈입니다.
"""
    if "cranial" in enabled:
        items.extend(
            [
                "total_head/direct/cranial.py",
                "total_head/direct/crown_policy.py",
                "total_head/direct/rig_bound.py",
                "runs/direct/cranial/completion.npz",
                "runs/direct/cranial/policy.npz",
            ]
        )
        note += "Additional scalp learned from Blender Studio Gabby (Settlers), native neck strips from Komachi, rebuilt rear UV tile and adaptive loops.\n"
        setup = (
            setup.replace("--anime", "--cranial")
            .replace(
                "헤어와 연결할 뒷면이 열려 있습니다.",
                "뒤통수가 연결되어 있고 몸체 연결용 목 아래 경계가 열려 있습니다.",
            )
            .replace(
                "후두부와 목을 마감하지 않은 실험용 얼굴 모듈입니다.",
                "뒤통수와 목 UV는 UDIM 1002입니다. --anime 옵션으로 기존 얼굴 모듈도 실행할 수 있습니다.",
            )
        )
    if "ocular" in enabled:
        items.extend(["total_head/direct/ocular.py", "total_head/direct/socket_fit.py"])
        setup = setup.replace("--cranial", "--ocular").replace("21개 부위", "23개 부위")
        note += "Lower lash chart separation and geometry-aware socket fitting.\n"
    if "oral" in enabled:
        items.extend(["total_head/direct/oral.py", "total_head/direct/oral_bound.py"])
        setup = setup.replace("--ocular", "--oral")
        setup += "\n기본 표정에서 입술이 거의 닫힙니다. JawOpen으로 입을 열고 두 Smile 채널로 입꼬리를 조절합니다. --ocular로 이전 입 모양을 사용할 수 있습니다.\n"
        note += "Revised lip and chin deformation and adjusted the lower arch as one unit.\n"
    if "contour" in enabled:
        items.extend(
            ["total_head/direct/contour.py", "runs/direct/contour/six/model.npz"]
        )
        setup = setup.replace("--oral", "--contour")
        setup += "\n이미지에서 턱·볼·귀의 비율을 예측합니다. 기존 구강 리그는 --oral로 실행할 수 있습니다.\n"
        note += (
            "Image-conditioned contours, relative chin height and ear proportions.\n"
        )
    if "profile" in enabled:
        items.extend(
            [
                "total_head/direct/profile_fit.py",
                "total_head/direct/fair.py",
                "runs/direct/profile_fit/six/model.npz",
            ]
        )
        setup = setup.replace("--contour", "--profile")
        setup += "\n33개 높이에서 얼굴 너비를 예측합니다. 학습 계보와의 유사도가 낮은 입력은 추가 보정을 제한합니다. 이전 모드는 --contour입니다.\n"
        note += "Predicted section constraints and smooth curve deformation of the animated rig.\n"
    if "aperture" in enabled:
        items.extend(
            [
                "total_head/direct/aperture.py",
                "total_head/direct/eye_targets.py",
                "runs/direct/aperture/six/model.npz",
                "runs/direct/aperture/six/local.npz",
            ]
        )
        setup = setup.replace("--profile", "--aperture")
        setup += "\n눈의 노출 크기와 기울기를 예측해 눈꺼풀과 분리된 눈 파츠에 함께 적용합니다. 이전 모드는 --profile입니다.\n"
        note += "Learned visible-eye coverage and aperture adjustment of the whole articulated assembly.\n"
    if "canthus" in enabled:
        items.extend(
            [
                "total_head/direct/canthus.py",
                "total_head/direct/lash_roots.py",
                "total_head/direct/lid_margin.py",
            ]
        )
        setup = setup.replace("--aperture", "--canthus")
        setup += "\n윗속눈썹은 각 5개 뿌리를 연결했고 아래 눈꺼풀에 두께를 추가했습니다. head.blend에서 Root.01~05와 Margin.L/R 그룹을 확인할 수 있습니다. 이전 모드는 --aperture입니다. 사선에서 눈가 틈이 남을 수 있습니다.\n"
        note += "Joined lash roots, tapered lower eyelid lining, adjusted eye shells and right highlight.\n"
    if "orbital" in enabled:
        items.extend(
            ["total_head/direct/orbital.py", "runs/direct/orbital/six/model.npz"]
        )
        setup = setup.replace("--canthus", "--orbital")
        setup += "\n얼굴 너비를 기준으로 눈 간격과 크기를 예측하고 속눈썹 끝의 움직임을 복원합니다. 이전 모드는 --canthus입니다.\n"
        note += "Image-conditioned orbital spacing, proportions and constrained eyelash motion.\n"
    if "sagittal" in enabled:
        items.extend(
            ["total_head/direct/sagittal.py", "runs/direct/sagittal/six/model.npz"]
        )
        setup = setup.replace("--orbital", "--sagittal")
        setup += "\n정면 이미지 한 장에서 옆모습과 사선 두 방향의 깊이를 예측해 코, 입, 턱의 앞뒤 위치를 조정합니다. 이전 모드는 --orbital입니다.\n"
        note += "Learned sagittal and oblique depth profiles, with articulated jaw shear and nasal contour adjustment.\n"
    if "brow" in enabled:
        items.extend(
            [
                "total_head/direct/brow.py",
                "runs/direct/brow/six/model.npz",
                "runs/direct/brow/six/local.npz",
            ]
        )
        setup = setup.replace("--sagittal", "--brow")
        setup += "\n눈썹 좌우의 양 끝점과 두께, 높이를 이미지로 예측합니다. BrowUp_L/R과 Blink_L/R을 함께 조절할 때 이마의 움직임을 따릅니다. 이전 모드는 --sagittal입니다.\n"
        note += "Image-dependent brow outlines, projected forehead offsets and coupled blink and brow keys.\n"
    write(
        f"TotalHead_{mode}.zip",
        {k: ROOT / k for k in items},
        {"README.txt": setup, "CREDITS.txt": note},
    )


def verify():
    mode = selected()
    root = (
        BASE / "profile_fit"
        if mode == "profile"
        else BASE / mode
        if mode != "anime"
        else OUT
    )
    ref = root / ("amarillo_front" if mode != "anime" else "amarillo")
    src = BASE / f"dental/TotalHead_{mode}.zip"
    path = Path(tempfile.mkdtemp(prefix="isolated_", dir=root))
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    if digest != src.with_suffix(".zip.sha256").read_text().split()[0]:
        raise ValueError("Wrong ZIP hash")
    with zipfile.ZipFile(src) as z:
        if z.testzip() or not all(
            (path / k).resolve().is_relative_to(path) for k in z.namelist()
        ):
            raise ValueError("Unexpected entry")
        z.extractall(path)
    img = (
        BASE.parents[2]
        / "rig-graph-head/data/paired-native-film-anime/amarillo-blender-chan/view-front.png"
    )
    with np.load(OUT / "evaluation_only/amarillo_front.npz") as z:
        if z["sha"].item() != hashlib.sha256(img.read_bytes()).hexdigest():
            raise ValueError("Image changed")
    subprocess.run(
        [sys.executable, "tools/direct_image_to_parts.py", str(img), "--" + mode],
        cwd=path,
        env=dict(os.environ, HF_HUB_OFFLINE="1"),
        check=True,
    )
    folder = path / "runs/direct/parts/view-front"
    with np.load(folder / "head.npz") as x, np.load(ref / "head.npz") as y:
        for k in ("faces_local", "lid", "uv"):
            if not np.array_equal(x[k], y[k]):
                raise ValueError(k)
        diff = float(np.abs(x["control_vertices"] - y["control_vertices"]).max())
    result = {
        "directory": path.name,
        "digest": digest,
        "face_uv_lid_equal": True,
        "max_coordinate_difference": diff,
        "parts": read(folder / "parts.json"),
    }
    print(diff)
    (root / "isolated.json").write_text(json.dumps(result, indent=2), encoding="utf8")


if __name__ == "__main__":
    runtime()
    if "--verify" in sys.argv:
        verify()
