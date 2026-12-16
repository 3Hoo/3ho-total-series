"""Run M1 on CPU: python -m total_head.assembly.evaluate --ai DIR. Oracle inputs never enter AI replay."""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from total_head import contracts as c
from total_head.assembly import calibration, masters

ROOT = masters.ROOT
MASTER = ROOT / "runs/masters_v1/mint_v1"
OUT = ROOT / "runs/m1_assembly_eval"


def frame(catalog, a):
    v = a["V0"] * catalog["scale_m"] + catalog["center_m"]
    eyes = [v[slice(*catalog["source_spans"]["Body.Eye." + s])] for s in ("L", "R")]
    return np.mean([0.5 * (p.min(0) + p.max(0)) for p in eyes], axis=0)


def style_landmarks(mesh, v, keys):
    import bmesh

    from total_head.assembly.mint import arcs, edge_cycles

    bm = bmesh.new()
    bm.from_mesh(mesh)
    result = {}
    for ring in edge_cycles([tuple(p.index for p in e.verts) for e in bm.edges if e.is_boundary]):
        center = v[ring].mean(axis=0)
        if abs(center[0]) > 0.05:
            side = "l" if center[0] > 0 else "r"
            result["upper_lid_" + side], result["lower_lid_" + side] = arcs(ring, v)
    # On the pinned StyleC rest cage the tongue material boundary is inside the mouth.
    # Follow the exterior vermilion quad loop from the annotated midline, not that boundary.
    bm.verts.ensure_lookup_table()
    start = bm.verts[79]
    edge = next(e for e in start.link_edges if e.other_vert(start).index == 77)
    lip = [start.index]
    cur = edge.other_vert(start)
    while cur != start:
        if cur.index in lip:
            raise ValueError("StyleC outer lip is no longer a simple loop")
        lip.append(cur.index)
        (edge,) = [
            e for e in cur.link_edges if e != edge and not set(edge.link_faces).intersection(e.link_faces)
        ]
        cur = edge.other_vert(cur)
    if len(lip) != 30 or 880 not in lip:
        raise ValueError("Requalify StyleC native lip labels")
    result["upper_lip"], result["lower_lip"] = arcs(lip, v)
    bm.free()
    eyebrow = np.unique(keys[keys[:, 0] == 3, 1:])

    def resample(chain, count):
        pts = v[chain]
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
        return np.stack([np.interp(np.linspace(0, s[-1], count), s, col) for col in pts.T], axis=1)

    curves = []
    for side in ("l", "r"):
        for arc in ("upper", "lower"):
            ids = result[f"{arc}_lid_{side}"]
            curves.append(resample(ids if side == "l" else ids[::-1], 9))
    for sign in (1, -1):
        pts = v[eyebrow]
        pts = pts[(pts[:, 0] * sign > 0) & (pts[:, 2] > np.max(np.vstack(curves[:4])[:, 2]) + 0.02)]
        pts = pts[np.argsort(abs(pts[:, 0]))]
        curves.append(np.stack([p.mean(0) for p in np.array_split(pts, 5)]))
    curves.extend([resample(result["upper_lip"], 6), resample(result["lower_lip"][::-1], 6)])
    return np.vstack(curves).astype(np.float32)


