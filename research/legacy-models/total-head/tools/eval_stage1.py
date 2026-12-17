"""Run with blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/eval_stage1.py.

Defaults to the registered Mint packet, or inventory if absent. For replay append
-- --master DIR. DIR contains catalog.json, master.npz, bindings.json and the
approved head-only source.blend. catalog.object_vid maps each object name to
master vertex IDs in native order. The source uses canonical world coordinates.
"""

import argparse
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head import contracts as c
from total_head.assembly import masters

ROOT = masters.ROOT
OUT = ROOT / "runs/m0_eval_calibration"
TOL = 2e-6


def uv_signed_area(uv):
    first, second = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    return 0.5 * (first[:, 0] * second[:, 1] - first[:, 1] * second[:, 0])


def texel_ratio(xyz, uv, regions):
    area = np.linalg.norm(np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0]), axis=1) * 0.5
    uv_area = np.abs(uv_signed_area(uv))
    density = []
    for mask in regions:
        if area[mask].sum() <= 0 or uv_area[mask].sum() <= 0:
            raise ValueError("No measurable texel density in region")
        density.append(float(np.sqrt(uv_area[mask].sum() / area[mask].sum())))
    return density[0] / density[1]


def topology(tri, slots, uv):
    incident = defaultdict(set)
    edge_uv = defaultdict(list)
    for row, slot, corners in zip(tri, slots, uv, strict=True):
        for j, v in enumerate(row):
            incident[v].add(slot)
            w = row[j - 1]
            edge = (min(v, w), max(v, w))
            order = [j, j - 1] if v < w else [j - 1, j]
            edge_uv[edge].append(corners[order])
    seams = {
        edge for edge, pair in edge_uv.items() if len(pair) == 2 and np.max(abs(pair[0] - pair[1])) > TOL
    }
    return {
        "fc_vertices": sum(len(parts) > 1 for parts in incident.values()),
        "nonmanifold_edges": sum(len(e) > 2 for e in edge_uv.values()),
        "boundary": {k for k, v in edge_uv.items() if len(v) == 1},
        "seams": seams,
    }


def seam_gap_count(ids, points, seams, vertex_count):
    # GLB duplicates UV seam vertices. Only divergent copies of the same source ID are cracks.
    lo = np.full((vertex_count, 3), np.inf)
    hi = np.full((vertex_count, 3), -np.inf)
    np.minimum.at(lo, ids, points)
    np.maximum.at(hi, ids, points)
    cracked = np.any(hi - lo > TOL, axis=1) | ~np.isfinite(hi).all(axis=1)
    return sum(bool(cracked[i] or cracked[j]) for i, j in seams)


def relative_motion(measured, expected):
    active = np.linalg.norm(expected, axis=1) > 1e-5
    if not active.any():
        raise ValueError("No active reference vertices")
    return float(np.linalg.norm((measured - expected)[active]) / np.linalg.norm(expected[active]))


def opening(xyz, loops, eye):
    curves = []
    for arc in ("upper", "lower"):
        points = xyz[loops[f"{arc}_lid_{eye}"]][:, (0, 2)]
        points = points[points[:, 0].argsort()]
        curves.append(points)
    left = max(p[0, 0] for p in curves)
    right = min(p[-1, 0] for p in curves)
    if right <= left:
        raise ValueError("Eyelid curves have no shared horizontal span")
    x = np.linspace(left, right, 33)[1:-1]
    up, down = (np.interp(x, p[:, 0], p[:, 1]) for p in curves)
    return float(np.mean(np.abs(up - down)))


def pose_set():
    for index, name in enumerate(c.EXPORT_CONTROL_CHANNELS):
        for value in (0.0, 0.25, 0.5, 0.75, 1.0):
            yield f"{name}:{value}", {index: value}
    yield "BilateralBlink", {c.EXPORT_CONTROL_TO_ID[key]: 1.0 for key in ("Blink_L", "Blink_R")}
    yield "Smile+BrowUp", {c.EXPORT_CONTROL_TO_ID[key]: 1.0 for key in ("Smile_L", "Smile_R", "BrowUp")}
    for blink in ("Blink_L", "Blink_R"):
        for look in ("LookLeft", "LookRight", "LookUp", "LookDown"):
            yield f"{blink}+{look}", {c.EXPORT_CONTROL_TO_ID[k]: 1.0 for k in (blink, look)}
    for smile in ("Smile_L", "Smile_R"):
        yield f"JawOpen+{smile}", {c.EXPORT_CONTROL_TO_ID[k]: 1.0 for k in ("JawOpen", smile)}


