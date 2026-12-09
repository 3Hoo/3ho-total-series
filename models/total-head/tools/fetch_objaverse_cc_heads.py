"""Step 2 CPU/Network tool:
Stream allenai/objaverse 160 metadata shards in memory, strictly filter for commercial-safe
CC0 / CC-BY character/animal heads across 5 diverse style buckets, and download top candidates.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT_ROOT = ROOT / "data/raw/objaverse_cc"
CACHE_DIR = OUT_ROOT / "cache"
GLB_DIR = OUT_ROOT / "glbs"
HF_BASE = "https://huggingface.co/datasets/allenai/objaverse/resolve/main"

ALLOWED_CATEGORIES = {"characters-creatures", "animals-pets", "people"}

POS_HEAD_NAME_RE = re.compile(
    r"\b(head|heads|bust|busts|face|faces|portrait|visage|basemesh|base mesh|topology|retopo|headmesh|chibi|vtuber|vroid|fursona|mobian|anthro)\b"
)
POS_TAG_HEAD_RE = re.compile(r"\b(head|bust|face)\b")

REJECT_TERMS = (
    "scan",
    "photogrammetry",
    "3dscan",
    "lidar",
    "raw scan",
    "statue",
    "marble",
    "stone",
    "roman",
    "greek",
    "museum",
    "antique",
    "skull",
    "skeleton",
    "helmet",
    "mask",
    "armor",
    "headphones",
    "headset",
    "headband",
    "headlight",
    "headstone",
    "axe",
    "spear",
    "arrow",
    "furniture",
    "bed",
    "building",
    "plaza",
    "scene",
    "diorama",
    "landscape",
    "room",
    "car",
    "vehicle",
    "gun",
    "weapon",
    "flower",
    "bottle",
    "voxel",
    "minecraft",
    "roblox",
    "lego",
    "pixel",
    "lowpoly rock",
)
REJECT_RE = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in REJECT_TERMS) + r")\b")

BUCKET_KEYWORDS: List[Tuple[str, Tuple[str, ...]]] = [
    (
        "mobian_cartoon_head",
        (
            "mobian",
            "sonic",
            "hedgehog",
            "echidna",
            "toony",
            "toon",
            "mascot",
            "creature",
            "critter",
            "monster",
            "imp",
            "kobold",
            "rat",
            "mouse",
            "squirrel",
            "otter",
        ),
    ),
    (
        "anthro_furry_head",
        (
            "furry",
            "anthro",
            "kemono",
            "fursona",
            "fox",
            "wolf",
            "cat",
            "feline",
            "canine",
            "dog",
            "husky",
            "shiba",
            "rabbit",
            "bunny",
            "dragon",
            "lion",
            "tiger",
            "deer",
            "shark",
            "hyena",
            "raccoon",
            "panda",
            "bear",
            "kitsune",
            "protogen",
        ),
    ),
    (
        "anime_head",
        (
            "anime",
            "manga",
            "vtuber",
            "vroid",
            "jrpg",
            "chibi",
            "kawaii",
            "cel",
            "waifu",
            "genshin",
            "honkai",
            "nier",
        ),
    ),
    (
        "human_real_head",
        (
            "human",
            "female",
            "male",
            "woman",
            "man",
            "girl",
            "boy",
            "realistic",
            "anatomy",
            "ecorche",
            "portrait",
            "basemesh",
            "retopo",
            "topology",
        ),
    ),
    (
        "game_stylized_head",
        (
            "stylized",
            "cartoon",
            "pixar",
            "disney",
            "game",
            "overwatch",
            "arcane",
            "fantasy",
            "elf",
            "orc",
            "goblin",
            "tiefling",
            "hero",
            "warrior",
            "witch",
            "mage",
            "dwarf",
            "alien",
            "demon",
            "cyberpunk",
        ),
    ),
]
BUCKET_RES = {
    b: re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b")
    for b, words in BUCKET_KEYWORDS
}


def download_object_paths(force: bool = False) -> Dict[str, str]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    gz_path = CACHE_DIR / "object-paths.json.gz"
    if not gz_path.exists() or force:
        url = f"{HF_BASE}/object-paths.json.gz"
        print(f"Downloading {url} -> {gz_path} ...")
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(gz_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 20):
                    if chunk:
                        f.write(chunk)
    print(f"Loading {gz_path} ...")
    with gzip.open(gz_path, "rb") as f:
        return json.load(f)


def _classify_and_score(entry: Dict) -> Optional[Tuple[str, float, Dict]]:
    lic = entry.get("license")
    if lic not in ("cc0", "by"):
        return None
    if entry.get("isAgeRestricted"):
        return None
    fc = int(entry.get("faceCount") or 0)
    if not (400 <= fc <= 40000):
        return None
    cats = {c.get("name", "") for c in entry.get("categories", [])}
    if not (cats & ALLOWED_CATEGORIES):
        return None

    name_l = str(entry.get("name") or "").lower()
    tags_l = " ".join(str(t.get("name") or "").lower() for t in entry.get("tags", []))
    txt = f"{name_l} {tags_l}"

    if REJECT_RE.search(txt):
        return None

    has_name_head = bool(POS_HEAD_NAME_RE.search(name_l))
    has_tag_head = bool(POS_TAG_HEAD_RE.search(txt))
    matched_buckets = [b for b, rx in BUCKET_RES.items() if rx.search(txt)]

    # Must match positive head/bust keyword in name, OR (head/bust/face in tags + style bucket)
    if not has_name_head and not (has_tag_head and matched_buckets):
        return None

    if matched_buckets:
        # Prioritize rarer stylized/furry/mobian/anime buckets first when multiple match
        bucket = matched_buckets[0]
    else:
        bucket = "game_stylized_head"

    score = 0.0
    if entry.get("staffpickedAt"):
        score += 50.0
    if re.search(r"\b(topology|retopo|basemesh|base mesh|quad|quads)\b", txt):
        score += 30.0
    if POS_TAG_HEAD_RE.search(name_l):
        score += 25.0
    likes = int(entry.get("likeCount") or 0)
    score += min(likes, 100) * 0.5
    if lic == "cc0":
        score += 10.0
    if fc > 25000:
        score -= 20.0
    if 600 <= fc <= 12000:
        score += 8.0

    user = entry.get("user") or {}
    meta = {
        "uid": entry.get("uid"),
        "name": entry.get("name"),
        "license": lic,
        "user": user.get("username") or user.get("displayName") or "",
        "viewerUrl": entry.get("viewerUrl") or f"https://sketchfab.com/3d-models/{entry.get('uid')}",
        "category": bucket,
        "categories": sorted(cats),
        "faceCount": fc,
        "vertexCount": int(entry.get("vertexCount") or 0),
        "likeCount": likes,
        "staffpicked": bool(entry.get("staffpickedAt")),
        "tags": [t.get("name") for t in entry.get("tags", [])[:12]],
        "score": round(score, 2),
    }
    return bucket, score, meta


def _scan_one_shard(shard_idx: int) -> Tuple[int, List[Dict]]:
    shard_name = f"000-{shard_idx:03d}.json.gz"
    url = f"{HF_BASE}/metadata/{shard_name}"
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=45)
            if r.status_code == 429:
                time.sleep(2.0 * (attempt + 1))
                continue
            r.raise_for_status()
            data = json.loads(gzip.decompress(r.content))
            out: List[Dict] = []
            for entry in data.values():
                res = _classify_and_score(entry)
                if res is not None:
                    out.append(res[2])
            return shard_idx, out
        except Exception:
            if attempt == 2:
                return shard_idx, []
            time.sleep(1.0)
    return shard_idx, []


def scan_metadata_shards(n_shards: int = 160, workers: int = 12) -> Dict[str, List[Dict]]:
    cand_path = OUT_ROOT / "candidates.json"
    if cand_path.exists():
        print(f"Loading existing candidates from {cand_path}")
        return json.loads(cand_path.read_text(encoding="utf-8"))

    by_bucket: Dict[str, List[Dict]] = {b: [] for b, _ in BUCKET_KEYWORDS}
    t0 = time.time()
    done = 0
    total_hits = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_scan_one_shard, i) for i in range(n_shards)]
        for fut in as_completed(futs):
            _, hits = fut.result()
            done += 1
            for m in hits:
                by_bucket[m["category"]].append(m)
            total_hits += len(hits)
            if done % 20 == 0 or done == n_shards:
                print(
                    f"[scan] {done}/{n_shards} shards ({time.time() - t0:.1f}s) | hits={total_hits} "
                    + " ".join(f"{k.split('_')[0]}={len(v)}" for k, v in by_bucket.items()),
                    flush=True,
                )

    for b in by_bucket:
        by_bucket[b].sort(key=lambda m: (-m["score"], -m["likeCount"], m["faceCount"]))

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    cand_path.write_text(json.dumps(by_bucket, indent=2), encoding="utf-8")
    return by_bucket


def _download_glb(meta: Dict, rel_path: str, max_bytes: int = 25 * 1024 * 1024) -> Tuple[str, str]:
    uid = meta["uid"]
    bucket = meta["category"]
    dst = GLB_DIR / bucket / f"{uid}.glb"
    if dst.exists() and dst.stat().st_size > 1024:
        return "cached", str(dst)

    url = f"{HF_BASE}/{rel_path.lstrip('/')}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".glb.part")
    for attempt in range(3):
        try:
            with requests.get(url, stream=True, timeout=45, allow_redirects=True) as r:
                if r.status_code == 429:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                r.raise_for_status()
                clen = int(r.headers.get("Content-Length") or 0)
                if clen > max_bytes:
                    return f"skip_size({clen})", ""
                written = 0
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1 << 18):
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > max_bytes:
                            f.close()
                            tmp.unlink(missing_ok=True)
                            return f"skip_stream_size(>{max_bytes})", ""
                        f.write(chunk)
            tmp.replace(dst)
            return "ok", str(dst)
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            if attempt == 2:
                return f"err:{type(exc).__name__}", ""
            time.sleep(1.0)
    return "err", ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-bucket", type=int, default=55)
    ap.add_argument("--shards", type=int, default=160)
    ap.add_argument("--scan-workers", type=int, default=12)
    ap.add_argument("--dl-workers", type=int, default=8)
    args = ap.parse_args()

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    by_bucket = scan_metadata_shards(n_shards=args.shards, workers=args.scan_workers)
    obj_paths = download_object_paths()

    selected: List[Tuple[Dict, str]] = []
    for bucket, items in by_bucket.items():
        cnt = 0
        for m in items:
            rp = obj_paths.get(m["uid"])
            if not rp:
                continue
            selected.append((m, rp))
            cnt += 1
            if cnt >= args.per_bucket:
                break

    print(f"Downloading up to {len(selected)} GLBs across {len(by_bucket)} buckets...")
    provenance: Dict[str, Dict] = {}
    stats: Dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=args.dl_workers) as ex:
        fut_map = {ex.submit(_download_glb, m, rp): m for m, rp in selected}
        for i, fut in enumerate(as_completed(fut_map), 1):
            m = fut_map[fut]
            status, path = fut.result()
            stats[status] = stats.get(status, 0) + 1
            if path:
                rec = dict(m)
                rec["glb_path"] = path
                provenance[m["uid"]] = rec
            if i % 30 == 0 or i == len(selected):
                print(f"[dl] {i}/{len(selected)} | {stats}", flush=True)

    prov_path = OUT_ROOT / "provenance.json"
    prov_path.write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    print(f"Saved {len(provenance)} downloaded entries -> {prov_path}")
    bucket_dl = {}
    for rec in provenance.values():
        b = rec["category"]
        bucket_dl[b] = bucket_dl.get(b, 0) + 1
    print("Downloaded per bucket:", bucket_dl)


if __name__ == "__main__":
    main()