def oracle(dest):
    import bpy
    from mathutils.bvhtree import BVHTree

    catalog, a, _ = masters.load_approved(MASTER)
    dev, keys, eyes = calibration.style_reference()
    ref = calibration.native_frame(dev, keys, eyes)
    metric_origin = frame(catalog, a) - catalog["center_m"]
    scale = catalog["scale_m"]
    dev = (dev - ref["origin_m"] + metric_origin) / scale
    lm = style_landmarks(bpy.data.objects["head"].data, dev, keys)
    n = 384
    camera = {
        "width_px": n,
        "height_px": n,
        "model": "weak_perspective_gl_v1",
        "confidence": 1.0,
        "camera_to_canonical": [[1, 0, 0, 0], [0, 0, -1, -3], [0, 1, 0, 0], [0, 0, 0, 1]],
        "projection_gl": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, -0.2, -0.6], [0, 0, 0, 1]],
    }
    pixel = (lm[:, [0, 2]] * [0.5, -0.5] + 0.5) * n
    tree = BVHTree.FromPolygons(dev.tolist(), keys[:, 1:].tolist(), all_triangles=True)
    masks = np.zeros((6, n, n), np.float16)
    depth = np.zeros((n, n), np.float32)
    normal = np.zeros((n, n, 3), np.float16)
    for j in range(n):
        for i in range(n):
            hit, nrm, face, d = tree.ray_cast(((i + 0.5) * 2 / n - 1, -3, 1 - (j + 0.5) * 2 / n), (0, 1, 0))
            if hit is not None:
                masks[keys[face, 0], j, i] = 1
                depth[j, i] = d
                normal[j, i] = nrm[:]
    v = a["V0"]
    dv = np.zeros_like(v)
    conf = np.zeros(len(v), np.float32)
    for slot in range(5):
        rows = a["faces"][a["face_slot"] == slot]
        ids = np.unique(rows[rows >= 0])
        tri = keys[keys[:, 0] == slot, 1:]
        target = dev[np.unique(tri)]
        if slot == 0:
            # Outer ray hits supply dense oracle scalp evidence; no correspondence is invented in cavities.
            tree = BVHTree.FromPolygons(dev.tolist(), tri.tolist(), all_triangles=True)
            center = (target.max(0) + target.min(0)) * 0.5
            for i in ids:
                ray = v[i] - center
                ray /= max(1e-6, np.linalg.norm(ray))
                hit, _, _, _ = tree.ray_cast(center + ray * 2, -ray)
                if hit is not None and np.linalg.norm(hit[:] - v[i]) < 0.29:
                    dv[i] = hit[:] - v[i]
                    conf[i] = 1
        else:
            # Weak part-center evidence only, never project one role onto a different slot.
            dv[ids] = 0.5 * ((target.min(0) + target.max(0)) - (v[ids].min(0) + v[ids].max(0)))
            conf[ids] = 0.12
    image = c.atomic_save_npz(
        dest / "intent.npz",
        {
            "route_p": np.array([1, 0], np.float32),
            "masks": masks,
            "mask_valid": np.ones(6, np.uint8),
            "lm_px": pixel.astype(np.float32),
            "lm_xyz": lm,
            "lm_conf": np.ones(58, np.float32),
            "dv": dv,
            "v_conf": conf,
            "expr_res": np.zeros_like(a["delta0"]),
            "expr_valid": np.zeros(10, np.uint8),
            "depth": depth,
            "normal": normal,
            "depth_valid": (depth > 0).astype(np.uint8),
        },
    )
    import hashlib

    meta = {
        "schema": c.INTENT_SCHEMA_V1,
        "run_id": "m1_oracle",
        "sample_id": "coloso_park_stylec",
        "split": "dev",
        "observation": "oracle_only",
        "image_sha256": hashlib.sha256(masks.tobytes()).hexdigest(),
        "checkpoint_sha256": None,
        "source_sha256": calibration.STYLE_SHA,
        "master_id": catalog["master_id"],
        "topology_sha256": catalog["topology_sha256"],
        "archetype": "anime_sheet",
        "camera": camera,
        "scale_source": "measured",
        "center_m": catalog["center_m"],
        "scale_m": scale,
        "status": "preview",
        "reasons": ["GT camera, native curves, ray-cast depth/normals and slot targets"],
        "payload_sha256": c.sha256_file(image),
    }
    c.validate_intent_bundle(meta, c.load_npz_strict(image), len(v), catalog["topology_sha256"])
    c.atomic_write_json(dest / "intent.json", meta)


