"""Build Phase 2 Post-AR UV Seam Corpus (`data/uv_seam_corpus/`).

Extracts Skin-only (`part == 0`) quad/tri meshes with binary per-edge ground-truth UV seam labels
across ALL legal verified sources:
  1. Objaverse Verified Rigged Heads (`CC-BY-4.0`, 24 heads with glTF `uv_seam_edges`; Kite/Nazo/Dragon held out in val/test)
  2. Blender Studio Film Rigs (`CC-BY-4.0`: ellie, jay, phil, rex, spring, victoria)
  3. Blender Human Base Meshes v1.4.1 (`CC0-1.0`: 7 eye-separated heads)
  4. MPFB2 Base Head+Neck (`CC0-1.0`, exact OBJ `vt` UV loop jump)
  5. VIPE Heroes Genesis (`CC-BY-4.0`, clean subset of VRMs with face UV seams)
  6. Strictly Held-Out Evaluation (`held_out_eval`: amarillo, rain, snow Skin + real artist UV seams)
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict, deque
from pathlib import Path
from typing import Dict, List, Set, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.contracts import fit_canonical_box, ict_to_blender  # noqa: E402
from total_head.uv.edge_gnn import build_edge_graph  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
CHAR_TOPO_RAW = (Path(__file__).resolve().parents[3] / "research/character-topo/data/raw")
RIG_GRAPH_RAW = (Path(__file__).resolve().parents[3] / "research/rig-graph-head/data/raw")
MPFB_OBJ = ROOT / "data/raw/mpfb2/src/mpfb/data/3dobjs/base.obj"
OUT_DIR = ROOT / "data/uv_seam_corpus"

UNSEEN_RIG_SPLITS = {
    "bf4635e8d3c74fc9bd5061a69a954d1a": "val",
    "832512f4ec8f4dd5b6f92f73b9bcaf27": "val",
    "2d0973f9e6514c0d93ec2230d4807dd2": "test",
}


def _pack_skin_seam_sample(
    verts: np.ndarray,
    faces: np.ndarray,
    seam_vert_pairs: Set[Tuple[int, int]],
) -> Dict | None:
    """Normalize Skin vertices into [-1, 1]^3, build edge graph, and match binary seam labels."""
    if len(verts) < 120 or len(faces) < 100 or not seam_vert_pairs:
        return None
    box = fit_canonical_box(verts, margin=1.05)
    v_c = box.to_canonical(verts).astype(np.float32)
    g = build_edge_graph(v_c, faces)
    edges = g["edges"]
    if len(edges) == 0:
        return None

    seam_norm = {(min(a, b), max(a, b)) for a, b in seam_vert_pairs}
    edge_seam = np.array(
        [1 if (int(e[0]), int(e[1])) in seam_norm else 0 for e in edges],
        dtype=np.uint8,
    )
    seam_ratio = float(edge_seam.mean())
    if seam_ratio < 0.008 or seam_ratio > 0.35:
        return None

    # Compute GT face chart (island) labels via BFS across non-seam interior edges
    n_f = len(faces)
    efp = g["edge_face_pairs"]
    face_adj: list[list[int]] = [[] for _ in range(n_f)]
    for ei, is_s in enumerate(edge_seam):
        if is_s:
            continue
        f0, f1 = int(efp[ei, 0]), int(efp[ei, 1])
        if f0 >= 0 and f1 >= 0:
            face_adj[f0].append(f1)
            face_adj[f1].append(f0)
    gt_face_island = np.full(n_f, -1, dtype=np.int32)
    cur_isl = 0
    for fi in range(n_f):
        if gt_face_island[fi] >= 0:
            continue
        q = deque([fi])
        gt_face_island[fi] = cur_isl
        while q:
            u = q.popleft()
            for nb in face_adj[u]:
                if gt_face_island[nb] < 0:
                    gt_face_island[nb] = cur_isl
                    q.append(nb)
        cur_isl += 1

    # Ground-truth bilateral symmetry rate
    se = edges[edge_seam.astype(bool)]
    sym_rate = 0.0
    if len(se) > 0:
        gt_mids = 0.5 * (v_c[se[:, 0]] + v_c[se[:, 1]])
        mir = gt_mids.copy()
        mir[:, 0] = -mir[:, 0]
        dist_sym = np.linalg.norm(gt_mids[:, None, :] - mir[None, :, :], axis=-1).min(axis=1)
        sym_rate = float((dist_sym < 0.06).mean())

    return {
        "vertices": v_c,
        "faces": np.asarray(faces, dtype=np.int32),
        "edges": edges,
        "edge_feats": g["edge_feats"],
        "adj_src": g["adj_src"],
        "adj_dst": g["adj_dst"],
        "edge_seam": edge_seam,
        "seam_ratio": seam_ratio,
        "edge_face_pairs": efp,
        "is_interior_vert": g["is_interior_vert"],
        "sym_edge_idx": g["sym_edge_idx"],
        "gt_face_island": gt_face_island,
        "sym_rate": sym_rate,
    }


def _extract_mpfb2_uv_sample() -> Dict | None:
    """Parse MPFB2 CC0 base.obj body head+neck (y_up >= 6.0) with exact `f v/vt` UV seam detection."""
    verts = []
    skin_polys_v = []
    skin_polys_vt = []
    cur_g = "none"
    for line in MPFB_OBJ.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("v "):
            p = line.split()
            verts.append((float(p[1]), float(p[2]), float(p[3])))
        elif line.startswith("g "):
            cur_g = line[2:].strip()
        elif line.startswith("f ") and cur_g == "body":
            v_idx, vt_idx = [], []
            for tok in line.split()[1:]:
                sp = tok.split("/")
                v_idx.append(int(sp[0]) - 1)
                vt_idx.append(int(sp[1]) - 1 if len(sp) > 1 and sp[1] else -1)
            skin_polys_v.append(v_idx)
            skin_polys_vt.append(vt_idx)

    v_raw = np.asarray(verts, dtype=np.float32)
    keep_idx = [i for i, fv in enumerate(skin_polys_v) if v_raw[fv, 1].min() >= 6.0]
    if not keep_idx:
        return None

    used_v = sorted({vi for i in keep_idx for vi in skin_polys_v[i]})
    vmap = {ov: ni for ni, ov in enumerate(used_v)}
    v_bl = ict_to_blender(v_raw[used_v])

    edge_uvs: Dict[Tuple[int, int], Set[Tuple[int, int]]] = defaultdict(set)
    faces_pad = []
    for i in keep_idx:
        fv = [vmap[vi] for vi in skin_polys_v[i]]
        fvt = skin_polys_vt[i]
        k = len(fv)
        for ci in range(k):
            a, b = fv[ci], fv[(ci + 1) % k]
            ta, tb = fvt[ci], fvt[(ci + 1) % k]
            if a < b:
                edge_uvs[(a, b)].add((ta, tb))
            else:
                edge_uvs[(b, a)].add((tb, ta))
        if k == 3:
            faces_pad.append([fv[0], fv[1], fv[2], -1])
        elif k == 4:
            faces_pad.append(fv)
        else:
            for ti in range(1, k - 1):
                faces_pad.append([fv[0], fv[ti], fv[ti + 1], -1])

    seam_pairs = {e for e, uvs in edge_uvs.items() if len(uvs) >= 2}
    return _pack_skin_seam_sample(v_bl, np.asarray(faces_pad, dtype=np.int32), seam_pairs)


def extract_blender_uv_skins(
    raw_cache_dir: Path,
    vipe_limit: int = 120,
    rebuild_cache: bool = False,
) -> List[Dict]:
    """Run one headless Blender pass to extract Skin + artist UV seams from Studio, HumanBase, Objaverse_cc, ICT, VIPE, and Held-Out."""
    idx_json = raw_cache_dir / "blender_uv_skins_v3.json"
    if idx_json.exists() and not rebuild_cache:
        return json.loads(idx_json.read_text(encoding="utf-8"))

    raw_cache_dir.mkdir(parents=True, exist_ok=True)
    vipe_m = json.loads((ROOT / "data/vipe/manifest.json").read_text(encoding="utf-8"))
    vipe_candidates = [
        {"id": s["id"], "split": s["split"], "vrm": str((ROOT / "data/raw/vipe" / f"{s['id']}.vrm").resolve())}
        for s in vipe_m["samples"][:vipe_limit]
        if (ROOT / "data/raw/vipe" / f"{s['id']}.vrm").exists()
    ]

    # Curated Objaverse-CC heads (44 verified GLBs with clean UV maps)
    occ_root = ROOT / "data/raw/objaverse_cc"
    occ_cm = json.loads((occ_root / "curated_manifest.json").read_text(encoding="utf-8"))["accepted"]
    occ_ex = json.loads((occ_root / "extra_mobian_anthro_passed.json").read_text(encoding="utf-8"))
    occ_val_cats = {"anime_head", "game_stylized_head", "human_real_head", "mobian_cartoon_head"}
    seen_val_cats: Set[str] = set()
    objaverse_cc_items = []
    for item in {x["uid"]: x for x in (occ_cm + occ_ex)}.values():
        cat = str(item["category"])
        glb_p = occ_root / "glbs" / cat / f"{item['uid']}.glb"
        if not glb_p.exists():
            continue
        if cat in occ_val_cats and cat not in seen_val_cats:
            sp = "val"
            seen_val_cats.add(cat)
        else:
            sp = "train"
        lic = "CC0-1.0" if str(item.get("license", "by")).lower() == "cc0" else "CC-BY-4.0"
        objaverse_cc_items.append({
            "id": f"uv_occ_{item['uid'][:8]}",
            "family": f"objaverse_cc_{cat}",
            "license": lic,
            "split": sp,
            "glb": str(glb_p.resolve()),
            "flipped_init": bool(item.get("flipped_init", False)),
        })

    ict_obj = ROOT / "data/raw/ict-facekit/FaceXModel/generic_neutral_mesh.obj"
    cfg = {
        "out_dir": str(raw_cache_dir.resolve()),
        "human_base": str(CHAR_TOPO_RAW / "human-base-meshes-v1.4.1/human_base_meshes_bundle.blend"),
        "blender_studio": [
            ("ellie", str(RIG_GRAPH_RAW / "native-head-sources/ellie-v1/ellie-v1.blend"), "GEO-ellie_head"),
            ("jay", str(RIG_GRAPH_RAW / "native-head-sources/jay-v1/jay-v1.blend"), "GEO-jay_head"),
            ("phil", str(RIG_GRAPH_RAW / "native-head-sources/phil-v1/phil-v1.blend"), "GEO-phil_head"),
            ("rex", str(RIG_GRAPH_RAW / "native-head-sources/rex-v1/rex-v1.blend"), "GEO-rex_head"),
            ("spring", str(RIG_GRAPH_RAW / "native-head-sources/spring-v1/spring.blend"), "GEO-spring_head"),
            ("victoria", str(RIG_GRAPH_RAW / "native-head-sources/victoria-v1/victoria-v1.blend"), "GEO-victoria_body_upper"),
        ],
        "held_out": [
            ("amarillo", str(RIG_GRAPH_RAW / "native-head-sources/amarillo-blender-chan/blender-chan-free.blend"), "heldout_cc0"),
            ("rain", str(RIG_GRAPH_RAW / "native-head-sources/rain-v4/rain-v4.blend"), "heldout_ccby"),
            ("snow", str(CHAR_TOPO_RAW / "snow-v2/snow_v02.blend"), "heldout_ccby"),
        ],
        "objaverse_cc": objaverse_cc_items,
        "ict_obj": str(ict_obj.resolve()) if ict_obj.exists() else None,
        "vipe_candidates": vipe_candidates,
    }
    tmp = Path(tempfile.mkdtemp(prefix="uv_seam_ext_"))
    cfg_p = tmp / "cfg.json"
    cfg_p.write_text(json.dumps(cfg), encoding="utf-8")

    bscript = f"""
