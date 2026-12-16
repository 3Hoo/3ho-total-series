"""Blender 5.2 headless replay and independent CPU proof sheet for Stage-2."""

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.eval_stage1 import pose_set, uv_signed_area
from total_head import contracts as c

PARTS = ("Skin", "Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral")
CHANNELS = c.EXPORT_CONTROL_CHANNELS
MAPS = (*PARTS, "FaceSDF_Map", "ILM_Mask_Map")
OUT = ROOT / "runs/m6_stage2_eval"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def mesh(name, v, f, uv):
    import bpy

    data = bpy.data.meshes.new(name)
    data.from_pydata(v.tolist(), [], f.tolist())
    data.update()
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    data.polygons.foreach_set("use_smooth", np.ones(len(f), bool))
    data.attributes.new("_TH_VID", "FLOAT", "POINT").data.foreach_set(
        "value", np.arange(len(v), dtype=np.float32)
    )
    layer = data.uv_layers.new(name="UV0")
    layer.data.foreach_set("uv", np.ascontiguousarray(uv, np.float32).ravel())
    return obj


def unwrap(folder):
    import bpy

    from total_head.uv.relax_blender import bake_chart, relax

    bpy.ops.wm.read_factory_settings(use_empty=True)
    g = dict(np.load(folder / "skin.npz"))
    obj = mesh("Skin", g["v"], g["f"], g["uv"])
    uv, stats = relax(obj, g["seed"])
    chart = bake_chart(obj)
    before = uv_signed_area(g["uv"][:, [0, 1, 2, 0, 2, 3]].reshape(-1, 3, 2))
    after = uv_signed_area(uv[:, [0, 1, 2, 0, 2, 3]].reshape(-1, 3, 2))
    stats["new_uv_flips"] = int((before * after < 0).sum())
    stats["new_zero_uv"] = int(((abs(before) > 1e-12) & (abs(after) < 1e-12)).sum())
    if stats["new_uv_flips"] or stats["new_zero_uv"]:
        raise ValueError("Skin UV drift")
    np.savez(folder / "atlas.npz", uv=uv, chart=chart)
    c.atomic_write_json(folder / "uv.json", stats)


KEYS = (*CHANNELS, "LidArc_L", "LidArc_R")
ANGLES = (18.0, 12.0)


def coefficients(weights):
    result = np.zeros(len(KEYS))
    for k, v in weights.items():
        result[k] = v
    result[10:] = 4 * result[:2] * (1 - result[:2])
    for k, angle in zip((6, 8), np.deg2rad(ANGLES), strict=True):
        t = (result[k] - result[k + 1]) * angle
        pair = (1 - np.cos(t)) / (1 - np.cos(angle))
        skew = np.sin(t) / np.sin(angle)
        result[k : k + 2] = [(pair + skew) / 2, (pair - skew) / 2]
    return result


