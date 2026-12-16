"""Audit TotalHead-AR v2 on held-out solid highpoly cases, unseen rigged/VIPE topologies, and dual-sym / LOD sweeps."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import torch
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.ar.infer_ar import run_ar_inference  # noqa: E402
from total_head.ar.stage1_bridge import sample_canonical_point_cloud  # noqa: E402

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())


def compute_bidirectional_chamfer(pred_v: np.ndarray, pred_f: np.ndarray, gt_pts: np.ndarray) -> float:
    if len(pred_v) == 0 or len(pred_f) == 0:
        return 999.0
    p_surf = sample_canonical_point_cloud(pred_v, pred_f, n_pts=2048, seed=0)[:, :3]
    g_pts = gt_pts[:2048, :3].astype(np.float32)
    with torch.no_grad():
        dm = torch.cdist(torch.from_numpy(p_surf), torch.from_numpy(g_pts))
        ch = float(dm.min(dim=1).values.mean().item() + dm.min(dim=0).values.mean().item())
    return ch


def render_ar_audit_cases(cases: List[Dict], out_png: Path) -> None:
    """Use Blender 5.2 to export .blend/.glb, measure bmesh manifoldness, and stitch contact sheet."""
    tmp = Path(tempfile.mkdtemp(prefix="ar_audit_v2_"))
    jobs = []
    for c in cases:
        jobs.append(
            {
                "id": c["id"],
                "pred_npz": str(Path(c["pred_npz"]).resolve()),
                "input_npz": str(Path(c["input_npz"]).resolve()),
                "out_blend": str((out_png.parent / f"{c['id']}.blend").resolve()),
                "out_glb": str((out_png.parent / f"{c['id']}.glb").resolve()),
                "stats_json": str((out_png.parent / f"{c['id']}_stats.json").resolve()),
                "shots_dir": str((tmp / c["id"]).resolve()),
            }
        )
    cfg_p = tmp / "audit_jobs.json"
    cfg_p.write_text(json.dumps(jobs), encoding="utf-8")

    bscript = f"""
import sys
sys.path.insert(0, {str(ROOT)!r})
import bpy, bmesh, json, math, importlib.util
from pathlib import Path
import numpy as np
from mathutils import Vector

_spec = importlib.util.spec_from_file_location("_sym", str(Path({str(ROOT / "total_head/ar/symmetry.py")!r})))
_sym = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_sym)

jobs = json.loads(open({str(cfg_p)!r}, "r", encoding="utf-8").read())
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 12
sc.render.resolution_x = 256
sc.render.resolution_y = 256
sc.render.image_settings.file_format = "PNG"

w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 165.0), ("Fill", (2.0, -2.0, 0.5), 85.0), ("Rim", (0.0, 2.2, 1.6), 90.0)]:
    ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
    lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
    lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
cam_d = bpy.data.cameras.new("Cam"); cam_d.lens = 55.0
cam_o = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o

def set_cam(yaw_deg):
    rad = math.radians(yaw_deg)
    cam_o.location = (3.0 * math.sin(rad), -3.0 * math.cos(rad), 0.05)
    cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

part_defs = [
    (0, "Skin", (0.88, 0.75, 0.68, 1.0)),
    (1, "Eye_L", (0.22, 0.48, 0.84, 1.0)),
    (2, "Eye_R", (0.22, 0.48, 0.84, 1.0)),
    (3, "Brow_Lash", (0.07, 0.05, 0.05, 1.0)),
    (4, "Oral", (0.56, 0.22, 0.22, 1.0)),
]
wire_mat = bpy.data.materials.new("Wire_Mat"); wire_mat.use_nodes = True
wire_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.04, 0.05, 0.08, 1.0)
hp_mat = bpy.data.materials.new("HP_Mat"); hp_mat.use_nodes = True
hp_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.68, 0.72, 0.78, 1.0)