import bpy, bmesh, json, math, re
import numpy as np
from pathlib import Path
from collections import Counter

cfg = json.loads(open({str(cfg_p)!r}, "r", encoding="utf-8").read())
out_dir = Path(cfg["out_dir"])
results = []

def _rk(co):
    return (round(float(co.x), 4), round(float(co.y), 4), round(float(co.z), 4))

def _ek(ka, kb):
    return (ka, kb) if ka <= kb else (kb, ka)

def _has_uv_jump(e, uv_lay):
    if uv_lay is None or len(e.link_faces) != 2:
        return False
    f0, f1 = e.link_faces[0], e.link_faces[1]
    v0, v1 = e.verts[0], e.verts[1]
    l0_a = next((l for l in f0.loops if l.vert == v0), None)
    l1_a = next((l for l in f1.loops if l.vert == v0), None)
    l0_b = next((l for l in f0.loops if l.vert == v1), None)
    l1_b = next((l for l in f1.loops if l.vert == v1), None)
    if l0_a and l1_a and (l0_a[uv_lay].uv - l1_a[uv_lay].uv).length > 1e-4:
        return True
    if l0_b and l1_b and (l0_b[uv_lay].uv - l1_b[uv_lay].uv).length > 1e-4:
        return True
    return False

def _keep_largest_component(bm, min_faces=120):
    from collections import deque as _dq
    v_to_f = {{}}
    for f in bm.faces:
        for v in f.verts:
            v_to_f.setdefault(_rk(v.co), []).append(f)
    seen_f = set()
    best_comp = []
    for f0 in bm.faces:
        if f0 in seen_f:
            continue
        comp = []; q = _dq([f0]); seen_f.add(f0)
        while q:
            cf = q.popleft(); comp.append(cf)
            for v in cf.verts:
                for nf in v_to_f.get(_rk(v.co), ()):
                    if nf not in seen_f:
                        seen_f.add(nf); q.append(nf)
        if len(comp) > len(best_comp):
            best_comp = comp
    if len(best_comp) < min_faces:
        return False
    bc_set = set(best_comp)
    drop_f = [f for f in bm.faces if f not in bc_set]
    if drop_f:
        bmesh.ops.delete(bm, geom=drop_f, context="FACES")
    return True

