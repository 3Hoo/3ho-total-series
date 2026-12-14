"""Re-tokenize TotalHead-AR v2 half-mode corpus using Half-Edge Frontier + Index Pointer Tokenizer."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.ar.pointer_tokenizer import PointerQuadTokenizer  # noqa: E402


def main() -> None:
    src_root = ROOT / "data/ar_corpus_v2"
    dst_root = ROOT / "data/ar_corpus_pointer"
    samples_dir = dst_root / "samples"
    samples_dir.mkdir(parents=True, exist_ok=True)

    src_m = json.loads((src_root / "manifest.json").read_text(encoding="utf-8"))
    tok = PointerQuadTokenizer(resolution=128, block_size=8, offset_size=16, max_ptr=256, half_mode=True)

    new_samples: List[Dict] = []
    strip_lens: List[int] = []
    ptr_lens: List[int] = []
    tot_ptr_hits = 0
    tot_new_verts = 0
    tot_attach = 0
    tot_seed = 0
    tot_skips = 0
    dropped = 0

    for s in src_m["samples"]:
        if s.get("sym_mode", "half") != "half":
            continue
        src_p = src_root / "samples" / f"{s['id']}.npz"
        if not src_p.exists():
            dropped += 1
            continue
        d = dict(np.load(src_p, allow_pickle=False))
        qb = str(s.get("quad_bucket", "auto"))
        seq, st = tok.encode_with_stats(
            d["half_verts"].astype(np.float32),
            d["half_faces"].astype(np.int32),
            d["half_parts"].astype(np.uint8),
            sym_mode="half",
            quad_bucket=qb,
        )
        if len(seq) < 10:
            dropped += 1
            continue

        payload = {
            "tokens": seq.astype(np.int32),
            "pts_nrms": d["pts_nrms"],
            "sym_mode": np.asarray("half"),
            "quad_bucket": np.asarray(qb),
            "full_quads": d["full_quads"],
            "full_faces": d["full_faces"],
            "half_verts": d["half_verts"],
            "half_faces": d["half_faces"],
            "half_parts": d["half_parts"],
        }
        for k in ("hp_pts_nrms", "hp_verts", "hp_faces"):
            if k in d:
                payload[k] = d[k]
        np.savez_compressed(samples_dir / f"{s['id']}.npz", **payload)

        ns = dict(s)
        ns["seq_len"] = int(len(seq))
        ns["npz"] = f"data/ar_corpus_pointer/samples/{s['id']}.npz"
        new_samples.append(ns)

        strip_lens.append(int(s.get("seq_len", len(d["tokens"]))))
        ptr_lens.append(int(len(seq)))
        tot_ptr_hits += st["ptr_hits"]
        tot_new_verts += st["new_verts"]
        tot_attach += st["attach_faces"]
        tot_seed += st["seed_faces"]
        tot_skips += st["skips"]

    out_m = {
        "schema": 1,
        "tokenizer": tok.meta_dict(),
        "samples": new_samples,
        "summary": {
            "total_samples": len(new_samples),
            "dropped": dropped,
            "by_split": {sp: sum(1 for x in new_samples if x["split"] == sp) for sp in ("train", "val", "test", "held_out_eval")},
            "strip_mean_len": round(float(np.mean(strip_lens)), 1),
            "strip_p95_len": int(np.percentile(strip_lens, 95)),
            "ptr_mean_len": round(float(np.mean(ptr_lens)), 1),
            "ptr_p95_len": int(np.percentile(ptr_lens, 95)),
            "pct_le_4096": round(float(np.mean(np.asarray(ptr_lens) <= 4096) * 100.0), 2),
            "ptr_hit_rate": round(tot_ptr_hits / max(tot_ptr_hits + tot_new_verts, 1), 4),
            "attach_face_rate": round(tot_attach / max(tot_attach + tot_seed, 1), 4),
            "avg_skips_per_mesh": round(tot_skips / max(len(new_samples), 1), 1),
        },
    }
    (dst_root / "manifest.json").write_text(json.dumps(out_m, indent=2), encoding="utf-8")
    print("Pointer Corpus Summary:", json.dumps(out_m["summary"], indent=2))


if __name__ == "__main__":
    main()
