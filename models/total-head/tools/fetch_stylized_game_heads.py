"""Fetch commercial-safe (CC0 / CC-BY) stylized game-character heads from allenai/objaverse
(Splatoon / Overwatch / Valorant / Endfield / ZZZ / Genshin aesthetics) into data/raw/stylized_game_cc/.
Excludes already-downloaded UIDs from objaverse_rigged/glbs and objaverse_cc/glbs.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.fetch_objaverse_rigged_heads import ALLOWED_CATEGORIES, HF_BASE, OBJECT_PATHS_GZ, REJECT_RE, RIG_RE  # noqa: E402

OUT_ROOT = ROOT / "data/raw/stylized_game_cc"
GLB_DIR = OUT_ROOT / "glbs"

STYLE_BUCKET_SPECS: List[Tuple[str, Tuple[str, ...]]] = [
    (
        "splatoon_cartoon",
        (
            "splatoon",
            "inkling",
            "octoling",
            "nintendo",
            "zelda",
            "pokemon",
            "chibi",
            "cartoon girl",
            "cartoon boy",
            "stylized chibi",
        ),
    ),
    (
        "overwatch_stylized",
        (
            "overwatch",
            "tracer",
            "dva",
            "mercy",
            "widowmaker",
            "kiriko",
            "valorant",
            "jett",
            "arcane",
            "jinx",
            "fortnite",
            "league of legends",
            "pixar",
            "stylized girl",
            "stylized hero",
            "stylized woman",
        ),
    ),
    (
        "endfield_anime_modern",
        (
            "arknights",
            "endfield",
            "genshin",
            "honkai",
            "star rail",
            "zenless",
            "zzz",
            "wuthering",
            "blue archive",
            "nikke",
            "hololive",
            "vroid",
            "vtuber",
            "anime girl",
            "anime head",
            "anime character",
        ),
    ),
]
STYLE_BUCKET_RES = {b: re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b") for b, words in STYLE_BUCKET_SPECS}
FACIAL_BONUS_RE = re.compile(r"\b(vrm|vroid|vtuber|blendshape|blendshapes|shapekey|shapekeys|facial)\b")


def _existing_uids() -> Set[str]:
    uids: Set[str] = set()
    for base in (ROOT / "data/raw/objaverse_rigged/glbs", ROOT / "data/raw/objaverse_cc/glbs"):
        if base.exists():
            for p in base.rglob("*.glb"):
                uids.add(p.stem)
    return uids


def _classify_stylized(entry: Dict, skip_uids: Set[str]) -> Optional[Dict]:
    uid = entry.get("uid")
    if not uid or uid in skip_uids:
        return None
    lic = entry.get("license")
    if lic not in ("cc0", "by"):
        return None
    if entry.get("isAgeRestricted"):
        return None
    fc = int(entry.get("faceCount") or 0)
    if not (2000 <= fc <= 120000):
        return None
    cats = {c.get("name", "") for c in entry.get("categories", [])}
    if not (cats & ALLOWED_CATEGORIES):
        return None

    name_l = str(entry.get("name") or "").lower()
    tags_l = " ".join(str(t.get("name") or "").lower() for t in entry.get("tags", []))
    txt = f"{name_l} {tags_l}"
    if REJECT_RE.search(txt):
        return None

    anim_cnt = int(entry.get("animationCount") or 0)
    likes = int(entry.get("likeCount") or 0)
    if anim_cnt <= 0 and not RIG_RE.search(txt) and likes < 25:
        return None

    bucket = None
    for b, _ in STYLE_BUCKET_SPECS:
        if STYLE_BUCKET_RES[b].search(txt):
            bucket = b
            break
    if bucket is None:
        return None

    score = 0.0
    if entry.get("staffpickedAt"):
        score += 50.0
    if FACIAL_BONUS_RE.search(txt):
        score += 35.0
    if RIG_RE.search(txt) or anim_cnt > 0:
        score += 20.0
    score += min(likes, 120) * 0.5
    if lic == "cc0":
        score += 10.0
    if fc > 70000:
        score -= 15.0

    user = entry.get("user") or {}
    return {
        "uid": uid,
        "name": entry.get("name"),
        "license": lic,
        "user": user.get("username") or user.get("displayName") or "",
        "viewerUrl": entry.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}",
        "category": bucket,
        "categories": sorted(cats),
        "faceCount": fc,
        "animationCount": anim_cnt,
        "likeCount": likes,
        "staffpicked": bool(entry.get("staffpickedAt")),
        "tags": [t.get("name") for t in entry.get("tags", [])[:12]],
        "score": round(score, 2),
    }


def _scan_shard(shard_idx: int, skip_uids: Set[str]) -> List[Dict]:
    url = f"{HF_BASE}/metadata/000-{shard_idx:03d}.json.gz"
    for attempt in range(4):
        try:
            r = requests.get(url, timeout=45)
            if r.status_code in (429, 502, 503):
                time.sleep(2.5 * (attempt + 1))
                continue
            r.raise_for_status()
            data = json.loads(gzip.decompress(r.content))
            out = []
            for entry in data.values():
                m = _classify_stylized(entry, skip_uids)
                if m is not None:
                    out.append(m)
            return out
        except Exception:
            if attempt == 3:
                return []
            time.sleep(1.5 * (attempt + 1))
    return []


def _download_glb_to(meta: Dict, rel_path: str, max_bytes: int = 35 * 1024 * 1024) -> Tuple[str, str]:
    uid = meta["uid"]
    bucket = meta["category"]
    dst = GLB_DIR / bucket / f"{uid}.glb"
    if dst.exists() and dst.stat().st_size > 1024:
        return "cached", str(dst)

    url = f"{HF_BASE}/{rel_path.lstrip('/')}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".glb.part")
    for attempt in range(4):
        try:
            with requests.get(url, stream=True, timeout=50, allow_redirects=True) as r:
                if r.status_code in (429, 502, 503):
                    time.sleep(2.5 * (attempt + 1))
                    continue
                r.raise_for_status()
                clen = int(r.headers.get("Content-Length") or 0)
                if clen > max_bytes:
                    return f"skip_size({clen})", ""
                written = 0
                with open(tmp, "wb") as f:
                    for ch in r.iter_content(chunk_size=1 << 18):
                        if not ch:
                            continue
                        written += len(ch)
                        if written > max_bytes:
                            f.close()
                            tmp.unlink(missing_ok=True)
                            return "skip_stream_size", ""
                        f.write(ch)
            tmp.replace(dst)
            return "ok", str(dst)
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            if attempt == 3:
                return f"err:{type(exc).__name__}", ""
            time.sleep(1.5)
    return "err", ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shards", type=int, default=160)
    ap.add_argument("--scan-workers", type=int, default=8)
    ap.add_argument("--dl-workers", type=int, default=8)
    ap.add_argument("--max-per-bucket", type=int, default=12)
    args = ap.parse_args()

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    cand_p = OUT_ROOT / "candidates.json"
    skip_uids = _existing_uids()
    print(f"Skipping {len(skip_uids)} existing UIDs from objaverse_rigged / objaverse_cc")

    if cand_p.exists():
        by_bucket = json.loads(cand_p.read_text(encoding="utf-8"))
        print(f"Loaded cached candidates -> {cand_p}")
    else:
        by_bucket = {b: [] for b, _ in STYLE_BUCKET_SPECS}
        t0 = time.time()
        done = 0
        with ThreadPoolExecutor(max_workers=args.scan_workers) as ex:
            futs = [ex.submit(_scan_shard, i, skip_uids) for i in range(args.shards)]
            for fut in as_completed(futs):
                hits = fut.result()
                done += 1
                for m in hits:
                    by_bucket[m["category"]].append(m)
                if done % 20 == 0 or done == args.shards:
                    print(
                        f"[scan] {done}/{args.shards} ({time.time() - t0:.1f}s) | "
                        + " ".join(f"{k.split('_')[0]}={len(v)}" for k, v in by_bucket.items()),
                        flush=True,
                    )
        for b in by_bucket:
            by_bucket[b].sort(key=lambda m: (-m["score"], -m["likeCount"], m["faceCount"]))
        cand_p.write_text(json.dumps(by_bucket, indent=2), encoding="utf-8")

    with gzip.open(OBJECT_PATHS_GZ, "rb") as f:
        obj_paths = json.load(f)

    meta_p = OUT_ROOT / "metadata.json"
    downloaded: Dict[str, Dict] = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
    selected: List[Tuple[Dict, str]] = []
    for b, _ in STYLE_BUCKET_SPECS:
        cnt = 0
        for m in by_bucket.get(b, []):
            rp = obj_paths.get(m["uid"])
            if not rp:
                continue
            cnt += 1
            if cnt <= args.max_per_bucket:
                if m["uid"] in downloaded and Path(downloaded[m["uid"]].get("glb_path", "")).exists():
                    continue
                selected.append((m, rp))
            if cnt >= args.max_per_bucket:
                break

    print(f"Downloading {len(selected)} new stylized game GLBs (max_per_bucket={args.max_per_bucket})...")
    dl_stats: Dict[str, int] = {}
    if selected:
        with ThreadPoolExecutor(max_workers=args.dl_workers) as ex:
            futs = {ex.submit(_download_glb_to, m, rp): m for m, rp in selected}
            for i, fut in enumerate(as_completed(futs), 1):
                m = futs[fut]
                st, path = fut.result()
                dl_stats[st] = dl_stats.get(st, 0) + 1
                if path:
                    rec = dict(m)
                    rec["glb_path"] = path
                    downloaded[m["uid"]] = rec
                if i % 10 == 0 or i == len(selected):
                    print(f"[dl] {i}/{len(selected)} | {dl_stats}", flush=True)

    meta_p.write_text(json.dumps(downloaded, indent=2), encoding="utf-8")
    by_cat: Dict[str, int] = {}
    for rec in downloaded.values():
        by_cat[rec["category"]] = by_cat.get(rec["category"], 0) + 1
    print(f"Saved {len(downloaded)} metadata entries -> {meta_p}")
    print("By bucket:", by_cat)


if __name__ == "__main__":
    main()