def _extract_skin_and_uv_seams(bm, max_faces=2800):
    uv_lay = bm.loops.layers.uv.active
    seam_coord_pairs = set()
    bnd_pairs = Counter()

    for e in bm.edges:
        kpair = _ek(_rk(e.verts[0].co), _rk(e.verts[1].co))
        if e.seam or _has_uv_jump(e, uv_lay):
            seam_coord_pairs.add(kpair)
        if len(e.link_faces) == 1:
            bnd_pairs[kpair] += 1

    for kpair, cnt in bnd_pairs.items():
        if cnt >= 2:
            seam_coord_pairs.add(kpair)

    if not seam_coord_pairs:
        return None

    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
    bmesh.ops.join_triangles(
        bm, faces=bm.faces[:],
        cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False, cmp_materials=False,
        angle_face_threshold=1.05, angle_shape_threshold=1.05,
    )

    # Mark e.seam BEFORE UNSUBDIV so Blender preserves seam flags and UV loops across decimation
    for e in bm.edges:
        if _ek(_rk(e.verts[0].co), _rk(e.verts[1].co)) in seam_coord_pairs:
            e.seam = True

    if len(bm.faces) > max_faces:
        tme = bpy.data.meshes.new("tmp_dec")
        bm.to_mesh(tme)
        to = bpy.data.objects.new("tmp_dec", tme)
        bpy.context.scene.collection.objects.link(to)
        bpy.context.view_layer.objects.active = to
        mod = to.modifiers.new("Dec", "DECIMATE")
        mod.decimate_type = "UNSUBDIV"
        mod.iterations = 4 if len(bm.faces) > 12000 else 2
        bpy.ops.object.modifier_apply(modifier="Dec")
        bm.clear()
        bm.from_mesh(tme)
        bmesh.ops.join_triangles(
            bm, faces=bm.faces[:],
            cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False, cmp_materials=False,
            angle_face_threshold=1.05, angle_shape_threshold=1.05,
        )
        bpy.data.objects.remove(to, do_unlink=True)
        bpy.data.meshes.remove(tme)

    bm.verts.index_update()
    uv_lay = bm.loops.layers.uv.active
    verts = np.asarray([[float(v.co.x), float(v.co.y), float(v.co.z)] for v in bm.verts], dtype=np.float32)
    faces = []
    for f in bm.faces:
        vs = [int(v.index) for v in f.verts]
        if len(vs) == 3:
            faces.append([vs[0], vs[1], vs[2], -1])
        elif len(vs) == 4:
            faces.append(vs)
        else:
            for ti in range(1, len(vs) - 1):
                faces.append([vs[0], vs[ti], vs[ti + 1], -1])

    seam_edges = []
    for e in bm.edges:
        if e.seam or _has_uv_jump(e, uv_lay):
            a, b = int(e.verts[0].index), int(e.verts[1].index)
            seam_edges.append([min(a, b), max(a, b)])
    if len(seam_edges) < 6 or len(faces) < 100:
        return None
    return verts, np.asarray(faces, dtype=np.int32), np.asarray(seam_edges, dtype=np.int32)