def gaze_drivers(root):
    import bpy

    for name in PARTS[1:3]:
        keys = bpy.data.objects[name].data.shape_keys.key_blocks
        for i in range(6, 10):
            key = keys[KEYS[i]]
            key.driver_remove("value")
            key.slider_min = -1
            driver = key.driver_add("value").driver
            for varname, idx in [("a", i), ("b", i ^ 1)]:
                var = driver.variables.new()
                var.name = varname
                var.type = "SINGLE_PROP"
                var.targets[0].id = root
                var.targets[0].data_path = '["' + KEYS[idx] + '"]'
            alpha = np.deg2rad(ANGLES[(i - 6) // 2])
            driver.expression = f"0.5*((1-cos((a-b)*{alpha}))/{1 - np.cos(alpha)}+sin((a-b)*{alpha})/{np.sin(alpha)})"


def author(folder, g):
    import bpy

    from total_head.export_blender import export_assembly
    from total_head.rig.assembly_blender import BONES, face_normals, neck_weights

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    scale = float(g["scale"])
    neck = g["v0"][g["neck"]].mean(0)
    arm = bpy.data.armatures.new("TotalHead")
    root = bpy.data.objects.new("TotalHead", arm)
    bpy.context.collection.objects.link(root)
    bpy.context.view_layer.objects.active = root
    root.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    for i, p in enumerate([neck, neck + [0, 0, 0.3], *g["centers"]]):
        b = arm.edit_bones.new(BONES[i])
        b.head = p * scale
        b.tail = (p + [0, 0, 0.22]) * scale
        if i:
            b.parent = arm.edit_bones[BONES[0 if i == 1 else 1]]
    bpy.ops.object.mode_set(mode="OBJECT")
    objects = []
    for j, name in enumerate(PARTS):
        v = g[f"v{j}"]
        uv = g[f"u{j}"]
        obj = mesh(name, v * scale, g[f"f{j}"], uv)
        data = obj.data
        layer = data.uv_layers.new(name="BakeUV")
        layer.data.foreach_set(
            "uv", np.ascontiguousarray(uv if j else g["chart"], np.float32).ravel()
        )
        if not j:
            np.save(folder / "custom.npy", face_normals(obj))
        obj.shape_key_add(name="Basis")
        for key, delta in zip(KEYS, g[f"k{j}"]):
            if not np.any(delta):
                continue
            kb = obj.shape_key_add(name=key, from_mix=False)
            kb.data.foreach_set(
                "co", np.ascontiguousarray((v + delta) * scale, np.float32).ravel()
            )
            if key.startswith("Look"):
                kb.slider_min = -1
        obj.parent = root
        obj.modifiers.new("TotalHead", "ARMATURE").object = root
        groups = [obj.vertex_groups.new(name=n) for n in BONES]
        if j:
            groups[j + 1 if j in (1, 2) else 1].add(list(range(len(v))), 1.0, "REPLACE")
        else:
            w = neck_weights(v, [e.vertices[:] for e in data.edges], g["neck"])
            for index, t in enumerate(w):
                if t:
                    groups[0].add([index], float(t), "REPLACE")
                if t < 1:
                    groups[1].add([index], float(1 - t), "REPLACE")
        objects.append(obj)
    images = {}
    for name in MAPS:
        img = bpy.data.images.load(str(folder / (name + ".png")))
        img.colorspace_settings.name = "Non-Color" if name in MAPS[-2:] else "sRGB"
        img.pack()
        images[name] = img
    export_assembly(objects, root, images, folder)
    bpy.ops.wm.open_mainfile(
        filepath=str(folder / "head.blend"), load_ui=False, use_scripts=False
    )
    gaze_drivers(bpy.data.objects["TotalHead"])
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "head.blend"))


def contacts(frame, triangles):
    from mathutils.bvhtree import BVHTree

    trees = []
    hits = {}
    for j, (q, tri) in enumerate(zip(frame, triangles, strict=True)):
        tree = BVHTree.FromPolygons(q.tolist(), tri.tolist(), all_triangles=True)
        for k, other in enumerate([*trees, tree]):
            pairs = tree.overlap(other)
            if k == j:
                pairs = [
                    (a, b)
                    for a, b in pairs
                    if a < b and not set(tri[a]).intersection(tri[b])
                ]
            if pairs:
                hits[PARTS[j] + "/" + PARTS[k]] = [len(pairs), list(pairs[0])]
        trees.append(tree)
    return hits


