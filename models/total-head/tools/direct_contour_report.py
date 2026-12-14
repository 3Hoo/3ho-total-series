"""Side-by-side comparison of facial contours and verification artifacts."""

import hashlib
import sys
from html import escape
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
from direct_dental_bundle import write
from direct_tissue_report import picture

from total_head.direct.transfer import BASE, read

PROFILE = "--profile" in sys.argv
OUT = BASE / ("profile_fit" if PROFILE else "contour")
PREVIOUS = BASE / ("contour" if PROFILE else "oral")
ARCHIVE = "TotalHead_profile" if PROFILE else "TotalHead_contour"

SHOTS = [
    ("front", "정면"),
    ("quarter", "사선 38°"),
    ("profile", "측면 86°"),
    ("laugh", "웃는 표정"),
]


def verify():
    audit = {k: r for k, r in read(OUT / "audit.json").items() if "error" not in r}
    if len(audit) != 48:
        raise ValueError("Check inputs")
    for key in audit:
        import json

        with np.load(OUT / "validation" / (key + ".npz")) as z:
            r = json.loads(z["meta"].item())["oral"]
        if (
            r["minimum_area_ratio"] <= 0.001
            or len(r["contact"]) != 9
            or any(c["unresolved"] or c["margin"] < 1e-5 for c in r["contact"].values())
        ):
            raise ValueError("Unresolved collision check")
    for stage in ["after", "eyes"]:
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
        != hashlib.sha256(
            (BASE / "dental" / (ARCHIVE + ".zip")).read_bytes()
        ).hexdigest()
        or any(cold["counts"].values())
        or len(cold["frames"]) != 101
    ):
        raise ValueError("Check isolated archive")
    metrics = read(OUT / "metrics.json")
    if metrics["cases"].keys() != audit.keys():
        raise ValueError("Contour population")
    return metrics


def graph(row):
    plots = []
    for name, tint in [
        ("reference", "#f5ede3"),
        ("previous", "#f09a75"),
        ("contour", "#79dcce"),
    ]:
        values = row[name][:47]
        path = " ".join(
            f"{12 + 9.8 * i:.2f},{156 - 142 * v:.2f}" for i, v in enumerate(values)
        )
        plots.append(
            f'<polyline stroke="{tint}" stroke-width="2.2" fill="none" points="{path}"/>'
        )
    return f"""<details><summary>턱부터 눈 위까지 너비 곡선</summary>
    <p>가로축은 턱에서 위쪽으로 올라가는 순서다. 세로축은 귀를 포함한 전체 너비에 대한 얼굴 너비의 비율이다.</p>
    <div><span style="color:#f5ede3">원본 메시</span>　<span style="color:#f09a75">이전</span>　<span style="color:#79dcce">수정</span></div>
    <svg viewBox="0 0 480 178" style="width:min(650px,100%)" role="img" aria-label="얼굴 너비 비교">
    <path d="M12 14H463M12 85H463M12 156H463M370 14V156" stroke="#41454a" stroke-dasharray="3,3"/>{"".join(plots)}
    <g font-size="10" fill="#ccd0d6"><text x="12" y="172">턱</text><text x="356" y="172">눈높이</text></g></svg></details>"""