for job in jobs:
    sdir = Path(job["shots_dir"]); sdir.mkdir(parents=True, exist_ok=True)
    inp_d = np.load(job["input_npz"])
    if "hp_verts" in inp_d and "hp_faces" in inp_d:
        hv, hf = inp_d["hp_verts"].astype(np.float32), inp_d["hp_faces"]
    elif "vertices" in inp_d and "faces" in inp_d:
        hv, hf = inp_d["vertices"].astype(np.float32), inp_d["faces"]
    else:
        hv, hf, _ = _sym.mirror_half_to_full(inp_d["half_verts"], inp_d["half_faces"], inp_d["half_parts"])
    hp_me = bpy.data.meshes.new("HP_In")
    hp_me.from_pydata(hv.tolist(), [], [[int(x) for x in f if x >= 0] for f in hf])
    hp_me.polygons.foreach_set("use_smooth", [True] * len(hp_me.polygons))
    hp_me.materials.append(hp_mat)
    hp_o = bpy.data.objects.new("HP_In", hp_me); sc.collection.objects.link(hp_o)
    set_cam(20.0)
    sc.render.filepath = str(sdir / "InputHP.png")
    bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(hp_o, do_unlink=True); bpy.data.meshes.remove(hp_me)

    pd = np.load(job["pred_npz"])
    verts = pd["vertices"].astype(np.float32)
    faces = pd["faces"]
    fp = pd["face_parts"]
    objs = []
    stats = {{"total_quads": 0, "total_tris": 0, "non_manifold_edges": 0, "parts": {{}}}}
    for pid, pname, col in part_defs:
        mask = fp == pid
        if not mask.any(): continue
        sub_f = faces[mask]
        used_v = np.unique(sub_f[sub_f >= 0])
        rm = {{int(ov): i for i, ov in enumerate(used_v)}}
        polys = [[rm[int(x)] for x in f if x >= 0] for f in sub_f]
        me = bpy.data.meshes.new(pname)
        me.from_pydata(verts[used_v].tolist(), [], polys)
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        m = bpy.data.materials.new(pname + "_Mat"); m.use_nodes = True
        m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = col
        me.materials.append(m)
        bm = bmesh.new(); bm.from_mesh(me)
        nm_e = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
        qc = sum(1 for f in bm.faces if len(f.verts) == 4)
        tc = sum(1 for f in bm.faces if len(f.verts) == 3)
        bm.free()
        stats["parts"][pname] = {{"verts": len(used_v), "quads": qc, "tris": tc, "non_manifold_edges": nm_e}}
        stats["total_quads"] += qc; stats["total_tris"] += tc; stats["non_manifold_edges"] += nm_e
        o = bpy.data.objects.new(pname, me); sc.collection.objects.link(o); objs.append(o)

    Path(job["stats_json"]).write_text(json.dumps(stats, indent=2), encoding="utf-8")
    bpy.ops.wm.save_as_mainfile(filepath=job["out_blend"])
    if objs:
        bpy.ops.export_scene.gltf(filepath=job["out_glb"], export_format="GLB", export_apply=False)

    for sname, yaw, wire in [("Front", 0.0, False), ("3Q", 32.0, False), ("Profile", 75.0, False), ("WireFront", 0.0, True), ("Wire3Q", 32.0, True)]:
        set_cam(yaw)
        mods = []
        if wire:
            for o in objs:
                o.data.materials.append(wire_mat)
                m = o.modifiers.new("Wire", "WIREFRAME"); m.thickness = 0.0028; m.use_replace = False; m.material_offset = len(o.data.materials) - 1
                mods.append((o, m))
        sc.render.filepath = str(sdir / f"{{sname}}.png")
        bpy.ops.render.render(write_still=True)
        for o, m in mods:
            o.modifiers.remove(m)
            o.data.materials.pop()

    for o in objs:
        me = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.meshes.remove(me)
