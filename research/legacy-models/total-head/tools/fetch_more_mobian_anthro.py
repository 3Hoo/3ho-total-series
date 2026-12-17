"""Bonus pass: download and curate the remaining anthro/mobian candidates from Objaverse candidates.json (55..end)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.curate_objaverse_heads import (  # noqa: E402
    BLENDER_EXE,
    BLENDER_WORKER_CODE,
    CURATED_DIR,
    OBJ_ROOT,
    STAGE_DIR,
    _canonical_align_and_save,
)
from tools.fetch_objaverse_cc_heads import _download_glb, download_object_paths  # noqa: E402
from tools.render_category_showcase import render_showcase  # noqa: E402


def main() -> None:
    cand = json.loads((OBJ_ROOT / "candidates.json").read_text(encoding="utf-8"))
    prov_path = OBJ_ROOT / "provenance.json"
    prov = json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.exists() else {}
    obj_paths = download_object_paths()

    targets: List[tuple] = []
    for bucket in ("mobian_cartoon_head", "anthro_furry_head"):
        for m in cand.get(bucket, [])[55:]:
            uid = m["uid"]
            if uid in prov:
                continue
            rp = obj_paths.get(uid)
            if rp:
                targets.append((m, rp))

    print(f"Fetching {len(targets)} remaining mobian/anthro candidates...")
    extra_prov: Dict[str, Dict] = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        fut_map = {ex.submit(_download_glb, m, rp): m for m, rp in targets}
        for fut in as_completed(fut_map):
            m = fut_map[fut]
            status, path = fut.result()
            if path:
                rec = dict(m)
                rec["glb_path"] = path
                extra_prov[m["uid"]] = rec
                prov[m["uid"]] = rec

    prov_path.write_text(json.dumps(prov, indent=2), encoding="utf-8")
    print(f"Downloaded {len(extra_prov)} new GLBs.")
    if not extra_prov:
        return

    tmp_dir = Path(tempfile.mkdtemp(prefix="extra_ma_"))
    worker_py = tmp_dir / "blender_curate.py"
    worker_py.write_text(BLENDER_WORKER_CODE, encoding="utf-8")
    jobs = [
        {
            "uid": m["uid"],
            "category": m["category"],
            "license": m["license"],
            "name": m["name"],
            "glb_path": m["glb_path"],
            "stage_npz": str(STAGE_DIR / f"{m['category']}__{m['uid']}.npz"),
        }
        for m in extra_prov.values()
    ]
    cfg_p = tmp_dir / "cfg.json"
    out_p = tmp_dir / "out.json"
    cfg_p.write_text(json.dumps({"jobs": jobs, "out_json": str(out_p)}), encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(worker_py), "--", str(cfg_p)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    recs = json.loads(out_p.read_text(encoding="utf-8"))
    passed = []
    for r in recs:
        if r.get("status") != "stage_ok":
            continue
        uid = r["uid"]
        fin = _canonical_align_and_save(
            r,
            extra_prov[uid],
            STAGE_DIR / f"{r['category']}__{uid}.npz",
            CURATED_DIR / f"{r['category']}__{uid}.npz",
        )
        passed.append(fin)

    extra_json = OBJ_ROOT / "extra_mobian_anthro_passed.json"
    extra_json.write_text(json.dumps(passed, indent=2), encoding="utf-8")
    print(f"Extra mobian/anthro stage_ok: {len(passed)}/{len(jobs)} -> {extra_json}")
    if passed:
        recs_show = [
            {
                "key": f"{x['category']}_{x['uid'][:8]}",
                "npz": x["npz"],
                "label": f"[{x['category']}] {x['uid'][:8]} | {x['name'][:36]} | Q={x['quad_ratio']:.2f} F={x['F']} | {x['license']}",
            }
            for x in sorted(passed, key=lambda r: (r["category"], -r["quad_ratio"]))
        ]
        render_showcase(recs_show, OBJ_ROOT / "showcase_extra_mobian_anthro.png")


if __name__ == "__main__":
    main()
