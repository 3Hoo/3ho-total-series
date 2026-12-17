"""Blender 5.2 CPU intake of the pinned OQ-05 Mint source. No source scene is saved."""

import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import bmesh
import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "packages" / "total-core"))
from total_core.paths import resolve_licensed_artist_dir
from total_head import contracts as c
from total_head.assembly import masters

SOURCE = resolve_licensed_artist_dir() / "Character_Mint.blend"
SHA = masters.MINT_SHA
PARTS = {
    "Body.Face": 0,
    "Body": 0,
    "Body.Eye.L": 1,
    "Body.Eye.viewport.L": 1,
    "Body.Eye.R": 2,
    "Body.Eye.viewport.R": 2,
    "Body.Eyebrow": 3,
    "Body.mouth": 4,
}
KEYS = {
    "Blink_L": ["Eye.Close.L"],
    "Blink_R": ["Eye.Close.R"],
    "JawOpen": ["AAA"],
    "Smile_L": ["Mouth.Up.L", "Mouth.Out.L"],
    "Smile_R": ["Mouth.Up.R", "Mouth.Out.R"],
    "BrowUp": ["Eyebrow.Up.L", "Eyebrow.Up.R"],
}
GAZE = {
    "LookLeft": (-0.35, 0, 0),
    "LookRight": (0.35, 0, 0),
    "LookUp": (0, 0, 0.28),
    "LookDown": (0, 0, -0.28),
}
BONES = ["head", "neck", "eye.L", "eye.R", "ribs", "shoulder.L", "shoulder.R"]


def sample_source():
    if c.sha256_file(SOURCE) != SHA:
        raise ValueError("Requalify changed Mint source")
    bpy.ops.wm.open_mainfile(filepath=str(SOURCE), load_ui=False, use_scripts=False)
    objects = [bpy.data.objects[k] for k in PARTS]
    for obj in objects:
        for mod in obj.modifiers:
            if mod.type == "NODES":
                mod.show_viewport = False
            if mod.type == "SUBSURF":
                mod.levels = 1
        if obj.data.shape_keys:
            obj.data.shape_keys.animation_data_clear()
    target = bpy.data.objects["Mint.Armature"].pose.bones["eye.IK.center"]
    samples = defaultdict(list)
    for channel in (None, *c.EXPORT_CONTROL_CHANNELS):
        target.location = GAZE.get(channel, (0, 0, 0))
        for obj in objects:
            if obj.data.shape_keys:
                for key in obj.data.shape_keys.key_blocks[1:]:
                    key.value = float(key.name in KEYS.get(channel, ()))
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        for obj in objects:
            ev = obj.evaluated_get(graph)
            samples[obj.name].append(np.array([ev.matrix_world @ v.co for v in ev.data.vertices], np.float32))
    return {k: np.stack(v) for k, v in samples.items()}, graph


def edge_cycles(edges):
    links = defaultdict(list)
    for i, j in edges:
        links[i].append(j)
        links[j].append(i)
    if any(len(v) != 2 for v in links.values()):
        raise ValueError("Non-simple feature cycle")
    unseen = set(links)
    while unseen:
        path = [min(unseen)]
        unseen.remove(path[0])
        for v in path:
            for n in sorted(links[v]):
                if n in unseen:
                    path.append(n)
                    unseen.remove(n)
                    break
        yield path


def arcs(ring, xyz):
    x = xyz[ring, 0]
    rotated = np.roll(ring, -int(x.argmin())).tolist()
    i = int(xyz[rotated, 0].argmax())
    pair = [rotated[: i + 1], [rotated[0], *rotated[i:][::-1]]]
    return sorted(pair, key=lambda p: -xyz[p, 2].mean())


