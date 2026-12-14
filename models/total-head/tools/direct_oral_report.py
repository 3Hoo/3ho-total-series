"""Side-by-side comparison of connected mouth poses and verification artifacts."""

import hashlib
import sys
from html import escape
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
from direct_dental_bundle import write
from direct_tissue_report import picture

from total_head.direct.oral import OUT
from total_head.direct.transfer import BASE, read

SHOTS = [
    ("front", "정면"),
    ("mouth_rest", "입술 확대"),
    ("mouth_smile", "미소"),
    ("mouth_speech", "한쪽 미소와 턱 열기"),
    ("mouth_open", "턱 열기"),
    ("laugh", "웃음과 눈 감기"),
]


def verify():
    audit = read(OUT / "audit.json")
    if len(audit) != 48:
        raise ValueError("Check inputs")
    for r in audit.values():
        if (
            r["minimum_area_ratio"] <= 0.001
            or len(r["contact"]) != 9
            or any(c["unresolved"] or c["margin"] < 1e-5 for c in r["contact"].values())
        ):
            raise ValueError("Unresolved collision check")
    for stage in ["before", "after", "eyes"]:
        data = read(OUT / (stage + ".json"))
        if data["cases"].keys() != audit.keys():
            raise ValueError("Mismatched cases")
        if stage == "eyes":
            if any(d["total"] != 32 for d in data["cases"].values()) or any(
                n for k, n in data["summary"].items() if not k.startswith("internal_")
            ):
                raise ValueError("Eye contact")
        elif any(len(d["frames"]) != 101 for d in data["cases"].values()):
            raise ValueError("Incomplete sample")
        if stage == "after" and any(data["summary"].values()):
            raise ValueError("Unexpected contact")
    iso = read(OUT / "isolated.json")
    cold = read(OUT / "cold.json")
    if (
        not iso["face_uv_lid_equal"]
        or iso["max_coordinate_difference"] > 1e-5
        or iso["digest"]
        != hashlib.sha256((BASE / "dental/TotalHead_oral.zip").read_bytes()).hexdigest()
        or any(cold["counts"].values())
        or len(cold["frames"]) != 101
    ):
        raise ValueError("Check isolated archive")
    vis = read(OUT / "visibility.json")
    if vis["cases"].keys() != audit.keys() or vis["summary"]["after"]["non_increasing"]:
        raise ValueError("Verify mouth aperture")
    return vis["summary"], read(OUT / "before.json")["summary"]["lining"]


