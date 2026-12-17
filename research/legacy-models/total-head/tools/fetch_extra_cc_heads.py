"""Step 1 CPU/Network helper:
1. Extract Blender Studio sprite-v1.blend (CC-BY-4.0) stylized creature head -> extra_cc/curated/studio_sprite.npz
2. Recover clean ICT-FaceKit (MIT) quad cage with lash LOD + 0-hole bisect(X=0) test -> extra_cc/curated/ict_lod_clean.npz
3. Probe ToxSam/open-source-avatars (NeonGlitch86, grifters-squaddies, toxsam) for strictly CC0/CC_BY VRMs.
"""

from __future__ import annotations

import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import requests
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.ar.symmetry import extract_half_head, mirror_half_to_full  # noqa: E402
from total_head.ar.tokenizer import QuadStripTokenizer  # noqa: E402
from total_head.contracts import fit_canonical_box  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())
SPRITE_BLEND = (Path(__file__).resolve().parents[3] / "research/character-topo/data/raw/sprite-v1.blend")
ICT_NPZ = ROOT / "data/ict/ict_basis.npz"
OUT_ROOT = ROOT / "data/raw/extra_cc"
CURATED_DIR = OUT_ROOT / "curated"


def _render_wireframe_pair(
    verts: np.ndarray,
    faces: np.ndarray,
    face_parts: np.ndarray,
    title: str,
    width: int = 560,
    height: int = 280,
) -> Image.Image:
    """Render front (-Y) and 3/4 view with dark quad wireframe + part colors."""
    img = Image.new("RGB", (width, height), (242, 244, 248))
    draw = ImageDraw.Draw(img)
    part_colors = {
        0: (218, 198, 182),
        1: (108, 155, 224),
        2: (108, 155, 224),
        3: (88, 72, 68),
        4: (212, 118, 128),
    }

    half_w = width // 2
    for panel_idx, yaw_deg in enumerate((0.0, 34.0)):
        yaw = np.deg2rad(yaw_deg)
        pitch = np.deg2rad(-8.0 if panel_idx == 1 else 0.0)
        cy, sy = np.cos(yaw), np.sin(yaw)
        cp, sp = np.cos(pitch), np.sin(pitch)
        x0, y0, z0 = verts[:, 0], verts[:, 1], verts[:, 2]
        xr = x0 * cy - y0 * sy
        yr = x0 * sy + y0 * cy
        zr = z0 * cp - yr * sp
        depth = yr * cp + z0 * sp

        scale = min(half_w, height) * 0.40
        ox = panel_idx * half_w + half_w * 0.5
        oy = height * 0.54
        px = ox + xr * scale
        py = oy - zr * scale

        order = []
        for fi, f in enumerate(faces):
            vs = [int(x) for x in f if x >= 0]
            if len(vs) < 3:
                continue
            d = float(depth[vs].mean())
            order.append((-d, fi, vs))
        order.sort(key=lambda t: t[0])

        for _, fi, vs in order:
            pts = [(float(px[v]), float(py[v])) for v in vs]
            col = part_colors.get(int(face_parts[fi]), (200, 200, 200))
            draw.polygon(pts, fill=col, outline=(36, 40, 48))

    draw.text((8, 6), title, fill=(18, 22, 28))
    return img


