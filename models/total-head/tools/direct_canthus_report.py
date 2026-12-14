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

from total_head.direct.transfer import BASE, read

BROW = "--brow" in sys.argv
SAGITTAL = "--sagittal" in sys.argv
ORBITAL = "--orbital" in sys.argv or SAGITTAL or BROW
OUT = BASE / ("orbital" if ORBITAL else "canthus")
PREVIOUS = BASE / ("canthus" if ORBITAL else "aperture")
TITLE = "눈 간격과 눈매 복원" if ORBITAL else "눈꼬리와 속눈썹"

SHOTS = [
    ("front", "정면"),
    ("oblique", "사선 35°"),
    ("corner_half", "50° 반쯤 감기"),
    ("closed", "두 눈 감기"),
    ("corner_open", "55° 눈꼬리"),
    ("wink", "미소와 윙크"),
]


if SAGITTAL:
    OUT = BASE / "sagittal"
    PREVIOUS = BASE / "orbital"
    TITLE = "코와 입, 턱의 깊이"
    SHOTS = [
        ("profile", "측면 90°"),
        ("three_quarter", "사선 60°"),
        ("smile_side", "미소와 입 벌림 78°"),
        ("front", "정면"),
        ("oblique", "사선 35°"),
        ("wink", "미소와 윙크"),
    ]


if BROW:
    OUT = BASE / "brow"
    PREVIOUS = BASE / "sagittal"
    TITLE = "눈썹 모양과 이마 움직임"
    SHOTS = [
        ("brow_rest", "정면 확대"),
        ("brow_raise", "눈썹 올리기"),
        ("brow_blink", "눈 감기와 눈썹 올리기"),
        ("front", "정면"),
        ("oblique", "사선 35°"),
        ("wink", "미소와 윙크"),
    ]


def brow_curves(key):
    from total_head.direct.brow import S

    row = read(OUT / "brows.json")["cases"][key]
    lines = []
    for values, color in (
        (row["reference"], "#f6f5ec"),
        (row["before"]["profile"], "#fd976b"),
        (row["after"]["profile"], "#64edd0"),
    ):
        for sign, v in zip((1, -1), values, strict=True):
            y = np.array(v[2:17])
            gap = np.array(v[17:]) * 0.5
            x = v[0] + (v[1] - v[0]) * S
            xx = 330 + 320 * sign * np.r_[x, x[::-1]]
            yy = 340 - 320 * np.r_[y + gap, (y - gap)[::-1]]
            points = " ".join(f"{a:.2f},{b:.2f}" for a, b in zip(xx, yy, strict=True))
            lines.append(
                f'<polygon fill="none" stroke="{color}" stroke-width="1.45" points="{points}"/>'
            )
    return f"""<details><summary>눈썹 윤곽 겹쳐 보기</summary><p>양쪽 눈썹마다 15곳에서 측정한 위·아래 경계다. 얼굴 너비와 눈높이를 맞췄다. 점선은 눈높이와 얼굴 중앙이다.</p>
    원본　<span style="color:#fd976b">이전</span>　<span style="color:#64edd0">수정</span>
    <svg viewBox="0 -25 660 380" style="display:block;width:min(100%,820px)" role="img" aria-label="눈썹 윤곽 비교"><path d="M0 340H660 M330 -20V350" stroke="#637481" stroke-dasharray="4 4"/>{"".join(lines)}</svg></details>"""