"""
    spy = tmp / "ar_render.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run([str(BLENDER_EXE), "--factory-startup", "-b", "--python", str(spy)], check=True)

    cols = ["InputHP", "Front", "3Q", "Profile", "WireFront", "Wire3Q"]
    sz = 256
    sheet = Image.new("RGB", (len(cols) * sz, len(jobs) * sz), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    for r, job in enumerate(jobs):
        sdir = Path(job["shots_dir"])
        for c, col in enumerate(cols):
            im = Image.open(sdir / f"{col}.png").convert("RGB")
            sheet.paste(im, (c * sz, r * sz))
            draw.rectangle([c * sz + 4, r * sz + 4, c * sz + 220, r * sz + 22], fill=(0, 0, 0))
            lbl = f"{job['id']} | {col}" if c == 0 else col
            draw.text((c * sz + 8, r * sz + 6), lbl[:34], fill=(240, 240, 240))
    sheet.save(out_png)


def _resolve_sample_npz(data_root: Path, s: Dict) -> Path:
    p = data_root / "samples" / f"{s['id']}.npz"
    if p.exists():
        return p
    rel = Path(s["npz"].replace("\\", "/"))
    if rel.parts[:2] in (("data", "ar_corpus"), ("data", "ar_corpus_v2")):
        return data_root.joinpath(*rel.parts[2:])
    return ROOT / rel


def _select_cases(manifest: Dict, suite: str) -> List[Dict]:
    samples = manifest["samples"]
    by_id = {s["id"]: s for s in samples}
    if suite == "quick":
        chosen = []
        if "heldout_amarillo" in by_id:
            chosen.append(by_id["heldout_amarillo"])
        for s in samples:
            if s["split"] in ("val", "test") and s["family"].startswith("objaverse_") and s["sym_mode"] == "half":
                chosen.append(s)
                break
        return chosen

    # Full suite: 3 held-out + 3 unseen rigged topologies + 1 unseen vipe test + 1 mpfb2 test
    chosen = [s for s in samples if s["split"] == "held_out_eval"]
    unseen_rigs = [
        "rig_anime_rig_bf4635e8_h00",
        "rig_mobian_rig_832512f4_h00",
        "rig_furry_rig_2d0973f9_h00",
    ]
    for rid in unseen_rigs:
        if rid in by_id:
            chosen.append(by_id[rid])
    for fam in ("vipe", "mpfb2"):
        cands = [s for s in samples if s["family"] == fam and s["split"] == "test" and s.get("sym_mode", "half") == "half"]
        if cands:
            chosen.append(cands[0])
    return chosen


def _eval_one(
    case_id: str,
    inp_npz: Path,
    pred_npz: Path,
    ckpt: Path,
    temp: float,
    sym: str,
    target_quads: Optional[int],
    skip_existing: bool,
) -> Dict:
    if skip_existing and pred_npz.exists():
        pd = np.load(pred_npz, allow_pickle=False)
        toks = pd["tokens"]
        faces = pd["faces"]
        info = {
            "sym_mode": str(pd["sym_mode"]) if "sym_mode" in pd else sym,
            "target_quads": int(pd["target_quads"]) if "target_quads" in pd else target_quads,
            "seq_len": int(len(toks)),
            "eos_terminated": bool(len(toks) > 0 and int(toks[-1]) == 2),
            "full_verts": int(len(pd["vertices"])),
            "full_faces": int(len(faces)),
            "full_quads": int((faces[:, 3] >= 0).sum()) if len(faces) else 0,
            "reused_cached": True,
        }
    else:
        info = run_ar_inference(
            ckpt,
            inp_npz,
            pred_npz,
            temperature=temp,
            top_p=0.90,
            top_k=50,
            max_snap=0.010,
            sym_mode=sym,
            target_quads=target_quads,
        )
        pd = np.load(pred_npz, allow_pickle=False)
    ip = np.load(inp_npz, allow_pickle=False)
    gt_pts = ip["hp_pts_nrms"] if "hp_pts_nrms" in ip else ip["pts_nrms"]
    ch = compute_bidirectional_chamfer(pd["vertices"], pd["faces"], gt_pts)
    info["chamfer_l1"] = round(ch, 5)
    info["quad_ratio"] = round(info["full_quads"] / max(info["full_faces"], 1), 4)
    return info


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", type=Path, required=True)
    ap.add_argument("--data-root", type=Path, default=ROOT / "data/ar_corpus_v2")
    ap.add_argument("--out", type=Path, default=ROOT / "runs/audit-ar-v2")
    ap.add_argument("--suite", choices=("full", "quick"), default="full")
    ap.add_argument("--sym", choices=("half", "full"), default="half")
    ap.add_argument("--target-quads", type=int, default=1400)
    ap.add_argument("--lod-sweep", action="store_true")
    ap.add_argument("--temp", type=float, default=0.30)
    ap.add_argument("--skip-existing", action="store_true")
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((args.data_root / "manifest.json").read_text(encoding="utf-8"))
    chosen = _select_cases(manifest, args.suite)

    cases = []
    metrics: Dict[str, Dict] = {}
    for s in chosen:
        inp_npz = _resolve_sample_npz(args.data_root, s)
        pred_npz = args.out / f"{s['id']}_ar_pred.npz"
        metrics[s["id"]] = _eval_one(
            s["id"], inp_npz, pred_npz, args.ckpt, args.temp, args.sym, args.target_quads, args.skip_existing
        )
        cases.append({"id": s["id"], "pred_npz": str(pred_npz), "input_npz": str(inp_npz)})

    render_ar_audit_cases(cases, args.out / "ar_audit_sheet.png")
    for s in chosen:
        st_p = args.out / f"{s['id']}_stats.json"
        if st_p.exists():
            metrics[s["id"]]["bmesh_stats"] = json.loads(st_p.read_text(encoding="utf-8"))

    if args.lod_sweep:
        sweep_target = next((s for s in manifest["samples"] if s["id"] == "heldout_amarillo"), chosen[0])
        inp_npz = _resolve_sample_npz(args.data_root, sweep_target)
        sweep_specs = [
            ("sweep_half_q800", "half", 800),
            ("sweep_half_q1400", "half", 1400),
            ("sweep_half_q2400", "half", 2400),
            ("sweep_full_q1400", "full", 1400),
        ]
        sweep_cases = []
        sweep_metrics = {}
        for cid, sym_m, tq in sweep_specs:
            pred_npz = args.out / f"{cid}.npz"
            sweep_metrics[cid] = _eval_one(
                cid, inp_npz, pred_npz, args.ckpt, args.temp, sym_m, tq, args.skip_existing
            )
            sweep_cases.append({"id": cid, "pred_npz": str(pred_npz), "input_npz": str(inp_npz)})
        render_ar_audit_cases(sweep_cases, args.out / "ar_lod_sym_sheet.png")
        for cid, _, _ in sweep_specs:
            st_p = args.out / f"{cid}_stats.json"
            if st_p.exists():
                sweep_metrics[cid]["bmesh_stats"] = json.loads(st_p.read_text(encoding="utf-8"))
        metrics["_lod_sym_sweep"] = sweep_metrics

    (args.out / "summary.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
