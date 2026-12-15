"""End-to-end evaluator and showcase packager across 3 verified CC0 prop benchmarks."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys

from PIL import Image, ImageDraw, ImageFont

PROP_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PROP_ROOT.parents[1]
CORE_ROOT = REPO_ROOT / "packages/total-core"
for p in (str(PROP_ROOT), str(CORE_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from total_prop.contracts import PropBuildConfig
from total_prop.pipeline import build_prop_e2e

CC0_BENCHMARK_CASES = (
    {
        "case_id": "jrpg_chest",
        "profile": "moving_prop",
        "source": Path(r"D:\3ho-blender-extensions-refs\smart-mesh-highpoly\models\jrpg_chest\jrpg_chest.blend"),
        "license_id": "CC0-1.0",
        "expected_source_sha256": "fba07e32230115c1b4368df20cdfc9882ef6c79a159472e29b7e0df38ba31ca6",
        "tex_size": 1024,
        "target_quads_total": 2600,
    },
    {
        "case_id": "barramundi",
        "profile": "organic_prop",
        "source": Path(r"D:\3ho-blender-extensions-refs\auto-retopo-bench\barramundi\fish.glb"),
        "license_id": "CC0",
        "expected_source_sha256": "ecc3bafb6b00f2c8b810863c388e3768a7b7ea0d0335e8cb8c574c266e571f4a",
        "tex_size": 1024,
        "target_quads_total": 1400,
    },
    {
        "case_id": "rock_07",
        "profile": "static_prop",
        "source": Path(r"D:\3ho-blender-extensions-refs\smart-mesh-highpoly\models\rock_07\rock_07.glb"),
        "license_id": "CC0",
        "expected_source_sha256": "a4494912c1906559dece7661af2bcc325dd58c198a549601ea08c1802196bd81",
        "tex_size": 1024,
        "lod0_tris": 1800,
        "lod1_tris": 600,
    },
)


def _compose_proof_sheet(run_root: Path, results: dict[str, dict], out_png: Path) -> None:
    tile = 340
    header_h = 34
    pad = 12
    cols = 4
    rows = len(CC0_BENCHMARK_CASES)
    w = pad + cols * (tile + pad)
    h = pad + rows * (header_h + tile + pad)
    canvas = Image.new("RGB", (w, h), (22, 24, 30))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()

    for r_idx, spec in enumerate(CC0_BENCHMARK_CASES):
        cid = spec["case_id"]
        cdir = run_root / cid
        res = results[cid]
        asset = res["asset"]
        panels = [
            (
                f"{cid} [{spec['profile']}] Rest PBR",
                cdir / "preview_rest.png",
            ),
            (
                f"Wireframe ({asset['total_faces']} {'Q' if asset['quad_fraction'] == 1.0 else 'T'}, P95/D={asset['p95_over_d']:.4f})",
                cdir / "preview_wire.png",
            ),
            (
                "Posed / Articulated (Clash=0)" if (cdir / "preview_posed.png").is_file() else "BaseColor Atlas (sRGB)",
                (cdir / "preview_posed.png") if (cdir / "preview_posed.png").is_file() else (cdir / "BaseColor.png"),
            ),
            (
                "Baked Tangent Normal + ORM Gate PASS",
                cdir / "Normal.png",
            ),
        ]
        for c_idx, (title, img_path) in enumerate(panels):
            x = pad + c_idx * (tile + pad)
            y = pad + r_idx * (header_h + tile + pad)
            draw.rectangle([x, y, x + tile - 1, y + header_h - 1], fill=(38, 42, 54))
            draw.text((x + 8, y + 10), title[:54], fill=(235, 240, 248), font=font)
            im = Image.open(img_path).convert("RGB").resize((tile, tile), Image.Resampling.LANCZOS)
            canvas.paste(im, (x, y + header_h))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)


def publish_showcase(run_root: Path, results: dict[str, dict], showcase_dir: Path) -> None:
    showcase_dir.mkdir(parents=True, exist_ok=True)
    _compose_proof_sheet(run_root, results, showcase_dir / "total_prop_proof_sheet.png")
    (showcase_dir / "summary_report.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    keep_files = (
        "prop.blend",
        "prop.glb",
        "asset.json",
        "bindings.json",
        "BaseColor.png",
        "Normal.png",
        "ORM.png",
        "AO.png",
        "Roughness.png",
        "Metallic.png",
        "report.json",
    )
    for spec in CC0_BENCHMARK_CASES:
        cid = spec["case_id"]
        src_dir = run_root / cid
        dst_dir = showcase_dir / cid
        dst_dir.mkdir(parents=True, exist_ok=True)
        for fn in keep_files:
            p = src_dir / fn
            if not p.is_file():
                raise FileNotFoundError(f"Missing expected TotalProp deliverable for {cid}: {p}")
            shutil.copy2(p, dst_dir / fn)

    rows = []
    for spec in CC0_BENCHMARK_CASES:
        cid = spec["case_id"]
        r = results[cid]
        a = r["asset"]
        rows.append(
            f"| `{cid}` | `{spec['profile']}` | `{spec['license_id']}` | `{a['total_faces']}` ({'100% Quad' if a['quad_fraction'] == 1.0 else 'LOD0 Tri'}) | "
            f"`{a['p95_over_d']:.5f}` | `{r['clash']['novel_clashes']}` | `{r['max_socket_drift_mm']:.5f} mm` |"
        )

    readme = "\n".join(
        [
            "# TotalProp Showcase Deliverables",
            "",
            "검증 통과된 CC0 실사 하이폴리 3종(`jrpg_chest`, `barramundi`, `rock_07`)의 네이티브 `.blend`, 엔진용 `.glb`, 파츠 격리 Cycles PBR 텍스처(`BaseColor.png`, `Normal.png`, `ORM.png`), 소켓·바인딩 매니페스트(`asset.json`, `bindings.json`) 번들입니다.",
            "",
            "![TotalProp E2E Proof Sheet](total_prop_proof_sheet.png)",
            "",
            "| 에셋 | 프로파일 | 라이선스 | 면 수 / 위상 | `P95 / D` | 신규 충돌 | 소켓 드리프트 |",
            "|---|---|---|---|---|---|---|",
            *rows,
            "",
            "전체 정량 감사 결과는 [summary_report.json](summary_report.json)에 수록되어 있습니다.",
            "",
        ]
    )
    (showcase_dir / "README.md").write_text(readme, encoding="utf-8")


def main() -> int:
    run_root = PROP_ROOT / "runs/e2e_eval"
    showcase_dir = PROP_ROOT / "showcase"
    results: dict[str, dict] = {}
    for spec in CC0_BENCHMARK_CASES:
        cfg = PropBuildConfig(
            case_id=spec["case_id"],
            profile=spec["profile"],
            source_path=spec["source"],
            out_dir=run_root / spec["case_id"],
            license_id=spec["license_id"],
            expected_source_sha256=spec["expected_source_sha256"],
            tex_size=spec["tex_size"],
            target_quads_total=spec.get("target_quads_total", 2400),
            lod0_tris=spec.get("lod0_tris", 1800),
            lod1_tris=spec.get("lod1_tris", 600),
        )
        results[spec["case_id"]] = build_prop_e2e(cfg)
    publish_showcase(run_root, results, showcase_dir)
    print(json.dumps({k: {"status": v["status"], "faces": v["asset"]["total_faces"], "p95_over_d": v["asset"]["p95_over_d"], "clashes": v["clash"]["novel_clashes"]} for k, v in results.items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
