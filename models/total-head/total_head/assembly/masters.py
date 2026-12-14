"""CPU-only master intake. Inventory is not evidence of production approval."""

import itertools
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from total_head import contracts as c

ROOT = Path(__file__).resolve().parents[2]
QUALIFICATION = ROOT.parent / "character-topo"
AKANE = ROOT / "data/archetypes/anime_akane.npz"
NATIVE = QUALIFICATION / "data/raw/akane/PC_akane.blend"
AKANE_SHA = "f8723f46a987d33048f6ada8b104caff746a0aa1cce73c6df0b5ea17b0601046"
MINT_SHA = "fd552d5497415e038a1089de09492b274c6df5befbbaf0ebbc54415c6f46a407"
LEGACY_SHA = "ea7bd391de2c447c3f59f2dc0d84c7f774e02c5e9b272f9a21714f5cd1c4bfdd"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def budget(faces, slots):
    skin_q = c.compute_triangle_budget_2qt(faces[slots == 0])[0]
    q, t, total = c.compute_triangle_budget_2qt(faces)
    reasons = []
    for value, key in ((skin_q, "skin_quads_range"), (total, "total_tris_2qt_range")):
        low, high = c.MIDPOLY_BUDGET_V1[key]
        if not low <= value <= high:
            reasons.append(f"{key}: {value} outside [{low},{high}]")
    return {"skin_quads": skin_q, "quads": q, "triangles": t, "total_2qt": total, "violations": reasons}


def inventory(path):
    a = c.load_npz_strict(path)
    slots = a["face_parts"]
    peak = np.abs(a["expr_deltas"]).max(axis=(1, 2))
    return {
        "file": path.relative_to(ROOT).as_posix(),
        "sha256": c.sha256_file(path),
        "vertices": len(a["vertices"]),
        "uv_shape": list(a["uv"].shape),
        "slot_faces": np.bincount(slots, minlength=5).tolist(),
        "budget": budget(a["faces"], slots),
        "zero_expression_rows": np.flatnonzero(peak == 0).tolist(),
        "missing_fields": sorted({"uv0", "bone_id", "weight", "loop_offsets", "loop_vid"} - a.keys()),
    }


def inspect_candidates():
    candidate = next(
        r for r in read_json(QUALIFICATION / "data/asset_candidates.json")["candidates"] if r["id"] == "akane"
    )
    eye = read_json(QUALIFICATION / "runs/asset-qualification/akane-native/eye-references.json")
    if (
        candidate["local_source"]["sha256"] != AKANE_SHA
        or c.sha256_file(NATIVE) != AKANE_SHA
        or c.sha256_file(AKANE) != LEGACY_SHA
    ):
        raise ValueError("Akane source revision changed; re-qualify source correspondence")
    if any(candidate["rights"].get(k) != "confirmed" for k in ("private-eval", "train")):
        raise PermissionError("Akane source rights not confirmed")
    counts = {}
    for corpus in ("ar_corpus", "ar_corpus_pointer", "ar_corpus_v2"):
        samples = read_json(ROOT / "data" / corpus / "manifest.json")["samples"]
        counts[corpus] = dict(Counter(r["split"] for r in samples if r.get("topology_id") == "cc0_akane_lod"))
    akane = inventory(AKANE)
    akane.update(
        source_sha256=AKANE_SHA,
        source_url=candidate["source"],
        family_id=candidate["family"],
        license="CC0-1.0",
        rights=candidate["rights"],
        qualification=candidate["quality"]["status"],
        eye_reference_production_approved=eye["production_approved"],
        lod_splits=counts,
        legacy_controls={
            "source": "tools/build_archetypes.py:162",
            "JawOpen": "A (viseme)",
            "BrowUp": "-eyebrows_downward",
            "Smile_L/R": "masked symmetric smile",
        },
    )
    vroid = inventory(ROOT / "data/archetypes/vroid_cc0_base.npz")
    return {"anime_akane": akane, "vroid_cc0_base": vroid}


def neck_ring(edges, xyz):
    adjacent = defaultdict(list)
    for a, b in edges:
        adjacent[a].append(b)
        adjacent[b].append(a)
    if not adjacent or any(len(n) != 2 for n in adjacent.values()):
        raise ValueError("Neck boundary is not a simple cycle")
    start = min(adjacent, key=lambda i: (xyz[i, 1], xyz[i, 0], i))
    ring = [start]
    prev, cur = start, min(adjacent[start])
    while cur != start:
        ring.append(cur)
        prev, cur = cur, next(v for v in adjacent[cur] if v != prev)
    if len(ring) != len(adjacent):
        raise ValueError("More than one neck boundary")
    xy = xyz[ring, :2]
    area2 = np.sum(xy[:, 0] * np.roll(xy[:, 1], -1) - xy[:, 1] * np.roll(xy[:, 0], -1))
    if abs(area2) < 1e-12:
        raise ValueError("Neck ring has no signed XY area")
    return ring if area2 > 0 else [start, *ring[:0:-1]]