def _save(sid, family, lic, split, res):
    if res is None:
        return
    v, f, se = res
    p = out_dir / f"{{sid}}.npz"
    np.savez_compressed(p, vertices=v, faces=f, seam_edges=se)
    results.append({{"id": sid, "family": family, "license": lic, "split": split, "npz": str(p), "V": int(len(v)), "F": int(len(f)), "S": int(len(se))}})

# 1. Human Base Meshes (7 eye-separated CC0)
bpy.ops.wm.open_mainfile(filepath=cfg["human_base"])
hb_specs = [
    ("uv_hb_anim_real", "GEO-head_animation_realistic", None),
    ("uv_hb_sculpt_real", "GEO-head_sculpting_realistic", None),
    ("uv_hb_stylized", "GEO-head_stylized", None),
    ("uv_hb_female_styl", "GEO-body_female_stylized", 0.14),
    ("uv_hb_male_styl", "GEO-body_male_stylized", 0.14),
    ("uv_hb_female_real", "GEO-body_female_realistic", 0.14),
    ("uv_hb_male_real", "GEO-body_male_realistic", 0.14),
]
for i, (sid, nm, crop) in enumerate(hb_specs):
    if nm not in bpy.data.objects: continue
    o = bpy.data.objects[nm]
    bm = bmesh.new(); bm.from_mesh(o.data)
    bmesh.ops.transform(bm, matrix=o.matrix_world, verts=bm.verts)
    if crop is not None:
        zs = [vv.co.z for vv in bm.verts]; z_cut = max(zs) - crop * (max(zs) - min(zs))
        bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < z_cut], context="FACES")
    sp = "train" if i < 5 else ("val" if i == 5 else "test")
    _save(sid, "human_base", "CC0-1.0", sp, _extract_skin_and_uv_seams(bm))
    bm.free()

