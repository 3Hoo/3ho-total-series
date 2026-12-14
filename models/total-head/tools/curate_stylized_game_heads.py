"""Curate newly fetched CC0/CC-BY stylized game-character GLBs in data/raw/stylized_game_cc/
by reusing tools.curate_rigged_heads Blender surgical head/part extraction and showcase rendering.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.curate_rigged_heads import (  # noqa: E402
    BLENDER_EXE,
    BLENDER_RIG_WORKER,
    _eye_anchored_align_and_save,
    render_showcase,
)

STYLE_ROOT = ROOT / "data/raw/stylized_game_cc"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-size", type=int, default=20)
    ap.add_argument("--min-quad-ratio", type=float, default=0.70)
    args = ap.parse_args()

    meta_p = STYLE_ROOT / "metadata.json"
    if not meta_p.exists():
        raise FileNotFoundError(f"Missing {meta_p} — run tools/fetch_stylized_game_heads.py first.")
    prov: Dict[str, Dict] = json.loads(meta_p.read_text(encoding="utf-8"))

    stage_dir = STYLE_ROOT / "stage_npz"
    curated_dir = STYLE_ROOT / "curated"
    stage_dir.mkdir(parents=True, exist_ok=True)
    curated_dir.mkdir(parents=True, exist_ok=True)

    tmp_dir = Path(tempfile.mkdtemp(prefix="style_curate_"))
    worker_py = tmp_dir / "rig_worker.py"
    worker_py.write_text(BLENDER_RIG_WORKER, encoding="utf-8")

    items = [m for m in prov.values() if Path(m.get("glb_path", "")).exists()]
    all_recs: List[Dict] = []
    for i in range(0, len(items), args.batch_size):
        batch = items[i : i + args.batch_size]
        jobs = [
            {
                "uid": m["uid"],
                "category": m["category"],
                "license": m["license"],
                "name": m["name"],
                "glb_path": m["glb_path"],
                "stage_npz": str(stage_dir / f"{m['category']}__{m['uid']}.npz"),
            }
            for m in batch
        ]
        cfg_p = tmp_dir / f"cfg_{i}.json"
        out_p = tmp_dir / f"out_{i}.json"
        cfg_p.write_text(json.dumps({"jobs": jobs, "out_json": str(out_p)}), encoding="utf-8")
        subprocess.run(
            [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(worker_py), "--", str(cfg_p)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        batch_recs = json.loads(out_p.read_text(encoding="utf-8"))
        all_recs.extend(batch_recs)
        ok_cnt = sum(1 for r in all_recs if r.get("status") == "stage_ok")
        print(f"[blender-curate] {min(i + len(batch), len(items))}/{len(items)} processed | stage_ok={ok_cnt}", flush=True)

    passed: List[Dict] = []
    rejected: List[Dict] = []
    for r in all_recs:
        if r.get("status") != "stage_ok":
            rejected.append(r)
            continue
        uid = r["uid"]
        fin = _eye_anchored_align_and_save(
            r,
            prov[uid],
            stage_dir / f"{r['category']}__{uid}.npz",
            curated_dir / f"{r['category']}__{uid}.npz",
        )
        if fin.get("status") != "ok":
            rejected.append(fin)
            continue
        if float(fin.get("quad_ratio", 0.0)) < args.min_quad_ratio:
            fin["status"] = f"low_quad_ratio({fin.get('quad_ratio')})"
            Path(fin["npz"]).unlink(missing_ok=True)
            rejected.append(fin)
            continue
        passed.append(fin)

    by_cat: Dict[str, int] = {}
    rej_reasons: Dict[str, int] = {}
    for x in passed:
        by_cat[x["category"]] = by_cat.get(x["category"], 0) + 1
    for x in rejected:
        k = x.get("status", "unknown").split("(")[0]
        rej_reasons[k] = rej_reasons.get(k, 0) + 1

    ordered = sorted(
        passed,
        key=lambda r: (r["category"], -int(r.get("has_brow", False)), -int(r.get("has_oral", False)), -r["quad_ratio"], r["uid"]),
    )
    showcase_p = STYLE_ROOT / "stylized_game_showcase.png"
    sheet_paths: List[str] = []
    if ordered:
        recs_show = [
            {
                "key": f"{x['category']}_{x['uid'][:8]}",
                "npz": x["npz"],
                "label": (
                    f"[{x['category']}] {x['uid'][:8]} | {x['name'][:24]} | {x['license']} | "
                    f"Q={x['quad_ratio']:.2f} F={x['F']} B={'Y' if x['has_brow'] else 'N'} "
                    f"O={'Y' if x['has_oral'] else 'N'} SK={'Y' if x['has_shapekeys'] else 'N'}"
                ),
            }
            for x in ordered[:16]
        ]
        render_showcase(recs_show, showcase_p)
        sheet_paths.append(str(showcase_p))

    manifest = {
        "schema": 1,
        "total_downloaded": len(items),
        "passed_count": len(passed),
        "rejected_count": len(rejected),
        "passed_by_category": by_cat,
        "rejected_reasons": rej_reasons,
        "showcase_sheets": sheet_paths,
        "passed_items": ordered,
        "rejected_items": rejected,
    }
    mp = STYLE_ROOT / "curated_manifest.json"
    mp.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Stylized game curation done: passed={len(passed)}/{len(items)} by_cat={by_cat}")
    print("Rejected reasons:", rej_reasons)
    if sheet_paths:
        print("Showcase:", showcase_p)


if __name__ == "__main__":
    main()