def feature_labels(bm, xyz):
    loops = {}
    borders = [(e.verts[0].index, e.verts[1].index) for e in bm.edges if e.is_boundary]
    for ring in edge_cycles(borders):
        center = xyz[ring].mean(axis=0)
        if center[2] < 1.26:
            loops["join"] = ring
        else:
            side = "l" if center[0] > 0 else "r"
            loops["upper_lid_" + side], loops["lower_lid_" + side] = arcs(ring, xyz)
    mouth = [
        (e.verts[0].index, e.verts[1].index)
        for e in bm.edges
        if len({f.material_index for f in e.link_faces}) > 1
    ]
    (ring,) = edge_cycles(mouth)
    loops["upper_lip"], loops["lower_lip"] = arcs(ring, xyz)
    return loops


def broad_rings(bm):
    # Refine complete opposite-edge strips across the broad forehead and cheeks, never the lid/neck borders.
    seen, chosen = set(), set()
    for start in bm.edges:
        if start in seen:
            continue
        strip = [start]
        seen.add(start)
        for edge in strip:
            for face in edge.link_faces:
                for opposite in face.edges:
                    if opposite not in seen and not set(edge.verts).intersection(opposite.verts):
                        seen.add(opposite)
                        strip.append(opposite)
        if not any(e.is_boundary for e in strip) and np.mean([e.calc_length() for e in strip]) > 0.014:
            chosen.update(strip)
    return chosen


def assemble(samples, graph):
    points, weights, faces, uvs, labels, materials = [], [], [], [], [], []
    spans = {}
    for name, slot in PARTS.items():
        obj = bpy.data.objects[name].evaluated_get(graph)
        mesh = obj.data
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bm.verts.ensure_lookup_table()
        xyz = samples[name][0]
        selected = list(bm.faces)
        strips = set()
        if name == "Body.Face":
            loops = feature_labels(bm, xyz)
            strips = broad_rings(bm)
        if name == "Body":
            first = {f for e in bm.edges if e.is_boundary for f in e.link_faces}
            selected = sorted(
                {g for f in first for e in f.edges for g in e.link_faces}, key=lambda f: f.index
            )
            join = loops.pop("join")
            join_xyz = np.stack([points[j][0] for j in join])
        indices = {}
        start = len(points)
        for i in sorted({v.index for f in selected for v in f.verts}):
            if name == "Body" and bm.verts[i].is_boundary:
                d = np.linalg.norm(join_xyz - xyz[i], axis=1)
                if d.min() > 2e-6:
                    raise ValueError("Neck interface drift")
                indices[i] = join[int(d.argmin())]
                continue
            indices[i] = len(points)
            points.append(samples[name][:, i])
            weight = np.zeros(len(BONES))
            for group in mesh.vertices[i].groups:
                bone = obj.vertex_groups[group.group].name
                if bone in BONES:
                    weight[BONES.index(bone)] = group.weight
            if weight.sum() == 0:
                if slot != 0:
                    raise ValueError("Unexpected unweighted secondary part")
                weight[BONES.index("neck")] = 1
            weights.append(weight / weight.sum())
        mids = {}
        for edge in sorted(strips, key=lambda e: e.index):
            i, j = [indices[v.index] for v in edge.verts]
            mids[edge] = len(points)
            points.append((points[i] + points[j]) * 0.5)
            weights.append((weights[i] + weights[j]) * 0.5)
        layer = bm.loops.layers.uv.active
        for f in selected:
            row = list(f.loops)
            cut = [i for i, l in enumerate(row) if l.edge in mids]
            if cut:
                row = row[cut[0] :] + row[: cut[0]]
            corners = [(indices[l.vert.index], np.array(l[layer].uv[:])) for l in row]
            children = [corners]
            if cut:
                mid = {
                    i: (mids[l.edge], (corners[i][1] + corners[(i + 1) % 4][1]) * 0.5)
                    for i, l in enumerate(row)
                    if l.edge in mids
                }
                if set(mid) == {0, 2}:
                    children = [
                        [corners[0], mid[0], mid[2], corners[3]],
                        [mid[0], corners[1], corners[2], mid[2]],
                    ]
                elif len(mid) == 4:
                    center = (len(points), np.mean([p[1] for p in corners], axis=0))
                    points.append(np.mean([points[p[0]] for p in corners], axis=0))
                    weights.append(np.mean([weights[p[0]] for p in corners], axis=0))
                    children = [[corners[i], mid[i], center, mid[(i - 1) % 4]] for i in range(4)]
                else:
                    raise ValueError("Incomplete loop cut")
            for child in children:
                faces.append([p[0] for p in child] + [-1] * (4 - len(child)))
                uvs.append([p[1] for p in child] + [[0.0, 0.0]] * (4 - len(child)))
                labels.append(slot)
                materials.append(mesh.materials[f.material_index].name)
        spans[name] = [start, len(points)]
        bm.free()
        if name == "Body":
            boundaries = {
                tuple(sorted((u, v)))
                for r in faces
                for u, v in zip(r, r[1:] + r[:1])
                if u >= start and v >= start
            }
            incidence = defaultdict(int)
            for r in faces:
                for u, v in zip(r, r[1:] + r[:1]):
                    incidence[tuple(sorted((u, v)))] += 1
            loops["neck"] = masters.neck_ring(
                [e for e in boundaries if incidence[e] == 1], np.stack(points)[:, 0]
            )
    states = np.stack(points, axis=1)
    box = c.fit_canonical_box(states[0])
    slots = np.array(labels, np.uint8)
    faces = np.array(faces, np.int32)
    weights = np.stack(weights)
    order = np.argsort(-weights, axis=1, kind="stable")[:, :4].astype(np.int32)
    w = np.take_along_axis(weights, order, axis=1)
    order[w == 0] = -1
    a = {
        "V0": box.to_canonical(states[0]),
        "faces": faces,
        "face_slot": slots,
        "uv0": np.array(uvs, np.float32),
        "delta0": ((states[1:] - states[0]) / box.scale).astype(np.float32),
        "bone_id": order,
        "weight": (w / w.sum(axis=1, keepdims=True)).astype(np.float32),
        "loop_offsets": np.cumsum([0, *map(len, loops.values())], dtype=np.int32),
        "loop_vid": np.concatenate(list(loops.values())).astype(np.int32),
    }
    return a, box, loops, spans, materials