def canonical_row(row):
    i = int(np.argmin(row))
    return tuple(row[i:]) + tuple(row[:i])


def scene_objects():
    import bpy

    found = {}
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH":
            continue
        slot = c.BLENDER_PART_ALIASES[obj.name]
        if slot in found:
            raise ValueError(f"Duplicate mesh {slot}")
        found[slot] = obj
    if set(found) != set(c.EXPORT_PART_SLOTS):
        raise ValueError("Not all five named objects survived")
    return [found[name] for name in c.EXPORT_PART_SLOTS]


def identity(objects, n):
    parts = []
    for obj in objects:
        attr = obj.data.attributes["_TH_VID"]
        raw = np.array([a.value for a in attr.data])
        if attr.domain != "POINT" or not np.all((raw >= 0) & (raw < n) & (raw == np.floor(raw))):
            raise ValueError("Missing or corrupt vertex identity")
        parts.append(raw.astype(np.int32))
    if len(np.unique(np.concatenate(parts))) != n:
        raise ValueError("Lost master vertex IDs")
    return parts


def surface(objects, ids, master, is_glb):
    polygons = Counter()
    records = []
    for slot, (obj, orig) in enumerate(zip(objects, ids, strict=True)):
        me = obj.data
        me.calc_loop_triangles()
        uv = me.uv_layers.active.data
        for face in me.polygons:
            polygons[slot, canonical_row(orig[list(face.vertices)])] += 1
        for tri in me.loop_triangles:
            row = orig[list(tri.vertices)]
            offset = -int(row.argmin())
            corners = np.array([uv[i].uv[:] for i in tri.loops])
            records.append(((slot, *np.roll(row, offset)), np.roll(corners, offset, axis=0)))
    if not is_glb:
        expected = Counter(
            (s, canonical_row(f[f >= 0])) for s, f in zip(master["face_slot"], master["faces"])
        )
        if polygons != expected:
            raise ValueError("Source polygons differ from master")
        lookup = {
            (s, canonical_row(f[f >= 0])): dict(zip(f, u))
            for s, f, u in zip(master["face_slot"], master["faces"], master["uv0"])
        }
        for slot, (obj, orig) in enumerate(zip(objects, ids, strict=True)):
            me = obj.data
            for face in me.polygons:
                row = orig[list(face.vertices)]
                by_id = lookup[slot, canonical_row(row)]
                for j, v in zip(face.loop_indices, row):
                    if np.max(abs(np.array(me.uv_layers.active.data[j].uv) - by_id[v])) > TOL:
                        raise ValueError("Source corner UV differs from master")
    records.sort(key=lambda record: record[0])
    keys = np.array([r[0] for r in records])
    return keys, np.stack([r[1] for r in records])


def evaluate_pose(objects, values):
    import bpy

    seen = set()
    for obj in objects:
        if obj.data.shape_keys:
            for key in obj.data.shape_keys.key_blocks[1:]:
                if key.name in c.EXPORT_CONTROL_TO_ID or key.name in c.EXPR_TO_ID:
                    idx = c.EXPORT_CONTROL_TO_ID[c.normalize_channel_name(key.name)]
                    seen.add(idx)
                    key.value = values.get(idx, 0.0)
                else:
                    key.value = 0.0
    if len(seen) != 10:
        raise ValueError("Incomplete named facial controls")
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    result = []
    for obj in objects:
        posed = obj.evaluated_get(graph)
        if len(posed.data.vertices) != len(obj.data.vertices):
            raise ValueError("Modifier changed the registered topology")
        result.extend(posed.matrix_world @ p.co for p in posed.data.vertices)
    values = np.array(result, np.float64)
    if not np.isfinite(values).all():
        raise ValueError("Nonfinite evaluated pose")
    return values