def recover_akane_attributes(directory):
    """Read original loop data without creating a mesh, evaluating poses or exporting a candidate."""
    import bmesh
    import bpy

    if c.sha256_file(NATIVE) != AKANE_SHA or c.sha256_file(AKANE) != LEGACY_SHA:
        raise ValueError("Unrecognized source revision")
    bpy.ops.wm.open_mainfile(filepath=str(NATIVE), load_ui=False, use_scripts=False)
    obj = bpy.data.objects["Body"]
    keys = obj.data.shape_keys.key_blocks
    a = c.load_npz_strict(AKANE)
    xyz = a["vertices"] * a["box_scale"] + a["box_center"]
    native = np.array([obj.matrix_world @ p.co for p in keys[0].data])
    ids = np.full(len(xyz), -1, np.int32)
    uv0 = np.zeros((*a["faces"].shape, 2), np.float32)
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        layer = bm.loops.layers.uv.active
        faces = iter(bm.faces)
        for fi, row in enumerate(a["faces"]):
            row = row[row >= 0]
            for face in faces:
                source = np.array([loop.vert.index for loop in face.loops])
                if len(source) == len(row) and np.max(np.abs(native[source] - xyz[row])) <= 2e-6:
                    break
            else:
                raise ValueError(f"No ordered source correspondence for face {fi}")
            if np.any((ids[row] != -1) & (ids[row] != source)):
                raise ValueError(f"Inconsistent source vertex on face {fi}")
            ids[row] = source
            uv0[fi, : len(row)] = [loop[layer].uv[:] for loop in face.loops]
        if np.any(ids < 0) or len(np.unique(ids)) != len(ids):
            raise ValueError("Not a one-to-one native vertex correspondence")
        inverse = {int(old): i for i, old in enumerate(ids)}
        bm.verts.ensure_lookup_table()
        component = {bm.verts[0]}
        queue = list(component)
        for v in queue:
            for edge in v.link_edges:
                other = edge.other_vert(v)
                if other not in component:
                    component.add(other)
                    queue.append(other)
        component_quads = sum(len(f.verts) == 4 for f in {f for v in component for f in v.link_faces})
        uv_name = layer.name
        boundary = {e for v in component for e in v.link_edges if e.is_boundary}
        ring = neck_ring([(inverse[e.verts[0].index], inverse[e.verts[1].index]) for e in boundary], xyz)
    finally:
        bm.free()
    bones = np.full((len(ids), 4), -1, np.int32)
    weights = np.zeros(bones.shape, np.float32)
    for i, src in enumerate(ids):
        groups = [g for g in obj.data.vertices[int(src)].groups if g.weight > 0]
        for col, group in enumerate(groups):
            bones[i, col] = group.group
            weights[i, col] = group.weight
    valid = a["faces"] >= 0
    diff = np.max(np.abs(a["uv"][a["faces"][valid]] - uv0[valid]), axis=1)

    def native_delta(name):
        key = keys[name]
        d = np.array([key.data[int(i)].co - key.relative_key.data[int(i)].co for i in ids])
        return (d @ np.array(obj.matrix_world.to_3x3()).T / a["box_scale"]).astype(np.float32)

    def active(delta):
        return np.linalg.norm(delta, axis=1) * a["box_scale"] > 1e-5

    brow = native_delta("eyebrows_top")
    old = a["expr_deltas"][c.EXPR_TO_ID["brow_up"]]
    if not np.allclose(old, -native_delta("eyebrows_downward"), atol=2e-6):
        raise ValueError("Unexpected legacy brow source")
    brow_audit = {
        "legacy_active": int(active(old).sum()),
        "native_top_active": int(active(brow).sum()),
        "intersection": int((active(old) & active(brow)).sum()),
        "legacy_also_in_blink": int((active(old) & active(native_delta("blink"))).sum()),
        "recovered_key": "eyebrows_top",
        "recovered_field": "brow_up",
        "units": "canonical delta, not pose-approved",
    }
    sums = weights.sum(axis=1, keepdims=True)
    if np.any(sums <= 0):
        raise ValueError("Unbound source vertices")
    path = directory / "source_attributes.npz"
    c.atomic_save_npz(
        path,
        {
            "source_vid": ids,
            "uv0": uv0,
            "bone_id": bones,
            "weight": weights / sums,
            "neck_vid": np.array(ring, np.int32),
            "brow_up": brow,
        },
    )
    return {
        "file": path.name,
        "sha256": c.sha256_file(path),
        "source_mesh": obj.name,
        "native_uv": uv_name,
        "source_vertices_matched": len(ids),
        "faces_matched": len(uv0),
        "corners": int(valid.sum()),
        "lost_corners_at_1e_6": int((diff > 1e-6).sum()),
        "max_abs_uv_error": float(diff.max()),
        "bone_names": list(obj.vertex_groups.keys()),
        "neck_ring_size": len(ring),
        "neck_order": "CCW from +Z, minimum Y first",
        "component_quads": component_quads,
        "source_weights_renormalized": int((abs(sums - 1) > 1e-5).sum()),
        "source_min_weight_sum": float(sums.min()),
        "brow_up": brow_audit,
    }


