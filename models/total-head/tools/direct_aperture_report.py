"""Side-by-side comparison of visible eye shapes and verification artifacts."""

import hashlib
import sys
from html import escape
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
import json

from direct_dental_bundle import write
from direct_tissue_report import picture

from total_head.direct.aperture import OUT
from total_head.direct.transfer import BASE, read

SHOTS = [
    ("front", "정면"),
    ("oblique", "사선 35°"),
    ("half", "반쯤 감기"),
    ("closed", "두 눈 감기"),
    ("gaze", "위쪽 시선"),
    ("wink", "미소와 윙크"),
]


def verify():
    audit = {k: r for k, r in read(OUT / "audit.json").items() if "error" not in r}
    if len(audit) != 48:
        raise ValueError("Check inputs")
    for key in audit:
        with np.load(OUT / "validation" / (key + ".npz")) as z:
            r = json.loads(z["meta"].item())["oral"]
        if (
            r["minimum_area_ratio"] <= 0.001
            or len(r["contact"]) != 9
            or any(c["unresolved"] or c["margin"] < 1e-5 for c in r["contact"].values())
        ):
            raise ValueError("Unresolved collision check")
    for stage in ["eyes_regular", "after", "eyes"]:
        data = read(OUT / (stage + ".json"))
        if data["cases"].keys() != audit.keys():
            raise ValueError("Mismatched cases")
        if stage.startswith("eyes"):
            if any(
                d["total"] != (32 if stage == "eyes" else 101)
                for d in data["cases"].values()
            ) or any(
                n
                for k, n in data["summary"].items()
                if k not in ("internal_Highlight", "internal_Lash")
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
            (BASE / "dental/TotalHead_aperture.zip").read_bytes()
        ).hexdigest()
        or any(cold["counts"].values())
        or len(cold["frames"]) != 101
    ):
        raise ValueError("Check isolated archive")
    other = read(OUT / "replication.json")
    if (
        not other["face_uv_lid_equal"]
        or other["max_coordinate_difference"] > 1e-5
        or other["digest"] != iso["digest"]
    ):
        raise ValueError("Gabby replay")
    for row in [cold, read(OUT / "replication_contacts.json")]:
        if (
            len(row["frames"]) != 101
            or any(row["counts"].values())
            or row["eyes"]["total"] != 32
            or any(
                n
                for k, n in row["eyes"]["counts"].items()
                if k not in ("internal_Lash", "internal_Highlight")
            )
        ):
            raise ValueError("Isolated contacts")
    data = read(OUT / "metrics.json")
    if (
        data["cases"].keys() != audit.keys()
        or read(OUT / "visibility.json")["rows"].keys() != audit.keys()
    ):
        raise ValueError("Input population")
    return data


def outlines(key):
    import cv2

    from total_head.direct.aperture_metrics import describe, mask, parts, reference

    ref = describe(mask(*reference(key), res=960))[1]
    layers = [ref]
    for p in (BASE / "profile_fit", OUT):
        with np.load(p / key / "head.npz") as z:
            args = parts(
                z["control_vertices"][0],
                z["faces_local"],
                read(p / key / "head.json")["parts"],
            )
            layers.append(describe(mask(*args, res=960))[1])
    body = []
    for a, color in zip(layers, ("#f6f5ec", "#fd976b", "#64edd0"), strict=True):
        for i in range(2):
            lines, _ = cv2.findContours(
                a[i].astype("uint8"), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
            )
            for line in lines:
                line = cv2.approxPolyDP(line, 0.75, True).reshape(-1, 2)
                pts = " ".join(f"{x + i * 234},{y}" for x, y in line)
                body.append(
                    f'<polygon fill="none" stroke="{color}" stroke-width="1.6" points="{pts}"/>'
                )
    return f"""<details><summary>정렬한 눈 윤곽 겹쳐 보기</summary><p>각 눈을 안쪽에서 바깥쪽 방향으로 표시했다. 양 눈 중심 간격으로 크기를 맞췄다.</p>
    <span style="color:#f6f5ec">원본 메시</span>　<span style="color:#fd976b">이전</span>　<span style="color:#64edd0">수정</span><br>
    <svg viewBox="10 0 470 256" style="width:min(100%,640px)" role="img" aria-label="정면 눈 노출 윤곽">{"".join(body)}</svg></details>"""