def replay(directory, packet, diagnostic):
    import bpy

    from tools import eval_stage1 as ev
    from total_head.assembly.mint import save_source

    catalog, a, loops = masters.load_approved(MASTER)
    bindings = masters.read_json(packet / "bindings.json")
    cage = c.load_npz_strict(packet / "cage.npz")
    c.validate_assembly_bundle(
        c.load_npz_strict(packet / "sculpt.npz"), cage, bindings, catalog["topology_sha256"]
    )
    if not np.array_equal(cage["uv"], a["uv0"]):
        raise ValueError("UV drift from master")
    bpy.ops.wm.open_mainfile(filepath=str(MASTER / "source.blend"), load_ui=False, use_scripts=False)
    objects = ev.scene_objects()
    mats = [o.data.materials[p.material_index].name for o in objects for p in o.data.polygons]
    master_keys, _ = ev.surface(
        objects, [np.asarray(catalog["object_vid"][o.name]) for o in objects], a, False
    )
    fitted = dict(a, V0=cage["V"], delta0=cage["delta"], uv0=cage["uv"])
    directory.mkdir(parents=True, exist_ok=True)
    ids = save_source(fitted, mats, directory)
    (directory / "bindings.json").write_bytes((packet / "bindings.json").read_bytes())
    bh = c.sha256_file(directory / "bindings.json")
    for obj in ev.scene_objects():
        attr = obj.data.attributes.new("_TH_VID", "FLOAT", "POINT")
        attr.data.foreach_set("value", np.array(ids[obj.name], np.float32))
        obj["bindings_sha256"] = bh
    path = directory / "head.blend"
    glb = directory / "head.glb"
    bpy.ops.wm.save_as_mainfile(filepath=str(path), copy=True)
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    blend, ref = ev.score_scene(ev.scene_objects(), fitted, loops, bh)
    bpy.ops.export_scene.gltf(
        filepath=str(glb),
        export_format="GLB",
        export_apply=False,
        export_attributes=True,
        export_extras=True,
        export_morph=True,
        export_texcoords=True,
        export_animations=False,
    )
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb), merge_vertices=False)
    objects = ev.scene_objects()
    result, _ = ev.score_scene(objects, fitted, loops, bh, ref)
    vertices = ev.evaluate_pose(objects, {})
    blink = ev.evaluate_pose(objects, {c.EXPORT_CONTROL_TO_ID["Blink_L"]: 1.0})
    jaw = ev.evaluate_pose(objects, {c.EXPORT_CONTROL_TO_ID["JawOpen"]: 1.0})
    tris, materials = [], []
    offset = 0
    for slot, obj in enumerate(objects):
        me = obj.data
        me.calc_loop_triangles()
        for t in me.loop_triangles:
            tris.append((slot, *(np.asarray(t.vertices) + offset)))
            materials.append(me.materials[t.material_index].name)
        offset += len(me.vertices)
    tris = np.array(tris, np.int32)
    origin = frame(catalog, a)

    def meters(x):
        return x * catalog["scale_m"] + catalog["center_m"] - origin

    arrays = {
        "pred": meters(vertices),
        "blink": meters(blink),
        "jaw": meters(jaw),
        "pred_keys": tris,
        "materials": np.asarray(materials),
        "master": meters(a["V0"]),
        "master_keys": master_keys,
    }
    scores = {
        "blend": blend,
        "glb": result,
        "bindings_sha256": bh,
        "engine_status": "pending",
        "status": "pass" if result["status"] == blend["status"] == "pass" else "fail",
    }
    gaze = {}
    for side in ("L", "R"):
        start, stop = catalog["source_spans"]["Body.Eye.viewport." + side]
        for name, axis in [("LookLeft", 0), ("LookRight", 0), ("LookUp", 2), ("LookDown", 2)]:
            k = c.EXPORT_CONTROL_TO_ID[name]
            source = a["delta0"][k, start:stop, axis].mean()
            fitted_move = cage["delta"][k, start:stop, axis].mean()
            gaze[f"{side}:{name}"] = float(fitted_move / source)
    scores["gaze_range_relative_to_master"] = gaze
    scores["uv_matches_master"] = True
    scores["socket_error_canonical"] = float(abs(cage["V"][loops["neck"]] - a["V0"][loops["neck"]]).max())
    if min(gaze.values()) <= 0 or scores["socket_error_canonical"] > ev.TOL:
        scores["status"] = "fail"
    if diagnostic:
        # Replay the frozen M0 GLB as well: area sampling with a fixed RNG depends on triangle order.
        m0 = masters.read_json(ROOT / "runs/m0_eval_calibration/report.json")
        if m0["catalog_sha256"] != c.sha256_file(MASTER / "catalog.json") or m0["status"] != "pass":
            raise ValueError("Missing matched M0 control")
        baseline_glb = ROOT / m0["packet"] / "head.glb"
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(baseline_glb), merge_vertices=False)
        original = ev.scene_objects()
        arrays["master"] = meters(ev.evaluate_pose(original, {}))
        baseline_tris = []
        offset = 0
        for slot, obj in enumerate(original):
            obj.data.calc_loop_triangles()
            baseline_tris.extend((slot, *(np.asarray(t.vertices) + offset)) for t in obj.data.loop_triangles)
            offset += len(obj.data.vertices)
        arrays["master_keys"] = np.asarray(baseline_tris, np.int32)
        xyz, keys, eyes = calibration.style_reference()
        frame_gt = calibration.native_frame(xyz, keys, eyes)
        gt = xyz - frame_gt["origin_m"]
        arrays.update(gt=gt, gt_keys=keys)
        scores.update(
            reference=frame_gt,
            source_sha256=calibration.STYLE_SHA,
            baseline_glb_sha256=c.sha256_file(baseline_glb),
            baseline=calibration.per_slot(
                (arrays["master"], arrays["master_keys"]), (gt, keys), frame_gt["D_m"]
            ),
            fitted=calibration.per_slot((arrays["pred"], tris), (gt, keys), frame_gt["D_m"]),
        )
    c.atomic_save_npz(directory / "visual.npz", arrays)
    c.atomic_write_json(directory / "scores.json", scores)