def audit(folder, g, kind):
    import bpy

    from tools.eval_m5_poc import check_triangulation, topology

    objects = [bpy.data.objects[n] for n in PARTS]
    root = next(ob for ob in bpy.context.scene.objects if ob.type == "ARMATURE")
    scale = float(g["scale"])
    custom = np.load(folder / "custom.npy")
    if kind == "blend":
        if bpy.context.scene.view_settings.view_transform != "Standard":
            raise ValueError("Color transform")
        for name in MAPS:
            img = bpy.data.images[name + ".png"]
            if (
                img.colorspace_settings.name
                != ("Non-Color" if name in MAPS[-2:] else "sRGB")
                or not img.packed_file
            ):
                raise ValueError("Map drift " + name)
    ids = []
    triangles = []
    atlas = []
    normal = []
    summary = {}
    err = 0.0
    for j, obj in enumerate(objects):
        data = obj.data
        if not any(m.type == "ARMATURE" for m in obj.modifiers):
            raise ValueError("Missing skin weights")
        v = g[f"v{j}"]
        f = g[f"f{j}"]
        ix = np.array([int(x.value) for x in data.attributes["_TH_VID"].data])
        if not np.array_equal(np.unique(ix), np.arange(len(v))):
            raise ValueError("Identity drift")
        ids.append(ix)
        data.calc_loop_triangles()
        tri = ix[np.array([t.vertices[:] for t in data.loop_triangles])]
        if kind == "blend" and not np.array_equal(
            ix[np.array([p.vertices[:] for p in data.polygons])], f
        ):
            raise ValueError("Quad drift")
        check_triangulation(f, tri)
        triangles.append(tri)
        summary[obj.name] = dict(quads=len(f), **topology(tri, v))
        loops = np.array([a.vertex_index for a in data.loops])
        n = np.zeros_like(v)
        n[ix[loops]] = np.array([x.vector[:] for x in data.corner_normals])
        if not j:
            normal_dot = float((custom * n).sum(1).min())
        normal.append(n)
        if len(data.uv_layers) != 2:
            raise ValueError("Missing corner layer")
        lookup = {
            (int(a), int(b)): 4 * k + i
            for k, face in enumerate(f)
            for i, (a, b) in enumerate(zip(face, np.roll(face, -1), strict=True))
        }
        lookup.update(
            {
                (int(a), int(b)): 4 * k + i
                for k, face in enumerate(f)
                for i, (a, b) in enumerate(zip(face, np.roll(face, -2), strict=True))
                if (int(a), int(b)) not in lookup
            }
        )
        corners = []
        for a, b, d in tri:
            candidates = [lookup.get((a, b)), lookup.get((b, d)), lookup.get((d, a))]
            row = next(
                i // 4
                for i in candidates
                if i is not None and {a, b, d}.issubset(f[i // 4])
            )
            corners.append([4 * row + int(np.argmax(f[row] == i)) for i in [a, b, d]])
        li = np.array([t.loops[:] for t in data.loop_triangles])
        for layer, expected in zip(
            data.uv_layers, [g[f"u{j}"], g[f"u{j}"] if j else g["chart"]], strict=True
        ):
            coords = np.array([x.uv[:] for x in layer.data])[li]
            err = max(
                err, float(np.max(abs(coords - expected.reshape(-1, 2)[corners])))
            )
        atlas.append(coords)
        actual = {x.name for x in data.shape_keys.key_blocks[1:]}
        expected = {key for key, k in zip(KEYS, g[f"k{j}"]) if np.any(k)}
        if actual != expected:
            raise ValueError((obj.name, actual, expected))
        for key in data.shape_keys.key_blocks[1:]:
            if key.name.startswith("Look"):
                key.slider_min = -1
    frames = []
    errors = []
    collisions = {}
    leak = 0.0
    neck = 0.0
    degenerate = 0
    labels = []
    for label, weights in pose_set():
        labels.append(label)
        coeff = coefficients(weights)
        if kind == "blend":
            for k, name in enumerate(CHANNELS):
                root[name] = weights.get(k, 0.0)
            root.update_tag()
        else:
            for obj in objects:
                for key in obj.data.shape_keys.key_blocks[1:]:
                    key.value = float(coeff[KEYS.index(key.name)])
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        frame = []
        for j, obj in enumerate(objects):
            ev = obj.evaluated_get(graph)
            xyz = np.empty((len(ids[j]), 3), "f")
            ev.data.vertices.foreach_get("co", xyz.ravel())
            transform = np.array(ev.matrix_world)
            xyz = (xyz @ transform[:3, :3].T + transform[:3, 3]) / scale
            rest = g[f"v{j}"]
            delta = g[f"k{j}"]
            expected = rest + np.einsum("i,ijk->jk", coeff[: len(delta)], delta)
            errors.append(float(np.max(abs(expected[ids[j]] - xyz))))
            q = np.empty_like(rest)
            q[ids[j]] = xyz
            frame.append(q)
            a, b, d = q[triangles[j]].transpose(1, 0, 2)
            degenerate += int(
                (np.linalg.norm(np.cross(b - a, d - a), axis=1) < 1e-11).sum()
            )
            if label in ("Blink_L:1.0", "Blink_R:1.0") and j in (0, 3):
                opposite = (rest[:, 0] < 0) if weights.get(0) else (rest[:, 0] > 0)
                leak = max(
                    leak, float(np.max(abs(q[opposite] - frames[0][j][opposite])))
                )
        frames.append(frame)
        hits = contacts(frame, triangles)
        if hits:
            collisions[label] = hits
        neck = max(
            neck,
            float(
                np.linalg.norm(frame[0][g["neck"]] - g["socket"], axis=1).max()
                * scale
                * 1000
            ),
        )
    np.savez(
        folder / (kind + ".npz"),
        frames=np.array([np.vstack(frame) for frame in frames]),
        tri=np.vstack([t + sum(map(len, normal[:i])) for i, t in enumerate(triangles)]),
        part=np.repeat(np.arange(5), list(map(len, triangles))),
        uv=np.vstack(atlas),
        n=np.vstack(normal),
        labels=labels,
    )
    return {
        "parts": summary,
        "poses": len(frames),
        "max_pose_error": max(errors),
        "max_neck_mm": neck,
        "blink_leak": leak,
        "degenerate": degenerate,
        "nonmanifold": sum(r["nonmanifold"] for r in summary.values()),
        "custom_normal_min_dot": normal_dot,
        "max_uv_error": err,
        "contacts": collisions,
    }


def blender(folder):
    import struct

    import bpy

    g = dict(np.load(folder / "parts.npz"))
    author(folder, g)
    bpy.ops.wm.open_mainfile(
        filepath=str(folder / "head.blend"), load_ui=False, use_scripts=False
    )
    report = {"blend": audit(folder, g, "blend")}
    bpy.ops.wm.read_factory_settings(use_empty=True)
    raw = (folder / "head.glb").read_bytes()
    doc = json.loads(raw[20 : 20 + struct.unpack_from("<I", raw, 12)[0]])
    if len(doc["materials"]) != 5 or any(
        "KHR_materials_unlit" not in m["extensions"] for m in doc["materials"]
    ):
        raise ValueError("Unlit material drift")
    bpy.ops.import_scene.gltf(
        filepath=str(folder / "head.glb"), merge_vertices=False, disable_bone_shape=True
    )
    report["glb"] = audit(folder, g, "glb")
    c.atomic_write_json(folder / "audit.json", report)


def project(v, yaw, size, span=2.14, focus=(0, 0)):
    angle = np.deg2rad(yaw)
    x, y, z = v.T
    pts = np.c_[
        x * np.cos(angle) + y * np.sin(angle), -z, y * np.cos(angle) - x * np.sin(angle)
    ]
    pts[:, :2] -= focus
    pts[:, :2] += span / 2
    return pts * size / span


def optics(folder, kind):
    from total_head.texture.albedo import rasterize

    a = dict(np.load(folder / (kind + ".npz")))
    g = dict(np.load(folder / "skin.npz"))
    faces = a["tri"]
    part = a["part"]
    holes = []
    size = 1024
    for side in ["l", "r"]:
        lid = np.r_[g["upper_lid_" + side], g["lower_lid_" + side][-2:0:-1]]
        p = project(a["frames"][0, lid], 0, size)
        cap = np.vstack([p, p.mean(0)])
        edge = np.arange(len(lid))
        idx, _, _ = rasterize(
            cap,
            np.c_[edge, np.roll(edge, -1), np.full(len(edge), len(edge))],
            size,
            size,
        )
        holes.append(idx >= 0)
    leak = 0
    gap = 0
    visible = []
    worst = {}
    for label, v in zip(a["labels"], a["frames"], strict=True):
        closed = [
            label.startswith(("Blink_" + s + ":1.", "Blink_" + s + "+"))
            or label == "BilateralBlink"
            for s in ("L", "R")
        ]
        if not (any(closed) or label.startswith("Look")):
            continue
        owner, _, _ = rasterize(project(v, 0, size), faces, size, size)
        slot = np.where(owner >= 0, part[owner], -1)
        for j in range(2):
            pixels = int((slot == j + 1).sum())
            if closed[j]:
                leak = max(leak, pixels)
                if pixels:
                    worst[label] = pixels
            else:
                visible.append(pixels)
                gap = max(gap, int(np.sum(holes[j] & ~np.isin(slot, [j + 1, 3]))))
    return {
        "closed_exposed_optics_px": leak,
        "open_gap_px": gap,
        "min_visible_px": min(visible),
        "failures": worst,
        "view": "1024x1024 orthographic front; full projected lid aperture",
    }


class Review:
    def __init__(self, folder, d):
        from PIL import Image

        self.a = dict(np.load(folder / "glb.npz"))
        self.g = dict(np.load(folder / "skin.npz"))
        self.d = d
        self.maps = [
            np.asarray(Image.open(folder / (name + ".png")))[:, :, :3] for name in MAPS
        ]

    def panel(
        self, yaw, label=None, light=32, mode="npr", size=544, span=2.13, focus=(0, 0)
    ):
        from PIL import Image

        from total_head.retopo_m6.surface_slide_skin import unit
        from total_head.texture.albedo import rasterize
        from total_head.texture.face_sdf import shade

        a = self.a
        if mode == "source":
            v = self.d["hp_vertices"]
            tri = self.d["hp_triangles"]
            n = self.d["hp_normals"]
            n = np.where((np.sum(n * (v - [0, 0.1, 0]), 1) < 0)[:, None], -n, n)
        elif mode == "wire":
            from total_head.retopo_m6.parametric_organs import tris

            v = a["frames"][0]
            tri = tris(self.g["f"])
            n = a["n"]
        else:
            if label == "Smile_LR":
                v = smile_frame(a)
            else:
                v = a["frames"][0 if label is None else list(a["labels"]).index(label)]
            tri = a["tri"]
            n = a["n"]
            if mode == "clay":
                tri = tri[a["part"] == 0]
        pix = project(v, yaw, size, span, focus)
        idx, bary, _ = rasterize(pix, tri, size, size)
        canvas = np.empty((size, size, 3), np.uint8)
        canvas[:] = [37, 44, 52]
        mask = idx >= 0
        ids = idx[mask]
        k = bary[mask]
        if mode == "npr":
            uv = np.einsum("ij,ijk->ik", k, a["uv"][ids])
            colors = np.zeros((len(ids), 3))
            for i in range(5):
                sel = a["part"][ids] == i
                tex = self.maps[i]
                u, w = (uv[sel] * len(tex)).astype(int).clip(0, len(tex) - 1).T
                color = tex[-1 - w, u].astype(float)
                if i == 0:
                    threshold = self.maps[5][-1 - w, u, int(light < 0)] / 255
                    ilm = self.maps[6][-1 - w, u, 0] / 255
                    shadow = (1 - shade(threshold, light)) * ilm
                    color *= (1 - shadow[:, None] * [0.38, 0.48, 0.36]) ** (1 / 2.2)
                colors[sel] = color
        else:
            normal = unit(np.einsum("ij,ijk->ik", k, n[tri[ids]]))
            theta = np.deg2rad(yaw)
            key = np.array(
                [
                    -0.46 * np.cos(theta) + 0.66 * np.sin(theta),
                    -0.46 * np.sin(theta) - 0.66 * np.cos(theta),
                    0.59,
                ]
            )
            diffuse = np.clip(normal @ key, 0, 1)
            colors = np.array([229, 218, 208]) * (0.50 + 0.48 * diffuse[:, None])
            if mode == "wire":
                screen = pix[tri[ids], :2]
                edge = screen[:, [1, 2, 0]] - screen[:, [2, 0, 1]]
                area = abs(
                    edge[:, 0, 0] * edge[:, 1, 1] - edge[:, 0, 1] * edge[:, 1, 0]
                )
                dist = (
                    k * area[:, None] / np.maximum(np.linalg.norm(edge, axis=2), 1.0e-6)
                )
                dist[np.arange(len(ids)), 1 + ids % 2] = 100
                ink = np.clip(dist.min(1) - 0.18, 0, 1)[:, None]
                colors = ink * colors + (1 - ink) * [27, 36, 43]
        canvas[mask] = np.clip(colors, 0, 255).astype(np.uint8)
        return Image.fromarray(canvas)


def sheet(folder, d):
    from PIL import Image, ImageDraw, ImageFont

    view = Review(folder, d)
    gap = 12
    size = 544
    pad = 32
    top = 100
    sheet = Image.new(
        "RGB",
        (2 * pad + 3 * size + 2 * gap, top + 5 * (size + 52) + size // 2 + 70),
        (19, 25, 32),
    )
    draw = ImageDraw.Draw(sheet)

    def text(x, y, label, bold=False, sz=19):
        draw.text(
            (x, y),
            label,
            font=ImageFont.truetype(
                str(__import__("total_core.paths", fromlist=["resolve_system_font"]).resolve_system_font(("segoeuib" if bold else "segoeui") + ".ttf")), sz
            ),
            fill=(118, 228, 201) if bold else (227, 233, 239),
        )

    text(pad, 16, "M6    /    STYLE B     +     SURFACE SLIDE", True, 31)
    text(
        pad,
        60,
        "Stage-1 packet   /   1,738 Skin quads   /   GLB replay   /   CPU orthographic, Standard sRGB    •    0.22 m",
        sz=18,
    )
    for row, (title, mode, panels) in enumerate(
        [
            (
                "01    STAGE 1      /      High-poly source",
                "source",
                [(0, 0), (37, 0), (90, 0)],
            ),
            (
                "02    STAGE 2      /      Skin only    •    custom normals",
                "clay",
                [(0, 0), (37, 0), (90, 0)],
            ),
            (
                "03    EDGE FLOW      /      orbit    •    lips    •    ear",
                "wire",
                [(0, 0), (0, 0), (80, 0)],
            ),
            (
                "04    ASSEMBLED      /      emerald optics + swept ink",
                "npr",
                [(0, 30), (37, 30), (90, 30)],
            ),
            (
                "05    FACE SDF      /      -45°                                      0°                                                           +45°",
                "npr",
                [(0, -45), (0, 0), (0, 45)],
            ),
        ]
    ):
        y = top + row * (size + 52)
        text(pad, y, title, True)
        for j, (yaw, angle) in enumerate(panels):
            span, focus = (
                [(0.65, (0.285, 0.028)), (0.69, (0, 0.432)), (0.69, (0.14, 0.055))][j]
                if mode == "wire"
                else (2.13, (0, 0))
            )
            panel = view.panel(yaw, light=angle, mode=mode, span=span, focus=focus)
            sheet.paste(panel, (pad + j * (size + gap), y + 34))
    y = top + 5 * (size + 52)
    for j, (name, label) in enumerate(
        [
            ("Neutral", None),
            ("Blink L", "Blink_L:1.0"),
            ("Blink L + R", "BilateralBlink"),
            ("Jaw open", "JawOpen:1.0"),
            ("Smile L + R", "Smile_LR"),
            ("Look left", "LookLeft:1.0"),
        ]
    ):
        x = pad + j * (size // 2 + gap // 2)
        text(x, y, name, True)
        panel = view.panel(0, label, span=1.43, focus=(0, 0.18))
        sheet.paste(
            panel.resize((size // 2 - 1, size // 2 - 1), Image.Resampling.LANCZOS),
            (x, y + 34),
        )
    sheet.save(folder / "sheet.png")


def smile_frame(a):
    labels = list(a["labels"])
    return (
        sum(a["frames"][labels.index("Smile_" + s + ":1.0")] for s in "LR")
        - a["frames"][0]
    )


def visual_checks(folder, a):
    from PIL import Image

    from total_head.texture.albedo import rasterize

    rest = a["frames"][0]
    smile = smile_frame(a)
    teeth = {}
    profile = {}
    cards = np.asarray(Image.open(folder / "Eyebrow_Eyelash.png"))[:, :, :3]
    for yaw in (-90, -65, -37, 0, 37, 65, 90):
        face, _, _ = rasterize(project(smile, yaw, 1024), a["tri"], 1024, 1024)
        ids = face[face >= 0]
        u = a["uv"][ids, :, 0].mean(1)
        # Oral atlas strips: cavity, upper arch, lower arch, tongue.
        teeth[str(yaw)] = int(np.sum((a["part"][ids] == 4) & (u > 0.25) & (u < 0.75)))
        if abs(yaw) != 90:
            continue
        face, bary, _ = rasterize(project(rest, yaw, 1024), a["tri"], 1024, 1024)
        visible = face >= 0
        slots = a["part"][face]
        mask = visible & (slots == 3)
        uv = np.einsum("ij,ijk->ik", bary[mask], a["uv"][face[mask]])
        x, y = (uv * len(cards)).astype(int).clip(0, len(cards) - 1).T
        white = np.all(cards[-1 - y, x] >= 220, axis=1)
        # In +-90 deg side profile, a flush anime cornea naturally occupies the
        # open notch between upper and lower lids, but must NEVER protrude
        # forward (-Y) past the upper eyelid front margin!
        side_key = "l" if yaw < 0 else "r"
        with np.load(folder / "skin.npz") as sk_lid:
            lid_front_y = float(rest[sk_lid["upper_lid_" + side_key], 1].min())
        eye_slot = 1 if yaw < 0 else 2
        eye_vis = visible & (slots == eye_slot)
        protrude = 0
        if np.any(eye_vis):
            pts3d = np.einsum("ij,ijk->ik", bary[eye_vis], rest[a["tri"][face[eye_vis]]])
            protrude = int((pts3d[:, 1] < lid_front_y - 0.002).sum())
        profile[str(yaw)] = int(white.sum() + protrude)

    with np.load(folder / "skin.npz") as skin:
        exterior = skin["f"][~skin["inside"]]
    x, y, z = rest[exterior].mean(1).T
    mouth = exterior[(abs(x) < 0.34) & (y < -0.37) & (abs(z + 0.435) < 0.117)]
    folds = 0
    for frame in [*a["frames"], smile]:
        q = frame[mouth]
        edges = np.roll(q, -1, 1) - q
        normals = np.cross(edges, np.roll(edges, 1, 1))
        folded = np.sum(normals * np.roll(normals, 2, 1), axis=2) <= 0
        folds += int(folded.any(1).sum())
    return {
        "smile_lr_teeth_px": teeth,
        "profile_white_or_optic_px": profile,
        "mouth_exterior_quads": len(mouth),
        "mouth_folded_quad_poses": folds,
    }


def measure(folder, kind):
    from total_head.texture.albedo import rasterize

    a = dict(np.load(folder / (kind + ".npz")))
    g = dict(np.load(folder / "parts.npz"))
    info = optics(folder, kind)
    info.update(visual_checks(folder, a))
    side = {}
    for yaw in (-90, -65, -37, 0, 37, 65, 90):
        v = a["frames"][list(a["labels"]).index("BilateralBlink")]
        own, _, _ = rasterize(project(v, yaw, 1024), a["tri"], 1024, 1024)
        ix = own[own >= 0]
        slots = a["part"][ix]
        return_face = (slots == 3) & (a["uv"][ix, 0, 0] > 0.60)
        side[str(yaw)] = int(np.sum(np.isin(slots, [1, 2]) | return_face))
    info["bilateral_multiview_px"] = side
    info["closed_exposed_optics_px"] = max(
        info["closed_exposed_optics_px"], *side.values()
    )
    offset = len(g["v0"])
    rigid = 0.0
    radii = []
    for j, center in enumerate(g["centers"]):
        v = a["frames"][:, offset : offset + len(g[f"v{j + 1}"])] - center
        offset += v.shape[1]
        dist = np.linalg.norm(v, axis=2)
        rigid = max(rigid, float(np.ptp(dist, axis=0).max()))
        radii.append(float(dist[0].max()))
    info["gaze_radial_drift"] = rigid
    info["globe_max_radius"] = radii
    info["requested_radius"] = g["radius"].tolist()
    info["active_channels"] = [
        name
        for name in CHANNELS
        if np.max(
            abs(a["frames"][list(a["labels"]).index(name + ":1.0")] - a["frames"][0])
        )
        > 1.0e-5
    ]
    return info


def passed(report):
    if (
        report["surface"]["p95_over_D"] > 0.015
        or report["uv"]["new_uv_flips"]
        or report["uv"]["new_zero_uv"]
        or report["FaceSDF"]["monotonic_violations"]
        or report["projection"]["max_exterior_luma_deviation"] > 0.10
    ):
        return False
    for kind in ("blend", "glb"):
        row = report[kind]
        if (
            row["poses"] != 62
            or row["nonmanifold"]
            or row["contacts"]
            or row["degenerate"]
            or row["blink_leak"]
            or row["max_neck_mm"] > 1e-4
        ):
            return False
        if (
            row["max_pose_error"] > 2.0e-6
            or row["custom_normal_min_dot"] < 0.999
            or row["max_uv_error"] > 1e-6
        ):
            return False
        if (
            row["closed_exposed_optics_px"]
            or row["open_gap_px"]
            or any(row["smile_lr_teeth_px"].values())
            or any(row["profile_white_or_optic_px"].values())
            or not row["mouth_exterior_quads"]
            or row["mouth_folded_quad_poses"]
            or row["min_visible_px"] == 0
            or row["gaze_radial_drift"] > 2.0e-6
        ):
            return False
        if not np.allclose(
            row["globe_max_radius"], row["requested_radius"], atol=1.0e-6
        ):
            return False
        if (
            set(row["parts"]) != set(PARTS)
            or tuple(row["active_channels"]) != CHANNELS
            or row["parts"]["Skin"]["quads"] != 1738
        ):
            return False
    return True


def publish(folder, d):
    report = read(folder / "build.json")
    report.update(read(folder / "audit.json"))
    for kind in ("blend", "glb"):
        report[kind].update(measure(folder, kind))
    report["engine_status"] = "pending"
    report["quad_fraction"] = 1.0
    report["total_quads"] = sum(
        item["quads"] for item in report["blend"]["parts"].values()
    )
    report["geometry_source"] = {
        "Skin": "Mint v1 graph, loops and corner UV only; curve harmonic initialization, tangential masked-BVH projection and signed corner fairing",
        "organs": "parametric, no artist part vertex or face reuse",
        "eye_clearance": "Packet centers and polar radii, narrowed temporal and nasal walls; medial conjunctival return on stationary lid apparatus",
        "distance": "directed area samples, non-cuff Skin to Stage-1 triangles with no dome vertices",
    }
    report["scope"] = (
        "Single StyleB Stage-1 fixture, Blender 5.2 reopen plus factory-empty GLB reimport. CPU proof sheet; GLB unlit albedo with external toon bindings. Not an Unreal validation."
    )
    report["passed"] = passed(report)
    sheet(folder, d)
    bindings = {
        "controls": CHANNELS,
        "bones": ["neck", "head", "eye.L", "eye.R"],
        "blend": "TotalHead custom properties drive shape keys; Blender Standard, emission preview",
        "glb": "Apply matching morph names across meshes. For each gaze axis enable negative morph weights; never linearly blend the endpoint rotations.",
        "uv": {"UV0": "source corners", "BakeUV": "TEXCOORD_1"},
        "gaze": {
            "yaw": ["LookLeft", "LookRight", 18],
            "pitch": ["LookUp", "LookDown", 12],
            "formula": "a=radians(degrees); t=a*(positive-negative); common=(1-cos(t))/(1-cos(a)); skew=sin(t)/sin(a); positive_weight=(common+skew)/2; negative_weight=(common-skew)/2",
            "scope": "single-axis sweeps; compose simultaneous axes with eye bones instead",
        },
        "correctives": {
            "LidArc_" + s: "4*Blink_" + s + "*(1-Blink_" + s + ")" for s in ("L", "R")
        },
        "textures": {
            name + ".png": ("Non-Color" if name in MAPS[-2:] else "sRGB")
            for name in MAPS
        },
        "shadow": "FaceSDF_Map R for +X, G for -X; multiply linear albedo by mix(1, [0.62,0.52,0.64], ILM.R*(1-smoothstep(-.025,.025,threshold-abs(azimuth_deg)/180)))",
        "materials": "KHR_materials_unlit",
        "engine_status": "pending",
    }
    c.atomic_write_json(folder / "bindings.json", bindings)
    files = [
        "head.blend",
        "head.glb",
        "bindings.json",
        "interfaces.npz",
        "sheet.png",
        *[name + ".png" for name in MAPS],
    ]
    asset = {
        "stage1": report["stage1"],
        "packet_sha256": report["packet_sha256"],
        "parts": PARTS,
        "meters_per_unit": 1,
        "engine_status": "pending",
        "review_required": True,
        "roundtrip_passed": report["passed"],
        "sha256": {name: c.sha256_file(folder / name) for name in files},
    }
    c.atomic_write_json(folder / "asset.json", asset)
    report["asset_sha256"] = c.sha256_file(folder / "asset.json")
    c.atomic_write_json(folder / "report.json", report)
    if not report["passed"]:
        raise ValueError("Stage-2 audit failed; see report.json")
    return report


def main():
    from total_head.retopo_m6 import assemble_m6 as build

    build.assemble(OUT)
    build.blender(OUT, "roundtrip")
    _, d = build.load_packet(build.PACKET)
    publish(OUT, d)
    print(OUT / "report.json")


if __name__ == "__main__":
    if "--" in sys.argv:
        mode, path = sys.argv[sys.argv.index("--") + 1 :]
        if mode == "uv":
            unwrap(Path(path))
        else:
            blender(Path(path))
    else:
        main()