def brow_table(data):
    d = read(OUT / "brows.json")
    motion = read(OUT / "motion.json")
    if (
        d["cases"].keys() != motion.keys()
        or d["cases"].keys() != data["cases"].keys()
        or any(
            r["side_states"] != 578 or r["min_quad_dot"] <= 0 for r in motion.values()
        )
    ):
        raise ValueError("Invalid brow sweep")
    rows = d["summary"]
    body = "".join(
        f"<tr><th>{label}</th><td>{rows[k]['count']}</td><td>{rows[k]['before']['iou']:.1%}</td><td>{rows[k]['after']['iou']:.1%}</td><td>{rows[k]['improved_before']}</td></tr>"
        for k, label in (
            ("amarillo", "Blender-chan"),
            ("inspector", "Inspector"),
            ("gabby", "Gabby"),
            ("source", "Komachi"),
            ("all", "전체"),
        )
    )
    return f"""<section><h2>정면 눈썹 영역의 일치도</h2><p>얼굴 너비와 눈높이를 맞춰 양쪽 눈썹 메시를 투영했다. 두 영역의 교집합을 합집합으로 나눈 값이므로 위치와 두께가 조금만 달라도 얇은 눈썹은 점수가 크게 변한다. 원본의 머리카락에 가려진 부분도 평가에 포함했다.</p>
    <table><tr><th>캐릭터</th><th>입력</th><th>이전</th><th>수정</th><th>개선된 입력</th></tr>{body}</table>
    <p>Gabby 31장에 훈련 평균을 적용하면 {rows["gabby"]["control"]["iou"]:.1%}다. 국소 검출기 없이 조립하면 Inspector {rows["inspector"]["control"]["iou"]:.1%}, Blender-chan {rows["amarillo"]["control"]["iou"]:.1%}였다. 같은 캐릭터의 여러 설정과 시점을 반복해 평가했다.</p></section>"""


def profile_lines(key):
    data = read(OUT / "depth.json")
    row = data["cases"][key]
    zs = np.array(data["heights"])
    graphs = []
    for j, yaw in enumerate(data["yaw"]):
        curves = [
            np.asarray(row[stage])[:, j] for stage in ("reference", "before", "after")
        ]
        offset = (np.min(curves) + np.max(curves)) * 0.5
        span = max(0.61, float(np.ptp(curves)) + 0.06)
        lines = []
        for curve, color in zip(curves, ("#f6f5ec", "#fd976b", "#64edd0"), strict=True):
            pts = " ".join(
                f"{(span * 0.5 + offset - x) * 240:.2f},{(1.23 - z) * 240:.2f}"
                for x, z in zip(curve, zs, strict=True)
            )
            lines.append(
                f'<polyline points="{pts}" stroke="{color}" stroke-width="1.6" fill="none"/>'
            )
        graphs.append(
            f'<div style="text-align:center"><b>{yaw:g}°</b><svg viewBox="0 0 {span * 240:.2f} 295" style="display:block;margin:6px auto;width:100%;max-height:300px;background:#222832" role="img" aria-label="{yaw:g}도 깊이 곡선"><path d="M0 55.2H{span * 240:.2f}" stroke="#576677" stroke-dasharray="4 4"/>{"".join(lines)}</svg><small>오차 {row["before_metrics"]["views"][j]:.3f} → {row["after_metrics"]["views"][j]:.3f}</small></div>'
        )
    return f"""<details><summary>원본과 깊이 곡선 겹쳐 보기</summary>
    <p>앞쪽은 왼쪽, 점선은 눈높이다. 시점마다 좌우를 평균했고 턱부터 눈까지의 높이를 1로 맞췄다. 세로축은 높이, 가로축은 해당 각도에서 가장 바깥에 보이는 점의 깊이 성분이다.</p>
    <p>원본 메시　<span style="color:#fd976b">이전</span>　<span style="color:#64edd0">수정</span></p>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;max-width:960px">{"".join(graphs)}</div></details>"""