# 2. Blender Studio (6 film rigs)
for i, (bid, fpath, head_name) in enumerate(cfg["blender_studio"]):
    bpy.ops.wm.open_mainfile(filepath=fpath)
    o = bpy.data.objects.get(head_name)
    if o is None:
        o = max(
            [obj for obj in bpy.data.objects if obj.type == "MESH" and "head" in obj.name.lower()],
            key=lambda obj: len(obj.data.polygons),
            default=None,
        )
    if o is None:
        continue
    bm = bmesh.new(); bm.from_mesh(o.data)
    bmesh.ops.transform(bm, matrix=o.matrix_world, verts=bm.verts)
    if "victoria" in bid:
        zs = [vv.co.z for vv in bm.verts]; z_cut = max(zs) - 0.36 * (max(zs) - min(zs))
        bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < z_cut], context="FACES")
    sp = "train" if i < 4 else ("val" if i == 4 else "test")
    _save(f"uv_studio_{{bid}}", "blender_studio", "CC-BY-4.0", sp, _extract_skin_and_uv_seams(bm))
    bm.free()

# 3. Held-out Eval (amarillo, rain, snow)
for bid, fpath, lic in cfg["held_out"]:
    bpy.ops.wm.open_mainfile(filepath=fpath)
    bm = None
    if bid == "amarillo" and "Body Top" in bpy.data.objects:
        o = bpy.data.objects["Body Top"]
        bm = bmesh.new(); bm.from_mesh(o.data)
        bmesh.ops.transform(bm, matrix=o.matrix_world, verts=bm.verts)
        bmesh.ops.delete(bm, geom=[ff for ff in bm.faces if min(vv.co.z for vv in ff.verts) < 1.38], context="FACES")
    elif bid == "rain" and "GEO-rain-head" in bpy.data.objects:
        o = bpy.data.objects["GEO-rain-head"]
        bm = bmesh.new(); bm.from_mesh(o.data)
        bmesh.ops.transform(bm, matrix=o.matrix_world, verts=bm.verts)
    elif bid == "snow" and "GEO-snow_head" in bpy.data.objects:
        o = bpy.data.objects["GEO-snow_head"]
        bm = bmesh.new(); bm.from_mesh(o.data)
        bmesh.ops.transform(bm, matrix=o.matrix_world, verts=bm.verts)
    if bm is not None:
        _save(f"uv_heldout_{{bid}}", "held_out_eval", lic, "held_out_eval", _extract_skin_and_uv_seams(bm))
        bm.free()