def main():
    data = verify()
    groups = data["summary"]
    ablation = read(OUT / "ablation.json")["summary"]
    files = {
        "metrics/" + k + ".json": OUT / (k + ".json")
        for k in (
            "after",
            "eyes",
            "cold",
            "isolated",
            "audit",
            "metrics",
            "ablation",
            "six/training",
            "without_inspector/training",
        )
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
    if PROFILE:
        cases.insert(0, cases.pop())
        files["metrics/surface.json"] = OUT / "surface.json"
        files["metrics/replication.json"] = OUT / "replication.json"
        second = read(OUT / "replication.json")
        second_bvh = read(OUT / "replication_contacts.json")
        files["metrics/replication_contacts.json"] = OUT / "replication_contacts.json"
        if (
            not second["face_uv_lid_equal"]
            or second["digest"] != read(OUT / "isolated.json")["digest"]
            or second["max_coordinate_difference"] > 1e-5
            or any(second_bvh["counts"].values())
            or any(
                v
                for k, v in second_bvh["eyes"]["counts"].items()
                if not k.startswith("internal_")
            )
        ):
            raise ValueError("Second image replication failed")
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
            np.load(PREVIOUS / key / "head.npz") as old,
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
        if PROFILE:
            role += f" · 단면 보정 강도 {info['profile_fit']['strength']:.2%}"
        panels.append(f"""<section><h2>{title} <small>{role} · 삼각형 환산 {info["mesh_triangle_equivalent"]:,}개</small></h2>
        <div class="grid">{picture("입력", source)}{shots}</div>
        <small><a href="{escape(info["input_source"])}">{escape(info["input_credit"])}</a> · {escape(info["input_license"])}</small>{graph(data["cases"][key])}</section>""")
    tabs = "".join(
        f'<input id="{k}" name="view" type="radio" {"checked" if k == "front" else ""}><label for="{k}">{label}</label>'
        for k, label in SHOTS
    )
    style = "".join(f"#{k}:checked~section .{k}{{display:contents}}" for k, _ in SHOTS)
    table = "".join(
        f"<tr><th>{title}</th><td>{groups[k]['count']}</td><td>{groups[k]['previous'][0]:.2%}</td><td>{groups[k]['contour'][0]:.2%}</td><td>{groups[k]['improved']}</td></tr>"
        for k, title in [
            ("amarillo", "Blender-chan"),
            ("inspector", "Inspector"),
            ("gabby", "Gabby"),
            ("source", "Komachi"),
        ]
    )
    if PROFILE:
        heading = "얼굴 단면과 턱선의 변화"
        label = "PROFILE"
        comparison = f"""Gabby의 {ablation["count"]}개 입력에서 새 단면 예측만 바꿨다. 너비 오차는 학습 평균 {ablation["mean"][0]:.2%}, 다른 설정의 예측 {ablation["permuted"][0]:.2%}, 해당 이미지의 예측 {ablation["predicted"][0]:.2%}였다. {ablation["improved"]}개 입력에서 이미지별 예측이 평균보다 정확했다. 학습 계보와의 유사도가 낮은 Inspector와 Blender-chan에서는 단면 보정을 제한했다. 피부 변형을 주변에 분산하는 처리는 모든 입력에 적용했다."""
    else:
        heading = "턱선과 귀의 비율"
        label = "CONTOUR"
        comparison = f"""Gabby의 같은 조립 방식에 학습 평균을 넣은 결과는 {ablation["mean"][0]:.2%}, 새 이미지별 예측을 넣은 결과는 {ablation["predicted"][0]:.2%}다. 눈에서 턱까지의 높이와 귀 중심 위치에는 이미지별 예측이 더 정확했다. Inspector에서는 기존 방식보다 눈에서 턱까지 높이 오차가 커졌다."""
    page = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>TotalHead · 얼굴 윤곽</title><style>
    *{{box-sizing:border-box}}body{{background:#17191e;color:#eff1f0;font:16px/1.65 system-ui,sans-serif;margin:auto;max-width:1440px;padding:3vw;word-break:keep-all}}
    h1{{font-size:clamp(32px,4vw,54px);letter-spacing:-.05em;margin:.32em 0;line-height:1.25}}header,a{{color:#ffb996}}small,p,figcaption{{font-size:14px;font-weight:400;color:#ccd0d6}}p{{max-width:85ch}}
    input{{opacity:0;position:absolute;width:1px}}summary{{cursor:pointer;color:#79dcce;margin:10px 0}}label{{display:inline-block;cursor:pointer;margin:3px;padding:9px 14px;background:#31353e;border-radius:6px}}input:checked+label{{background:#ffb996;color:#211a18}}input:focus-visible+label{{outline:2px solid white}}
    section{{border-top:1px solid #42464d;margin-top:26px;padding-bottom:8px}}.grid{{display:grid;grid-template-columns:1fr 1.35fr 1.35fr;gap:12px;align-items:center}}figure{{margin:0}}figcaption{{text-align:center}}img{{width:100%;aspect-ratio:704/592;object-fit:contain;background:#383d44;border-radius:8px}}.pair{{display:none}}{style}
    table{{width:min(740px,100%);font-size:14px;border-collapse:collapse}}th,td{{border-bottom:1px solid #41454a;text-align:right;padding:9px}}th:first-child{{text-align:left}}
    @media(max-width:720px){{.grid{{grid-template-columns:1fr 1fr;gap:7px}}.grid>figure{{grid-column:1/-1;width:55%;margin:auto}}small{{display:block}}label{{font-size:13px;padding:7px}}}}
    </style><header>TOTALHEAD DIRECT / {label}</header><h1>{heading}</h1>
    <p>시점이나 표정을 선택하면 같은 입력의 이전 리그와 수정 리그가 함께 바뀐다. 두 리그에 같은 카메라와 조명, 표시용 재질을 썼다. 눈 색상은 Komachi 원작의 맵을 사용했다. 입력의 색상과 헤어는 복원하지 않는다.</p>
    {tabs}{"".join(panels)}
    <section><h2>얼굴 너비 오차</h2><p>턱에서 눈 위까지 47개 높이에서 앞쪽 피부의 너비를 재고 귀를 포함한 전체 너비로 나눴다. 원본과 출력 사이의 절대 차이를 평균했다. 48장은 네 캐릭터의 여러 시점과 리그 설정이다.</p>
    <table><tr><th>캐릭터</th><th>입력</th><th>이전</th><th>수정</th><th>개선된 입력</th></tr>{table}</table>
    <p>{comparison}</p>
    <p>볼과 관자놀이의 굴곡, 옆모습의 코와 턱, 입력과 다른 눈매가 남는다. 속눈썹과 하이라이트에는 내부 겹침이 있다. 입력의 머리카락과 색상을 복원하지 않는다.</p></section>
    <footer><p><a href="https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c">小倉小町 by keiichiisozaki</a> · <a href="https://studio.blender.org/characters/gabby/v3/">Gabby (Settlers), Blender Studio / Blender Foundation</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> · 두상 비율, 뒤통수와 목, 눈 및 구강 조립, 표정 리그 변경</p></footer></html>"""
    p = OUT / "review.html"
    p.write_text(page, encoding="utf8")
    files["review.html"] = p
    write(
        ARCHIVE + "_review.zip",
        files,
        {
            "README.txt": """TotalHead Direct · 얼굴 윤곽
review.html에서 이전과 수정 리그를 비교하세요. Blender 5.2의 Scene Custom Properties에서 JawOpen과 Smile_L, Smile_R 등을 0~1로 조절하세요. head.blend에는 피부가 연결되어 있고 parts.blend에는 23개 편집 부위가 있습니다. 숨겨진 Rig.Welded를 유지하세요. 목 아래는 몸체에 연결하는 경계입니다.
Komachi by keiichiisozaki and Gabby by Blender Studio, CC BY 4.0 https://creativecommons.org/licenses/by/4.0/
Modified image-dependent jaw, cheeks and ear shape, posterior, layered eyes, UV charts, lip contact, lower dental placement, rig and part boundaries. Full credits in each head.json.
"""
        },
    )


if __name__ == "__main__":
    main()
