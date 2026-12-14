"""Create an editable Blender file from predictions alone. Run with --factory-startup."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from total_head.direct.lid_mix import install, masks


def build(folder):
    meta = json.loads((folder / "head.json").read_text(encoding="utf8"))
    with np.load(folder / "head.npz", allow_pickle=False) as z:
        controls = z["control_vertices"]
        faces = z["faces_local"]
        lid = z.get("lid")
        radius = z.get("radius")
        uv = z.get("uv")
    ri = 0
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene["credits"] = json.dumps(meta.get("training_credits", meta["credit"]))
    scene["changes"] = meta["changes"]
    scene["status"] = meta["status"]
    scene["center"] = meta["center"]
    scene["scale_to_source"] = meta["scale"]
    for label in meta["poses"][1:]:
        scene[label] = float(label == meta["pose"])
        scene.id_properties_ui(label).update(
            min=0.0, max=1.0, default=0.0, description=f"TotalHead {label}"
        )
    i = j = 0
    for name, n, m in meta["parts"]:
        xyz = controls[:, i : i + n]
        if m:
            geom = bpy.data.meshes.new(name)
            geom.from_pydata(
                xyz[0].tolist(),
                [],
                [row[row >= 0].tolist() for row in faces[j : j + m]],
            )
            if geom.validate():
                raise ValueError(f"Invalid source prediction {name}")
            geom.update()
            geom.polygons.foreach_set("use_smooth", np.ones(m, dtype=bool))
            if uv is not None and name not in meta.get("uv_missing", []):
                layer = geom.uv_layers.new(name="Predicted")
                layer.data.foreach_set(
                    "uv",
                    np.ascontiguousarray(uv[j : j + m][faces[j : j + m] >= 0]).ravel(),
                )
        else:
            geom = bpy.data.curves.new(name, "CURVE")
            geom.dimensions = "3D"
            if radius is not None:
                geom.bevel_depth = float(radius.max())
                geom.bevel_resolution = 0
            offset = 0
            for count in meta["curves"][name]:
                spline = geom.splines.new("POLY")
                spline.points.add(count - 1)
                pos = np.ones((count, 4), dtype=np.float32)
                pos[:, :3] = xyz[0, offset : offset + count]
                spline.points.foreach_set("co", pos.ravel())
                if radius is not None:
                    spline.points.foreach_set(
                        "radius", radius[ri : ri + count] / geom.bevel_depth
                    )
                    ri += count
                offset += count
        obj = bpy.data.objects.new(name, geom)
        scene.collection.objects.link(obj)
        if name == "Skin" and lid is not None:
            for col, group in enumerate(meta["lid_groups"]):
                vg = obj.vertex_groups.new(name=group)
                for idx in np.flatnonzero(lid[:, col] > 1e-4):
                    vg.add([int(idx)], float(lid[idx, col]), "REPLACE")
        if "canthus" in meta:
            if name in ("Lash.L", "Lash.R"):
                for index, ids in enumerate(meta["canthus"]["roots"][name[-1]], 1):
                    obj.vertex_groups.new(name=f"Root.{index:02d}").add(
                        ids, 1.0, "REPLACE"
                    )
            if name == "Skin":
                for side_index, side in enumerate(("R", "L")):
                    obj.vertex_groups.new(name="Margin." + side).add(
                        list(range(n - 18 + 9 * side_index, n - 9 + 9 * side_index)),
                        1.0,
                        "REPLACE",
                    )
        obj.shape_key_add(name="Basis", from_mix=False)
        for label, v in zip(meta["poses"][1:], xyz[1:], strict=True):
            key = obj.shape_key_add(name=label, from_mix=False)
            key.data.foreach_set("co", np.ascontiguousarray(v).ravel())
            key.value = float(meta["pose"] == label)
            driver = key.driver_add("value").driver
            driver.type = "AVERAGE"
            prop = driver.variables.new()
            prop.type = "SINGLE_PROP"
            prop.targets[0].id_type = "SCENE"
            prop.targets[0].id = scene
            prop.targets[0].data_path = f'["{label}"]'
        if name == "Skin":
            install(obj, scene, meta, xyz, masks(meta, faces, lid))
        i += n
        j += m
    dest = folder / "head.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(dest))
    bpy.ops.wm.open_mainfile(filepath=str(dest), load_ui=False)
    report = {}
    ri = 0
    i = j = 0
    for name, n, m in meta["parts"]:
        obj = bpy.data.objects[name]
        geom = obj.data
        if m:
            actual = np.asarray(
                [
                    tuple(p.vertices) + (-1,) * (4 - len(p.vertices))
                    for p in geom.polygons
                ]
            )
            if not np.array_equal(actual, faces[j : j + m]):
                raise ValueError(f"Connectivity drift on {name}")
            if uv is not None and name not in meta.get("uv_missing", []):
                loops = np.empty((len(geom.loops), 2), np.float32)
                geom.uv_layers["Predicted"].data.foreach_get("uv", loops.ravel())
                if not np.array_equal(loops, uv[j : j + m][actual >= 0]):
                    raise ValueError(f"UV drift on {name}")
        elif [len(s.points) for s in geom.splines] != meta["curves"][name]:
            raise ValueError(f"Strand break on {name}")
        if not m and radius is not None:
            actual = np.array(
                [p.radius * geom.bevel_depth for s in geom.splines for p in s.points]
            )
            if np.max(np.abs(actual - radius[ri : ri + n])) > 1e-8:
                raise ValueError(f"Strand radius drift on {name}")
            ri += n
        if name == "Skin" and lid is not None:
            actual = np.zeros_like(lid)
            for v in geom.vertices:
                for w in v.groups:
                    if w.group < actual.shape[1]:
                        actual[v.index, w.group] = w.weight
            if np.abs(actual - lid).max() > 1.01e-4:
                raise ValueError("Lid group drift")
        err = []
        native = geom.shape_keys.key_blocks
        if [key.name for key in native][: len(meta["poses"])] != [
            "Basis",
            *meta["poses"][1:],
        ]:
            raise ValueError("Unexpected channels")
        for p in range(len(meta["poses"])):
            key = native[p]
            a = np.empty((n, 3), np.float32)
            key.data.foreach_get("co", a.ravel())
            err.append(float(np.abs(a - controls[p, i : i + n]).max()))
        if len(err) != len(controls) or max(err) > 1e-6:
            raise ValueError(f"Control drift on {name}")
        report[name] = {
            "max_error": max(err),
            "faces": m,
            "points": n,
            "controls": len(err) - 1,
        }
        i += n
        j += m
    (folder / "roundtrip.json").write_text(
        json.dumps(report, indent=2), encoding="utf8"
    )
    # Replay scene controls after reloading from disk, with auto-execution off.
    scene = bpy.context.scene
    replay = {}
    for idx, label in enumerate(meta["poses"]):
        for value in [1.0] if idx == 0 else [0.25, 0.5, 0.75, 1.0]:
            for channel in meta["poses"][1:]:
                scene[channel] = value if channel == label else 0.0
            scene.update_tag()
            bpy.context.view_layer.update()
            deps = bpy.context.evaluated_depsgraph_get()
            offset = 0
            maximum = 0.0
            for name, n, m in meta["parts"]:
                obj = bpy.data.objects[name].evaluated_get(deps)
                if m:
                    coords = np.empty((n, 3), np.float32)
                    obj.data.vertices.foreach_get("co", coords.ravel())
                    truth = (1 - value) * controls[
                        0, offset : offset + n
                    ] + value * controls[idx, offset : offset + n]
                    maximum = max(maximum, float(np.abs(coords - truth).max()))
                offset += n
            if maximum > 2e-6:
                raise ValueError(
                    f"Evaluated driver mismatch at {label} {value}: {maximum}"
                )
            replay[f"{label}@{value}"] = maximum
    (folder / "driver_replay.json").write_text(
        json.dumps(replay, indent=2), encoding="utf8"
    )
    print("Roundtrip", folder, len(report))


for path in sys.argv[sys.argv.index("--") + 1 :]:
    build(Path(path).resolve())