def extract_sprite_head() -> Dict:
    CURATED_DIR.mkdir(parents=True, exist_ok=True)
    out_npz = CURATED_DIR / "studio_sprite.npz"
    tmp_dir = Path(tempfile.mkdtemp(prefix="sprite_ext_"))
    bscript = f"""
import bpy, bmesh
import numpy as np

bpy.ops.wm.open_mainfile(filepath={str(SPRITE_BLEND)!r})

targets = [
    ("GEO-sprite_body_head", 0, 0),
    ("GEO-sprite_eye.L", 1, 2),
    ("GEO-sprite_eye.R", 2, 2),
    ("GEO-sprite_eyebrows", 3, 0),
]

def _rejoin(me):
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.join_triangles(
        bm, faces=bm.faces[:],
        cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False, cmp_materials=False,
        angle_face_threshold=1.05, angle_shape_threshold=1.05,
    )
    bm.to_mesh(me)
    bm.free()

comb_v, comb_f, comb_p = [], [], []
for name, pid, unsub_iters in targets:
    if name not in bpy.data.objects:
        continue
    src = bpy.data.objects[name]
    mw = src.matrix_world
    me = bpy.data.meshes.new("tmp_sp")
    me.from_pydata([list(mw @ v.co) for v in src.data.vertices], [], [list(p.vertices) for p in src.data.polygons])
    o = bpy.data.objects.new("tmp_sp_o", me)
    bpy.context.scene.collection.objects.link(o)
    if unsub_iters > 0 and len(me.polygons) > 300:
        bpy.context.view_layer.objects.active = o
        mod = o.modifiers.new("Dec", "DECIMATE")
        mod.decimate_type = "UNSUBDIV"
        mod.iterations = unsub_iters
        bpy.ops.object.modifier_apply(modifier="Dec")
        _rejoin(me)
    base_off = len(comb_v)
    for v in me.vertices:
        comb_v.append([v.co.x, v.co.y, v.co.z])
    for p in me.polygons:
        vs = [base_off + int(vi) for vi in p.vertices]
        if len(vs) == 3:
            comb_f.append([vs[0], vs[1], vs[2], -1]); comb_p.append(pid)
        elif len(vs) == 4:
            comb_f.append(vs); comb_p.append(pid)
        else:
            for ti in range(1, len(vs) - 1):
                comb_f.append([vs[0], vs[ti], vs[ti + 1], -1]); comb_p.append(pid)
    bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.meshes.remove(me)

np.savez_compressed(
    {str(out_npz)!r},
    vertices=np.asarray(comb_v, dtype=np.float32),
    faces=np.asarray(comb_f, dtype=np.int32),
    face_parts=np.asarray(comb_p, dtype=np.uint8),
)
"""
    spy = tmp_dir / "ext_sprite.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)],
        check=True,
    )
    raw = dict(np.load(out_npz, allow_pickle=False))
    verts = raw["vertices"].astype(np.float32)
    box = fit_canonical_box(verts, margin=1.05)
    verts = box.to_canonical(verts)
    faces = raw["faces"].astype(np.int32)
    fparts = raw["face_parts"].astype(np.uint8)
    quad_ratio = float((faces[:, 3] >= 0).sum()) / max(len(faces), 1)

    hv, hf, hp = extract_half_head(verts, faces, fparts, seam_tol=0.004)
    tok = QuadStripTokenizer(resolution=128, half_mode=True)
    toks = tok.encode(hv, hf, hp)

    np.savez_compressed(
        out_npz,
        vertices=verts,
        faces=faces,
        face_parts=fparts,
        category=np.asarray("mobian_cartoon_head"),
        license=np.asarray("CC-BY-4.0"),
        source=np.asarray("blender_studio_sprite"),
    )
    return {
        "id": "studio_sprite",
        "license": "CC-BY-4.0",
        "category": "mobian_cartoon_head",
        "full_V": int(len(verts)),
        "full_F": int(len(faces)),
        "quad_ratio": round(quad_ratio, 4),
        "half_F": int(len(hf)),
        "tok_len": int(len(toks)),
        "npz": str(out_npz),
    }