# 4. VIPE Heroes VRM Skin UV seams (body object -> Head/Neck bone vertices excluding eyes/oral/brows via Z/connected head skin)
NON_SKIN_RE = re.compile(r"(eye|iris|sclera|cornea|highlight|brow|lash|mouth|teeth|tongue|oral|hair|cloth|shirt|dress|shoe|earring|accessory|outline)", re.I)
for vc in cfg["vipe_candidates"]:
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=vc["vrm"])
        body_obj = next((o for o in bpy.data.objects if o.type == "MESH" and "body" in o.name.lower()), None)
        if body_obj is None:
            continue
        # Find head-bone vertex groups (Neck / Head)
        head_vg = {{vg.index for vg in body_obj.vertex_groups if "head" in vg.name.lower() or "neck" in vg.name.lower()}}
        if not head_vg:
            continue
        head_vidx = set()
        for v in body_obj.data.vertices:
            best_g = max(v.groups, key=lambda g: g.weight, default=None)
            if best_g is not None and best_g.group in head_vg and best_g.weight > 0.25:
                head_vidx.add(v.index)
        if len(head_vidx) < 120:
            continue
        bm = bmesh.new(); bm.from_mesh(body_obj.data)
        bm.verts.index_update()
        # Keep faces in head vertex set, drop eye/brow/mouth detached sub-parts by keeping largest vertex-connected Skin island!
        keep_f = [f for f in bm.faces if any(v.index in head_vidx for v in f.verts)]
        keep_set = set(keep_f)
        del_f = [f for f in bm.faces if f not in keep_set]
        if del_f:
            bmesh.ops.delete(bm, geom=del_f, context="FACES")
        bmesh.ops.transform(bm, matrix=body_obj.matrix_world, verts=bm.verts)
        # Keep only the largest connected geometric component (Head Skin, dropping detached eyes/brows/teeth)
        if _keep_largest_component(bm, min_faces=120):
            _save(f"uv_{{vc['id']}}", "vipe", "CC-BY-4.0", vc["split"], _extract_skin_and_uv_seams(bm, max_faces=4500))
        bm.free()
    except Exception as ex:
        print("VIPE UV skip", vc["id"], ex)

# 5. Objaverse-CC Curated Heads (44 verified GLBs)
for occ in cfg["objaverse_cc"]:
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=occ["glb"])
        meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons) > 0]
        if not meshes:
            continue
        skin_meshes = [o for o in meshes if not NON_SKIN_RE.search(o.name)] or meshes
        bm = bmesh.new()
        for mo in skin_meshes:
            if len(mo.data.uv_layers) > 0:
                mo.data.uv_layers[0].name = "UVMap"
            tbm = bmesh.new(); tbm.from_mesh(mo.data)
            bmesh.ops.transform(tbm, matrix=mo.matrix_world, verts=tbm.verts)
            tme = bpy.data.meshes.new("_tmp_join"); tbm.to_mesh(tme); tbm.free()
            bm.from_mesh(tme)
            bpy.data.meshes.remove(tme)
        if occ.get("flipped_init"):
            for vv in bm.verts:
                vv.co.x = -vv.co.x
                vv.co.y = -vv.co.y
        if _keep_largest_component(bm, min_faces=120):
            _save(occ["id"], occ["family"], occ["license"], occ["split"], _extract_skin_and_uv_seams(bm, max_faces=3200))
        bm.free()
    except Exception as ex:
        print("Objaverse_cc UV skip", occ["id"], ex)

# 6. ICT-FaceKit Studio Neutral Head (UNSUBDIV + UV Seam preserve)
if cfg.get("ict_obj"):
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.wm.obj_import(filepath=cfg["ict_obj"])
        meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons) > 0]
        if meshes:
            mo = max(meshes, key=lambda o: len(o.data.polygons))
            bm = bmesh.new(); bm.from_mesh(mo.data)
            bmesh.ops.transform(bm, matrix=mo.matrix_world, verts=bm.verts)
            if _keep_largest_component(bm, min_faces=120):
                _save("uv_ict_neutral", "ict_facekit", "ICT-Research", "train", _extract_skin_and_uv_seams(bm, max_faces=2800))
            bm.free()
    except Exception as ex:
        print("ICT UV skip", ex)

