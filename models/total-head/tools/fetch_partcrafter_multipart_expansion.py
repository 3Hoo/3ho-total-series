"""HTTP-Range glTF header pre-screener & multi-part character GLB expansion downloader.

Scans un-downloaded CC0/CC-BY Objaverse candidates cached in:
  - data/raw/objaverse_rigged/candidates.json
  - data/raw/stylized_game_cc/candidates.json
  - data/raw/objaverse_cc/candidates.json
against HuggingFace `allenai/objaverse` using HTTP 206 Partial Content Range requests
to inspect glTF JSON chunks (`materials` + `meshes`) BEFORE downloading full GLBs.

Enforces:
  - Zero leakage against runs/evaluator_alignment_v1/split_snapshot.json (UID32, UID8, named_no_train)
  - Verified commercial licenses (CC0 / CC-BY)
  - Separated eye geometry/material requirement (no single-mesh baked faces)
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import struct
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OBJECT_PATHS_GZ = ROOT / "data/raw/objaverse_cc/cache/object-paths.json.gz"
SPLIT_SNAPSHOT = ROOT / "runs/evaluator_alignment_v1/split_snapshot.json"
OUT_ROOT = ROOT / "data/raw/partcrafter_expansion"
GLB_DIR = OUT_ROOT / "glbs"
HF_BASE = "https://huggingface.co/datasets/allenai/objaverse/resolve/main"

COMMERCIAL_LICENSES = {"cc0", "cc0-1.0", "by", "cc-by", "cc-by-4.0"}

PRIORITY_RANK = {
    "anime_rig": 0,
    "endfield_anime_modern": 1,
    "anime_head": 2,
    "overwatch_stylized": 3,
    "splatoon_cartoon": 4,
    "game_stylized_rig": 5,
    "game_stylized_head": 6,
    "human_real_head": 7,
    "furry_rig": 8,
    "mobian_rig": 9,
}

JUNK_RE = re.compile(
    r"(?:^|[^a-z])(minecraft|roblox|voxel|lego|brick|ps1|psx|spider|insect|bug|fish|shark|crab|"
    r"dinosaur|skeleton|bone|skull|statue|marble|photogrammetry|3dscan|weapon|gun|sword|vehicle|"
    r"car|building|furniture|diorama|terrain)(?:$|[^a-z])",
    re.IGNORECASE,
)

EYE_HDR_RE = re.compile(
    r"(eye|iris|pupil|sclera|ojo|ojos|auge|augen|yeux|hitomi|白目|黒目|瞳|眼)",
    re.IGNORECASE,
)
EYE_EXCL_RE = re.compile(
    r"(lid|lids|eyelides|socket|brow|lash|cornea|highlight|eye_dot|eyewhite_shine|glasses|goggles|shadow|outline)",
    re.IGNORECASE,
)
BROW_HDR_RE = re.compile(r"(brow|eyebrow|lash|eyelash|eyeline|mayu|mayuge|matsuge|ceja|眉|まつげ)", re.IGNORECASE)
ORAL_HDR_RE = re.compile(r"(teeth|tooth|tongue|mouth|oral|gum|kuchi|boca|diente|lengua|口|歯|舌)", re.IGNORECASE)
FACE_HDR_RE = re.compile(r"(face|head|skin|cranium|kao|atama|cara|piel|顔|肌)", re.IGNORECASE)


def _load_split_exclusions(snapshot_path: Path) -> Tuple[Set[str], Set[str], Set[str]]:
    snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
    uids32: Set[str] = set()
    uid8s: Set[str] = set()
    names: Set[str] = set()

    def _walk(obj):
        if isinstance(obj, dict):
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for v in obj:
                _walk(v)
        elif isinstance(obj, str):
            s = obj.lower()
            for m in re.findall(r"[0-9a-f]{32}", s):
                uids32.add(m)
                uid8s.add(m[:8])
            for tok in re.split(r"[_\-/:\s]+", s):
                if re.fullmatch(r"[0-9a-f]{8}", tok):
                    uid8s.add(tok)

    _walk(snap.get("ar_v2_all_nontrain_topology_ids", []))
    _walk(snap.get("declared_nontrain_rows", []))
    _walk(snap.get("named_no_train", {}))
    for k in ("ellie", "jay", "phil", "rex", "victoria-v1", "studio_victoria", "amarillo", "rain-v4", "heldout_rain", "snow-v2", "heldout_snow", "tatsumaki", "sprite-fright", "vipe"):
        names.add(k)
    return uids32, uid8s, names


_tls = threading.local()


def _session() -> requests.Session:
    if not hasattr(_tls, "sess"):
        s = requests.Session()
        s.headers.update({"User-Agent": "TotalHead-PartCrafter-Expander/1.0"})
        _tls.sess = s
    return _tls.sess


def _probe_glb_header(item: Dict, rel_path: str, max_bytes: int) -> Tuple[str, Dict]:
    url = f"{HF_BASE}/{rel_path}"
    sess = _session()
    try:
        r = sess.get(url, headers={"Range": "bytes=0-196607"}, timeout=20, allow_redirects=True)
        if r.status_code == 429:
            return "rate_limit", {}
        if r.status_code not in (200, 206):
            return f"http_{r.status_code}", {}
        buf = r.content
        if len(buf) < 28:
            return "short_hdr", {}
        magic, _ver, total_len = struct.unpack("<4sII", buf[:12])
        if magic != b"glTF":
            return "not_glb", {}
        if total_len > max_bytes:
            return "too_large", {"total_bytes": total_len}
        clen, ctype = struct.unpack("<I4s", buf[12:20])
        if ctype != b"JSON" or clen > 2_500_000:
            return "bad_json_chunk", {"json_len": clen}
        if 20 + clen > len(buf):
            r2 = sess.get(url, headers={"Range": f"bytes=20-{20 + clen - 1}"}, timeout=20, allow_redirects=True)
            if r2.status_code == 429:
                return "rate_limit", {}
            if r2.status_code not in (200, 206) or len(r2.content) < clen:
                return "incomplete_json", {}
            jraw = r2.content[:clen]
        else:
            jraw = buf[20 : 20 + clen]

        gj = json.loads(jraw.decode("utf-8", errors="ignore"))
        mats = [str(m.get("name", "")) for m in gj.get("materials", []) if m.get("name")]
        meshes = [str(m.get("name", "")) for m in gj.get("meshes", []) if m.get("name")]
        nodes = [str(n.get("name", "")) for n in gj.get("nodes", []) if n.get("mesh") is not None and n.get("name")]
        geom_names = mats + meshes + nodes

        eye_hits = [s for s in geom_names if EYE_HDR_RE.search(s) and not EYE_EXCL_RE.search(s)]
        if not eye_hits:
            return "no_eye_part", {}

        brow_hits = [s for s in geom_names if BROW_HDR_RE.search(s)]
        oral_hits = [s for s in geom_names if ORAL_HDR_RE.search(s)]
        face_hits = [s for s in geom_names if FACE_HDR_RE.search(s)]

        bonus = 0.0
        if brow_hits:
            bonus += 3.0
        if oral_hits:
            bonus += 3.0
        if face_hits:
            bonus += 2.0
        bonus += max(0, 10 - PRIORITY_RANK.get(item["category"], 10)) * 0.5
        if len(eye_hits) >= 2:
            bonus += 1.0

        return "ok", {
            "total_bytes": total_len,
            "eye_hits": eye_hits[:8],
            "has_brow_hit": bool(brow_hits),
            "has_oral_hit": bool(oral_hits),
            "has_face_hit": bool(face_hits),
            "header_score": round(bonus + float(item.get("score", 0.0)) * 0.02, 3),
        }
    except Exception as exc:
        return f"err:{type(exc).__name__}", {}


def _download_glb(item: Dict, rel_path: str, dst_path: Path) -> Tuple[bool, str]:
    if dst_path.exists() and dst_path.stat().st_size > 1000:
        return True, "cached"
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    url = f"{HF_BASE}/{rel_path}"
    tmp_p = dst_path.with_suffix(".glb.part")
    for attempt in range(3):
        try:
            r = _session().get(url, stream=True, timeout=60, allow_redirects=True)
            if r.status_code == 429:
                wait_s = min(int(r.headers.get("Retry-After", 60)) + 2, 180)
                time.sleep(wait_s)
                continue
            if r.status_code != 200:
                return False, f"http_{r.status_code}"
            with tmp_p.open("wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 16):
                    if chunk:
                        f.write(chunk)
            tmp_p.replace(dst_path)
            return True, "downloaded"
        except Exception as exc:
            tmp_p.unlink(missing_ok=True)
            if attempt == 2:
                return False, f"err:{type(exc).__name__}"
            time.sleep(2)
    return False, "rate_limit"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max_scan", type=int, default=2800, help="Stay within HF 3000 req/300s fixed window")
    ap.add_argument("--max_download", type=int, default=500)
    ap.add_argument("--max_glb_mb", type=int, default=80)
    ap.add_argument("--scan_workers", type=int, default=8)
    ap.add_argument("--dl_workers", type=int, default=6)
    ap.add_argument("--skip_scan_if_cached", action="store_true")
    args = ap.parse_args()

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    GLB_DIR.mkdir(parents=True, exist_ok=True)

    uids32, uid8s, excl_names = _load_split_exclusions(SPLIT_SNAPSHOT)
    existing_glbs = {p.stem.lower() for p in (ROOT / "data/raw").rglob("*.glb")}
    # Note: do not exclude files already inside data/raw/partcrafter_expansion if resuming
    existing_other = {
        p.stem.lower()
        for p in (ROOT / "data/raw").rglob("*.glb")
        if OUT_ROOT not in p.parents
    }
    print(f"Existing raw GLBs outside expansion: {len(existing_other)} | Snapshot exclusions: uid32={len(uids32)}, uid8={len(uid8s)}", flush=True)

    with gzip.open(OBJECT_PATHS_GZ, "rt", encoding="utf-8") as f:
        object_paths: Dict[str, str] = json.load(f)

    # Collect unique candidates across all 3 caches
    by_uid: Dict[str, Dict] = {}
    for rel_json in (
        "data/raw/objaverse_rigged/candidates.json",
        "data/raw/stylized_game_cc/candidates.json",
        "data/raw/objaverse_cc/candidates.json",
    ):
        p = ROOT / rel_json
        if not p.exists():
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        for bucket, lst in data.items():
            if not isinstance(lst, list):
                continue
            for x in lst:
                if not isinstance(x, dict):
                    continue
                uid = str(x.get("uid", "")).lower().strip()
                if not uid or uid not in object_paths:
                    continue
                if uid in existing_other or uid in uids32 or uid[:8] in uid8s:
                    continue
                lic = str(x.get("license", "")).lower().strip()
                if lic not in COMMERCIAL_LICENSES:
                    continue
                name = str(x.get("name", ""))
                tags = [str(t) for t in x.get("tags", [])]
                blob = f"{name} {' '.join(tags)}".lower()
                if any(nm in blob for nm in excl_names):
                    continue
                if JUNK_RE.search(blob):
                    continue
                cat = str(x.get("category", bucket))
                user_val = x.get("user", "")
                if isinstance(user_val, dict):
                    user_val = user_val.get("username", "")
                cand = {
                    "uid": uid,
                    "name": name,
                    "license": lic,
                    "user": str(user_val),
                    "viewerUrl": str(x.get("viewerUrl", "")),
                    "category": cat,
                    "tags": tags,
                    "faceCount": int(x.get("faceCount", 0) or 0),
                    "likeCount": int(x.get("likeCount", 0) or 0),
                    "score": float(x.get("score", 0.0) or 0.0),
                }
                if uid not in by_uid or PRIORITY_RANK.get(cat, 99) < PRIORITY_RANK.get(by_uid[uid]["category"], 99):
                    by_uid[uid] = cand

    candidates = sorted(
        by_uid.values(),
        key=lambda c: (PRIORITY_RANK.get(c["category"], 99), -c["score"], c["uid"]),
    )[: args.max_scan]
    print(f"Eligible unique candidates to HTTP-Range scan: {len(candidates)}", flush=True)

    cache_p = OUT_ROOT / "scanned_cache.json"
    scanned_status: Dict[str, str] = {}
    hits_by_uid: Dict[str, Dict] = {}
    if cache_p.exists():
        cd = json.loads(cache_p.read_text(encoding="utf-8"))
        scanned_status = dict(cd.get("scanned_status", {}))
        for h in cd.get("hits", []):
            hits_by_uid[h["uid"]] = h

    to_scan = [] if args.skip_scan_if_cached else [c for c in candidates if scanned_status.get(c["uid"]) in (None, "rate_limit")]
    max_bytes = args.max_glb_mb * 1024 * 1024
    rate_limited = 0
    abort_scan = threading.Event()

    if to_scan:
        t0 = time.perf_counter()
        print(f"Resuming Range scan on {len(to_scan)} un-cached candidates (cached hits={len(hits_by_uid)})...", flush=True)
        with ThreadPoolExecutor(max_workers=args.scan_workers) as ex:
            futs = {
                ex.submit(_probe_glb_header, c, object_paths[c["uid"]], max_bytes): c
                for c in to_scan
            }
            done = 0
            for fut in as_completed(futs):
                done += 1
                c = futs[fut]
                st, info = fut.result()
                scanned_status[c["uid"]] = st
                if st == "rate_limit":
                    rate_limited += 1
                    if rate_limited >= 20:
                        abort_scan.set()
                elif st == "ok":
                    hits_by_uid[c["uid"]] = {**c, **info}
                if done % 250 == 0 or done == len(to_scan):
                    print(
                        f"[range-scan] {done}/{len(to_scan)} | total_hits={len(hits_by_uid)} | rate_limit={rate_limited} | {time.perf_counter()-t0:.1f}s",
                        flush=True,
                    )
                if abort_scan.is_set() and done % 50 == 0:
                    break

        cache_p.write_text(
            json.dumps({"scanned_status": scanned_status, "hits": list(hits_by_uid.values())}, indent=2),
            encoding="utf-8",
        )

    hits = sorted(hits_by_uid.values(), key=lambda x: (-x["header_score"], x["faceCount"], x["uid"]))
    to_dl = hits[: args.max_download]
    print(f"Verified multi-part eye hits={len(hits)}; downloading top {len(to_dl)} (dl_workers={args.dl_workers})...", flush=True)

    provenance: Dict[str, Dict] = {}
    dl_ok = 0
    dl_fail = 0
    with ThreadPoolExecutor(max_workers=args.dl_workers) as ex:
        futs = {}
        for c in to_dl:
            dst = GLB_DIR / c["category"] / f"{c['uid']}.glb"
            futs[ex.submit(_download_glb, c, object_paths[c["uid"]], dst)] = (c, dst)
        done = 0
        for fut in as_completed(futs):
            done += 1
            c, dst = futs[fut]
            ok, msg = fut.result()
            if ok:
                dl_ok += 1
                provenance[c["uid"]] = {
                    **c,
                    "glb_path": str(dst),
                }
            else:
                dl_fail += 1
            if done % 50 == 0 or done == len(to_dl):
                print(f"[download] {done}/{len(to_dl)} | ok={dl_ok} | fail={dl_fail}", flush=True)

    from collections import Counter
    (OUT_ROOT / "provenance.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    summary = {
        "scanned_total_cached": len(scanned_status),
        "status_counts": dict(Counter(scanned_status.values())),
        "verified_eye_hits": len(hits),
        "downloaded_ok": dl_ok,
        "downloaded_fail": dl_fail,
        "hits_with_brow_or_oral": sum(1 for h in to_dl if h["has_brow_hit"] or h["has_oral_hit"]),
    }
    (OUT_ROOT / "header_scan_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n=== EXPANSION SUMMARY ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