def recover_ict_clean_cage() -> Dict:
    """Build a 0-hole bisect(X=0) clean UNSUBDIV ICT-FaceKit cage with seq_len <= 4500."""
    CURATED_DIR.mkdir(parents=True, exist_ok=True)
    out_npz = CURATED_DIR / "ict_lod_clean.npz"
    ict = dict(np.load(ICT_NPZ, allow_pickle=False))
    tmp_dir = Path(tempfile.mkdtemp(prefix="ict_clean_"))

    # Save raw neutral subset so Blender opens quickly
    raw_tmp = tmp_dir / "ict_neut.npz"
    np.savez(
        raw_tmp,
        neutral=ict["neutral"].astype(np.float32),
        faces=ict["faces"].astype(np.int32),
        face_parts=ict["face_parts"].astype(np.uint8),
    )

    bscript = f"""
import bpy, bmesh
import numpy as np

d = np.load({str(raw_tmp)!r}, allow_pickle=False)
neut = d["neutral"]
faces = d["faces"]
fparts = d["face_parts"]

def _rejoin(me):
    bm = bmesh.new(); bm.from_mesh(me)
    bmesh.ops.join_triangles(
        bm, faces=bm.faces[:],
        cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False, cmp_materials=False,
        angle_face_threshold=1.05, angle_shape_threshold=1.05,
    )
    bm.to_mesh(me); bm.free()

# Crop lower neck slightly on ICT skin and use clean 2-iteration UNSUBDIV (power-of-2 grid decimation preserves quads!)
comb_v, comb_f, comb_p, comb_orig = [], [], [], []
specs = [(0, 2), (1, 2), (2, 2), (3, 4)]
for pid, iters in specs:
    pm = fparts == pid
    if not pm.any():
        continue
    sub_f = faces[pm]
    used = np.unique(sub_f[sub_f >= 0])
    rm = {{int(ov): i for i, ov in enumerate(used)}}
    polys = [[rm[int(x)] for x in row if x >= 0] for row in sub_f]
    me = bpy.data.meshes.new(f"ict_{{pid}}")
    me.from_pydata(neut[used].tolist(), [], polys)
    o = bpy.data.objects.new(f"ict_{{pid}}", me)
    bpy.context.scene.collection.objects.link(o)

    if pid == 0:
        # Remove lower neck/shoulder skirt to keep pure head+upper-neck (~3800 -> ~1000 faces @ UNSUBDIV 2)
        bm = bmesh.new(); bm.from_mesh(me)
        # In ict_basis.npz verts are in ICT space (+Y up) or Blender (+Z up)? Check max span axis
        zs = [v.co.z for v in bm.verts]; ys = [v.co.y for v in bm.verts]
        if (max(zs) - min(zs)) >= (max(ys) - min(ys)):
            z_lo, z_hi = min(zs), max(zs)
            z_cut = z_lo + 0.18 * (z_hi - z_lo)
            del_f = [f for f in bm.faces if min(v.co.z for v in f.verts) < z_cut]
        else:
            y_lo, y_hi = min(ys), max(ys)
            y_cut = y_lo + 0.18 * (y_hi - y_lo)
            del_f = [f for f in bm.faces if min(v.co.y for v in f.verts) < y_cut]
        if del_f:
            bmesh.ops.delete(bm, geom=del_f, context="FACES")
        bm.to_mesh(me); bm.free()

    if pid == 3:
        bpy.context.view_layer.objects.active = o
        mod = o.modifiers.new("Dec", "DECIMATE")
        mod.decimate_type = "UNSUBDIV"
        mod.iterations = 4
        bpy.ops.object.modifier_apply(modifier="Dec")
        _rejoin(me)
        if len(me.polygons) > 360:
            mod2 = o.modifiers.new("Dec2", "DECIMATE")
            mod2.decimate_type = "UNSUBDIV"
            mod2.iterations = 2
            bpy.ops.object.modifier_apply(modifier="Dec2")
            _rejoin(me)
    else:
        bpy.context.view_layer.objects.active = o
        mod = o.modifiers.new("Dec", "DECIMATE")
        mod.decimate_type = "UNSUBDIV"
        mod.iterations = iters
        bpy.ops.object.modifier_apply(modifier="Dec")
        _rejoin(me)
        if pid == 0 and len(me.polygons) > 1800:
            mod2 = o.modifiers.new("Dec2", "DECIMATE")
            mod2.decimate_type = "UNSUBDIV"
            mod2.iterations = 2
            bpy.ops.object.modifier_apply(modifier="Dec2")
            _rejoin(me)

    # For skin (pid == 0), cleanly bisect at X=0 and symmetrize so UNSUBDIV diagonal cuts across X=0 produce 0 holes!
    if pid == 0:
        bm = bmesh.new(); bm.from_mesh(me)
        # Snap near-X=0 vertices before bisecting to keep clean centerline
        for v in bm.verts:
            if abs(v.co.x) < 0.008:
                v.co.x = 0.0
        bmesh.ops.bisect_plane(
            bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:],
            plane_co=(0.0, 0.0, 0.0), plane_no=(1.0, 0.0, 0.0),
            clear_inner=True, clear_outer=False, dist=1e-4,
        )
        # Re-join any split quads near seam
        bmesh.ops.join_triangles(
            bm, faces=bm.faces[:],
            cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False, cmp_materials=False,
            angle_face_threshold=1.05, angle_shape_threshold=1.05,
        )
        # Mirror back into clean watertight full mesh via bmesh
        ret = bmesh.ops.duplicate(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:])
        for g in ret["geom"]:
            if isinstance(g, bmesh.types.BMVert):
                g.co.x = -g.co.x
        bmesh.ops.reverse_faces(bm, faces=[g for g in ret["geom"] if isinstance(g, bmesh.types.BMFace)])
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-4)
        bm.normal_update()
        bm.to_mesh(me); bm.free()

    sub_pts = np.asarray([list(vv.co) for vv in me.vertices], dtype=np.float32)
    orig_pts = neut[used]
    dmat = np.linalg.norm(sub_pts[:, None, :] - orig_pts[None, :, :], axis=-1)
    nn_idx = used[dmat.argmin(axis=1)]

    base_off = len(comb_v)
    comb_v.extend(sub_pts.tolist())
    comb_orig.extend(nn_idx.tolist())
    for p in me.polygons:
        vs = [base_off + int(vi) for vi in p.vertices]
        if len(vs) == 3:
            comb_f.append([vs[0], vs[1], vs[2], -1]); comb_p.append(pid)
        elif len(vs) == 4:
            comb_f.append(vs); comb_p.append(pid)
        else:
            for ti in range(1, len(vs) - 1):
                comb_f.append([vs[0], vs[ti], vs[ti + 1], -1]); comb_p.append(pid)
    bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.meshes.remove(me)

np.savez_compressed(
    {str(out_npz)!r},
    vertices=np.asarray(comb_v, dtype=np.float32),
    faces=np.asarray(comb_f, dtype=np.int32),
    face_parts=np.asarray(comb_p, dtype=np.uint8),
    orig_idx=np.asarray(comb_orig, dtype=np.int32),
)
"""
    spy = tmp_dir / "ict_clean.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)],
        check=True,
    )
    raw = dict(np.load(out_npz, allow_pickle=False))
    verts = raw["vertices"].astype(np.float32)
    box = fit_canonical_box(verts, margin=1.05)
    verts = box.to_canonical(verts)
    faces = raw["faces"].astype(np.int32)
    fparts = raw["face_parts"].astype(np.uint8)
    quad_ratio = float((faces[:, 3] >= 0).sum()) / max(len(faces), 1)

    hv, hf, hp = extract_half_head(verts, faces, fparts, seam_tol=0.004)
    mv, mf, mp = mirror_half_to_full(hv, hf, hp, seam_tol=0.004)
    tok = QuadStripTokenizer(resolution=128, half_mode=True)
    toks = tok.encode(hv, hf, hp)

    # Count boundary edges on skin (non-neck boundary near X=0 indicates hole!)
    skin_f = mf[mp == 0]
    edge_cnt: Dict[tuple, int] = {}
    for row in skin_f:
        vs = [int(x) for x in row if x >= 0]
        for i in range(len(vs)):
            a, b = vs[i], vs[(i + 1) % len(vs)]
            e = (a, b) if a < b else (b, a)
            edge_cnt[e] = edge_cnt.get(e, 0) + 1
    seam_open = 0
    for (a, b), c in edge_cnt.items():
        if c == 1 and abs(mv[a, 0]) < 0.02 and abs(mv[b, 0]) < 0.02:
            seam_open += 1

    np.savez_compressed(
        out_npz,
        vertices=verts,
        faces=faces,
        face_parts=fparts,
        orig_idx=raw["orig_idx"],
        category=np.asarray("human_real_head"),
        license=np.asarray("MIT"),
        source=np.asarray("ict_facekit"),
    )
    return {
        "id": "ict_lod_clean",
        "license": "MIT",
        "category": "human_real_head",
        "full_V": int(len(verts)),
        "full_F": int(len(faces)),
        "quad_ratio": round(quad_ratio, 4),
        "half_F": int(len(hf)),
        "tok_len": int(len(toks)),
        "seam_open_edges": seam_open,
        "parts": {int(p): int((fparts == p).sum()) for p in np.unique(fparts)},
        "npz": str(out_npz),
    }