def score_scene(objects, a, loops, binding_hash, reference=None):
    if any(o.get("bindings_sha256") != binding_hash for o in objects):
        raise ValueError("Socket/engine binding hash mismatch")
    v, delta = a["V0"], a["delta0"]
    ids = identity(objects, len(v))
    flat = np.concatenate(ids)
    keys, uv = surface(objects, ids, a, reference is not None)
    tri, slots = keys[:, 1:], keys[:, 0]
    stats = topology(tri, slots, uv)
    if reference is None:
        reference = keys, uv, stats
    ref_keys, ref_uv, ref_stats = reference
    if not np.array_equal(keys, ref_keys):
        raise ValueError("Slot or oriented triangle connectivity drift")
    if not np.isfinite(uv).all():
        raise ValueError("Nonfinite UV")
    ref_area, area = uv_signed_area(ref_uv), uv_signed_area(uv)
    neutral = evaluate_pose(objects, {})
    inverse = np.unique(flat, return_index=True)[1]
    skin_y = v[tri, 1].mean(axis=1)
    mid_y = (skin_y[slots == 0].min() + skin_y[slots == 0].max()) / 2
    regions = [(slots == 0) & (skin_y < mid_y), (slots == 0) & (skin_y >= mid_y)]
    td = texel_ratio(neutral[inverse][tri], uv, regions)
    td0 = texel_ratio(v[tri], ref_uv, regions)
    seams = ref_stats["seams"]
    gaps = seam_gap_count(flat, neutral, seams, len(v))
    neutral_error = float(abs(neutral - v[flat]).max())
    neck_error = np.linalg.norm((neutral[inverse] - v)[loops["neck"]], axis=1)
    errors, negative, leaks, closed = {}, {}, {}, {}
    for label, values in pose_set():
        posed = evaluate_pose(objects, values)
        expected = sum(delta[k] * value for k, value in values.items())
        errors[label] = float(abs(posed - (v + expected)[flat]).max())
        gaps = max(gaps, seam_gap_count(flat, posed, seams, len(v)))
        if label in ("Blink_L:1.0", "Blink_R:1.0"):
            other = "r" if label.startswith("Blink_L") else "l"
            active = "l" if other == "r" else "r"
            closed[label] = opening(posed[inverse], loops, active) / opening(neutral[inverse], loops, active)
            before = opening(neutral[inverse], loops, other)
            if before <= TOL:
                raise ValueError("No contralateral aperture in neutral")
            leaks[label] = abs(opening(posed[inverse], loops, other) / before - 1)
            measured = (posed - neutral)[inverse]
            negative[label] = {
                "correct": relative_motion(measured, expected),
                "swapped": relative_motion(measured, delta[c.EXPR_TO_ID["blink_" + other]]),
            }
    evaluate_pose(objects, {})
    result = {
        "parts": list(c.EXPORT_PART_SLOTS),
        "nonmanifold_edges": stats["nonmanifold_edges"],
        "FC_vertices": stats["fc_vertices"],
        "FC_rate": stats["fc_vertices"] / len(v),
        "FD_max_cracked_seams": gaps,
        "FD_denominator": len(seams),
        "FD_rate": gaps / len(seams) if seams else None,
        "boundary_drift": len(stats["boundary"] ^ ref_stats["boundary"]),
        "new_seams": len(stats["seams"] - seams),
        "lost_seams": len(seams - stats["seams"]),
        "new_uv_flips": int(np.sum(ref_area * area < 0)),
        "new_zero_uv": int(np.sum((abs(ref_area) > 1e-12) & (abs(area) <= 1e-12))),
        "max_corner_uv_error": float(abs(uv - ref_uv).max()),
        "TD_front_over_back": td,
        "master_TD_front_over_back": td0,
        "max_pose_error": errors,
        "opposite_eye_leak": leaks,
        "closed_to_neutral_mean_aperture": closed,
        "pose_count": len(errors),
        "FC_definition": "shared logical IDs across slots / source vertices",
        "FD_definition": "maximum open reference UV seams across all poses / reference seam edges",
        "blink_relative_error": negative,
        "neck_max_error": float(neck_error.max()),
        "neutral_max_error": neutral_error,
        "td_partition": "Skin triangle centroid Y vs Skin Y midrange",
    }
    result["status"] = (
        "fail"
        if (
            any(
                result[k]
                for k in (
                    "nonmanifold_edges",
                    "FC_vertices",
                    "FD_max_cracked_seams",
                    "boundary_drift",
                    "new_seams",
                    "lost_seams",
                    "new_uv_flips",
                    "new_zero_uv",
                )
            )
            or neutral_error > TOL
            or result["max_corner_uv_error"] > TOL
            or td + TOL < td0
            or max(errors.values()) > TOL
            or max(leaks.values()) > 0.05
            or any(d["correct"] >= d["swapped"] for d in negative.values())
        )
        else "pass"
    )
    return result, reference


