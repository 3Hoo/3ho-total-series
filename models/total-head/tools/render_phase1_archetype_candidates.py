"""Render a 5-column Phase 1 Base Archetype Comparison Sheet across top CC0/CC-BY/MIT candidates:
  1. anime_akane (CC0-1.0)
  2. vipe_0010 (CC-BY-4.0 ToxSam VIPE)
  3. asuna_f582ecdb (CC-BY-4.0 Sketchfab anime rig)
  4. ict_globe (MIT ICT-FaceKit)
  5. anime_base_053c7fa3 (CC-BY-4.0 newly curated stylized_game_cc original anime base)

Columns: Front Clay | 3Q Clay | Front Wireframe | Parts Colored | Side/Neck + Specs
Outputs:
  - runs/phase1_archetypes/archetype_candidates_sheet.png
  - runs/phase1_archetypes/candidates_summary.json
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head.contracts import fit_canonical_box  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())

BLENDER_CMP_WORKER = r'''
import bpy, bmesh, json, math, sys
from pathlib import Path
import numpy as np
from mathutils import Vector

jobs = json.loads(open(sys.argv[-1], "r", encoding="utf-8").read())
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 16
sc.render.resolution_x = 256
sc.render.resolution_y = 256
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.6, 1.8), 185.0), ("Fill", (2.0, -2.0, 0.6), 100.0), ("Rim", (0.0, 2.2, 1.6), 110.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.2
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0, 0, 0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 50.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

def set_cam(yaw_deg):
    rad = math.radians(yaw_deg)
    cam_o.location = (3.25 * math.sin(rad), -3.25 * math.cos(rad), 0.05)
    cam_o.rotation_euler = (Vector((0, 0, 0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

clay_mat = bpy.data.materials.new("Clay"); clay_mat.use_nodes = True
clay_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.84, 0.82, 0.80, 1.0)
clay_mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.55

wire_mat = bpy.data.materials.new("Wire"); wire_mat.use_nodes = True
wire_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.04, 0.05, 0.07, 1.0)

part_defs = [
    (0, "Skin", (0.88, 0.77, 0.70, 1.0)),
    (1, "Eye_L", (0.20, 0.54, 0.92, 1.0)),
    (2, "Eye_R", (0.20, 0.54, 0.92, 1.0)),
    (3, "Brow_Lash", (0.12, 0.72, 0.44, 1.0)),
    (4, "Oral", (0.78, 0.25, 0.28, 1.0)),
    (5, "Extra", (0.72, 0.65, 0.22, 1.0)),
]
part_mats = {}
for pid, pname, col in part_defs:
    m = bpy.data.materials.new(pname + "_Mat"); m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = col
    part_mats[pid] = m

results = []
for job in jobs:
    sdir = Path(job["shots_dir"]); sdir.mkdir(parents=True, exist_ok=True)
    pd = np.load(job["norm_npz"], allow_pickle=False)
    verts = pd["vertices"].astype(np.float32)
    faces = pd["faces"]
    fp = pd["face_parts"].astype(np.int32)

    objs = []
    tot_quads = 0
    tot_faces = 0
    for pid, pname, _ in part_defs:
        mask = fp == pid
        if not mask.any():
            continue
        sub_f = faces[mask]
        used_v = np.unique(sub_f[sub_f >= 0])
        rm = {int(ov): i for i, ov in enumerate(used_v)}
        polys = [[rm[int(x)] for x in f if x >= 0] for f in sub_f]
        me = bpy.data.meshes.new(pname)
        me.from_pydata(verts[used_v].tolist(), [], polys)
        if job.get("rejoin_quads", False):
            bm = bmesh.new()
            bm.from_mesh(me)
            bmesh.ops.join_triangles(
                bm, faces=bm.faces[:],
                cmp_seam=False, cmp_sharp=False, cmp_uvs=False,
                cmp_vcols=False, cmp_materials=False,
                angle_face_threshold=1.05, angle_shape_threshold=1.05,
            )
            bm.to_mesh(me)
            bm.free()
        tot_faces += len(me.polygons)
        tot_quads += sum(1 for p in me.polygons if len(p.vertices) == 4)
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        o = bpy.data.objects.new(pname, me); sc.collection.objects.link(o)
        objs.append((pid, o))

    # Shots 0,1,2 in Clay / Wire
    for _, o in objs:
        o.data.materials.clear()
        o.data.materials.append(clay_mat)

    for sname, yaw, wire in [("FrontClay", 0.0, False), ("3QClay", 34.0, False), ("FrontWire", 0.0, True)]:
        set_cam(yaw)
        mods = []
        if wire:
            for _, o in objs:
                o.data.materials.append(wire_mat)
                m = o.modifiers.new("Wire", "WIREFRAME")
                m.thickness = 0.0032
                m.use_replace = False
                m.material_offset = len(o.data.materials) - 1
                mods.append((o, m))
        sc.render.filepath = str(sdir / f"{sname}.png")
        bpy.ops.render.render(write_still=True)
        for o, m in mods:
            o.modifiers.remove(m)
            o.data.materials.pop()

    # Shots 3,4 in Parts Colored (Front + Side68 Neck view)
    for pid, o in objs:
        o.data.materials.clear()
        o.data.materials.append(part_mats.get(pid, part_mats[0]))

    for sname, yaw in [("PartsFront", 0.0), ("NeckSide", 68.0)]:
        set_cam(yaw)
        sc.render.filepath = str(sdir / f"{sname}.png")
        bpy.ops.render.render(write_still=True)

    for _, o in objs:
        me = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.meshes.remove(me)

    results.append({
        "id": job["id"],
        "rendered_faces": tot_faces,
        "rendered_quads": tot_quads,
        "rendered_quad_ratio": round(tot_quads / max(tot_faces, 1), 4),
    })

Path(sys.argv[-2]).write_text(json.dumps(results, indent=2), encoding="utf-8")
'''


def _prepare_candidate_npz(spec: Dict, tmp_dir: Path) -> Dict:
    d = np.load(spec["path"], allow_pickle=False)
    v = d["vertices"].astype(np.float32)
    f = d["faces"] if "faces" in d else d["tris"]
    fp = d["face_parts"].astype(np.int32)

    # Split generic -1 eye faces into 1 (Eye_L, x>0) / 2 (Eye_R, x<=0) cleanly
    if (fp == -1).any():
        neg = fp == -1
        for fi in np.where(neg)[0]:
            vs = [vi for vi in f[fi] if vi >= 0]
            cx = float(v[vs, 0].mean()) if vs else 0.0
            fp[fi] = 1 if cx > 0.0 else 2

    # Ensure canonical +Z up, -Y forward box normalization
    v_canon = fit_canonical_box(v, margin=1.05).to_canonical(v).astype(np.float32)
    norm_p = tmp_dir / f"{spec['id']}_norm.npz"
    np.savez_compressed(norm_p, vertices=v_canon, faces=f, face_parts=fp)

    u, c = np.unique(fp, return_counts=True)
    part_counts = {int(k): int(val) for k, val in zip(u.tolist(), c.tolist())}
    if f.ndim == 2 and f.shape[1] == 4:
        nq = int((f[:, 3] >= 0).sum())
        nf = int(len(f))
    else:
        nq = 0
        nf = int(len(f))

    # Measure neck depth relative to eye-level Z
    skin_v = v_canon[np.unique(f[fp == 0][f[fp == 0] >= 0])] if (fp == 0).any() else v_canon
    eye_mask = (fp == 1) | (fp == 2)
    eye_z = float(v_canon[np.unique(f[eye_mask][f[eye_mask] >= 0]), 2].mean()) if eye_mask.any() else 0.0
    skin_z_min = float(skin_v[:, 2].min())
    skin_z_max = float(skin_v[:, 2].max())
    neck_below_eye = round(float((eye_z - skin_z_min) / max(skin_z_max - skin_z_min, 1e-4)), 2)

    return {
        **spec,
        "norm_npz": str(norm_p),
        "V": int(len(v_canon)),
        "F": nf,
        "raw_quad_ratio": round(nq / max(nf, 1), 4),
        "part_counts": part_counts,
        "neck_frac_below_eye": neck_below_eye,
    }


def main() -> None:
    out_dir = ROOT / "runs/phase1_archetypes"
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="p1_arch_"))

    specs = [
        {
            "id": "anime_akane",
            "title": "1. anime_akane (PC_akane)",
            "license": "CC0-1.0",
            "path": str(ROOT / "data/archetypes/anime_akane.npz"),
            "rejoin_quads": False,
            "shapekeys": "10+ (Blink/Pupil/Smile/Jaw)",
        },
        {
            "id": "vipe_0010",
            "title": "2. vipe_0010 (ToxSam VIPE)",
            "license": "CC-BY-4.0",
            "path": str(ROOT / "data/vipe/raw_extract/vipe_0010.npz"),
            "rejoin_quads": True,
            "shapekeys": "10 deltas (17 VRM keys)",
        },
        {
            "id": "asuna_f582ecdb",
            "title": "3. asuna_f582ecdb (Sketchfab)",
            "license": "CC-BY-4.0",
            "path": str(ROOT / "data/raw/objaverse_rigged/curated/anime_rig__f582ecdb87b1451f8004b31a982aaf0c.npz"),
            "rejoin_quads": False,
            "shapekeys": "0 (Bone-only)",
        },
        {
            "id": "ict_globe",
            "title": "4. ict_globe (ICT-FaceKit)",
            "license": "MIT",
            "path": str(ROOT / "data/archetypes/ict_globe.npz"),
            "rejoin_quads": False,
            "shapekeys": "53 ARKit morphs",
        },
        {
            "id": "anime_base_053c7fa3",
            "title": "5. AnimeBase_053c7fa3 (New CC-BY)",
            "license": "CC-BY-4.0",
            "path": str(ROOT / "data/raw/stylized_game_cc/stage_npz/endfield_anime_modern__053c7fa322414b269c6ffcf96a4bb070.npz"),
            "rejoin_quads": False,
            "shapekeys": "0 (Static base + eyes/brows)",
        },
    ]

    jobs: List[Dict] = []
    for sp in specs:
        if not Path(sp["path"]).exists():
            continue
        info = _prepare_candidate_npz(sp, tmp_dir)
        info["shots_dir"] = str(tmp_dir / f"shots_{sp['id']}")
        jobs.append(info)

    worker_py = tmp_dir / "cmp_worker.py"
    worker_py.write_text(BLENDER_CMP_WORKER, encoding="utf-8")
    cfg_p = tmp_dir / "jobs.json"
    res_p = tmp_dir / "results.json"
    cfg_p.write_text(json.dumps(jobs, indent=2), encoding="utf-8")

    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(worker_py), "--", str(res_p), str(cfg_p)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    bl_res = {r["id"]: r for r in json.loads(res_p.read_text(encoding="utf-8"))}

    cols = [
        ("FrontClay", "Front Clay"),
        ("3QClay", "3Q Clay"),
        ("FrontWire", "Front Wire"),
        ("PartsFront", "Parts (S/E/B/O)"),
        ("NeckSide", "Neck Side + Specs"),
    ]
    row_h = 28 + 256
    sheet = Image.new("RGB", (5 * 256, len(jobs) * row_h), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)

    summary_rows: List[Dict] = []
    for r_idx, job in enumerate(jobs):
        br = bl_res.get(job["id"], {})
        job.update(br)
        pc = job["part_counts"]
        has_e = (1 in pc) and (2 in pc)
        has_b = 3 in pc
        has_o = 4 in pc
        parts_str = f"S={pc.get(0,0)} E={'Y' if has_e else 'N'} B={'Y' if has_b else 'N'} O={'Y' if has_o else 'N'}"
        q_disp = br.get("rendered_quad_ratio", job["raw_quad_ratio"])
        f_disp = br.get("rendered_faces", job["F"])

        y0 = r_idx * row_h
        draw.rectangle([0, y0, 5 * 256, y0 + 27], fill=(28, 32, 38))
        header = (
            f"{job['title']} | Lic={job['license']} | V={job['V']} F={f_disp} Q={q_disp:.2f} | "
            f"{parts_str} | SK: {job['shapekeys']} | NeckFrac={job['neck_frac_below_eye']:.2f}"
        )
        draw.text((8, y0 + 7), header, fill=(235, 240, 245))

        sdir = Path(job["shots_dir"])
        for c_idx, (sname, clabel) in enumerate(cols):
            im = Image.open(sdir / f"{sname}.png").convert("RGB")
            x = c_idx * 256
            y = y0 + 28
            sheet.paste(im, (x, y))
            draw.rectangle([x + 4, y + 4, x + 150, y + 20], fill=(0, 0, 0))
            draw.text((x + 8, y + 6), clabel, fill=(220, 225, 230))
            if sname == "NeckSide":
                spec_lines = [
                    f"Parts: E={'Y' if has_e else 'N'} B={'Y' if has_b else 'N'} O={'Y' if has_o else 'N'}",
                    f"Quad: {q_disp:.1%}",
                    f"SK: {job['shapekeys'][:22]}",
                    f"Neck: {job['neck_frac_below_eye']:.2f}",
                ]
                draw.rectangle([x + 4, y + 184, x + 216, y + 250], fill=(12, 14, 18))
                for li, line in enumerate(spec_lines):
                    draw.text((x + 8, y + 188 + li * 15), line, fill=(195, 235, 205))
        summary_rows.append(job)

    sheet_out = out_dir / "archetype_candidates_sheet.png"
    sheet.save(sheet_out)
    sum_out = out_dir / "candidates_summary.json"
    sum_out.write_text(json.dumps(summary_rows, indent=2), encoding="utf-8")
    print("Saved Phase 1 Archetype Sheet:", sheet_out)
    print("Saved Summary:", sum_out)


if __name__ == "__main__":
    main()