def _parse_glb_vrm_license(glb_bytes: bytes) -> Dict:
    if len(glb_bytes) < 20 or glb_bytes[:4] != b"glTF":
        return {"error": "not_glb"}
    idx = 12
    chunk_len, chunk_type = struct.unpack_from("<II", glb_bytes, idx)
    if chunk_type != 0x4E4F534A:
        return {"error": "no_json_chunk"}
    gltf = json.loads(glb_bytes[idx + 8 : idx + 8 + chunk_len].decode("utf-8"))
    ext = gltf.get("extensions", {})
    if "VRM" in ext:
        meta = ext["VRM"].get("meta", {})
        return {
            "spec": "VRM0",
            "licenseName": meta.get("licenseName"),
            "otherLicenseUrl": meta.get("otherLicenseUrl"),
            "commercialUssageName": meta.get("commercialUssageName"),
            "title": meta.get("title"),
            "author": meta.get("author"),
        }
    if "VRMC_vrm" in ext:
        meta = ext["VRMC_vrm"].get("meta", {})
        return {
            "spec": "VRM1",
            "licenseName": meta.get("licenseUrl") or meta.get("creditNotation"),
            "commercialUsage": meta.get("commercialUsage"),
            "title": meta.get("name"),
            "authors": meta.get("authors"),
        }
    return {"error": "no_vrm_ext", "extensions": list(ext.keys())}