def sheet(out, results):
    from PIL import Image, ImageDraw, ImageFont

    from total_head.assembly import sheet as vis

    canvas = Image.new("RGB", (1600, 1570), (17, 21, 27))
    draw = ImageDraw.Draw(canvas)

    def text(x, y, s, size=19, color=vis.INK):
        draw.text((x, y), s, font=ImageFont.truetype(str(__import__("total_core.paths", fromlist=["resolve_system_font"]).resolve_system_font("segoeui.ttf")), size), fill=color)

    def put(i, j, im, title):
        x, y = 18 + 316 * i, 110 + 375 * j
        canvas.paste(im.resize((300, 300), Image.Resampling.LANCZOS), (x, y))
        text(x, y + 306, title)

    text(20, 10, "TOTALHEAD    /    M1     +     CONSTRAINED CAGE", 29)
    text(
        20,
        62,
        "ORACLE    /    StyleC GT observation only.   Orange: prediction only     Blue: target only     Gray: shared",
        21,
        vis.GOLD,
    )
    d = {}
    for case in ("oracle", "ai"):
        with np.load(out / case / "visual.npz", allow_pickle=False) as data:
            d[case] = dict(data)
    a = d["oracle"]
    views = []
    for i, yaw in enumerate(c.CANONICAL_YAWS_DEG):
        gt = vis.silhouette(a["gt"], a["gt_keys"], yaw)
        base = vis.silhouette(a["master"], a["master_keys"], yaw)
        fit = vis.silhouette(a["pred"], a["pred_keys"], yaw)
        before, after = vis.iou(gt, base), vis.iou(gt, fit)
        views.append({"yaw_deg": yaw, "baseline_iou": before, "fitted_iou": after})
        put(i, 0, vis.overlay(gt, base), f"Mint    /    {yaw:+.0f} deg     {before:.4f}")
        put(i, 1, vis.overlay(gt, fit), f"Fitted    /    {yaw:+.0f} deg     {after:.4f}")
    results["oracle"]["views"] = views
    text(
        20,
        817,
        "GLB REPLAY   /   Oracle constraints     ·     material ID inspection, not final shading",
        20,
        vis.GOLD,
    )
    text(
        20,
        1193,
        "GLB REPLAY   /   AI packet only     ·     no StyleC reference, master units for display",
        20,
        vis.GOLD,
    )
    for j, case in enumerate(("oracle", "ai"), 2):
        a = d[case]
        colors = np.array([list(bytes.fromhex(vis.PALETTE[k])) for k in a["materials"]])
        for i, (pose, angle, label) in enumerate(
            [
                ("pred", 0, "Neutral"),
                ("pred", 35, "Yaw +35"),
                ("pred", 70, "Yaw +70"),
                ("blink", 0, "Blink_L"),
                ("jaw", 0, "JawOpen"),
            ]
        ):
            put(i, j, vis.render(a[pose], a["pred_keys"][:, 1:], colors, angle, i >= 3), label)
    canvas.save(out / "comparison.png")