def main():
    data = verify()
    groups = data["summary"]
    vis = read(OUT / "visibility.json")["summary"]["after"]
    files = {
        "metrics/" + k + ".json": OUT / (k + ".json")
        for k in (
            "eyes_regular",
            "after",
            "eyes",
            "cold",
            "isolated",
            "audit",
            "metrics",
            "ablation",
            "visibility",
            "replication",
            "replication_contacts",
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
            np.load(BASE / "profile_fit" / key / "head.npz") as old,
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
        <small><a href="{escape(info["input_source"])}">{escape(info["input_credit"])}</a> · {escape(info["input_license"])}</small>{outlines(key)}</section>""")
    tabs = "".join(
        f'<input id="{k}" name="view" type="radio" {"checked" if k == "front" else ""}><label for="{k}">{label}</label>'
        for k, label in SHOTS
    )
    style = "".join(f"#{k}:checked~section .{k}{{display:contents}}" for k, _ in SHOTS)
    table = "".join(
        f"<tr><th>{title}</th><td>{groups[k]['count']}</td><td>{groups[k]['before'][4]:.1%}</td><td>{groups[k]['after'][4]:.1%}</td><td>{groups[k]['better_iou']}</td></tr>"
        for k, title in [
            ("amarillo", "Blender-chan"),
            ("inspector", "Inspector"),
            ("gabby", "Gabby"),
            ("source", "Komachi"),
        ]
    )
    page = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>TotalHead · 눈매와 눈꺼풀</title><style>
    *{{box-sizing:border-box}}body{{background:#17191e;color:#eff1f0;font:16px/1.65 system-ui,sans-serif;margin:auto;max-width:1440px;padding:3vw;word-break:keep-all}}
    h1{{font-size:clamp(32px,4vw,54px);letter-spacing:-.05em;margin:.32em 0;line-height:1.25}}header,a{{color:#ffb996}}small,p,figcaption{{font-size:14px;font-weight:400;color:#ccd0d6}}p{{max-width:85ch}}
    input{{opacity:0;position:absolute;width:1px}}summary{{cursor:pointer;color:#79dcce;margin:10px 0}}label{{display:inline-block;cursor:pointer;margin:3px;padding:9px 14px;background:#31353e;border-radius:6px}}input:checked+label{{background:#ffb996;color:#211a18}}input:focus-visible+label{{outline:2px solid white}}
    section{{border-top:1px solid #42464d;margin-top:26px;padding-bottom:8px}}.grid{{display:grid;grid-template-columns:1fr 1.35fr 1.35fr;gap:12px;align-items:center}}figure{{margin:0}}figcaption{{text-align:center}}img{{width:100%;aspect-ratio:704/592;object-fit:contain;background:#383d44;border-radius:8px}}.pair{{display:none}}{style}
    table{{width:min(740px,100%);font-size:14px;border-collapse:collapse}}th,td{{border-bottom:1px solid #41454a;text-align:right;padding:9px}}th:first-child{{text-align:left}}
    @media(max-width:720px){{.grid{{grid-template-columns:1fr 1fr;gap:7px}}.grid>figure{{grid-column:1/-1;width:55%;margin:auto}}small{{display:block}}label{{font-size:13px;padding:7px}}}}
    </style><header>TOTALHEAD DIRECT / APERTURE</header><h1>눈매와 눈꺼풀의 움직임</h1>
    <p>시점이나 표정을 선택하면 같은 입력의 이전 리그와 수정 리그가 함께 바뀐다. 두 리그에 같은 카메라와 조명, 표시용 재질을 썼다. 눈 색상은 Komachi 원작의 맵을 사용했다. 입력의 색상과 헤어는 복원하지 않는다.</p>
    {tabs}{"".join(panels)}
    <section><h2>정면 눈 노출 영역의 일치도</h2><p>원본과 출력에서 피부와 속눈썹에 가리지 않은 눈의 영역을 구했다. 눈 중심 간격과 위치를 맞춘 뒤 교집합 면적을 합집합 면적으로 나눈 값이다. 수치가 높을수록 원본의 눈 모양과 더 많이 겹친다. 48장은 네 캐릭터의 여러 시점과 설정이다.</p>
    <table><tr><th>캐릭터</th><th>입력</th><th>이전</th><th>수정</th><th>개선된 입력</th></tr>{table}</table>
    <p>두 눈을 감았을 때 정면과 좌우 25도에서 눈이 열린 상태의 최대 {vis["remaining_eye_max"]:.2%}가 보였다. 512×512 중립 투영에서 피부 뒷면이 비친 픽셀 수는 좌우 45도에서 최대 0개에서 {vis["45"]["max_back"]}개로, 55도에서 최대 10개에서 {vis["55"]["max_back"]}개로 늘었다. 속눈썹과 하이라이트 조각 내부에도 교차가 남았다.</p>
    <p>Gabby 31개 입력에서 눈 크기와 기울기를 학습 평균으로 고정한 일치도는 {read(OUT / "ablation.json")["summary"]["gabby"]["control"][4]:.1%}였다. 이미지별 보정의 이점은 이 계보에서 확인되지 않았다.</p>
    <p>속눈썹의 두께와 각진 윗눈매에는 기준 원본의 영향이 크다. 세로로 긴 눈은 변형을 제한했다. 입력의 눈 색상과 헤어는 복원하지 않는다.</p></section>
    <footer><p><a href="https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c">小倉小町 by keiichiisozaki</a> · <a href="https://studio.blender.org/characters/gabby/v3/">Gabby (Settlers), Blender Studio / Blender Foundation</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> · 두상 비율, 뒤통수와 목, 눈 및 구강 조립, 표정 리그 변경</p></footer></html>"""
    p = OUT / "review.html"
    p.write_text(page, encoding="utf8")
    files["review.html"] = p
    write(
        "TotalHead_aperture_review.zip",
        files,
        {
            "README.txt": """TotalHead Direct · 눈매와 눈꺼풀
review.html에서 이전과 수정 리그를 비교하세요. Blender 5.2의 Scene Custom Properties에서 JawOpen과 Smile_L, Smile_R 등을 0~1로 조절하세요. head.blend에는 피부가 연결되어 있고 parts.blend에는 23개 편집 부위가 있습니다. 숨겨진 Rig.Welded를 유지하세요. 목 아래는 몸체에 연결하는 경계입니다.
Komachi by keiichiisozaki and Gabby by Blender Studio, CC BY 4.0 https://creativecommons.org/licenses/by/4.0/
Modified eye aperture and tilt, shape, posterior, layered eyes, UV charts, lip contact, lower dental placement, rig and part boundaries. Full credits in each head.json.
"""
        },
    )


if __name__ == "__main__":
    main()