def _probe_single_vrm(item: Dict) -> Dict:
    vrm_url = (
        item.get("model_file_url")
        or item.get("vrm_url")
        or item.get("vrmUrl")
        or item.get("model_url")
    )
    if not vrm_url:
        return {"status": "no_url"}
    try:
        with requests.get(vrm_url, headers={"Range": "bytes=0-262143"}, stream=True, timeout=8) as vr:
            if not vr.ok:
                return {"status": f"http_{vr.status_code}"}
            buf = bytearray()
            for ch in vr.iter_content(chunk_size=32768):
                buf.extend(ch)
                if len(buf) >= 262144:
                    break
            raw = bytes(buf)
        if len(raw) < 20 or raw[:4] != b"glTF":
            return {"status": "not_glb"}
        chunk_len, chunk_type = struct.unpack_from("<II", raw, 12)
        if chunk_type != 0x4E4F534A or len(raw) < 20 + chunk_len:
            return {"status": "partial_or_no_json"}
        gltf = json.loads(raw[20 : 20 + chunk_len].decode("utf-8"))
        ext = gltf.get("extensions", {})
        if "VRM" in ext:
            meta = ext["VRM"].get("meta", {})
            info = {
                "spec": "VRM0",
                "licenseName": meta.get("licenseName"),
                "otherLicenseUrl": meta.get("otherLicenseUrl"),
                "commercialUssageName": meta.get("commercialUssageName"),
                "title": meta.get("title"),
                "author": meta.get("author"),
            }
        elif "VRMC_vrm" in ext:
            meta = ext["VRMC_vrm"].get("meta", {})
            info = {
                "spec": "VRM1",
                "licenseName": meta.get("licenseUrl") or meta.get("creditNotation"),
                "commercialUsage": meta.get("commercialUsage"),
                "title": meta.get("name"),
                "authors": meta.get("authors"),
            }
        else:
            return {"status": "no_vrm_ext"}
        lic = str(info.get("licenseName") or "unknown")
        comm = str(info.get("commercialUssageName") or info.get("commercialUsage") or "")
        other_url = str(info.get("otherLicenseUrl") or "").lower()
        is_cc0_or_ccby = (
            lic in ("CC0", "CC_BY")
            or ("creativecommons.org/publicdomain/zero" in other_url)
            or ("creativecommons.org/licenses/by/4.0" in other_url)
            or ("creativecommons.org/licenses/by/3.0" in other_url)
        )
        return {
            "status": "ok",
            "license": lic,
            "accepted": bool(is_cc0_or_ccby and comm.lower() != "disallow"),
            "sample": {"name": item.get("name"), "vrm_url": vrm_url, "meta": info},
        }
    except Exception as exc:
        return {"status": f"err:{type(exc).__name__}"}