def blender(*args):
    subprocess.run(
        [
            "blender",
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "-t",
            "2",
            "--python-exit-code",
            "1",
            "-P",
            str(Path(__file__).resolve()),
            "--",
            *map(str, args),
        ],
        check=True,
        cwd=ROOT,
        env={
            **os.environ,
            "BLENDER_USER_RESOURCES": str(OUT / "blender_user"),
            "BLENDER_USER_EXTENSIONS": str(OUT / "blender_user/extensions"),
        },
    )


def main(ai):
    from total_head.assembly.solve import solve

    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        work = Path(tmp)
        oracle_path = work / "oracle_intent"
        blender("oracle", oracle_path)
        results = {}
        for case, intent in (("oracle", oracle_path), ("ai", ai)):
            packet = solve(MASTER, intent, OUT / case / "assembly")
            dest = work / case
            blender("replay", dest, packet, case)
            scores = masters.read_json(dest / "scores.json")
            scores.update(
                solve=masters.read_json(packet / "solve.json"),
                assembly=packet.relative_to(ROOT).as_posix(),
                input=masters.read_json(intent / "intent.json"),
            )
            results[case] = scores
        sheet(work, results)
        o = results["oracle"]
        better = (
            o["fitted"]["Skin"]["p95_over_D"] < o["baseline"]["Skin"]["p95_over_D"]
            and o["views"][0]["fitted_iou"] > o["views"][0]["baseline_iou"]
        )
        if (
            results["ai"]["input"].get("observation") == "oracle_only"
            or not results["ai"]["input"]["checkpoint_sha256"]
        ):
            raise ValueError("AI case must use an actual checkpoint")
        report = dict(
            status="pass" if better and all(r["status"] == "pass" for r in results.values()) else "fail",
            schema=c.INTENT_SCHEMA_V1,
            engine_status="pending",
            asset_status="review_required",
            scope="M1 improvement and round-trip integrity only, not production acceptance",
            projection="M0 fixed native eye origin; no refit. AI comparison uses master display units only.",
            oracle_improved=better,
            ai_intent=ai.relative_to(ROOT).as_posix(),
            **results,
        )
        from uuid import uuid4

        run = OUT / "runs" / uuid4().hex[:12]
        run.parent.mkdir(parents=True, exist_ok=True)
        report["run"] = run.relative_to(ROOT).as_posix()
        c.atomic_write_json(work / "report.json", report)
        work.rename(run)
        tmpimage = OUT / ".comparison.tmp"
        tmpimage.write_bytes((run / "comparison.png").read_bytes())
        tmpimage.replace(OUT / "comparison.png")
        c.atomic_write_json(OUT / "report.json", report)
        print("M1", report["status"], report["run"])


if __name__ == "__main__":
    if "--" in sys.argv:
        mode, *params = sys.argv[sys.argv.index("--") + 1 :]
        if mode == "oracle":
            oracle(Path(params[0]))
        elif mode == "replay":
            replay(Path(params[0]), Path(params[1]), params[2] == "oracle")
        else:
            raise ValueError(mode)
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--ai", type=Path, default=ROOT / "runs/intent_v1_smoke/vipe_1509_intent")
        main(parser.parse_args().ai.resolve())