def roundtrip(directory, work):
    import bpy

    catalog, a, loops = masters.load_approved(directory)
    source = directory / "source.blend"
    bindings = directory / "bindings.json"
    for p, k in ((source, "source_blend_sha256"), (bindings, "bindings_sha256")):
        if c.sha256_file(p) != catalog[k]:
            raise ValueError(f"Hash mismatch: {p.name}")
    data = masters.read_json(bindings)
    cartoon = dict(c.UNREAL_CARTOON_BINDING_DEFAULTS)
    cartoon["texture_parameters"] = list(cartoon["texture_parameters"])
    if (
        data["schema"] != c.INTENT_SCHEMA_V1
        or data["target_engine"] != "unreal"
        or data["sockets"] != catalog["sockets"]
        or data["cartoon"] != cartoon
        or data["engine_status"] != "pending"
        or data["controls"] != list(c.EXPORT_CONTROL_CHANNELS)
    ):
        raise ValueError("Incorrect bindings")
    (work / "bindings.json").write_bytes(bindings.read_bytes())
    binding_hash = c.sha256_file(work / "bindings.json")
    bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
    objects = scene_objects()
    for obj in objects:
        ids = catalog["object_vid"][obj.name]
        if len(ids) != len(obj.data.vertices):
            raise ValueError("Invalid object_vid table")
        attr = obj.data.attributes.new("_TH_VID", "FLOAT", "POINT")
        if attr.name != "_TH_VID":
            raise ValueError("Reserved attribute already present")
        attr.data.foreach_set("value", np.asarray(ids, np.float32))
        obj["bindings_sha256"] = binding_hash
    evaluate_pose(objects, {})
    blend, glb = work / "head.blend", work / "head.glb"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), copy=True)
    bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=False, use_scripts=False)
    positive, reference = score_scene(scene_objects(), a, loops, binding_hash)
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
    objects = scene_objects()
    replay, _ = score_scene(objects, a, loops, binding_hash, reference)
    points = evaluate_pose(objects, {})
    poses = {
        name: evaluate_pose(objects, {c.EXPORT_CONTROL_TO_ID[name]: 1.0})
        for name in ("Blink_L", "Blink_R", "BrowUp", "JawOpen", "LookLeft", "LookRight")
    }
    keys, material_ids, materials = [], [], []
    offset = 0
    for slot, obj in enumerate(objects):
        mesh = obj.data
        mesh.calc_loop_triangles()
        for tri in mesh.loop_triangles:
            keys.append((slot, *(np.array(tri.vertices) + offset)))
            name = mesh.materials[tri.material_index].name
            if name not in materials:
                materials.append(name)
            material_ids.append(materials.index(name))
        offset += len(mesh.vertices)
    from total_head.assembly.calibration import controls

    cross = controls(
        work, catalog, a, reference[0], points, np.array(keys, np.int32), poses, material_ids, materials
    )
    return {
        "blend": positive,
        "glb": replay,
        "controls": cross,
        "master_id": catalog["master_id"],
        "budget": catalog["budget"],
        "coordinate_space": "canonical in both files; bindings scale_m and center_m restore source meters",
        "bindings_preserved": True,
        "bindings_sha256": binding_hash,
        "scope": "calibration of named morphs, corner UVs, socket and logical ID connectivity only",
        "status": "pass" if positive["status"] == replay["status"] == cross["status"] == "pass" else "fail",
    }