PALETTE = {
    "Body.Skin": (0.93, 0.66, 0.53),
    "Body.Mouth": (0.26, 0.046, 0.055),
    "Body.Eyebrow": (0.055, 0.026, 0.044),
    "Eye.white": (0.96, 0.96, 0.95),
    "Eye.viewport": (0.038, 0.24, 0.19),
    "Eye.viewport.001": (0.96, 0.96, 0.95),
    "Body.mouth.white": (0.98, 0.94, 0.92),
    "Body.mouth.red": (0.63, 0.12, 0.13),
}


def save_source(a, materials, directory):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ids = {}
    for slot, name in enumerate(c.EXPORT_PART_SLOTS):
        mask = a["face_slot"] == slot
        rows = a["faces"][mask]
        vi = np.unique(rows[rows >= 0])
        ids[name] = vi.tolist()
        me = bpy.data.meshes.new(name)
        me.from_pydata(a["V0"][vi].tolist(), [], [np.searchsorted(vi, r[r >= 0]).tolist() for r in rows])
        me.update()
        obj = bpy.data.objects.new(name, me)
        bpy.context.collection.objects.link(obj)
        uv = me.uv_layers.new(name="UVMap")
        uv.data.foreach_set("uv", np.ascontiguousarray(a["uv0"][mask][rows >= 0]).ravel())
        semantic = np.asarray(materials)[mask].tolist()
        names = list(dict.fromkeys(semantic))
        for mat in names:
            material = bpy.data.materials.get(mat) or bpy.data.materials.new(mat)
            material.diffuse_color = (*PALETTE[mat], 1.0)
            me.materials.append(material)
        for poly, mat in zip(me.polygons, semantic, strict=True):
            poly.material_index = names.index(mat)
            poly.use_smooth = True
        for j, bone in enumerate(BONES):
            group = obj.vertex_groups.new(name=bone)
            for i, k in zip(*np.where(a["bone_id"][vi] == j)):
                group.add([int(i)], float(a["weight"][vi[i], k]), "REPLACE")
        obj.shape_key_add(name="Basis")
        for key, d in zip(c.EXPORT_CONTROL_CHANNELS, a["delta0"], strict=True):
            if np.max(abs(d[vi])) > 1e-7:
                kb = obj.shape_key_add(name=key, from_mix=False)
                kb.data.foreach_set("co", np.ascontiguousarray(a["V0"][vi] + d[vi]).ravel())
    bpy.ops.wm.save_as_mainfile(filepath=str(directory / "source.blend"))
    return ids