def probe_open_source_avatars() -> Dict[str, Dict]:
    from concurrent.futures import ThreadPoolExecutor

    collections = ["NeonGlitch86.json", "grifters-squaddies.json", "toxsam.json"]
    report: Dict[str, Dict] = {}
    for cname in collections:
        url = f"https://raw.githubusercontent.com/ToxSam/open-source-avatars/main/data/avatars/{cname}"
        r = requests.get(url, timeout=15)
        if not r.ok:
            report[cname] = {"status": r.status_code}
            continue
        items = r.json()
        if isinstance(items, dict):
            items = items.get("data", list(items.values()))
        licenses: Dict[str, int] = {}
        commercial_cc_urls: List[Dict] = []
        probed = 0
        with ThreadPoolExecutor(max_workers=8) as ex:
            for res in ex.map(_probe_single_vrm, items[:15]):
                st = res["status"]
                if st == "ok":
                    probed += 1
                    lic = res["license"]
                    licenses[lic] = licenses.get(lic, 0) + 1
                    if res["accepted"]:
                        commercial_cc_urls.append(res["sample"])
                else:
                    licenses[st] = licenses.get(st, 0) + 1
        report[cname] = {
            "total_entries": len(items),
            "probed": probed,
            "licenses": licenses,
            "accepted_cc0_ccby_count": len(commercial_cc_urls),
            "accepted_samples": commercial_cc_urls[:5],
        }
    return report


def main() -> None:
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    sprite_res = extract_sprite_head()
    print("[sprite]", json.dumps(sprite_res))
    ict_res = recover_ict_clean_cage()
    print("[ict_clean]", json.dumps(ict_res))
    osa_res = probe_open_source_avatars()
    print("[open_source_avatars]", json.dumps(osa_res, indent=2))

    # Render combined quick-win sanity sheet
    panels = []
    for res in (sprite_res, ict_res):
        d = np.load(res["npz"], allow_pickle=False)
        title = f"{res['id']} | {res['license']} | F={res['full_F']} Q={res['quad_ratio']:.2f} tok={res['tok_len']}"
        panels.append(_render_wireframe_pair(d["vertices"], d["faces"], d["face_parts"], title))
    sheet = Image.new("RGB", (1120, 280), (242, 244, 248))
    sheet.paste(panels[0], (0, 0))
    sheet.paste(panels[1], (560, 0))
    sheet_path = OUT_ROOT / "quick_wins_sheet.png"
    sheet.save(sheet_path)
    (OUT_ROOT / "quick_wins_summary.json").write_text(
        json.dumps({"sprite": sprite_res, "ict_clean": ict_res, "open_source_avatars": osa_res}, indent=2),
        encoding="utf-8",
    )
    print(f"Saved quick wins sheet -> {sheet_path}")


if __name__ == "__main__":
    main()