def load_approved(directory):
    catalog = read_json(directory / "catalog.json")
    for field in (
        "production_approved",
        "commercial_rights_confirmed",
        "lineage_cleared",
    ):
        if catalog.get(field) is not True:
            raise PermissionError(f"Missing approval: {field}")
    if catalog.get("rights_id") == "owner_licensed_coloso_derivative_allowed":
        if catalog.get("source_sha256") != MINT_SHA:
            raise PermissionError("Not the registered OQ-05 Mint master")
    elif catalog.get("training_rights_confirmed") is not True:
        raise PermissionError("Missing approval: training_rights_confirmed")
    if catalog.get("archetype") != "anime_sheet" or catalog.get("rights_id") not in (
        "CC0-1.0",
        "CC-BY-4.0",
        "MIT",
        "owner_licensed_coloso_derivative_allowed",
    ):
        raise PermissionError("Unsupported M0 master or license")
    path = directory / "master.npz"
    if c.sha256_file(path) != catalog["master_sha256"]:
        raise ValueError("Master hash mismatch")
    a = c.load_npz_strict(path)
    c.validate_master_bundle(catalog, a)
    if set(a["face_slot"]) != set(range(5)):
        raise ValueError("Incomplete five-slot master")
    violations = budget(a["faces"], a["face_slot"])["violations"]
    if violations:
        raise ValueError(str(violations))
    delta, valid = c.map_named_channel_deltas(catalog["channels"], a["delta0"], len(a["V0"]))
    if not valid.all() or np.any(np.max(abs(delta), axis=(1, 2)) == 0):
        raise ValueError("Missing or inert controls")
    a["delta0"] = delta
    if not np.allclose(a["weight"].sum(axis=1), 1, atol=1e-5) or np.any(
        (a["bone_id"] < 0) & (a["weight"] > 0)
    ):
        raise ValueError("Invalid bone influences")
    if len(set(catalog["loop_names"])) != len(catalog["loop_names"]):
        raise ValueError("Duplicate loop labels")
    loops = dict(zip(catalog["loop_names"], np.split(a["loop_vid"], a["loop_offsets"][1:-1]), strict=True))
    neck = next(s for s in catalog["sockets"] if s["socket_id"] == "neck")
    if not np.array_equal(loops["neck"], neck["ring_order"]) or len(loops["neck"]) < 3:
        raise ValueError("Invalid neck binding")
    skin = a["faces"][a["face_slot"] == 0]
    edges = Counter()
    for row in skin:
        row = row[row >= 0]
        edges.update(tuple(sorted(pair)) for pair in zip(row, np.roll(row, 1)))
    ring = loops["neck"]
    if len(np.unique(ring)) != len(ring) or any(
        edges[tuple(sorted(pair))] != 1 for pair in zip(ring, np.roll(ring, 1))
    ):
        raise ValueError("Neck ring is not an ordered skin boundary")
    for feature in ("lid_l", "lid_r", "lip"):
        upper, lower = (loops[f"{arc}_{feature}"] for arc in ("upper", "lower"))
        if not np.array_equal(upper[[0, -1]], lower[[0, -1]]) or set(upper[1:-1]) & set(lower[1:-1]):
            raise ValueError(f"Inconsistent {feature} endpoints")
        for arc in (upper, lower):
            if (
                len(arc) < 3
                or len(np.unique(arc)) != len(arc)
                or any(
                    edges[tuple(sorted(pair))] != (2 if feature == "lip" else 1)
                    for pair in itertools.pairwise(arc)
                )
            ):
                raise ValueError(f"Invalid {feature} chain")
        if a["V0"][upper, 2].mean() <= a["V0"][lower, 2].mean():
            raise ValueError(f"Inverted {feature} labels")
    return catalog, a, loops