def register(directory):
    a, box, loops, spans, materials = assemble(*sample_source())
    budget = masters.budget(a["faces"], a["face_slot"])
    print("Budget", budget, flush=True)
    if budget["violations"]:
        raise ValueError(budget)
    socket = np.eye(4)
    socket[:3, 3] = box.to_world(a["V0"][loops["neck"]]).mean(0)
    sockets = [
        {
            "owner": "TotalBody",
            "mate": "TotalHead",
            "socket_id": "neck",
            "local_to_owner_m": socket.tolist(),
            "ring_order": loops["neck"],
            "tolerance_m": 0.001,
        }
    ]
    bindings = {
        "schema": c.INTENT_SCHEMA_V1,
        "target_engine": "unreal",
        "engine_status": "pending",
        "sockets": sockets,
        "cartoon": c.UNREAL_CARTOON_BINDING_DEFAULTS,
        "controls": list(c.EXPORT_CONTROL_CHANNELS),
        "gaze_driver": "baked_lattice_morph",
        "materials": sorted(set(materials)),
        "appearance": "slot diagnostic only",
        "center_m": box.center.tolist(),
        "scale_m": box.scale,
    }
    c.atomic_write_json(directory / "bindings.json", bindings)
    c.atomic_save_npz(directory / "master.npz", a)
    ids = save_source(a, materials, directory)
    catalog = {
        "schema": c.INTENT_SCHEMA_V1,
        "master_id": "mint_v1",
        "family_id": "coloso_minust_mint",
        "archetype": "anime_sheet",
        "rights_id": "owner_licensed_coloso_derivative_allowed",
        "production_approved": True,
        "commercial_rights_confirmed": True,
        "training_rights_confirmed": False,
        "lineage_cleared": True,
        "approval_scope": "OQ-05 master and binding derivative; not corpus training or raw redistribution",
        "source_asset": SOURCE.name,
        "source_sha256": SHA,
        "master_sha256": c.sha256_file(directory / "master.npz"),
        "bindings_sha256": c.sha256_file(directory / "bindings.json"),
        "source_blend_sha256": c.sha256_file(directory / "source.blend"),
        "topology_sha256": c.compute_topology_sha256(a["faces"], a["face_slot"]),
        "bone_names": BONES,
        "loop_names": list(loops),
        "sockets": sockets,
        "channels": list(c.EXPORT_CONTROL_CHANNELS),
        "object_vid": ids,
        "source_spans": spans,
        "native_keys": KEYS,
        "eye_ik_center_location": GAZE,
        "center_m": box.center.tolist(),
        "scale_m": box.scale,
        "budget": budget,
        "extraction": "evaluated level 1; joined two rows of Body neck; subdivided wide closed quad strips; corner UV inherited",
        "allowed_contacts": ["eyelash/lid", "iris/sclera", "inner lip/teeth"],
    }
    c.validate_master_bundle(catalog, a)
    c.atomic_write_json(directory / "catalog.json", catalog)
    masters.load_approved(directory)


if __name__ == "__main__":
    base = masters.ROOT / "runs/masters_v1"
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as folder:
        packet = Path(folder) / "mint_v1"
        packet.mkdir()
        register(packet)
        packet.rename(base / "mint_v1")