def depth_table(data):
    summary = read(OUT / "depth.json")
    if summary["cases"].keys() != data["cases"].keys():
        raise ValueError("Different depth population")
    rows = summary["summary"]
    g = rows["gabby"]
    body = "".join(
        f"<tr><th>{label}</th><td>{rows[key]['count']}</td><td>{rows[key]['before']['mae']:.4f}</td><td>{rows[key]['after']['mae']:.4f}</td><td>{rows[key]['better_before']}</td></tr>"
        for key, label in (
            ("amarillo", "Blender-chan"),
            ("inspector", "Inspector"),
            ("gabby", "Gabby"),
            ("source", "Komachi"),
            ("all", "전체"),
        )
    )
    return f"""<section><h2>옆모습과 사선의 깊이 오차</h2>
        <p>턱에서 눈까지의 높이를 1로 정규화한 뒤 73개 높이에서 정면 기준 90°, 75°, 60°, 45°로 돌려 좌우 윤곽의 평균을 구했다. 측면 평균 깊이를 기준으로 맞춰 전체 앞뒤 이동은 제외했다. 평균 절대오차가 작을수록 원본에 가깝다.</p>
        <table><tr><th>캐릭터</th><th>입력</th><th>이전 오차</th><th>수정 오차</th><th>개선된 입력</th></tr>{body}</table>
        <p>Gabby 31장의 깊이 예측을 훈련 평균으로 교체한 오차는 {g["fixed"]["mae"]:.4f}였다. 이미지별 결과는 {g["after"]["mae"]:.4f}였고 {g["better_fixed"]}장에서 훈련 평균보다 나았다. 네 캐릭터에 여러 시점과 설정을 적용한 결과다.</p></section>"""


def verify():
    audit = {k: r for k, r in read(OUT / "audit.json").items() if "error" not in r}
    if len(audit) != 48:
        raise ValueError("Check inputs")
    for key, expected in audit.items():
        with np.load(OUT / "validation" / (key + ".npz")) as z:
            meta = json.loads(z["meta"].item())
            if ORBITAL:
                wall = meta["orbital"]["lining_skin"]
                if wall["unresolved"] or wall["margin"] < 1e-6:
                    raise ValueError("Unverified skin wall")
                with np.load(PREVIOUS / "validation" / (key + ".npz")) as prior:
                    if BROW:
                        if not np.array_equal(prior["lid"], z["lid"]):
                            raise ValueError("Changed lid masks")
                        start = 0
                        for name, n, count in meta["parts"]:
                            is_brow = name.startswith("Brow.")
                            if is_brow and (n, count) != (51, 32):
                                raise ValueError("Unexpected brow layout")
                            sel = slice(start + 4 * int(is_brow), start + count)
                            for field in ("uv", "faces"):
                                if not np.array_equal(z[field][sel], prior[field][sel]):
                                    raise ValueError("Unrelated chart drift")
                            start += count
                        reports = meta["brow"]["reports"]
                        if len(reports) != 6 or any(
                            v["unresolved"] or v["margin"] < 0.0001
                            for v in reports.values()
                        ):
                            raise ValueError("Brow contacts")
                    elif not all(
                        np.array_equal(prior[field], z[field])
                        for field in ("faces", "uv", "lid")
                    ):
                        raise ValueError("Topology drift")
            r = meta["oral"]
            eye = meta["canthus"]
            if (
                eye != expected
                or len(eye["contact"]) != 8
                or any(
                    c["unresolved"] or c["margin"] < 1e-6
                    for c in eye["contact"].values()
                )
            ):
                raise ValueError("Unverified eye intervals")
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
            ) or any(data["summary"].values()):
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
            (BASE / f"dental/TotalHead_{OUT.name}.zip").read_bytes()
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
            or any(row["eyes"]["counts"].values())
        ):
            raise ValueError("Isolated contacts")
    data = read(OUT / "metrics.json")
    if (
        data["cases"].keys() != audit.keys()
        or read(OUT / "visibility.json")["rows"].keys() != audit.keys()
    ):
        raise ValueError("Input population")
    motion = read(OUT / "grid.json")
    sweep = read(OUT / "sweep.json")
    if (
        any(motion["summary"].values())
        or motion["blink_steps"] != 65
        or motion["gaze_steps_per_axis"] != 7
        or motion["cases"].keys() != audit.keys()
        or sweep["cases"].keys() != audit.keys()
        or len(sweep["grid"]) != 99
        or any(len(d) != 99 for x in sweep["cases"].values() for d in x.values())
    ):
        raise ValueError("Motion or coverage grid incomplete")
    return data