def main():
    vis, pairs = verify()
    files = {
        "metrics/" + k + ".json": OUT / (k + ".json")
        for k in ("before", "after", "eyes", "cold", "isolated", "audit", "visibility")
    }
    cases = [
        (
            "amarillo_front",
            "Blender-chan",
            "외부 평가",
            BASE.parents[2]
            / "rig-graph-head/data/paired-native-film-anime/amarillo-blender-chan/view-front.png",
        ),
        (
            "inspector_0",
            "Inspector",
            "해당 계보를 뺀 모델",
            BASE / "diverse/inspector/frame_0000.png",
        ),
        ("source_0", "Komachi", "얼굴 기준 원본", BASE / "komachi/view_0.png"),
        (
            "gabby_230",
            "Gabby",
            "별도 리그 설정",
            BASE / "identity_clean/frame_0230.png",
        ),
    ]
    panels = []
    for key, title, role, source in cases:
        d = OUT / key
        info = read(d / "head.json")
        stats = read(d / "parts.json")
        if (
            len(info["parts"]) + len(stats["parts"]) - 1 != 23
            or stats["states"] != 76
            or stats["max_position_error"] > 2e-6
            or stats["max_seam_gap"]
            or stats["max_normal_vector_error"]
            or not stats["exact_uv"]
            or max(read(d / "driver_replay.json").values()) > 2e-6
        ):
            raise ValueError(key)
        with (
            np.load(d / "head.npz") as a,
            np.load(OUT / "validation" / (key + ".npz")) as b,
            np.load(BASE / "ocular" / key / "head.npz") as old,
        ):
            if not np.array_equal(a["control_vertices"], b["vertices"]) or any(
                not np.array_equal(a[k], old[k]) for k in ["faces_local", "uv", "lid"]
            ):
                raise ValueError(key)
        for name in (
            "head.blend",
            "parts.blend",
            "head.json",
            "head.npz",
            "parts.json",
            "driver_replay.json",
            "roundtrip.json",
            "head.obj",
            "parts.png",
        ):
            files[key + "/" + name] = d / name
        shots = "".join(
            f'<div class="pair {k}">{picture("이전 · " + label, d / "before" / (k + ".png"))}{picture("수정 · " + label, d / (k + ".png"))}</div>'
            for k, label in SHOTS
        )
        panels.append(f"""<section><h2>{title} <small>{role} · 삼각형 환산 {info["mesh_triangle_equivalent"]:,}개</small></h2>
        <div class="grid">{picture("입력", source)}{shots}</div>
        <small><a href="{escape(info["input_source"])}">{escape(info["input_credit"])}</a> · {escape(info["input_license"])}</small></section>""")
    tabs = "".join(
        f'<input id="{k}" name="view" type="radio" {"checked" if k == "front" else ""}><label for="{k}">{label}</label>'
        for k, label in SHOTS
    )
    style = "".join(f"#{k}:checked~section .{k}{{display:contents}}" for k, _ in SHOTS)
    table = "".join(
        f"<tr><th>{label}</th><td>{vis['before'][k]['median']:.2%}</td><td>{vis['after'][k]['median']:.2%}</td><td>{vis['after'][k]['max']:.2%}</td></tr>"
        for k, label in [("rest", "기본 표정"), ("smile", "양쪽 미소")]
    )
    page = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>TotalHead · 입술과 치열</title><style>
    *{{box-sizing:border-box}}body{{background:#17191e;color:#eff1f0;font:16px/1.65 system-ui,sans-serif;margin:auto;max-width:1440px;padding:3vw;word-break:keep-all}}
    h1{{font-size:clamp(32px,4vw,54px);letter-spacing:-.05em;margin:.32em 0;line-height:1.25}}header,a{{color:#ffb996}}small,p,figcaption{{font-size:14px;font-weight:400;color:#ccd0d6}}p{{max-width:85ch}}
    input{{opacity:0;position:absolute;width:1px}}label{{display:inline-block;cursor:pointer;margin:3px;padding:9px 14px;background:#31353e;border-radius:6px}}input:checked+label{{background:#ffb996;color:#211a18}}input:focus-visible+label{{outline:2px solid white}}
    section{{border-top:1px solid #42464d;margin-top:26px;padding-bottom:8px}}.grid{{display:grid;grid-template-columns:1fr 1.35fr 1.35fr;gap:12px;align-items:center}}figure{{margin:0}}figcaption{{text-align:center}}img{{width:100%;aspect-ratio:704/592;object-fit:contain;background:#383d44;border-radius:8px}}.pair{{display:none}}{style}
    table{{width:min(740px,100%);font-size:14px;border-collapse:collapse}}th,td{{border-bottom:1px solid #41454a;text-align:right;padding:9px}}th:first-child{{text-align:left}}
    @media(max-width:720px){{.grid{{grid-template-columns:1fr 1fr;gap:7px}}.grid>figure{{grid-column:1/-1;width:55%;margin:auto}}small{{display:block}}label{{font-size:13px;padding:7px}}}}
    </style><header>TOTALHEAD DIRECT / ORAL</header><h1>입술과 치열의 움직임</h1>
    <p>각 표정을 선택하면 같은 입력의 이전 리그와 수정 리그가 함께 바뀐다. 두 리그에 같은 카메라와 조명, 표시용 재질을 썼다. 눈 색상은 Komachi 원작의 맵을 사용했다. 입력의 색상과 헤어는 복원하지 않는다.</p>
    {tabs}{"".join(panels)}
    <section><h2>입 안이 보이는 면적</h2><p>네 캐릭터의 48개 입력을 정면과 좌우 35도에서 검사했다. 턱을 최대로 열었을 때 보이는 내벽·치열·혀의 픽셀 수를 100%로 삼았다.</p>
    <table><tr><th>표정</th><th>이전 중앙값</th><th>수정 중앙값</th><th>수정 최댓값</th></tr>{table}</table>
    <p>입술 사이에 가느다란 틈을 남겼다. 중립 표정을 닫는 대신 미소의 최대 변위를 이전의 80%로 줄였다. 전체 4,848상태에서 치열과 내벽의 교차 삼각형 쌍은 {pairs:,}건에서 0건으로 줄었다. 같은 쌍도 상태마다 다시 센 값이다. 제어망의 지정된 대각선 기준이며, 세분화 후나 다른 삼각분할 결과에는 적용되지 않는다.</p>
    <p>치열과 잇몸의 결합은 구현하지 않았다. 턱선·눈 형태에 기준 원본의 특징이 남고, 속눈썹과 하이라이트 내부에는 겹침이 있다.</p></section>
    <footer><p><a href="https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c">小倉小町 by keiichiisozaki</a> · <a href="https://studio.blender.org/characters/gabby/v3/">Gabby (Settlers), Blender Studio / Blender Foundation</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> · 두상 비율, 뒤통수와 목, 눈 및 구강 조립, 표정 리그 변경</p></footer></html>"""
    p = OUT / "review.html"
    p.write_text(page, encoding="utf8")
    files["review.html"] = p
    write(
        "TotalHead_oral_review.zip",
        files,
        {
            "README.txt": """TotalHead Direct · 입술과 치열
review.html에서 이전과 수정 리그를 비교하세요. Blender 5.2의 Scene Custom Properties에서 JawOpen과 Smile_L, Smile_R 등을 0~1로 조절하세요. head.blend에는 피부가 연결되어 있고 parts.blend에는 23개 편집 부위가 있습니다. 숨겨진 Rig.Welded를 유지하세요. 목 아래는 몸체에 연결하는 경계입니다.
Komachi by keiichiisozaki and Gabby by Blender Studio, CC BY 4.0 https://creativecommons.org/licenses/by/4.0/
Modified shape, posterior, layered eyes, UV charts, lip contact, lower dental placement, rig and part boundaries. Full credits in each head.json.
"""
        },
    )


if __name__ == "__main__":
    main()
