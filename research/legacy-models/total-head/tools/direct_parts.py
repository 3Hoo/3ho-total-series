"""Separate predicted anatomy at existing edges. Blender 5.2, after direct_blend.py."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.direct.lid_mix import compound, evaluate, install, masks


def bands(meta, faces):
    import hashlib

    # Follow the artist's concentric quad strips, before any RL splits.
    path = Path(__file__).resolve().parents[1] / "runs/direct/vincent/topology.npz"
    with np.load(path, allow_pickle=False) as z:
        base = z["faces"]
    digest = hashlib.sha256(base.astype("<i8").tobytes()).hexdigest()
    if digest != "d0660eed32f21457f10db6093fd5bd7eb6a10ac07810a2ea12498c9a200145ec":
        raise ValueError("Wrong strip atlas")
    plan = meta.get("ring_policy", {})
    parents = plan.get("parents", [])
    if len(faces) != 2908 + len(parents) or plan.get("base_digest", digest) != digest:
        raise ValueError("Wrong refinement lineage")
    base = base[:2908]
    directed = {}
    for i, row in enumerate(base):
        ids = row[row >= 0]
        for j, x in enumerate(ids):
            directed[ids[j - 1], x] = (i, j)

    def strip(start, j, count):
        found = []
        i = start
        for _ in range(count):
            if base[i, 3] < 0 or i in found:
                raise ValueError("Unexpected artist strip")
            found.append(i)
            i, j = directed[base[i, j], base[i, j - 1]]
            j = (j + 2) % 4
        if i != start:
            raise ValueError("Open strip")
        return found

    lineage = np.r_[np.arange(2908), np.asarray(parents, dtype=int)]
    lips = np.isin(
        lineage, [i for seed in (1425, 1426, 1685, 1723) for i in strip(seed, 1, 28)]
    )
    lids = np.isin(lineage, strip(1437, 0, 20) + strip(2226, 1, 20))
    rim = np.isin(lineage, strip(1568, 0, 20) + strip(2356, 1, 20))
    return lips, lids, rim


def partition(faces, weights, meta):
    valid = faces >= 0
    scores = (weights[faces.clip(0)] * valid[:, :, None]).sum(1) / valid.sum(1)[:, None]
    role = np.where(scores.max(1) > 0.5, scores.argmax(1) + 1, 0)
    lips, lids, rim = bands(meta, faces)
    role[(role == 5) | (role == 6) | rim] = 0
    role[lips] = scores[lips, 4:6].argmax(1) + 5
    role[lids] = scores[lids, :4].argmax(1) + 1
    # Find connected face sets, rejecting ambiguous cuts or non-manifold rims.
    neighbors = [[] for _ in faces]
    edge = {}
    for i, row in enumerate(faces):
        ids = row[row >= 0]
        for j, x in enumerate(ids):
            e = tuple(sorted((int(x), int(ids[j - 1]))))
            if e in edge:
                a = edge[e]
                if a < 0:
                    raise ValueError("Non-manifold edge")
                if role[a] == role[i]:
                    neighbors[a].append(i)
                    neighbors[i].append(a)
                edge[e] = -1
            else:
                edge[e] = i
    parts = {}
    untouched = set(range(len(faces)))
    while untouched:
        i = min(untouched)
        stack = [i]
        selected = []
        while stack:
            k = stack.pop()
            if k in untouched:
                untouched.remove(k)
                stack.extend(neighbors[k])
                selected.append(k)
        selected = np.array(sorted(selected))
        # On this reviewed layout the outer skin alone touches the neck cut.
        r = int(role[i])
        if r == 0 and not any(edge[e] in set(selected) for e in edge if edge[e] >= 0):
            r = 8
        if r in parts:
            raise ValueError("Disconnected part")
        rows = faces[selected]
        edges = np.vstack(
            [
                np.column_stack((v, np.roll(v, 1)))
                for row in rows
                for v in [row[row >= 0]]
            ]
        )
        pair, count = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
        if np.any(np.bincount(pair[count == 1].ravel()) > 2):
            raise ValueError("Pinched boundary")
        parts[r] = selected
    if set(parts) != set(range(9)):
        raise ValueError("Incomplete anatomy")
    return parts


def shared_normals(source):
    tree = bpy.data.node_groups.new("Read welded corner normals", "GeometryNodeTree")
    for io in ("INPUT", "OUTPUT"):
        tree.interface.new_socket(
            name="Geometry", in_out=io, socket_type="NodeSocketGeometry"
        )

    def node(kind, x, y):
        item = tree.nodes.new(kind)
        item.location = (x, y)
        return item

    link = tree.links.new
    src = node("GeometryNodeObjectInfo", -640, 150)
    src.inputs["Object"].default_value = source
    normal = node("GeometryNodeInputNormal", -640, -140)
    index = node("GeometryNodeInputNamedAttribute", -640, -300)
    index.data_type = "INT"
    index.inputs["Name"].default_value = "source_corner"
    sample = node("GeometryNodeSampleIndex", -360, 10)
    sample.data_type = "FLOAT_VECTOR"
    sample.domain = "CORNER"
    link(src.outputs["Geometry"], sample.inputs["Geometry"])
    link(normal.outputs["Normal"], sample.inputs["Value"])
    link(index.outputs["Attribute"], sample.inputs["Index"])
    assign = node("GeometryNodeSetMeshNormal", -90, 230)
    assign.mode = "FREE"
    assign.domain = "CORNER"
    link(node("NodeGroupInput", -360, 300).outputs[0], assign.inputs["Mesh"])
    link(sample.outputs["Value"], assign.inputs["Custom Normal"])
    link(assign.outputs[0], node("NodeGroupOutput", 180, 230).inputs[0])
    return tree


def build(folder):
    bpy.ops.wm.open_mainfile(filepath=str(folder / "head.blend"), load_ui=False)
    scene = bpy.context.scene
    meta = json.loads((folder / "head.json").read_text(encoding="utf8"))
    sheet = meta.get("archetype") == "anime_sheet" and meta["id"] == "komachi"
    if not sheet and (
        meta["id"] != "vincent-v1"
        or meta["lid_groups"]
        != [
            "Lid.Upper.L",
            "Lid.Lower.L",
            "Lid.Upper.R",
            "Lid.Lower.R",
            "Lip.Upper",
            "Lip.Lower",
            "Tongue",
        ]
    ):
        raise ValueError("Unsupported skin semantics")
    _, n, m = meta["parts"][0]
    with np.load(folder / "head.npz", allow_pickle=False) as z:
        f = z["faces_local"][:m]
        w = z["lid"]
        uv = z["uv"][:m]
        v = z["control_vertices"][:, :n]
    if sheet:
        role = np.asarray(meta["skin_region"])
        extension = meta.get("cranial")
        extra = 0
        if extension:
            rings = extension["topology_policy"]["inserted"]
            if (
                len(rings) > 2
                or len(set(rings)) != len(rings)
                or not set(rings) <= set(range(4))
            ):
                raise ValueError("Unsupported crown actions")
            if (extension["crown_quads"], extension["neck_quads"]) != (
                420 + 56 * len(rings),
                96,
            ) or np.any(role[2392 : 2392 + 516 + 56 * len(rings)]):
                raise ValueError("Wrong posterior partition")
            extra = 516 + 56 * len(rings)
        margin = 10 if "canthus" in meta else 0
        if margin and role[2392 + extra :].tolist() != [4] * 10 + [2] * 10:
            raise ValueError("Unexpected lid margins")
        if role.shape != (m,) or not np.array_equal(
            np.bincount(role),
            [2096 + extra, 12, 16 + margin, 12, 16 + margin, 36, 36, 168],
        ):
            raise ValueError("Unrecognized layered facial partition")
        regions = {r: np.flatnonzero(role == r) for r in range(8)}
    else:
        regions = partition(f, w, meta)
    blink_mask = masks(meta, f, w)
    names = ["Skin", *meta["lid_groups"], "Mouth.Inner"]
    source = bpy.data.objects["Skin"]
    source.name = "Rig.Welded"
    source.hide_set(True)
    source.hide_render = True
    source.hide_select = True
    normal_tree = shared_normals(source)
    corner = np.full_like(f, -1)
    corner[f >= 0] = np.arange((f >= 0).sum())
    report = {}
    for r, label in enumerate(names):
        sel = regions[r]
        t = f[sel]
        good = t >= 0
        ids = np.unique(t[good])
        mesh = bpy.data.meshes.new(label)
        mesh.from_pydata(
            v[0, ids].tolist(),
            [],
            [np.searchsorted(ids, row[row >= 0]).tolist() for row in t],
        )
        if mesh.validate():
            raise ValueError("Invalid part")
        mesh.update()
        mesh.polygons.foreach_set("use_smooth", np.ones(len(t), dtype=bool))
        mesh.uv_layers.new(name="Predicted").data.foreach_set(
            "uv", np.ascontiguousarray(uv[sel][good]).ravel()
        )
        for key, domain, data in [
            ("source_corner", "CORNER", corner[sel][good]),
            ("source_face", "FACE", sel),
            ("source_vertex", "POINT", ids),
        ]:
            mesh.attributes.new(key, "INT", domain).data.foreach_set(
                "value", np.ascontiguousarray(data, dtype=np.int32)
            )
        obj = bpy.data.objects.new(label, mesh)
        scene.collection.objects.link(obj)
        obj.shape_key_add(name="Basis", from_mix=False)
        for i, pose in enumerate(meta["poses"][1:], 1):
            key = obj.shape_key_add(name=pose, from_mix=False)
            key.data.foreach_set("co", np.ascontiguousarray(v[i, ids]).ravel())
            driver = key.driver_add("value").driver
            driver.type = "AVERAGE"
            prop = driver.variables.new()
            prop.type = "SINGLE_PROP"
            prop.targets[0].id_type = "SCENE"
            prop.targets[0].id = scene
            prop.targets[0].data_path = f'["{pose}"]'
        if blink_mask is not None:
            install(obj, scene, meta, v[:, ids], blink_mask[ids])
        obj.modifiers.new("Continuous normals", "NODES").node_group = normal_tree
        report[label] = {"vertices": len(ids), "faces": len(t)}
    scene["changes"] += (
        " Separate face regions along original edges with shared controls. Hidden source supplies normals."
    )
    scene["input_credit"] = meta.get("input_credit", "")
    scene["input_source"] = meta.get("input_source", "")
    from mathutils import Quaternion

    palette = {
        "Skin": (0.65, 0.55, 0.47),
        "Lid.Upper": (0.10, 0.48, 0.49),
        "Lid.Lower": (0.35, 0.76, 0.7),
        "Brow": (0.12, 0.075, 0.065),
        "Eye": (0.88, 0.89, 0.86),
        "Lash": (0.05, 0.025, 0.04),
        "Iris": (0.14, 0.36, 0.53),
        "Highlight": (0.98, 0.98, 0.99),
        "Cornea": (0.09, 0.23, 0.31),
        "Lip.Upper": (0.64, 0.135, 0.14),
        "Lip.Lower": (0.89, 0.33, 0.21),
        "Teeth": (0.93, 0.86, 0.68),
        "Mouth.Inner": (0.15, 0.025, 0.03),
        "Tongue": (0.63, 0.17, 0.31),
    }
    for obj in scene.objects:
        if obj != source:
            obj.color = (
                *next(
                    rgb for name, rgb in palette.items() if obj.name.startswith(name)
                ),
                1.0,
            )
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                space = area.spaces.active
                space.shading.type = "SOLID"
                space.shading.color_type = "OBJECT"
                space.overlay.show_floor = False
                space.overlay.show_cursor = False
                space.overlay.show_axis_x = False
                space.overlay.show_axis_y = False
                space.region_3d.view_rotation = Quaternion((1, 0, 0), np.pi / 2)
                space.region_3d.view_location = (0, 0, 0)
                space.region_3d.view_distance = 3.35
                space.region_3d.view_perspective = "ORTHO"
    path = folder / "parts.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    check(folder, names, meta, report, f, uv, v, blink_mask)
    if "--preview" in sys.argv:
        preview(folder, meta)


def preview(folder, meta):
    scene = bpy.context.scene
    for k in meta["poses"][1:]:
        scene[k] = 0.0
    scene.update_tag()
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 8
    scene.cycles.use_denoising = True
    scene.render.resolution_x = scene.render.resolution_y = 540
    scene.render.resolution_percentage = 100
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.color = (0.035, 0.05, 0.075)
    for obj in scene.objects:
        if obj.hide_render:
            continue
        mat = bpy.data.materials.new(obj.name)
        mat.use_nodes = True
        shader = mat.node_tree.nodes.get("Principled BSDF")
        shader.inputs["Base Color"].default_value = obj.color
        shader.inputs["Roughness"].default_value = 0.58
        obj.data.materials.append(mat)
    camera = bpy.data.objects.new("Portrait", bpy.data.cameras.new("Lens"))
    scene.collection.objects.link(camera)
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 2.27
    camera.location = (0.82, -6, 0.12)
    camera.rotation_euler = (-camera.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera
    for xyz, power in [((-3, -4, 4), 520), ((3, -3, 1), 220), ((1, 2, 3), 500)]:
        obj = bpy.data.objects.new("Studio", bpy.data.lights.new("Softbox", "AREA"))
        scene.collection.objects.link(obj)
        obj.location = xyz
        obj.rotation_euler = (-obj.location).to_track_quat("-Z", "Y").to_euler()
        obj.data.energy = power
        obj.data.size = 3.0
    scene.render.filepath = str(folder / "parts.png")
    bpy.ops.render.render(write_still=True)


def field(seq, key, width=1, dtype=np.int32):
    result = np.empty((len(seq), width), dtype=dtype)
    seq.foreach_get(key, result.ravel())
    return result if width > 1 else result.ravel()


def check(folder, names, meta, report, f, uv, v, blink_mask):
    scene = bpy.context.scene
    src = bpy.data.objects["Rig.Welded"]
    seen = np.zeros(len(f), int)
    mapping = {}
    for name in names:
        mesh = bpy.data.objects[name].data
        ids, sel, corners = [
            field(mesh.attributes["source_" + k].data, "value")
            for k in ("vertex", "face", "corner")
        ]
        np.add.at(seen, sel, 1)
        np.testing.assert_array_equal(
            field(mesh.polygons, "loop_total"), (f[sel] >= 0).sum(1)
        )
        np.testing.assert_array_equal(
            ids[field(mesh.loops, "vertex_index")], f[sel][f[sel] >= 0]
        )
        np.testing.assert_array_equal(
            field(mesh.uv_layers["Predicted"].data, "uv", 2, np.float32),
            uv[sel][f[sel] >= 0],
        )
        mapping[name] = ids, corners
    if not (seen == 1).all():
        raise ValueError("Face coverage")
    keys = meta["poses"][1:]
    tests = [np.zeros(len(keys)), *np.eye(len(keys)), *(np.eye(len(keys)) * 0.5)]
    tests.append(np.array([0.6, 0.6, 0.35, 0.2, 0.2, 0.15, 0.0, 0.0, 0.0, 0.1, 0.1]))
    if blink_mask is not None or meta.get("archetype") == "anime_sheet":
        tests.extend(compound(391534, 20))
        tests.extend(compound(190621, 32))
    error = angle = seam = 0.0
    for weights in tests:
        for key, value in zip(keys, weights, strict=True):
            scene[key] = float(value)
        scene.update_tag()
        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        welded = src.evaluated_get(deps).data
        expected = evaluate(v, weights, blink_mask)
        normals = field(welded.corner_normals, "vector", 3, np.float32)
        coords = np.full_like(v[0], np.nan)
        for name, (ids, corners) in mapping.items():
            part = bpy.data.objects[name].evaluated_get(deps).data
            points = field(part.vertices, "co", 3, np.float32)
            if not np.isfinite(points).all():
                raise ValueError(name)
            matched = np.isfinite(coords[ids, 0])
            if matched.any():
                seam = max(
                    seam, float(np.abs(coords[ids[matched]] - points[matched]).max())
                )
            coords[ids] = points
            actual = field(part.corner_normals, "vector", 3, np.float32)
            drift = np.linalg.norm(actual - normals[corners], axis=1)
            if not np.isfinite(drift).all():
                raise ValueError("Non-finite normals")
            angle = max(angle, float(drift.max()))
        if not np.isfinite(coords).all():
            raise ValueError("Incomplete vertex coverage")
        error = max(error, float(np.abs(coords - expected).max()))
    print("CHECK", folder, error, seam, angle, flush=True)
    if error > 2e-6 or seam > 1e-6 or angle > 1e-3:
        raise ValueError("Split drift")
    result = {
        "parts": report,
        "states": len(tests),
        "max_position_error": error,
        "max_seam_gap": seam,
        "max_normal_vector_error": angle,
        "source_faces": len(f),
        "exact_uv": True,
    }
    (folder / "parts.json").write_text(json.dumps(result, indent=2), encoding="utf8")


if __name__ == "__main__":
    for item in sys.argv[sys.argv.index("--") + 1 :]:
        if item != "--preview":
            build(Path(item).resolve())
