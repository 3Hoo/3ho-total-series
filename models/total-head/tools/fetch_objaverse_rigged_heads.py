"""Step 1: Scan allenai/objaverse 160 metadata shards for commercial-safe CC0/CC-BY rigged
multi-part characters (anime/VRM/VTuber, furry/anthro, mobian/cartoon, stylized game)
and download up to 360 GLBs into data/raw/objaverse_rigged/glbs/.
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
OUT_ROOT = ROOT / "data/raw/objaverse_rigged"
GLB_DIR = OUT_ROOT / "glbs"
OBJECT_PATHS_GZ = ROOT / "data/raw/objaverse_cc/cache/object-paths.json.gz"
HF_BASE = "https://huggingface.co/datasets/allenai/objaverse/resolve/main"

ALLOWED_CATEGORIES = {"characters-creatures", "people"}

RIG_RE = re.compile(
    r"\b(rig|rigged|vrm|vroid|vtuber|vrchat|mmd|blendshape|blendshapes|shapekey|shapekeys|"
    r"shape key|facial|avatar|game-ready|game ready|animation-ready|animatable)\b"
)

REJECT_TERMS = (
    "scan",
    "photogrammetry",
    "3dscan",
    "statue",
    "marble",
    "armor",
    "helmet",
    "mech",
    "mecha",
    "robot",
    "skeleton",
    "skull",
    "zombie",
    "voxel",
    "minecraft",
    "roblox",
    "lego",
    "ps1",
    "psx",
    "n64",
    "pixel",
    "stickman",
    "mannequin",
    "weapon",
    "gun",
    "sword",
    "prop",
    "diorama",
    "scene",
    "vehicle",
    "car",
    "building",
    "furniture",
    "paw",
    "hand only",
    "foot",
)
REJECT_RE = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in REJECT_TERMS) + r")\b")

BUCKET_SPECS: List[Tuple[str, int, Tuple[str, ...]]] = [
    (
        "anime_rig",
        110,
        (
            "anime",
            "vrm",
            "vroid",
            "vtuber",
            "mmd",
            "manga",
            "jrpg",
            "chibi",
            "genshin",
            "honkai",
            "zenless",
            "zzz",
            "waifu",
            "cel",
            "vrchat",
            "b3d",
        ),
    ),
    (
        "furry_rig",
        90,
        (
            "furry",
            "anthro",
            "kemono",
            "fursona",
            "fox",
            "wolf",
            "cat",
            "neko",
            "rabbit",
            "bunny",
            "dragon",
            "canine",
            "feline",
            "protogen",
            "shiba",
            "husky",
            "hyena",
            "deer",
            "lion",
            "tiger",
            "bear",
            "raccoon",
        ),
    ),
    (
        "mobian_rig",
        80,
        (
            "mobian",
            "sonic",
            "hedgehog",
            "echidna",
            "cartoon",
            "toony",
            "toon",
            "pixar",
            "disney",
            "mascot",
        ),
    ),
    (
        "game_stylized_rig",
        80,
        (
            "stylized",
            "overwatch",
            "arcane",
            "fortnite",
            "fantasy",
            "elf",
            "rpg",
            "hero",
            "game-ready",
            "character",
            "girl",
            "boy",
            "woman",
            "man",
            "female",
            "male",
        ),
    ),
]
BUCKET_RES = {b: re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b") for b, _, words in BUCKET_SPECS}
FACIAL_BONUS_RE = re.compile(r"\b(vrm|vroid|vtuber|blendshape|blendshapes|shapekey|shapekeys|facial)\b")


def _classify_and_score(entry: Dict) -> Optional[Dict]:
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
    if anim_cnt <= 0 and not RIG_RE.search(txt):
        return None

    bucket = None
    for b, _, _ in BUCKET_SPECS:
        if BUCKET_RES[b].search(txt):
            bucket = b
            break
    if bucket is None:
        return None

    score = 0.0
    if entry.get("staffpickedAt"):
        score += 50.0
    if FACIAL_BONUS_RE.search(txt):
        score += 35.0
    if anim_cnt > 0:
        score += 20.0
    likes = int(entry.get("likeCount") or 0)
    score += min(likes, 100) * 0.5
    if lic == "cc0":
        score += 10.0
    if fc > 70000:
        score -= 15.0

    user = entry.get("user") or {}
    return {
        "uid": entry.get("uid"),
        "name": entry.get("name"),
        "license": lic,
        "user": user.get("username") or user.get("displayName") or "",
        "viewerUrl": entry.get("viewerUrl") or f"https://sketchfab.com/3d-models/{entry.get('uid')}",
        "category": bucket,
        "categories": sorted(cats),
        "faceCount": fc,
        "animationCount": anim_cnt,
        "likeCount": likes,
        "staffpicked": bool(entry.get("staffpickedAt")),
        "tags": [t.get("name") for t in entry.get("tags", [])[:12]],
        "score": round(score, 2),
    }


def _scan_one_shard(shard_idx: int) -> List[Dict]:
    url = f"{HF_BASE}/metadata/000-{shard_idx:03d}.json.gz"
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=45)
            if r.status_code == 429:
                time.sleep(2.0 * (attempt + 1))
                continue
            r.raise_for_status()
            data = json.loads(gzip.decompress(r.content))
            hits = []
            for entry in data.values():
                m = _classify_and_score(entry)
                if m is not None:
                    hits.append(m)
            return hits
        except Exception:
            if attempt == 2:
                return []
            time.sleep(1.0)
    return []


def scan_shards(n_shards: int = 160, workers: int = 12) -> Dict[str, List[Dict]]:
    cand_p = OUT_ROOT / "candidates.json"
    if cand_p.exists():
        print(f"Loading cached rigged candidates -> {cand_p}")
        return json.loads(cand_p.read_text(encoding="utf-8"))

    by_bucket: Dict[str, List[Dict]] = {b: [] for b, _, _ in BUCKET_SPECS}
    t0 = time.time()
    done = 0
    tot = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_scan_one_shard, i) for i in range(n_shards)]
        for fut in as_completed(futs):
            hits = fut.result()
            done += 1
            for m in hits:
                by_bucket[m["category"]].append(m)
            tot += len(hits)
            if done % 20 == 0 or done == n_shards:
                print(
                    f"[scan] {done}/{n_shards} ({time.time() - t0:.1f}s) | total={tot} "
                    + " ".join(f"{k.split('_')[0]}={len(v)}" for k, v in by_bucket.items()),
                    flush=True,
                )

    for b in by_bucket:
        by_bucket[b].sort(key=lambda m: (-m["score"], -m["likeCount"], m["faceCount"]))

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    cand_p.write_text(json.dumps(by_bucket, indent=2), encoding="utf-8")
    return by_bucket


def _download_glb(meta: Dict, rel_path: str, max_bytes: int = 35 * 1024 * 1024) -> Tuple[str, str]:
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
            with requests.get(url, stream=True, timeout=50, allow_redirects=True) as r:
                if r.status_code == 429:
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
                            return f"skip_stream_size", ""
                        f.write(ch)
            tmp.replace(dst)
            return "ok", str(dst)
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            if attempt == 2:
                return f"err:{type(exc).__name__}", ""
            time.sleep(1.0)
    return "err", ""


def _fetch_toxsam_cc0_vrms(provenance: Dict[str, Dict], max_bytes: int = 35 * 1024 * 1024) -> int:
    import struct

    url = "https://raw.githubusercontent.com/ToxSam/open-source-avatars/main/data/avatars/toxsam.json"
    r = requests.get(url, timeout=20)
    if not r.ok:
        return 0
    items = r.json()
    if isinstance(items, dict):
        items = items.get("data", list(items.values()))

    added = 0
    vrm_dir = GLB_DIR / "cc0_vrm"
    vrm_dir.mkdir(parents=True, exist_ok=True)
    for item in items:
        vrm_url = item.get("model_file_url") or item.get("vrm_url")
        if not vrm_url:
            continue
        raw_id = str(item.get("id") or item.get("name") or added).replace("/", "_")
        uid = f"toxsam_{raw_id[-12:]}"
        dst = vrm_dir / f"{uid}.glb"
        if uid in provenance and dst.exists() and dst.stat().st_size > 1024:
            continue
        try:
            with requests.get(vrm_url, stream=True, timeout=30) as vr:
                if not vr.ok:
                    continue
                buf = bytearray()
                for ch in vr.iter_content(chunk_size=1 << 17):
                    buf.extend(ch)
                    if len(buf) > max_bytes:
                        buf.clear()
                        break
            if len(buf) < 20 or bytes(buf[:4]) != b"glTF":
                continue
            clen, ctype = struct.unpack_from("<II", buf, 12)
            if ctype != 0x4E4F534A:
                continue
            gltf = json.loads(bytes(buf[20 : 20 + clen]).decode("utf-8"))
            meta = gltf.get("extensions", {}).get("VRM", {}).get("meta", {})
            lic = str(meta.get("licenseName") or "")
            comm = str(meta.get("commercialUssageName") or "")
            if lic not in ("CC0", "CC_BY") or comm.lower() == "disallow":
                continue
            dst.write_bytes(bytes(buf))
            provenance[uid] = {
                "uid": uid,
                "name": str(item.get("name") or meta.get("title") or uid),
                "license": lic.lower(),
                "user": str(meta.get("author") or "ToxSam"),
                "viewerUrl": vrm_url,
                "category": "cc0_vrm",
                "faceCount": 0,
                "likeCount": 0,
                "glb_path": str(dst),
            }
            added += 1
        except Exception:
            continue
    print(f"[toxsam] Verified & added {added} CC0/CC_BY VRM/GLB files.")
    return added


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shards", type=int, default=160)
    ap.add_argument("--scan-workers", type=int, default=12)
    ap.add_argument("--dl-workers", type=int, default=8)
    ap.add_argument("--anime", type=int, default=110)
    ap.add_argument("--furry", type=int, default=90)
    ap.add_argument("--mobian", type=int, default=80)
    ap.add_argument("--game", type=int, default=80)
    ap.add_argument("--add-toxsam", action="store_true")
    args = ap.parse_args()

    quotas = {
        "anime_rig": args.anime,
        "furry_rig": args.furry,
        "mobian_rig": args.mobian,
        "game_stylized_rig": args.game,
    }

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    by_bucket = scan_shards(n_shards=args.shards, workers=args.scan_workers)

    with gzip.open(OBJECT_PATHS_GZ, "rb") as f:
        obj_paths = json.load(f)

    prov_p = OUT_ROOT / "provenance.json"
    provenance: Dict[str, Dict] = json.loads(prov_p.read_text(encoding="utf-8")) if prov_p.exists() else {}

    selected: List[Tuple[Dict, str]] = []
    for bucket, _, _ in BUCKET_SPECS:
        quota = quotas[bucket]
        cnt = 0
        for m in by_bucket.get(bucket, []):
            rp = obj_paths.get(m["uid"])
            if not rp:
                continue
            cnt += 1
            if cnt <= quota:
                uid = m["uid"]
                if uid in provenance and Path(provenance[uid].get("glb_path", "")).exists():
                    continue
                selected.append((m, rp))
            if cnt >= quota:
                break

    print(f"Downloading {len(selected)} new rigged GLBs across quotas={quotas}...")
    stats: Dict[str, int] = {}
    if selected:
        with ThreadPoolExecutor(max_workers=args.dl_workers) as ex:
            fut_map = {ex.submit(_download_glb, m, rp): m for m, rp in selected}
            for i, fut in enumerate(as_completed(fut_map), 1):
                m = fut_map[fut]
                st, path = fut.result()
                stats[st] = stats.get(st, 0) + 1
                if path:
                    rec = dict(m)
                    rec["glb_path"] = path
                    provenance[m["uid"]] = rec
                if i % 30 == 0 or i == len(selected):
                    print(f"[dl] {i}/{len(selected)} | {stats}", flush=True)

    if args.add_toxsam:
        _fetch_toxsam_cc0_vrms(provenance)

    prov_p.write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    dl_by_cat: Dict[str, int] = {}
    for rec in provenance.values():
        dl_by_cat[rec["category"]] = dl_by_cat.get(rec["category"], 0) + 1
    print(f"Saved {len(provenance)} total entries -> {prov_p}")
    print("Total downloaded per bucket:", dl_by_cat)


if __name__ == "__main__":
    main()