def run(master):
    import bpy

    report = {
        "schema": c.INTENT_SCHEMA_V1,
        "engine_status": "pending",
        "target_engine": "unreal",
        "asset_status": "review_required",
        "blender": bpy.app.version_string,
        "status": "BLOCKED",
        "calibration": None,
        "thresholds_frozen": False,
        "reasons": [],
    }
    try:
        if master is None:
            candidates = masters.inspect_candidates()
            dest = ROOT / "runs/masters_v1/intake" / masters.LEGACY_SHA
            candidates["anime_akane"]["recovered_attributes"] = masters.recover_akane_attributes(dest)
            c.atomic_write_json(dest / "intake.json", candidates)
            report.update(intake=(dest / "intake.json").relative_to(ROOT).as_posix(), candidates=candidates)
            report["eligibility_evidence"] = [
                "research/character-topo/data/asset_candidates.json#akane",
                "research/character-topo/runs/asset-qualification/akane-native/eye-references.json",
                "models/total-head/data/ar_corpus_v2/manifest.json",
                "models/total-head/tools/build_archetypes.py",
            ]
            report["unmeasured"] = [
                "blend_reopen",
                "glb_reimport",
                "nonmanifold_edges",
                "new_uv_flips",
                "new_zero_uv",
                "TD_front_over_back",
                "FC",
                "FD",
                "pose_replay",
                "opposite_eye_leak",
                "swapped_blink_control",
            ]
            report["reasons"] = [
                "No approved anime_sheet packet supplied; no 3D controls executed.",
                "Akane: shortlist only, LOD split unresolved; missing reviewed lid labels.",
                "Akane: legacy BrowUp affects blink vertices, not native brow-top vertices.",
                "VRoid: six inert controls; not a replacement.",
            ]
            for name, record in candidates.items():
                report["reasons"].extend(f"{name}: {v}" for v in record["budget"]["violations"])
        else:
            output = OUT / "roundtrip"
            output.mkdir(parents=True, exist_ok=True)
            catalog_hash = c.sha256_file(master / "catalog.json")
            from hashlib import sha256

            from total_head.assembly import calibration

            sources = [
                Path(__file__),
                Path(masters.__file__),
                Path(calibration.__file__),
                Path(calibration.__file__).with_name("sheet.py"),
                Path(c.__file__),
            ]
            key = sha256(
                (catalog_hash + bpy.app.version_string + "".join(c.sha256_file(p) for p in sources)).encode()
            ).hexdigest()
            with tempfile.TemporaryDirectory(dir=output) as tmp:
                work = Path(tmp) / "packet"
                work.mkdir()
                result = roundtrip(master, work)
                c.atomic_write_json(work / "scores.json", result)
                final = output / key
                if final.exists():
                    from uuid import uuid4

                    final = output / f"{key}-{uuid4().hex[:8]}"
                work.rename(final)
            report.update(
                status=result["status"],
                calibration=result,
                catalog_sha256=catalog_hash,
                master=master.relative_to(ROOT).as_posix(),
                run_key=key,
                packet=final.relative_to(ROOT).as_posix(),
                visual_sheet="calibration.png",
            )
            image_tmp = OUT / ".calibration.tmp"
            image_tmp.write_bytes((final / "calibration.png").read_bytes())
            image_tmp.replace(OUT / "calibration.png")
    except Exception as exc:
        report["reasons"].append(f"{type(exc).__name__}: {exc}")
        raise
    finally:
        c.atomic_write_json(OUT / "report.json", report)
    print(report["status"], OUT / "report.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--master", type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])
    default = ROOT / "runs/masters_v1/mint_v1"
    run(args.master.resolve() if args.master else (default if default.is_dir() else None))