def outlines(key):
    import cv2

    from total_head.direct.aperture_metrics import describe, mask, parts, reference

    ref = describe(mask(*reference(key), res=960))[1]
    layers = [ref]
    for p in (PREVIOUS, OUT):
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
            "sweep",
            "grid",
            "visibility",
            "replication",
            "replication_contacts",
        )
    }
    if ORBITAL:
        for task in (
            "six/training",
            "without_inspector/training",
            "brows" if BROW else "depth" if SAGITTAL else "frames",
            *(["motion"] if BROW else []),
        ):
            files[f"metrics/{task}.json"] = OUT / f"{task}.json"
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
        ):
            if not np.array_equal(a["control_vertices"], b["vertices"]) or any(
                not np.array_equal(a[k], b["faces" if k == "faces_local" else k])
                for k in ["faces_local", "uv", "lid"]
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
        prior = PREVIOUS / key if ORBITAL else d / "before"
        shots = "".join(
            f'<div class="pair {k}">{picture("이전 · " + label, (d / "before" if (BROW and k.startswith("brow_")) or (SAGITTAL and k in ("profile", "three_quarter", "smile_side")) else prior) / (k + ".png"))}{picture("수정 · " + label, d / (k + ".png"))}</div>'
            for k, label in SHOTS
        )
        panels.append(f"""<section><h2>{title} <small>{role} · 삼각형 환산 {info["mesh_triangle_equivalent"]:,}개</small></h2>
        <div class="grid">{picture("입력", source)}{shots}</div>
        <small><a href="{escape(info["input_source"])}">{escape(info["input_credit"])}</a> · {escape(info["input_license"])}</small>{brow_curves(key) if BROW else profile_lines(key) if SAGITTAL else ""}{outlines(key)}</section>""")
    tabs = "".join(
        f'<input id="{k}" name="view" type="radio" {"checked" if k == SHOTS[0][0] else ""}><label for="{k}">{label}</label>'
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
    summary = read(OUT / "sweep.json")["summary"]
    gaps = "".join(
        f"<tr><th>±{a}°</th><td>{summary['before'][str(a) + '_0']['total']:,}</td><td>{summary['after'][str(a) + '_0']['total']:,}</td><td>{summary['after'][str(a) + '_0']['max']}</td></tr>"
        for a in (35, 45, 50, 55, 60)
    )
    intro = (
        "각 눈의 속눈썹 다섯 가닥을 윗줄에 연결하고 아래 눈꺼풀 안쪽에 두께를 더했다."
    )
    result = "속눈썹이 짧아지면서 48개 입력 중 47개에서 정면 일치도가 낮아졌다."
    comparison = ""
    if BROW:
        intro = "이전은 Sagittal 리그, 수정은 이미지에서 양쪽 눈썹을 따로 예측한 리그다. 두 눈썹은 각각 쿼드 32개로 연결했다. 눈을 감을 때 이마 피부의 움직임을 따라간다."
        result = "두 눈썹을 제외한 파츠의 정점과 표정 키는 그대로 유지했다."
        comparison = brow_table(data)
    elif SAGITTAL:
        intro = "이전은 Orbital 리그, 수정은 코와 입, 턱의 앞뒤 위치를 이미지에서 예측한 Sagittal 리그다. 측면과 사선 60°는 같은 배율로 렌더링했다."
        result = "이 단계는 깊이 방향으로만 이동한다. 정면의 눈매도 다시 측정했다."
        comparison = depth_table(data)
    elif ORBITAL:
        intro = "이전은 Canthus 모델, 수정은 얼굴 너비에 맞춰 눈 간격과 크기를 예측하는 Orbital 모델이다. 뿌리는 연결된 채 속눈썹 끝의 경로를 복원했다."
        frames = read(OUT / "frames.json")
        if frames["cases"].keys() != data["cases"].keys():
            raise ValueError("Different evaluation set")
        rows = frames["summary"]
        g = rows["gabby"]
        result = f"48개 입력의 평균 정면 일치도는 {rows['all']['before_iou']:.2%}에서 {rows['all']['after_iou']:.2%}로 바뀌었다. 개선된 입력은 {sum(s['better_iou'] for s in groups.values())}개다."
        body = "".join(
            f"<tr><th>{label}</th><td>{rows[key]['before_mae']:.4f}</td><td>{rows[key]['after_mae']:.4f}</td></tr>"
            for key, label in (
                ("amarillo", "Blender-chan"),
                ("inspector", "Inspector"),
                ("gabby", "Gabby"),
                ("source", "Komachi"),
                ("all", "전체"),
            )
        )
        comparison = f"""<section><h2>얼굴 너비에 대한 눈 간격과 크기</h2>
        <p>눈 간격과 가로·세로 크기를 얼굴 너비로 나눈 세 비율의 평균 절대오차다. 값이 작을수록 원본에 가깝다. 위 표의 윤곽 일치도와 달리 눈 사이 거리를 원본에 맞춰 정렬하지 않는다.</p>
        <table><tr><th>캐릭터</th><th>이전 오차</th><th>수정 오차</th></tr>{body}</table>
        <p>Gabby 31장에 같은 조립 과정을 적용했다. 새 모델의 예측을 학습 평균으로 교체하면 정면 일치도는 {g["constant_iou"]:.2%}다. 이미지별 예측은 {g["after_iou"]:.2%}였고, {g["better_than_constant"]}장에서 학습 평균보다 나았다. 다른 계보에는 이 실험 결과를 그대로 적용할 수 없다.</p></section>"""
    page = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>TotalHead · {TITLE}</title><style>
    *{{box-sizing:border-box}}body{{background:#17191e;color:#eff1f0;font:16px/1.65 system-ui,sans-serif;margin:auto;max-width:1440px;padding:3vw;word-break:keep-all}}
    h1{{font-size:clamp(32px,4vw,54px);letter-spacing:-.05em;margin:.32em 0;line-height:1.25}}header,a{{color:#ffb996}}small,p,figcaption{{font-size:14px;font-weight:400;color:#ccd0d6}}p{{max-width:85ch}}
    input{{opacity:0;position:absolute;width:1px}}summary{{cursor:pointer;color:#79dcce;margin:10px 0}}label{{display:inline-block;cursor:pointer;margin:3px;padding:9px 14px;background:#31353e;border-radius:6px}}input:checked+label{{background:#ffb996;color:#211a18}}input:focus-visible+label{{outline:2px solid white}}
    section{{border-top:1px solid #42464d;margin-top:26px;padding-bottom:8px}}.grid{{display:grid;grid-template-columns:1fr 1.35fr 1.35fr;gap:12px;align-items:center}}figure{{margin:0}}figcaption{{text-align:center}}img{{width:100%;aspect-ratio:704/592;object-fit:contain;background:#383d44;border-radius:8px}}.pair{{display:none}}{style}
    table{{width:min(740px,100%);font-size:14px;border-collapse:collapse}}th,td{{border-bottom:1px solid #41454a;text-align:right;padding:9px}}th:first-child{{text-align:left}}
    @media(max-width:720px){{.grid{{grid-template-columns:1fr 1fr;gap:7px}}.grid>figure{{grid-column:1/-1;width:55%;margin:auto}}small{{display:block}}label{{font-size:13px;padding:7px}}}}
    </style><header>TOTALHEAD DIRECT / {OUT.name.upper()}</header><h1>{TITLE}</h1>
    <p>{intro} 시점이나 표정을 선택하면 같은 입력의 이전 리그와 수정 리그가 함께 바뀐다. 정면은 동일한 배율이다. 확대 시점은 각 리그의 눈 위치를 따라간다. 조명과 표시용 재질은 같다. 눈 색상은 Komachi 원작의 맵을 사용했다. 입력의 색상과 헤어는 복원하지 않는다.</p>
    {tabs}{"".join(panels)}
    {comparison}
    <section><h2>눈꼬리 안쪽으로 비치는 피부 뒷면</h2>
    <p>눈높이에서 좌우로 돌려 눈을 뜬 상태, 반쯤 감은 상태, 완전히 감은 상태를 1024×1024로 투영했다. 각 행은 48개 입력에서 양쪽 방향을 합친 288개 화면의 픽셀 수다. 위아래로 10° 기울인 경우에는 일부 각도에서 틈이 남는다.</p>
    <table><tr><th>회전</th><th>이전 누계</th><th>수정 누계</th><th>수정 후 화면당 최대</th></tr>{gaps}</table></section>
    <section><h2>정면 눈 노출 영역의 일치도</h2><p>원본과 출력에서 피부와 속눈썹에 가리지 않은 눈의 영역을 구했다. 눈 중심 간격과 위치를 맞춘 뒤 교집합 면적을 합집합 면적으로 나눈 값이다. 수치가 높을수록 원본의 눈 모양과 더 많이 겹친다. 48장은 네 캐릭터의 여러 시점과 설정이다.</p>
    <table><tr><th>캐릭터</th><th>입력</th><th>이전</th><th>수정</th><th>개선된 입력</th></tr>{table}</table>
    <p>두 눈을 감았을 때 정면과 좌우 25도에서 눈이 열린 상태의 최대 {vis["remaining_eye_max"]:.2%}가 보였다. 이 검사는 512×512로 측정했다.</p>
    <p>{result} 눈의 각도와 비율에는 기준 원본의 영향이 크다. 작업용 실험본이며 상용 납품 품질은 확인되지 않았다.</p></section>
    <footer><p><a href="https://sketchfab.com/3d-models/0e89f32791b6411287922b9d62f45e3c">小倉小町 by keiichiisozaki</a> · <a href="https://studio.blender.org/characters/gabby/v3/">Gabby (Settlers), Blender Studio / Blender Foundation</a> · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> · 두상 비율, 뒤통수와 목, 눈 및 구강 조립, 표정 리그 변경</p></footer></html>"""
    p = OUT / "review.html"
    p.write_text(page, encoding="utf8")
    files["review.html"] = p
    write(
        f"TotalHead_{OUT.name}_review.zip",
        files,
        {
            "README.txt": f"""TotalHead Direct · {TITLE}
review.html에서 이전과 수정 리그를 비교하세요. Blender 5.2의 Scene Custom Properties에서 JawOpen과 Smile_L, Smile_R 등을 0~1로 조절하세요. head.blend에는 피부가 연결되어 있고 parts.blend에는 23개 편집 부위가 있습니다. 숨겨진 Rig.Welded를 유지하세요. 목 아래는 몸체에 연결하는 경계입니다.
Komachi by keiichiisozaki and Gabby by Blender Studio, CC BY 4.0 https://creativecommons.org/licenses/by/4.0/
{"Predicted and retopologized both brows with coupled blink keys. " if BROW else ""}{"Fitted three depth profiles and changed jaw shear. " if SAGITTAL or BROW else ""}{"Adjusted orbital spacing and facial proportions, restored lash tip movement. " if ORBITAL else ""}Joined lash roots, fitted eye shells, added lower lid lining, moved right highlight. Modified eye aperture and tilt, shape, posterior, layered eyes, UV charts, lip contact, lower dental placement, rig and part boundaries. Full credits in each head.json.
"""
        },
    )


if __name__ == "__main__":
    main()