idx_json = out_dir / "blender_uv_skins_v3.json"
idx_json.write_text(json.dumps(results, indent=2), encoding="utf-8")
print(f"Extracted {{len(results)}} Blender UV Skin samples")
"""
    spy = tmp / "ext_uv.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True)
    return json.loads(idx_json.read_text(encoding="utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vipe-limit", type=int, default=120)
    ap.add_argument("--rebuild-cache", action="store_true")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    samples_dir = OUT_DIR / "samples"
    samples_dir.mkdir(exist_ok=True)
    raw_cache_dir = OUT_DIR / "raw_cache"

    manifest: Dict = {"schema": 1, "samples": []}
    by_family: Dict[str, int] = {}
    by_split: Dict[str, int] = {}

    def record(sid: str, family: str, lic: str, split: str, packed: Dict | None) -> None:
        if packed is None:
            return
        out_p = samples_dir / f"{sid}.npz"
        np.savez_compressed(
            out_p,
            vertices=packed["vertices"],
            faces=packed["faces"],
            edges=packed["edges"],
            edge_feats=packed["edge_feats"],
            adj_src=packed["adj_src"],
            adj_dst=packed["adj_dst"],
            edge_seam=packed["edge_seam"],
            edge_face_pairs=packed["edge_face_pairs"],
            is_interior_vert=packed["is_interior_vert"],
            sym_edge_idx=packed["sym_edge_idx"],
            gt_face_island=packed["gt_face_island"],
            sym_rate=np.asarray(packed["sym_rate"], dtype=np.float32),
        )
        manifest["samples"].append({
            "id": sid,
            "family": family,
            "license": lic,
            "split": split,
            "num_verts": int(len(packed["vertices"])),
            "num_faces": int(len(packed["faces"])),
            "num_edges": int(len(packed["edges"])),
            "num_seams": int(packed["edge_seam"].sum()),
            "seam_ratio": round(float(packed["seam_ratio"]), 4),
            "npz": f"data/uv_seam_corpus/samples/{sid}.npz",
        })
        by_family[family] = by_family.get(family, 0) + 1
        by_split[split] = by_split.get(split, 0) + 1

    # 1. Verified 24 Objaverse rigged heads (glTF uv_seam_edges on Skin part == 0)
    rig_m = json.loads((ROOT / "data/raw/objaverse_rigged/curated_rigged_manifest.json").read_text(encoding="utf-8"))
    for item in rig_m["accepted"]:
        d = dict(np.load(item["npz"], allow_pickle=False))
        if "uv_seam_edges" not in d:
            continue
        verts = d["vertices"].astype(np.float32)
        faces = d["faces"]
        fp = d["face_parts"]
        skin_mask = fp == 0
        if not skin_mask.any():
            continue
        sub_f = faces[skin_mask]
        used = np.unique(sub_f[sub_f >= 0])
        rm = {int(ov): i for i, ov in enumerate(used)}
        skin_v = verts[used]
        skin_f = np.full_like(sub_f, -1)
        for ri, row in enumerate(sub_f):
            for ci, x in enumerate(row):
                if x >= 0:
                    skin_f[ri, ci] = rm[int(x)]
        seams = {(rm[int(a)], rm[int(b)]) for a, b in d["uv_seam_edges"] if int(a) in rm and int(b) in rm}
        uid = item["uid"]
        sp = UNSEEN_RIG_SPLITS.get(uid, "train")
        lic = "CC0-1.0" if str(item.get("license", "by")).lower() == "cc0" else "CC-BY-4.0"
        record(f"uv_rig_{uid[:8]}", f"objaverse_{item['category']}", lic, sp, _pack_skin_seam_sample(skin_v, skin_f, seams))

    # 2. MPFB2 CC0 Base
    record("uv_mpfb2_base", "mpfb2", "CC0-1.0", "train", _extract_mpfb2_uv_sample())

    # 3. Blender Studio, HumanBase, VIPE VRMs, Held-Out
    bl_items = extract_blender_uv_skins(raw_cache_dir, vipe_limit=args.vipe_limit, rebuild_cache=args.rebuild_cache)
    for it in bl_items:
        bd = dict(np.load(it["npz"], allow_pickle=False))
        spairs = {(int(a), int(b)) for a, b in bd["seam_edges"]}
        record(it["id"], it["family"], it["license"], it["split"], _pack_skin_seam_sample(bd["vertices"], bd["faces"], spairs))

    manifest["summary"] = {
        "total_samples": len(manifest["samples"]),
        "by_family": by_family,
        "by_split": by_split,
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("UV Seam Corpus Summary:", json.dumps(manifest["summary"], indent=2))


if __name__ == "__main__":
    main()
