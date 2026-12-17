"""Strict multi-part head curation & visual audit for C-Raw PartCrafter training.

Scans untapped local raw pools (objaverse_rigged, objaverse_cc, stylized_game_cc,
osa_probe/100avatars, vroid_cc0) while strictly excluding:
  1. Any ID / UID8 / topology / source_sha256 / named family in split_snapshot.json
  2. Non-commercial or unverified licenses, and third-party IP / fanart
  3. Open-back face masks (like VRoid/VIPE open craniums), single-part painted eyes,
     or fused torso/hair blobs

Extracts canonical bare-head per-slot GLBs (preserving materials/UVs/textures for
downstream 6-view conditioning renders) in Blender canonical frame (+Z up, -Y front,
+X anatomical left) for present semantic slots only:
  0 = Skin, 1 = Eye_L (+X), 2 = Eye_R (-X), 3 = Eyebrow_Eyelash, 4 = Oral

Outputs:
  runs/partcrafter_dataset_v1/extracted/<source>__<uid>/{part_0X.glb, geom.npz, meta.json}
  runs/partcrafter_dataset_v1/audit_sheets/curation_sheet_XX.png
  runs/partcrafter_dataset_v1/curation_report.json
  runs/partcrafter_dataset_v1/curated_families.json (supports --apply-vetoes)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import subprocess
import sys
import tempfile
from collections import Counter, deque
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
SPLIT_SNAPSHOT = ROOT / "runs/evaluator_alignment_v1/split_snapshot.json"
OUT_ROOT = ROOT / "runs/partcrafter_dataset_v1"
EXTRACTED_DIR = OUT_ROOT / "extracted"
SHEETS_DIR = OUT_ROOT / "audit_sheets"

COMMERCIAL_LICENSES = {"cc0", "cc0-1.0", "by", "cc-by", "cc-by-4.0", "mit"}

LICENSE_MAP = {
    "cc0": "CC0-1.0",
    "cc0-1.0": "CC0-1.0",
    "by": "CC-BY-4.0",
    "cc-by": "CC-BY-4.0",
    "cc-by-4.0": "CC-BY-4.0",
    "cc_by": "CC-BY-4.0",
    "mit": "MIT",
}

# Comprehensive third-party IP / fanart / franchise filter (title + tags + author)
IP_FANART_RE = re.compile(
    r"(?:^|[^a-z0-9])("
    r"sonic|tails|knuckles|shadow\s+the|amy\s+rose|cream\s+the|rouge\s+the|silver\s+the|eggman|mobian|chao|"
    r"ugandan\s+knuckle|"
    r"fortnite|overwatch|mccree|tracer|d\.va|mercy|genji|widowmaker|kiriko|juno|"
    r"valorant|omen|jett|reyna|"
    r"league\s+of\s+legends|arcane|jinx|vi\s+arcane|ahri|yasuo|"
    r"genshin|honkai|star\s+rail|zenless|zzz|wuthering|blue\s+archive|nikke|arknights|"
    r"pokemon|pikachu|eevee|lucario|jigglypuff|sudowoodo|ariados|mr\.?\s*mime|charizard|bulbasaur|mewtwo|gardevoir|lopunny|"
    r"mario|luigi|peach|bowser|zelda|link|ganondorf|samus|kirby|splatoon|inkling|octoling|fire\s+emblem|lucina|chrom|ike|byleth|animal\s+crossing|isabelle|ankha|raymond|"
    r"hololive|vtuber|haachama|akai\s+haato|mumei|sukon|pomu|nijisanji|vshojo|kizuna|"
    r"dragon\s*ball|dbz|goku|vegeta|gohan|piccolo|frieza|broly|"
    r"naruto|sasuke|sakura|kakashi|one\s+piece|luffy|zoro|nami|sanji|bleach|ichigo|"
    r"spy\s*x?\s*family|anya\s+forger|hunter\s*x?\s*hunter|hxh|gon|killua|kite\s+hxh|"
    r"evangelion|rei\s+ayanami|asuka|shinji|sao|sword\s+art|asuna|kirito|"
    r"touhou|reimu|marisa|cirno|flandre|remilia|sakuya|"
    r"vocaloid|miku|hatsune|rin\s+kagamine|len\s+kagamine|luka|teto|"
    r"ghibli|totoro|spirited\s+away|no-?face|kaonashi|chihiro|"
    r"my\s+hero\s+academia|deku|bakugo|chainsaw\s+man|denji|makima|power|demon\s+slayer|tanjiro|nezuko|jujutsu|gojo|itadori|"
    r"panty\s+and\s+stocking|stocking|anarchy|"
    r"witcher|ciri|geralt|yennefer|"
    r"murdered:\s*soul\s+suspect|okami|amaterasu|shift\s+happens|plom|bismo|nitw|mae\s+borowski|"
    r"helluva|hazbin|loona|blitz|stolas|alastor|angeldust|"
    r"fnaf|freddy\s+fazbear|foxy|chica|bonnie|springtrap|undertale|sans|papyrus|deltarune|kris|ralsei|"
    r"my\s+little\s+pony|mlp|rainbow\s+dash|twilight\s+sparkle|fluttershy|digimon|minecraft|roblox|steven\s+universe|"
    r"marvel|black\s+panther|psylocke|spider-?man|batman|superman|iron\s+man|captain\s+america|joker|harley\s+quinn|star\s+wars|darth|vader|yoda|disney|pixar|shrek|mickey|donald\s+duck|"
    r"atelier|lila\s+decyrus|yandere|persona|final\s+fantasy|cloud\s+strife|tifa|sephiroth|aerith|vivi\s+ff|kingdom\s+hearts|sora|nier|2b|street\s+fighter|chun-?li|ryu|tekken|mortal\s+kombat|"
    r"hollow\s+knight|cuphead|bendy|poppy\s+playtime|huggy|skibidi|among\s+us|fall\s+guys|brawl\s+stars|clash\s+royale|godzilla|kong|"
    r"sunbird\s+fortnite|lynx\s+fortnite|vipe"
    r")(?:$|[^a-z0-9])",
    re.IGNORECASE,
)


def _load_split_exclusions(snapshot_path: Path) -> Tuple[Set[str], Set[str], Set[str]]:
    """Return (excluded_uids_32, excluded_uid8_prefixes, excluded_names)."""
    snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
    uids_32: Set[str] = set()
    uid8s: Set[str] = set()
    names: Set[str] = set()

    def _collect(obj):
        if isinstance(obj, dict):
            for v in obj.values():
                _collect(v)
        elif isinstance(obj, list):
            for v in obj:
                _collect(v)
        elif isinstance(obj, str):
            s = obj.lower()
            for m in re.findall(r"[0-9a-f]{32}", s):
                uids_32.add(m)
                uid8s.add(m[:8])
            # Split topology ids such as rig_anime_rig_0aca1d5c, sa_anthro_furry_head_6301b1b6
            for tok in re.split(r"[_\-/:\s]+", s):
                if re.fullmatch(r"[0-9a-f]{8}", tok):
                    uid8s.add(tok)

    _collect(snap.get("ar_v2_all_nontrain_topology_ids", []))
    _collect(snap.get("declared_nontrain_rows", []))
    _collect(snap.get("named_no_train", {}))

    # Named non-train families (strictly lowercase tokens)
    for key in (
        "ellie", "jay", "phil", "rex", "victoria-v1", "studio_victoria",
        "amarillo", "rain-v4", "heldout_rain", "snow-v2", "heldout_snow",
        "tatsumaki", "sprite-fright", "studio_sprite", "studio_spring",
    ):
        names.add(key)

    return uids_32, uid8s, names


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _parse_vrm_meta(vrm_path: Path) -> Dict[str, str]:
    b = vrm_path.read_bytes()
    clen, _ = struct.unpack("<I4s", b[12:20])
    j = json.loads(b[20 : 20 + clen])
    meta = j.get("extensions", {}).get("VRM", {}).get("meta", {})
    return {
        "licenseName": str(meta.get("licenseName", "")),
        "commercialUssageName": str(meta.get("commercialUssageName", "")),
        "author": str(meta.get("author", "")),
        "title": str(meta.get("title", "")),
    }


def _gather_candidates() -> List[Dict]:
    """Gather all candidate raw records across local non-template multi-part pools."""
    items: List[Dict] = []

    # 0. partcrafter_expansion (HTTP-Range verified multi-part Objaverse GLBs)
    exp_root = ROOT / "data/raw/partcrafter_expansion"
    if (exp_root / "provenance.json").exists():
        prov = json.loads((exp_root / "provenance.json").read_text(encoding="utf-8"))
        for uid, m in sorted(prov.items()):
            gp = Path(m.get("glb_path", ""))
            if not gp.exists():
                continue
            items.append({
                "source": "pc_expansion",
                "uid": uid,
                "name": str(m.get("name", "")),
                "user": str(m.get("user", "")),
                "tags": list(m.get("tags", [])),
                "license_raw": str(m.get("license", "")),
                "viewerUrl": str(m.get("viewerUrl", "")),
                "category": str(m.get("category", "pc_expansion")),
                "file_path": str(gp),
                "is_vrm": False,
            })

    # 1. objaverse_rigged (geom-pass + previously no_separated_eyes matching multilingual eye keywords)
    rig_root = ROOT / "data/raw/objaverse_rigged"
    alt_eye_hdr_re = re.compile(
        r"(eye|iris|pupil|sclera|cornea|hitomi|matsuge|mayu|ojo|ojos|auge|augen|yeux|目|瞳|眼|白目|黒目)",
        re.IGNORECASE,
    )
    if (rig_root / "curation_pre_visual.json").exists() and (rig_root / "provenance.json").exists():
        pv = json.loads((rig_root / "curation_pre_visual.json").read_text(encoding="utf-8"))
        prov = json.loads((rig_root / "provenance.json").read_text(encoding="utf-8"))
        keep_uids = {x["uid"] for x in pv.get("passed_items", [])}
        for x in pv.get("rejected_items", []):
            st = str(x.get("status", ""))
            if any(k in st for k in ("low_quad", "lod_failed", "too_dense", "post_aspect", "non_manifold", "post_gate", "unbalanced_eyes")):
                keep_uids.add(x["uid"])
            elif "no_separated_eyes" in st:
                uid = x.get("uid", "")
                m = prov.get(uid)
                gp = Path(m.get("glb_path", "")) if m else None
                if gp and gp.exists():
                    try:
                        with gp.open("rb") as gf:
                            hdr = gf.read(20)
                            clen, _ = struct.unpack("<I4s", hdr[12:20])
                            gj = json.loads(gf.read(clen))
                        hdr_names = [str(y.get("name", "")) for y in (gj.get("materials", []) + gj.get("meshes", []))]
                        if any(alt_eye_hdr_re.search(hn) for hn in hdr_names):
                            keep_uids.add(uid)
                    except Exception:
                        pass
        for uid in sorted(keep_uids):
            m = prov.get(uid)
            if not m:
                continue
            gp = Path(m.get("glb_path", ""))
            if not gp.exists():
                continue
            items.append({
                "source": "objaverse_rigged",
                "uid": uid,
                "name": str(m.get("name", "")),
                "user": str(m.get("user", "")),
                "tags": list(m.get("tags", [])),
                "license_raw": str(m.get("license", "")),
                "viewerUrl": str(m.get("viewerUrl", "")),
                "category": str(m.get("category", "rigged")),
                "file_path": str(gp),
                "is_vrm": False,
            })

    # 2. objaverse_cc (scan all items in provenance.json whose glb exists; eye check happens cleanly in Blender)
    occ_root = ROOT / "data/raw/objaverse_cc"
    if (occ_root / "provenance.json").exists():
        prov = json.loads((occ_root / "provenance.json").read_text(encoding="utf-8"))
        # Skip ones definitely no_valid_mesh from curation_pre_visual if present
        bad_uids: Set[str] = set()
        if (occ_root / "curation_pre_visual.json").exists():
            pv = json.loads((occ_root / "curation_pre_visual.json").read_text(encoding="utf-8"))
            for x in pv.get("rejected_items", []):
                if "no_valid_mesh" in str(x.get("status", "")):
                    bad_uids.add(x.get("uid", ""))
        for uid, m in sorted(prov.items()):
            if uid in bad_uids:
                continue
            gp = Path(m.get("glb_path", ""))
            if not gp.exists():
                continue
            items.append({
                "source": "objaverse_cc",
                "uid": uid,
                "name": str(m.get("name", "")),
                "user": str(m.get("user", "")),
                "tags": list(m.get("tags", [])),
                "license_raw": str(m.get("license", "")),
                "viewerUrl": str(m.get("viewerUrl", "")),
                "category": str(m.get("category", "objaverse_cc")),
                "file_path": str(gp),
                "is_vrm": False,
            })

    # 3. stylized_game_cc
    sg_root = ROOT / "data/raw/stylized_game_cc"
    if (sg_root / "metadata.json").exists():
        meta = json.loads((sg_root / "metadata.json").read_text(encoding="utf-8"))
        for uid, m in sorted(meta.items()):
            gp = Path(m.get("glb_path", ""))
            if not gp.exists():
                continue
            items.append({
                "source": "stylized_game_cc",
                "uid": uid,
                "name": str(m.get("name", "")),
                "user": str(m.get("user", "")),
                "tags": list(m.get("tags", [])),
                "license_raw": str(m.get("license", "")),
                "viewerUrl": str(m.get("viewerUrl", "")),
                "category": str(m.get("category", "stylized_game")),
                "file_path": str(gp),
                "is_vrm": False,
            })

    # 4. osa_probe (100avatars ONLY; skip vipe_*.vrm explicitly)
    osa_root = ROOT / "data/raw/osa_probe"
    if osa_root.exists():
        for vp in sorted(osa_root.glob("100avatars-*.vrm")):
            vm = _parse_vrm_meta(vp)
            if vm["commercialUssageName"].lower() != "allow":
                continue
            items.append({
                "source": "osa_100avatars",
                "uid": vp.stem,
                "name": vm["title"] or vp.stem,
                "user": vm["author"] or "Polygonal Mind",
                "tags": ["cc0", "100avatars", "vrm"],
                "license_raw": vm["licenseName"].lower(),
                "viewerUrl": "https://github.com/ToxSam/open-source-avatars",
                "category": "100avatars_cc0",
                "file_path": str(vp),
                "is_vrm": True,
            })

    # 5. vroid_cc0 (checked via strict 360 cranium closure gate)
    vroid_root = ROOT / "data/raw/vroid_cc0"
    if vroid_root.exists():
        for vp in sorted(vroid_root.glob("*.vrm")):
            vm = _parse_vrm_meta(vp)
            if vm["commercialUssageName"].lower() != "allow":
                continue
            items.append({
                "source": "vroid_cc0",
                "uid": vp.stem.lower(),
                "name": vm["title"] or vp.stem,
                "user": vm["author"] or "VRoid Studio Sample",
                "tags": ["cc0", "vroid", "vrm"],
                "license_raw": vm["licenseName"].lower() or "cc0",
                "viewerUrl": "https://vroid.com",
                "category": "vroid_cc0",
                "file_path": str(vp),
                "is_vrm": True,
            })

    return items


# Blender 5.2 worker: extracts bare-head per-slot textured GLBs + canonical geom.npz
BLENDER_PART_EXTRACTOR = r'''
import bpy, bmesh, json, os, re, shutil, sys, tempfile
import numpy as np
from pathlib import Path
from mathutils import Matrix, Vector
from collections import deque

cfg = json.loads(open(sys.argv[-1], "r", encoding="utf-8").read())
out_records = []

EXCL_RE = re.compile(
    r"(?:^|[^a-z])(hair|bangs?|ponytail|braid|ahoge|hat|helmet|hood|cap|beanie|headband|hairpin|hairclip|"
    r"glasses|goggles?|scarf|cloth|clothes|shirt|dress|jacket|coat|pants?|skirt|shoe|boot|glove|weapon|sword|"
    r"bag|cape|wings?|tail|collar|collar_cloth|jacket_collar|armor_neck|necklace|earring|choker|ribbon|crown|"
    r"mask|visor|tanktop|bra|strap|headphones|earpiece|scrunchie|bowtie|necktie|spacesuit|"
    r"outline|backface|inverted|cornea|highlight|eye_dot|eyewhite_shine|shadow|"
    r"floor|backdrop|ground|torso|body_cloth)(?:$|[^a-z])"
)
HAIR_BONE_RE = re.compile(
    r"(?:^|[^a-z])(hair|bangs?|ponytail|braid|ahoge|ribbon|hat|hood|cap|glasses|earring|accessory|quill_hair)(?:$|[^a-z])"
)
EYE_WORD_RE = re.compile(r"(eye|iris|pupil|sclera|ojo|ojos|auge|augen|yeux|hitomi|白目|黒目|瞳|眼)")
BROW_WORD_RE = re.compile(r"(brow|eyebrow|lash|eyelash|eyeline|eyeliner|mayu|mayuge|matsuge|ceja|cejas|眉|まつげ)")
ORAL_WORD_RE = re.compile(r"(teeth|tooth|tongue|mouth|oral|gum|fang|kuchi|ha_|shita|boca|diente|lengua|口|歯|舌)")

HEAD_VG_KEEP = (
    "head", "neck", "face", "eye", "jaw", "ear", "tongue", "brow", "lash",
    "cheek", "lip", "chin", "nose", "mouth", "skull", "cranium", "muzzle", "snout",
)
BODY_VG_EXCL = (
    "hair", "bang", "tail", "breast", "chest", "spine", "hips", "pelvis",
    "shoulder", "upperarm", "upper_arm", "forearm", "hand", "thigh", "calf",
    "leg", "foot", "clavicle", "rib", "quill_hair",
)

def _is_bone_widget(o) -> bool:
    nm = o.name.lower()
    if nm.startswith(("icosphere", "wgt-", "cs_", "bone")):
        if len(o.material_slots) == 0 or (len(o.data.polygons) == 80 and len(o.data.vertices) == 42):
            return True
    return False

def classify_part(name: str) -> int:
    nm = name.lower()
    if BROW_WORD_RE.search(nm):
        if "hair" not in nm:
            return 3
    if ORAL_WORD_RE.search(nm):
        if not any(k in nm for k in ("mouth_mask", "face_mask")):
            return 4
    if EYE_WORD_RE.search(nm):
        if not any(k in nm for k in ("lid", "lids", "eyelides", "socket", "brow", "lash", "cornea", "highlight", "eye_dot", "eyewhite_shine", "shadow", "glasses")):
            return -1
    if EXCL_RE.search(nm):
        return -2
    return 0

def _vg_part(vg_name: str) -> int:
    nm = vg_name.lower()
    if BROW_WORD_RE.search(nm):
        return 3
    if ORAL_WORD_RE.search(nm):
        return 4
    if EYE_WORD_RE.search(nm):
        if not any(k in nm for k in ("lid", "lids", "eyelides", "socket", "brow", "lash", "cornea", "highlight")):
            return -1
    return 0

def filter_detached(verts, faces, fparts):
    if len(faces) == 0:
        return np.ones(0, dtype=bool)
    v_to_f = [[] for _ in range(len(verts))]
    for fi, f in enumerate(faces):
        for vi in f:
            if vi >= 0:
                v_to_f[int(vi)].append(fi)
    comp_id = np.full(len(faces), -1, dtype=np.int32)
    comps = []
    for fi in range(len(faces)):
        if comp_id[fi] != -1:
            continue
        cid = len(comps)
        q = deque([fi])
        comp_id[fi] = cid
        members = []
        while q:
            cur = q.popleft()
            members.append(cur)
            for vi in faces[cur]:
                if vi < 0:
                    continue
                for nb in v_to_f[int(vi)]:
                    if comp_id[nb] == -1:
                        comp_id[nb] = cid
                        q.append(nb)
        comps.append(members)
    if len(comps) <= 1:
        return np.ones(len(faces), dtype=bool)

    eye_f = (fparts == -1) | (fparts == 1) | (fparts == 2)
    eye_vs = np.unique(faces[eye_f][faces[eye_f] >= 0]) if eye_f.any() else np.arange(len(verts))
    eye_c = verts[eye_vs].mean(axis=0)

    best_cid = -1
    best_score = -1.0
    for cid, flist in enumerate(comps):
        skin_cnt = sum(1 for fi in flist if fparts[fi] == 0)
        if skin_cnt < 20:
            continue
        c_vs = np.unique(faces[flist][faces[flist] >= 0])
        c_center = verts[c_vs].mean(axis=0)
        dist = float(np.linalg.norm(c_center - eye_c))
        score = float(skin_cnt) / (1.0 + dist * dist * 4.0)
        if score > best_score:
            best_score = score
            best_cid = cid
    if best_cid == -1:
        return np.ones(len(faces), dtype=bool)

    head_vs = np.unique(faces[comps[best_cid]][faces[comps[best_cid]] >= 0])
    c_head = verts[head_vs].mean(axis=0)
    r_head = float(max(np.linalg.norm(verts[head_vs] - c_head[None, :], axis=1).max(), 1e-4))
    keep = np.zeros(len(faces), dtype=bool)
    for cid, flist in enumerate(comps):
        if cid == best_cid:
            keep[flist] = True
            continue
        c_vs = np.unique(faces[flist][faces[flist] >= 0])
        c_center = verts[c_vs].mean(axis=0)
        dist = float(np.linalg.norm(c_center - c_head))
        has_eye = any(fparts[fi] in (-1, 1, 2) for fi in flist)
        max_r = (1.25 * r_head) if has_eye else (1.30 * r_head)
        if dist <= max_r:
            keep[flist] = True
    return keep

tmp_vrm_dir = tempfile.mkdtemp(prefix="vrm_copy_")

for job in cfg["jobs"]:
    key = job["key"]
    fpath = job["file_path"]
    out_dir = Path(job["out_dir"])
    rec = {"key": key, "source": job["source"], "uid": job["uid"], "name": job["name"]}
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        imp_path = fpath
        if fpath.lower().endswith(".vrm"):
            imp_path = os.path.join(tmp_vrm_dir, f"{key}.glb")
            shutil.copy2(fpath, imp_path)
        bpy.ops.import_scene.gltf(filepath=imp_path)

        # Auto-upright lying-flat skeletons (e.g. Unity/UE/Maya FBX->GLB where head bone lies along +-Y/X)
        upright_vec = None
        for ao in bpy.data.objects:
            if ao.type != "ARMATURE":
                continue
            amw = ao.matrix_world
            h_pt = None
            n_pt = None
            hip_pt = None
            h_tail = None
            for b in ao.data.bones:
                bn = b.name.lower()
                if "head" in bn and "end" not in bn and h_pt is None:
                    h_pt = amw @ b.head_local
                    h_tail = amw @ b.tail_local
                elif "neck" in bn and n_pt is None:
                    n_pt = amw @ b.head_local
                elif any(k in bn for k in ("hips", "pelvis", "root_jnt", "spine_01", "spine")) and hip_pt is None:
                    hip_pt = amw @ b.head_local
            if h_pt is not None and hip_pt is not None and (h_pt - hip_pt).length > 1e-3:
                upright_vec = (h_pt - hip_pt).normalized()
            elif h_pt is not None and n_pt is not None and (h_pt - n_pt).length > 1e-3:
                upright_vec = (h_pt - n_pt).normalized()
            elif h_pt is not None and h_tail is not None and (h_tail - h_pt).length > 1e-3:
                upright_vec = (h_tail - h_pt).normalized()
            if upright_vec is not None:
                break
        if upright_vec is not None and abs(float(upright_vec.z)) < 0.55:
            R_up = upright_vec.rotation_difference(Vector((0.0, 0.0, 1.0))).to_matrix().to_4x4()
            for obj_root in [o for o in bpy.data.objects if o.parent is None]:
                obj_root.matrix_world = R_up @ obj_root.matrix_world
            bpy.context.view_layer.update()

        mesh_objs = [
            o for o in bpy.data.objects
            if o.type == "MESH" and not o.hide_viewport and len(o.data.polygons) >= 6 and not _is_bone_widget(o)
        ]
        if not mesh_objs:
            rec["status"] = "reject:no_meshes"
            out_records.append(rec)
            continue

        all_pts = []
        for o in mesh_objs:
            if any(k in o.name.lower() for k in ("floor", "ground", "backdrop", "shadow")):
                continue
            mw = o.matrix_world
            pts = [list(mw @ v.co) for v in o.data.vertices]
            if pts:
                all_pts.extend(pts)
        if not all_pts:
            rec["status"] = "reject:empty_pts"
            out_records.append(rec)
            continue
        all_pts_arr = np.asarray(all_pts, dtype=np.float32)
        body_lo, body_hi = all_pts_arr.min(0), all_pts_arr.max(0)
        body_h = float(max(body_hi[2] - body_lo[2], 1e-4))
        body_w = float(max(body_hi[0] - body_lo[0], 1e-4))

        # Armature recursive head bone subtree
        head_pos = None
        neck_z = None
        has_armature = False
        head_bone_names = set()
        hair_bone_names = set()
        for ao in bpy.data.objects:
            if ao.type != "ARMATURE":
                continue
            has_armature = True
            amw = ao.matrix_world
            root_heads = []
            for b in ao.data.bones:
                bn = b.name.lower()
                bh = amw @ b.head_local
                if "head" in bn and "end" not in bn:
                    root_heads.append(b)
                    if head_pos is None:
                        head_pos = np.asarray([bh.x, bh.y, bh.z], dtype=np.float32)
                if "neck" in bn:
                    head_bone_names.add(bn)
                    if neck_z is None:
                        neck_z = float(bh.z)
            stack = list(root_heads)
            seen_b = set()
            while stack:
                cb = stack.pop()
                cbn = cb.name.lower()
                if cbn in seen_b:
                    continue
                seen_b.add(cbn)
                if HAIR_BONE_RE.search(cbn):
                    hair_bone_names.add(cbn)
                    for ch in cb.children_recursive:
                        hair_bone_names.add(ch.name.lower())
                        seen_b.add(ch.name.lower())
                else:
                    head_bone_names.add(cbn)
                    stack.extend(cb.children)

        is_full_body = has_armature and (body_h > 1.8 * max(body_w * 0.45, 1e-4)) and (head_pos is not None or neck_z is not None)

        # Pass 1: annotate per-object per-face initial part ids + collect world coords for canonical alignment
        obj_records = []
        world_verts = []
        world_faces = []
        world_fparts = []
        v_offset = 0

        for o in mesh_objs:
            full_obj_label = f"{o.name} {o.data.name} {o.parent.name if o.parent else ''}"
            obj_pid = classify_part(full_obj_label)
            if obj_pid == -2:
                continue
            me = o.data
            mw = o.matrix_world
            verts_w = np.asarray([list(mw @ v.co) for v in me.vertices], dtype=np.float32)
            if len(verts_w) < 6:
                continue
            obj_h = float(verts_w[:, 2].max() - verts_w[:, 2].min())

            mat_pids = []
            for ms in o.material_slots:
                mname = ms.material.name if ms.material else ""
                p_m = classify_part(mname)
                if p_m == -2:
                    mat_pids.append(-2)
                elif p_m != 0:
                    mat_pids.append(p_m)
                else:
                    mat_pids.append(obj_pid)

            keep_vert = np.ones(len(verts_w), dtype=bool)
            head_vg_ids, excl_vg_ids = set(), set()
            vg_eye_ids, vg_brow_ids, vg_oral_ids = set(), set(), set()
            for vg in o.vertex_groups:
                vgn = vg.name.lower()
                if vgn in hair_bone_names or any(k in vgn for k in BODY_VG_EXCL):
                    excl_vg_ids.add(vg.index)
                elif vgn in head_bone_names or any(k in vgn for k in HEAD_VG_KEEP):
                    head_vg_ids.add(vg.index)
                vp = _vg_part(vgn)
                if vp == -1:
                    vg_eye_ids.add(vg.index)
                elif vp == 3:
                    vg_brow_ids.add(vg.index)
                elif vp == 4:
                    vg_oral_ids.add(vg.index)

            vert_vg_pid = np.zeros(len(verts_w), dtype=np.int32)
            if vg_eye_ids or vg_brow_ids or vg_oral_ids:
                for vi, v in enumerate(me.vertices):
                    we = sum(g.weight for g in v.groups if g.group in vg_eye_ids)
                    wb = sum(g.weight for g in v.groups if g.group in vg_brow_ids)
                    wo = sum(g.weight for g in v.groups if g.group in vg_oral_ids)
                    if we >= 0.50:
                        vert_vg_pid[vi] = -1
                    elif wb >= 0.50:
                        vert_vg_pid[vi] = 3
                    elif wo >= 0.50:
                        vert_vg_pid[vi] = 4

            if is_full_body and obj_h > 0.32 * body_h:
                if head_vg_ids:
                    hw = np.zeros(len(verts_w), dtype=np.float32)
                    ew = np.zeros(len(verts_w), dtype=np.float32)
                    for vi, v in enumerate(me.vertices):
                        for g in v.groups:
                            if g.group in head_vg_ids:
                                hw[vi] += g.weight
                            elif g.group in excl_vg_ids:
                                ew[vi] += g.weight
                    if int((hw >= 0.35).sum()) >= 20:
                        keep_vert = (hw >= 0.35) & (ew < 0.35)
                    elif neck_z is not None or head_pos is not None:
                        zc = (neck_z - 0.04 * body_h) if neck_z is not None else (head_pos[2] - 0.09 * body_h)
                        keep_vert = verts_w[:, 2] >= zc
                        if head_pos is not None:
                            keep_vert &= np.hypot(verts_w[:, 0] - head_pos[0], verts_w[:, 1] - head_pos[1]) <= 0.25 * body_h
                elif neck_z is not None or head_pos is not None:
                    zc = (neck_z - 0.04 * body_h) if neck_z is not None else (head_pos[2] - 0.09 * body_h)
                    keep_vert = verts_w[:, 2] >= zc
                    if head_pos is not None:
                        keep_vert &= np.hypot(verts_w[:, 0] - head_pos[0], verts_w[:, 1] - head_pos[1]) <= 0.25 * body_h

            poly_pids = []
            poly_indices = []
            for pi, poly in enumerate(me.polygons):
                pid = mat_pids[poly.material_index] if (0 <= poly.material_index < len(mat_pids)) else obj_pid
                if pid == -2:
                    continue
                if is_full_body and obj_h > 0.32 * body_h:
                    if sum(1 for vi in poly.vertices if keep_vert[vi]) < 2:
                        continue
                if pid == 0 and (vg_eye_ids or vg_brow_ids or vg_oral_ids):
                    v_pids = [int(vert_vg_pid[vi]) for vi in poly.vertices]
                    if sum(1 for p in v_pids if p == -1) >= max(2, len(v_pids) // 2):
                        pid = -1
                    elif sum(1 for p in v_pids if p == 3) >= max(2, len(v_pids) // 2):
                        pid = 3
                    elif sum(1 for p in v_pids if p == 4) >= max(2, len(v_pids) // 2):
                        pid = 4
                poly_pids.append(pid)
                poly_indices.append(pi)
                # Triangulate fan for connected component + alignment math
                vs = list(poly.vertices)
                for ti in range(1, len(vs) - 1):
                    world_faces.append([v_offset + vs[0], v_offset + vs[ti], v_offset + vs[ti + 1]])
                    world_fparts.append(pid)

            if poly_indices:
                world_verts.append(verts_w)
                obj_records.append((o, poly_indices, poly_pids, v_offset))
                v_offset += len(verts_w)

        if not obj_records or not world_faces:
            rec["status"] = "reject:no_head_faces"
            out_records.append(rec)
            continue

        wv = np.concatenate(world_verts, axis=0)
        wf = np.asarray(world_faces, dtype=np.int32)
        wp = np.asarray(world_fparts, dtype=np.int32)

        # Detached component removal
        keep_mask = filter_detached(wv, wf, wp)
        wf = wf[keep_mask]
        wp = wp[keep_mask]
        eye_f_mask = (wp == -1) | (wp == 1) | (wp == 2)
        if int(eye_f_mask.sum()) < 8:
            rec["status"] = f"reject:no_separated_eyes(eye_faces={int(eye_f_mask.sum())})"
            out_records.append(rec)
            continue
        skin_f_mask = wp == 0
        if int(skin_f_mask.sum()) < 200:
            rec["status"] = f"reject:few_skin_faces({int(skin_f_mask.sum())})"
            out_records.append(rec)
            continue

        eye_vs = np.unique(wf[eye_f_mask])
        skin_vs = np.unique(wf[skin_f_mask])
        all_kept_vs = np.unique(wf)
        eye_pts = wv[eye_vs]
        skin_center = wv[skin_vs].mean(axis=0)
        eye_center = eye_pts.mean(axis=0)

        # Compute eye-anchored canonical XY rotation (+Z up, -Y front, +X anatomical left)
        xy = eye_pts[:, :2] - eye_pts[:, :2].mean(axis=0, keepdims=True)
        cov = np.cov(xy.T) if len(xy) > 2 else np.eye(2)
        eigvals, eigvecs = np.linalg.eigh(cov)
        lr_axis = eigvecs[:, int(np.argmax(eigvals))]
        lr_axis = lr_axis / max(float(np.linalg.norm(lr_axis)), 1e-8)
        fwd = np.array([-lr_axis[1], lr_axis[0]], dtype=np.float32)

        # Use area-weighted outward normal of eye triangles when non-cancelling to prevent 180-deg flips
        ev0 = wv[wf[eye_f_mask, 0]]
        ev1 = wv[wf[eye_f_mask, 1]]
        ev2 = wv[wf[eye_f_mask, 2]]
        e_cross = np.cross(ev1 - ev0, ev2 - ev0)
        e_area = float(0.5 * np.linalg.norm(e_cross, axis=1).sum())
        e_n_xy = e_cross.sum(axis=0)[:2].astype(np.float32)
        if float(np.linalg.norm(e_n_xy)) / max(2.0 * e_area, 1e-6) > 0.15:
            fwd_ref = e_n_xy
        else:
            fwd_ref = (eye_center[:2] - skin_center[:2]).astype(np.float32)
        if float(np.dot(fwd_ref, fwd)) < 0:
            fwd = -fwd
        lr_final = np.array([-fwd[1], fwd[0]], dtype=np.float32)

        R_xy = np.eye(3, dtype=np.float32)
        R_xy[0, 0], R_xy[0, 1] = float(lr_final[0]), float(lr_final[1])
        R_xy[1, 0], R_xy[1, 1] = float(-fwd[0]), float(-fwd[1])

        v_kept_rot = (wv[all_kept_vs] @ R_xy.T)
        lo, hi = v_kept_rot.min(0), v_kept_rot.max(0)
        center = ((lo + hi) * 0.5).astype(np.float32)
        scale = float(max(float((hi - lo).max()) * 0.5 * 1.05, 1e-6))

        T_canon = Matrix.Identity(4)
        for r in range(3):
            for c in range(3):
                T_canon[r][c] = float(R_xy[r, c]) / scale
            T_canon[r][3] = -float(center[r]) / scale

        # Verify canonical eyes face -Y front; if +Y rear, rotate 180 deg around Z
        wv_test = (wv[all_kept_vs] @ R_xy.T - center[None, :]) / scale
        wv_all_canon = (wv @ R_xy.T - center[None, :]) / scale
        ym_test = 0.5 * (float(wv_all_canon[skin_vs, 1].min()) + float(wv_all_canon[skin_vs, 1].max()))
        ey_test = float(wv_all_canon[eye_vs, 1].mean())
        if ey_test > ym_test + 0.05:
            R_180 = Matrix.Rotation(3.141592653589793, 4, "Z")
            T_canon = R_180 @ T_canon
            R_xy = np.array([[-R_xy[0, 0], -R_xy[0, 1], 0.0], [-R_xy[1, 0], -R_xy[1, 1], 0.0], [0.0, 0.0, 1.0]], dtype=np.float32)
            center = np.array([-center[0], -center[1], center[2]], dtype=np.float32)

        # Track kept world-triangle set (mapped per object poly centroid/mask)
        # Export per-slot textured GLBs + build clean canonical geom.npz
        out_dir.mkdir(parents=True, exist_ok=True)

        # Map original per-object polygon -> canonical slot (splitting eyes -1 into 1=+X, 2=-X)
        per_slot_objs = {0: [], 1: [], 2: [], 3: [], 4: []}
        geom_verts_list = []
        geom_faces_list = []
        geom_parts_list = []
        gv_off = 0

        # Compute connected components per kept world face to exclude detached fragments from actual objects too
        # Quick bounding-sphere filter matching filter_detached:
        wv_canon = (wv @ R_xy.T - center[None, :]) / scale
        c_head_c = wv_canon[skin_vs].mean(axis=0)
        r_head_c = float(max(np.linalg.norm(wv_canon[skin_vs] - c_head_c[None, :], axis=1).max(), 1e-4))

        for o, poly_indices, poly_pids, _ in obj_records:
            me = o.data
            mw = o.matrix_world
            mw_canon = T_canon @ mw

            # Group faces of this object by final slot
            slot_poly_map = {0: [], 1: [], 2: [], 3: [], 4: []}
            for pi, pid in zip(poly_indices, poly_pids):
                poly = me.polygons[pi]
                pts_c = np.asarray([list(mw_canon @ me.vertices[vi].co) for vi in poly.vertices], dtype=np.float32)
                c_p = pts_c.mean(axis=0)
                if float(np.linalg.norm(c_p - c_head_c)) > (1.25 * r_head_c if pid == -1 else 1.35 * r_head_c):
                    continue
                if pid == -1:
                    slot = 1 if float(c_p[0]) >= 0.0 else 2
                elif pid in (0, 3, 4):
                    slot = pid
                else:
                    slot = 0
                slot_poly_map[slot].append(pi)

            for slot, keep_pis in slot_poly_map.items():
                if not keep_pis:
                    continue
                keep_set = set(keep_pis)
                dup = o.copy()
                dup.data = o.data.copy()
                bpy.context.scene.collection.objects.link(dup)
                dup.modifiers.clear()
                dup.constraints.clear()
                dup.animation_data_clear()
                dup.parent = None
                dup.matrix_parent_inverse = Matrix.Identity(4)
                dup.matrix_basis = Matrix.Identity(4)
                dup.matrix_world = Matrix.Identity(4)

                bm = bmesh.new()
                bm.from_mesh(dup.data)
                bmesh.ops.transform(bm, matrix=mw_canon, verts=bm.verts)
                bm.faces.ensure_lookup_table()
                del_f = [f for fi, f in enumerate(bm.faces) if fi not in keep_set]
                if del_f:
                    bmesh.ops.delete(bm, geom=del_f, context="FACES")
                del_v = [v for v in bm.verts if len(v.link_faces) == 0]
                if del_v:
                    bmesh.ops.delete(bm, geom=del_v, context="VERTS")
                if len(bm.faces) == 0:
                    bm.free()
                    bpy.data.objects.remove(dup, do_unlink=True)
                    continue

                bm.verts.index_update()
                vs_arr = np.asarray([list(v.co) for v in bm.verts], dtype=np.float32)
                fs_arr = []
                for f in bm.faces:
                    fvs = [v.index + gv_off for v in f.verts]
                    for ti in range(1, len(fvs) - 1):
                        fs_arr.append([fvs[0], fvs[ti], fvs[ti + 1]])
                        geom_parts_list.append(slot)
                geom_verts_list.append(vs_arr)
                geom_faces_list.extend(fs_arr)
                gv_off += len(vs_arr)

                bm.to_mesh(dup.data)
                bm.free()
                dup.data.update()
                # Remove unused material slots on dup
                used_mats = {p.material_index for p in dup.data.polygons}
                for mi in range(len(dup.material_slots) - 1, -1, -1):
                    if mi not in used_mats:
                        bpy.context.view_layer.objects.active = dup
                        dup.active_material_index = mi
                        try:
                            bpy.ops.object.material_slot_remove()
                        except Exception:
                            pass
                per_slot_objs[slot].append(dup)

        # Export per-slot GLB in Blender canonical frame
        exported_slots = []
        slot_face_counts = {}
        bpy.ops.object.select_all(action="DESELECT")
        for slot in (0, 1, 2, 3, 4):
            objs = per_slot_objs[slot]
            if not objs:
                continue
            bpy.ops.object.select_all(action="DESELECT")
            for ob in objs:
                ob.select_set(True)
            out_glb = out_dir / f"part_{slot:02d}.glb"
            # Note: export_yup=False keeps our canonical +Z up, -Y front, +X left directly
            # Wait: standard glTF expects export_yup=True so Blender +Z -> glTF +Y!
            # Keep GLB as standard glTF Y-up (+Y up, +Z front, +X left) OR canonical Blender?
            # Standard glTF Y-up matches PartCrafter directly; importing back into Blender converts back to +Z up!
            bpy.ops.export_scene.gltf(
                filepath=str(out_glb),
                use_selection=True,
                export_format="GLB",
                export_yup=True,
                export_apply=True,
                export_animations=False,
                export_skins=False,
            )
            exported_slots.append(slot)
            slot_face_counts[str(slot)] = sum(len(ob.data.polygons) for ob in objs)

        if not geom_verts_list or not geom_faces_list:
            rec["status"] = "reject:empty_export"
            out_records.append(rec)
            continue

        np.savez_compressed(
            out_dir / "geom.npz",
            vertices=np.concatenate(geom_verts_list, axis=0).astype(np.float32),
            faces=np.asarray(geom_faces_list, dtype=np.int32),
            face_parts=np.asarray(geom_parts_list, dtype=np.uint8),
        )
        rec["status"] = "extracted"
        rec["slots"] = exported_slots
        rec["slot_faces"] = slot_face_counts
        rec["out_dir"] = str(out_dir)
    except Exception as exc:
        rec["status"] = f"reject:err:{type(exc).__name__}:{str(exc)[:100]}"
    out_records.append(rec)

shutil.rmtree(tmp_vrm_dir, ignore_errors=True)
Path(cfg["out_json"]).write_text(json.dumps(out_records, indent=2), encoding="utf-8")
'''


def _check_geometry_and_classify(cand: Dict, geom_npz: Path, out_dir: Path) -> Dict:
    """Apply strict Astra-aligned geometric checks (no open-back shells, symmetric separated eyes, clean proportions)."""
    d = np.load(geom_npz, allow_pickle=False)
    verts = d["vertices"].astype(np.float32)
    faces = d["faces"].astype(np.int32)
    fparts = d["face_parts"].astype(np.uint8)

    skin_mask = fparts == 0
    eyel_mask = fparts == 1
    eyer_mask = fparts == 2
    brow_mask = fparts == 3
    oral_mask = fparts == 4

    n_skin = int(skin_mask.sum())
    n_eyel = int(eyel_mask.sum())
    n_eyer = int(eyer_mask.sum())
    n_brow = int(brow_mask.sum())
    n_oral = int(oral_mask.sum())

    if n_skin < 200:
        return {**cand, "audit_status": f"reject:few_skin_faces({n_skin})"}
    if n_eyel < 8 or n_eyer < 8:
        return {**cand, "audit_status": f"reject:missing_or_tiny_eyes(L={n_eyel},R={n_eyer})"}

    # Centroids of Eye_L (+X) and Eye_R (-X)
    el_vs = np.unique(faces[eyel_mask])
    er_vs = np.unique(faces[eyer_mask])
    el_pts = verts[el_vs]
    er_pts = verts[er_vs]
    el_cx = float(el_pts[:, 0].mean())
    er_cx = float(er_pts[:, 0].mean())
    if el_cx <= 0.01 or er_cx >= -0.01:
        return {**cand, "audit_status": f"reject:eye_lr_not_separated(L_x={el_cx:.3f},R_x={er_cx:.3f})"}

    # Bilateral eye area / bbox extent ratio
    def _tri_area(f_sub):
        v0, v1, v2 = verts[f_sub[:, 0]], verts[f_sub[:, 1]], verts[f_sub[:, 2]]
        return float(0.5 * np.linalg.norm(np.cross(v1 - v0, v2 - v0), axis=1).sum())

    area_l = max(_tri_area(faces[eyel_mask]), 1e-8)
    area_r = max(_tri_area(faces[eyer_mask]), 1e-8)
    eye_ratio = area_l / area_r
    if eye_ratio < 0.30 or eye_ratio > 3.33:
        return {**cand, "audit_status": f"reject:unbalanced_eye_area(ratio={eye_ratio:.2f})"}

    # Eye style classification (both globe & anime_sheet accepted!)
    el_ext = el_pts.max(0) - el_pts.min(0)
    eye_style = "anime_sheet" if float(el_ext[1]) / max(float(el_ext[0]), 1e-5) < 0.50 else "globe"

    # Full 360-degree cranium closure check on Skin via upper-rear 4-sector azimuth coverage
    skin_faces = faces[skin_mask]
    skin_vs = np.unique(skin_faces)
    skin_pts = verts[skin_vs]
    s_lo, s_hi = skin_pts.min(0), skin_pts.max(0)
    s_ext = s_hi - s_lo
    y_mid = float(0.5 * (s_lo[1] + s_hi[1]))
    z_mid = float(0.5 * (s_lo[2] + s_hi[2]))

    rear_frac = float((skin_pts[:, 1] > y_mid).mean())
    depth_width = float(s_ext[1] / max(float(s_ext[0]), 1e-5))
    height_width = float(s_ext[2] / max(float(s_ext[0]), 1e-5))

    upper_pts = skin_pts[skin_pts[:, 2] > z_mid]
    if len(upper_pts) < 20:
        upper_pts = skin_pts
    az_deg = np.degrees(np.arctan2(upper_pts[:, 1] - y_mid, upper_pts[:, 0]))
    rear_sectors = [(20.0, 55.0), (55.0, 90.0), (90.0, 125.0), (125.0, 160.0)]
    sector_counts = [int(((az_deg >= lo_a) & (az_deg < hi_a)).sum()) for lo_a, hi_a in rear_sectors]
    min_rear_sector = min(sector_counts)

    if rear_frac < 0.28 or min_rear_sector < 5:
        return {
            **cand,
            "audit_status": f"reject:open_rear_cranium(rear_frac={rear_frac:.3f},min_sec={min_rear_sector})",
        }
    if depth_width < 0.52 or height_width > 2.5 or height_width < 0.42:
        return {
            **cand,
            "audit_status": f"reject:bad_aspect(z/x={height_width:.2f},y/x={depth_width:.2f})",
        }
    mean_eye_y = float(0.5 * (el_pts[:, 1].mean() + er_pts[:, 1].mean()))
    if mean_eye_y > y_mid + 0.08:
        return {
            **cand,
            "audit_status": f"reject:eyes_in_rear(eye_y={mean_eye_y:.3f},y_mid={y_mid:.3f})",
        }

    # Optional slots check (never fabricate missing!)
    present_slots = [0, 1, 2]
    if n_brow >= 6 and (out_dir / "part_03.glb").exists():
        present_slots.append(3)
    else:
        (out_dir / "part_03.glb").unlink(missing_ok=True)
        n_brow = 0
    if n_oral >= 6 and (out_dir / "part_04.glb").exists():
        present_slots.append(4)
    else:
        (out_dir / "part_04.glb").unlink(missing_ok=True)
        n_oral = 0

    meta = {
        "key": cand["key"],
        "source": cand["source"],
        "uid": cand["uid"],
        "uid8": cand["uid"][:8].lower(),
        "name": cand["name"],
        "user": cand["user"],
        "license": cand["license"],
        "viewerUrl": cand["viewerUrl"],
        "source_sha256": cand["source_sha256"],
        "eye_style": eye_style,
        "slots": present_slots,
        "slot_count": len(present_slots),
        "has_brow": 3 in present_slots,
        "has_oral": 4 in present_slots,
        "skin_verts": int(len(skin_vs)),
        "skin_faces": n_skin,
        "eye_l_faces": n_eyel,
        "eye_r_faces": n_eyer,
        "brow_faces": n_brow,
        "oral_faces": n_oral,
        "rear_frac": round(rear_frac, 4),
        "rear_sector_counts": sector_counts,
        "out_dir": str(out_dir),
        "geom_npz": str(geom_npz),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return {**meta, "audit_status": "passed"}


BLENDER_AUDIT_RENDER = r'''
import bpy, json, math, sys
from pathlib import Path
import numpy as np
from mathutils import Vector

jobs = json.loads(open(sys.argv[-1], "r", encoding="utf-8").read())
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 16
sc.render.resolution_x = 320
sc.render.resolution_y = 320
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 85.0), ("Rim", (0.0, 2.2, 1.6), 95.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0, 0, 0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 50.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

def set_cam(yaw_deg):
    rad = math.radians(yaw_deg)
    cam_o.location = (3.1 * math.sin(rad), -3.1 * math.cos(rad), 0.08)
    cam_o.rotation_euler = (Vector((0, 0, 0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

part_defs = [
    (0, "Skin", (0.87, 0.76, 0.69, 1.0)),
    (1, "Eye_L", (0.20, 0.50, 0.92, 1.0)),
    (2, "Eye_R", (0.15, 0.78, 0.88, 1.0)),
    (3, "Brow_Lash", (0.85, 0.58, 0.15, 1.0)),
    (4, "Oral", (0.82, 0.24, 0.24, 1.0)),
]

for job in jobs:
    sdir = Path(job["shots_dir"]); sdir.mkdir(parents=True, exist_ok=True)
    pd = np.load(job["geom_npz"], allow_pickle=False)
    verts = pd["vertices"].astype(np.float32)
    faces = pd["faces"]
    fp = pd["face_parts"]
    objs = []
    for pid, pname, col in part_defs:
        mask = fp == pid
        if not mask.any():
            continue
        sub_f = faces[mask]
        used_v = np.unique(sub_f)
        rm = {int(ov): i for i, ov in enumerate(used_v)}
        polys = [[rm[int(x)] for x in f] for f in sub_f]
        me = bpy.data.meshes.new(pname)
        me.from_pydata(verts[used_v].tolist(), [], polys)
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        m = bpy.data.materials.new(pname + "_Mat"); m.use_nodes = True
        m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = col
        me.materials.append(m)
        o = bpy.data.objects.new(pname, me); sc.collection.objects.link(o); objs.append(o)

    for sname, yaw in [("Front", 0.0), ("3Q", 38.0), ("Back", 155.0)]:
        set_cam(yaw)
        sc.render.filepath = str(sdir / f"{sname}.png")
        bpy.ops.render.render(write_still=True)

    for o in objs:
        me = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.meshes.remove(me)
'''


def _render_audit_sheets(families: List[Dict]) -> List[str]:
    SHEETS_DIR.mkdir(parents=True, exist_ok=True)
    for old in SHEETS_DIR.glob("curation_sheet_*.png"):
        old.unlink()
    tmp = Path(tempfile.mkdtemp(prefix="audit_shots_"))
    jobs = [
        {"key": f["key"], "geom_npz": f["geom_npz"], "shots_dir": str(tmp / f["key"])}
        for f in families
    ]
    worker = tmp / "render_audit.py"
    worker.write_text(BLENDER_AUDIT_RENDER, encoding="utf-8")
    for s in range(0, len(jobs), 40):
        cfg = tmp / f"cfg_{s}.json"
        cfg.write_text(json.dumps(jobs[s : s + 40]), encoding="utf-8")
        subprocess.run(
            [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(worker), "--", str(cfg)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    sheet_paths: List[str] = []
    # 12 candidates per sheet (6 cols = 2 candidates x 3 views each, 6 rows)
    cols_per_row = 2
    rows_per_page = 6
    per_page = cols_per_row * rows_per_page
    tile_w = 320 * 3
    tile_h = 320 + 34
    for pi, start in enumerate(range(0, len(families), per_page), 1):
        chunk = families[start : start + per_page]
        sheet = Image.new("RGB", (cols_per_row * tile_w + 16, rows_per_page * tile_h + 16), (20, 23, 28))
        draw = ImageDraw.Draw(sheet)
        for idx, fam in enumerate(chunk):
            r = idx // cols_per_row
            c = idx % cols_per_row
            x0 = 8 + c * tile_w
            y0 = 8 + r * tile_h
            for vi, sname in enumerate(("Front", "3Q", "Back")):
                ip = tmp / fam["key"] / f"{sname}.png"
                if ip.exists():
                    im = Image.open(ip).convert("RGB")
                    sheet.paste(im, (x0 + vi * 320, y0 + 26))
            slots_s = ",".join(str(x) for x in fam["slots"])
            lbl = f"{fam['uid'][:8]} [{fam['source'][:8]}] {fam['name'][:28]} | {fam['eye_style']} slots=[{slots_s}] | {fam['user'][:14]}"
            draw.rectangle([x0, y0, x0 + tile_w - 4, y0 + 24], fill=(34, 40, 50))
            draw.text((x0 + 6, y0 + 5), lbl, fill=(235, 240, 245))
        sp = SHEETS_DIR / f"curation_sheet_{pi:02d}.png"
        sheet.save(sp)
        sheet_paths.append(str(sp))
    return sheet_paths


def _deduplicate_families(passed: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    """Group exact file hashes and identical Skin topology+author pairs into unique families."""
    seen_sha: Set[str] = set()
    seen_topo_author: Set[Tuple[str, int, int, str]] = set()
    unique: List[Dict] = []
    dups: List[Dict] = []
    # Prefer more complete slot count & higher face resolution
    ordered = sorted(passed, key=lambda x: (-x["slot_count"], -x["skin_faces"], x["key"]))
    for fam in ordered:
        sha = fam["source_sha256"]
        sig = (fam["source"], fam["skin_verts"], fam["skin_faces"], fam["user"].lower().strip())
        if sha in seen_sha or sig in seen_topo_author:
            dups.append(fam)
            continue
        seen_sha.add(sha)
        seen_topo_author.add(sig)
        unique.append(fam)
    return sorted(unique, key=lambda x: x["key"]), dups


def _finalize_families(unique_families: List[Dict], veto_file: Path, sheet_paths: List[str]) -> Dict:
    veto_uids: Set[str] = set()
    if veto_file.exists():
        vd = json.loads(veto_file.read_text(encoding="utf-8"))
        for x in vd.get("veto_uids", []):
            veto_uids.add(str(x).lower()[:8])
            veto_uids.add(str(x).lower())

    final = [
        f for f in unique_families
        if f["uid"].lower() not in veto_uids and f["uid"][:8].lower() not in veto_uids
    ]
    slot_bd = Counter(f"{f['slot_count']}-slot" for f in final)
    eye_bd = Counter(f["eye_style"] for f in final)
    src_bd = Counter(f["source"] for f in final)
    lic_bd = Counter(f["license"] for f in final)

    manifest = {
        "schema": "craw.curated_families.v1",
        "unique_family_count": len(final),
        "visual_vetoed_count": len(unique_families) - len(final),
        "breakdown_by_slot_completeness": dict(sorted(slot_bd.items())),
        "breakdown_by_eye_style": dict(sorted(eye_bd.items())),
        "breakdown_by_source": dict(sorted(src_bd.items())),
        "breakdown_by_license": dict(sorted(lic_bd.items())),
        "audit_sheets": sheet_paths,
        "families": final,
    }
    (OUT_ROOT / "curated_families.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


BLENDER_GLB_TRANSFORM = r'''
import bpy, bmesh, json, sys
from pathlib import Path
from mathutils import Matrix

jobs = json.loads(open(sys.argv[-1], "r", encoding="utf-8").read())
for job in jobs:
    src = job["src"]
    dst = job["dst"]
    M = Matrix([list(r) + [0.0] for r in job["mat3"]] + [[0.0, 0.0, 0.0, 1.0]])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=src)
    for o in bpy.data.objects:
        if o.type == "MESH":
            bm = bmesh.new()
            bm.from_mesh(o.data)
            bmesh.ops.transform(bm, matrix=M, verts=bm.verts)
            bm.to_mesh(o.data)
            bm.free()
            o.data.update()
    bpy.ops.export_scene.gltf(
        filepath=dst,
        export_format="GLB",
        export_yup=True,
        export_apply=True,
        export_animations=False,
        export_skins=False,
    )
'''


def _apply_orient_fixes(flip_uids: List[str], pitch_uids: List[str], glb_only_uids: List[str] = ()) -> None:
    """Apply explicit 180-deg Z flip and/or (-x, -z, -y) pitch-upright transform via lossless Blender GLB transform."""
    flip_set = {u.lower()[:8] for u in flip_uids}
    pitch_set = {u.lower()[:8] for u in pitch_uids}
    glb_only_set = {u.lower()[:8] for u in glb_only_uids}
    M_flip = np.diag([-1.0, -1.0, 1.0]).astype(np.float32)
    M_pitch = np.array([[-1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, -1.0, 0.0]], dtype=np.float32)

    tmp = Path(tempfile.mkdtemp(prefix="orient_glb_"))
    wpy = tmp / "xform_glb.py"
    wpy.write_text(BLENDER_GLB_TRANSFORM, encoding="utf-8")
    glb_jobs = []
    post_swaps = []

    def _queue_dir(d: Path, mat: np.ndarray, swap_eyes: bool, skip_geom: bool) -> None:
        if not skip_geom:
            arr = dict(np.load(d / "geom.npz", allow_pickle=False))
            v = (arr["vertices"].astype(np.float32) @ mat.T).astype(np.float32)
            fp = arr["face_parts"].astype(np.uint8)
            if swap_eyes:
                fp_new = fp.copy()
                fp_new[fp == 1] = 2
                fp_new[fp == 2] = 1
                fp = fp_new
            np.savez_compressed(d / "geom.npz", vertices=v, faces=arr["faces"], face_parts=fp)

        mat3 = mat.tolist()
        for s in (0, 3, 4):
            gp = d / f"part_{s:02d}.glb"
            if gp.exists():
                glb_jobs.append({"src": str(gp), "dst": str(gp), "mat3": mat3})
        p1, p2 = d / "part_01.glb", d / "part_02.glb"
        if swap_eyes:
            t1, t2 = d / "_tmp_eye1.glb", d / "_tmp_eye2.glb"
            if p1.exists():
                glb_jobs.append({"src": str(p1), "dst": str(t2), "mat3": mat3})
            if p2.exists():
                glb_jobs.append({"src": str(p2), "dst": str(t1), "mat3": mat3})
            post_swaps.append(d)
        else:
            for gp in (p1, p2):
                if gp.exists():
                    glb_jobs.append({"src": str(gp), "dst": str(gp), "mat3": mat3})

    for d in sorted(EXTRACTED_DIR.iterdir()):
        if not d.is_dir() or not (d / "geom.npz").exists():
            continue
        uid_part = d.name.split("__", 1)[-1].lower()
        uid8 = uid_part[:8]
        skip_g = uid8 in glb_only_set
        if uid8 in pitch_set or uid_part in {u.lower() for u in pitch_uids}:
            _queue_dir(d, M_pitch, swap_eyes=True, skip_geom=skip_g)
            print(f"Queued pitch (-x,-z,-y){' [glb-only]' if skip_g else ''}: {d.name}")
        if uid8 in flip_set or uid_part in {u.lower() for u in flip_uids}:
            _queue_dir(d, M_flip, swap_eyes=True, skip_geom=skip_g)
            print(f"Queued flip 180Z{' [glb-only]' if skip_g else ''}: {d.name}")

    for s in range(0, len(glb_jobs), 40):
        cfg_p = tmp / f"jobs_{s}.json"
        cfg_p.write_text(json.dumps(glb_jobs[s : s + 40]), encoding="utf-8")
        subprocess.run(
            [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(wpy), "--", str(cfg_p)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    for d in post_swaps:
        p1, p2 = d / "part_01.glb", d / "part_02.glb"
        t1, t2 = d / "_tmp_eye1.glb", d / "_tmp_eye2.glb"
        if p1.exists():
            p1.unlink()
        if p2.exists():
            p2.unlink()
        if t1.exists():
            t1.rename(p1)
        if t2.exists():
            t2.rename(p2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-size", type=int, default=20)
    ap.add_argument("--allow-fanart", action="store_true", help="Include fanart/IP assets from commercial CC0/CC-BY pools")
    ap.add_argument("--flip-uids", nargs="*", default=[], help="UID/UID8 prefixes to rotate 180 deg around Z and swap Eye_L/Eye_R")
    ap.add_argument("--pitch-uids", nargs="*", default=[], help="UID/UID8 prefixes lying flat (+Z eyes, -Y crown) to upright via (-x,-z,-y)")
    ap.add_argument("--glb-only-uids", nargs="*", default=[], help="UID8s whose geom.npz was already transformed and only GLBs need update")
    ap.add_argument("--apply-vetoes", action="store_true", help="Re-apply visual_vetoes.json to existing audit report")
    ap.add_argument("--skip-extract", action="store_true", help="Skip Blender extraction if geom.npz already extracted")
    ap.add_argument("--keep-known-eyes-only", action="store_true", help="For non-pc_expansion sources, re-extract only keys that previously yielded geom.npz (skips known painted-eye GLBs)")
    ap.add_argument("--only-uid8s", nargs="*", default=[], help="Extract only the specified UID8 prefixes")
    args = ap.parse_args()

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    veto_file = OUT_ROOT / "visual_vetoes.json"

    if args.flip_uids or args.pitch_uids:
        _apply_orient_fixes(args.flip_uids, args.pitch_uids, args.glb_only_uids)
        if not args.apply_vetoes and not args.skip_extract:
            return

    if args.apply_vetoes and (OUT_ROOT / "curation_report.json").exists():
        rep = json.loads((OUT_ROOT / "curation_report.json").read_text(encoding="utf-8"))
        manifest = _finalize_families(rep["unique_families_pre_veto"], veto_file, rep["audit_sheets"])
        print(f"Applied vetoes: unique_families={manifest['unique_family_count']} (vetoed={manifest['visual_vetoed_count']})")
        print("Slot breakdown:", manifest["breakdown_by_slot_completeness"])
        print("Eye style breakdown:", manifest["breakdown_by_eye_style"])
        return

    uids_32, uid8s, excl_names = _load_split_exclusions(SPLIT_SNAPSHOT)
    raw_cands = _gather_candidates()
    print(f"Scanned raw candidates: {len(raw_cands)} (excl_uids32={len(uids_32)}, excl_uid8s={len(uid8s)})", flush=True)

    excluded_leakage: List[Dict] = []
    excluded_lic_ip: List[Dict] = []
    eligible: List[Dict] = []
    seen_file_paths: Set[str] = set()

    for c in raw_cands:
        fp = str(Path(c["file_path"]).resolve())
        if fp in seen_file_paths:
            continue
        seen_file_paths.add(fp)

        uid_l = c["uid"].lower()
        uid8 = uid_l[:8]
        name_l = c["name"].lower()
        if (
            uid_l in uids_32
            or uid8 in uid8s
            or any(nm in name_l for nm in excl_names)
        ):
            excluded_leakage.append({**c, "audit_status": "reject:leakage_split_snapshot"})
            continue

        lic_raw = c["license_raw"].lower().strip()
        if lic_raw not in COMMERCIAL_LICENSES:
            excluded_lic_ip.append({**c, "audit_status": f"reject:license({lic_raw})"})
            continue

        text_blob = f"{c['name']} {' '.join(c['tags'])} {c['user']}".lower()
        if re.search(r"\bvipe\b", text_blob):
            excluded_lic_ip.append({**c, "audit_status": "reject:vipe_open_mask"})
            continue
        if not args.allow_fanart:
            m_ip = IP_FANART_RE.search(text_blob)
            if m_ip:
                excluded_lic_ip.append({**c, "audit_status": f"reject:ip_fanart({m_ip.group(0).strip()})"})
                continue

        key = f"{c['source']}__{c['uid']}"
        eligible.append({
            **c,
            "key": key,
            "license": LICENSE_MAP[lic_raw],
            "source_sha256": _sha256_file(Path(c["file_path"])),
            "out_dir": str(EXTRACTED_DIR / key),
        })

    print(
        f"After leakage ({len(excluded_leakage)}) & license/IP ({len(excluded_lic_ip)}) filter: "
        f"{len(eligible)} eligible for Blender extraction",
        flush=True,
    )

    EXTRACTED_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="pc_curate_"))
    worker_py = tmp_dir / "part_extractor.py"
    worker_py.write_text(BLENDER_PART_EXTRACTOR, encoding="utf-8")

    only_u8_set = {u.lower()[:8] for u in args.only_uid8s}
    all_extract_recs: List[Dict] = []
    to_run = []
    for c in eligible:
        geom_p = Path(c["out_dir"]) / "geom.npz"
        if only_u8_set and c["uid"][:8].lower() not in only_u8_set:
            if geom_p.exists() and (Path(c["out_dir"]) / "part_00.glb").exists():
                all_extract_recs.append({"key": c["key"], "status": "extracted", "out_dir": c["out_dir"]})
            continue
        if args.skip_extract and geom_p.exists() and (Path(c["out_dir"]) / "part_00.glb").exists():
            all_extract_recs.append({"key": c["key"], "status": "extracted", "out_dir": c["out_dir"]})
        elif args.keep_known_eyes_only and c["source"] != "pc_expansion" and not geom_p.exists():
            all_extract_recs.append({"key": c["key"], "status": "reject:no_separated_eyes(cached)"})
        else:
            to_run.append(c)

    for s in range(0, len(to_run), args.batch_size):
        batch = to_run[s : s + args.batch_size]
        cfg_p = tmp_dir / f"cfg_{s}.json"
        out_p = tmp_dir / f"out_{s}.json"
        cfg_p.write_text(json.dumps({"jobs": batch, "out_json": str(out_p)}), encoding="utf-8")
        subprocess.run(
            [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(worker_py), "--", str(cfg_p)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        batch_recs = json.loads(out_p.read_text(encoding="utf-8"))
        all_extract_recs.extend(batch_recs)
        ok_n = sum(1 for r in all_extract_recs if r.get("status") == "extracted")
        print(f"[blender-extract] {min(s + len(batch), len(to_run))}/{len(to_run)} | extracted={ok_n}", flush=True)

    cand_by_key = {c["key"]: c for c in eligible}
    passed_raw: List[Dict] = []
    excluded_geom: List[Dict] = []
    for r in all_extract_recs:
        c = cand_by_key[r["key"]]
        if r.get("status") != "extracted":
            excluded_geom.append({**c, "audit_status": r.get("status", "reject:extract_failed")})
            continue
        out_dir = Path(c["out_dir"])
        geom_npz = out_dir / "geom.npz"
        if not geom_npz.exists():
            excluded_geom.append({**c, "audit_status": "reject:missing_geom_npz"})
            continue
        res = _check_geometry_and_classify(c, geom_npz, out_dir)
        if res["audit_status"] == "passed":
            passed_raw.append(res)
        else:
            excluded_geom.append(res)

    unique_families, dups = _deduplicate_families(passed_raw)
    print(f"Geometry passed={len(passed_raw)}, deduplicated={len(dups)}, unique_families_pre_veto={len(unique_families)}", flush=True)

    sheet_paths = _render_audit_sheets(unique_families) if unique_families else []
    manifest = _finalize_families(unique_families, veto_file, sheet_paths)

    geom_reasons = Counter(x["audit_status"].split("(")[0] for x in excluded_geom)
    report = {
        "total_scanned": len(raw_cands),
        "excluded_leakage": len(excluded_leakage),
        "excluded_license_or_ip": len(excluded_lic_ip),
        "eligible_extracted": len(eligible),
        "excluded_geometry_count": len(excluded_geom),
        "excluded_geometry_by_reason": dict(geom_reasons.most_common()),
        "duplicates_removed": len(dups),
        "passed_unique_families": manifest["unique_family_count"],
        "breakdown_by_slot_completeness": manifest["breakdown_by_slot_completeness"],
        "breakdown_by_eye_style": manifest["breakdown_by_eye_style"],
        "breakdown_by_source": manifest["breakdown_by_source"],
        "breakdown_by_license": manifest["breakdown_by_license"],
        "audit_sheets": sheet_paths,
        "unique_families_pre_veto": unique_families,
    }
    (OUT_ROOT / "curation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("\n=== CURATION SUMMARY ===")
    for k in ("total_scanned", "excluded_leakage", "excluded_license_or_ip", "excluded_geometry_count", "duplicates_removed", "passed_unique_families"):
        print(f"  {k}: {report[k]}")
    print("  geom_reasons:", report["excluded_geometry_by_reason"])
    print("  slots:", report["breakdown_by_slot_completeness"])
    print("  eye_style:", report["breakdown_by_eye_style"])
    print("  sheets:", sheet_paths)


if __name__ == "__main__":
    main()
