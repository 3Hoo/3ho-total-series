"""Blender round-trip on direct T8 evidence; comparison only reads M4 geometry."""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from total_head import contracts as c

OUT = ROOT / "runs/m5_poc_eval"
INPUT = ROOT / "runs/m5_constructive_packets"
BASE = ROOT / "runs/m4_identity_socket_eval"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def pose_set(parts):
    names = sorted(set().union(*(p.moves for p in parts)))
    closed = {}
    poses = {"Neutral": {}}
    for key in names:
        if key.endswith(".Blink"):
            arc = key.replace(".Blink", ".Arc")
            for w in [0.25, 0.50, 0.75, 1.0]:
                weights = {key: w}
                if arc in names:
                    weights[arc] = 4 * w * (1 - w)
                poses[f"{key}:{w}"] = weights
            closed[key] = 1.0
        elif not key.endswith(".Arc"):
            poses[key] = {key: 1.0}
    poses["AllClosed"] = closed
    return poses


def prepare(folder, meta, d):
    from total_head.constructive.assemble_m5 import assemble

    parts, eyes, chart = assemble(meta, d)
    data = {}
    specs = []
    for j, p in enumerate(parts):
        specs.append({"name": p.name, "keys": list(p.moves), "color": p.color.tolist()})
        data[f"p{j}"] = p.v.astype("f")
        data[f"f{j}"] = p.f.astype("i")
        data[f"d{j}"] = np.asarray(list(p.moves.values()), "f")
        if p.normals is not None:
            data[f"n{j}"] = p.normals.astype("f")
        if p.atlas is not None:
            data[f"a{j}"] = p.atlas
            data[f"u{j}"] = p.uv.astype("f")
    np.savez_compressed(folder / "geometry.npz", **data)
    spec = {
        "parts": specs,
        "poses": pose_set(parts),
        "socket_count": sum(int(e.mode > 0) for e in eyes),
        "chart": {"yaw_rad": float(chart.yaw), "scale": float(chart.scale), "offset": chart.offset.tolist()},
        "num_packet_brows": int(meta["num_brows"]),
        "amodal_brows": [
            p.name
            for p in parts
            if p.name.startswith("Brow_")
            and (
                int(p.name[5:]) >= len(d["brow_amodal_completed"])
                or d["brow_amodal_completed"][int(p.name[5:])]
            )
        ],
        "lash_aligned_strokes": [p.name for p in parts if p.name.startswith("Brow_") and len(p.moves) > 1],
        "vertical": [e.vertical for e in eyes],
        "atlas_restations": [e.i for e in eyes if e.restated],
        "sdf_fit_abs_median": float(np.median(chart.sdf.residual)),
        "sdf_fit_abs_p95": float(np.percentile(chart.sdf.residual, 95)),
        "neck_ring_3d": d["neck_ring_3d"].tolist(),
    }
    c.atomic_write_json(folder / "replay.json", spec)


def topology(faces, vertices, skin=False):
    from collections import Counter

    edges = Counter((i, j) for face in faces for i, j in zip(face, np.roll(face, -1), strict=True))
    boundary = [(i, j) for i, j in edges if (j, i) not in edges]
    links = [{} for _ in range(len(vertices))]
    for face in faces:
        for i, v in enumerate(face):
            links[v][face[i - 1]] = face[(i + 1) % len(face)]
    broken = 0
    for link in links:
        starts = link.keys() - set(link.values())
        if not link or len(starts) > 1:
            broken += 1
            continue
        head = next(iter(starts or link))
        while head in link:
            head = link.pop(head)
        broken += bool(link)
    result = {"nonmanifold": sum(n != 1 for n in edges.values()) + broken, "boundary": len(boundary)}
    if skin:
        val = np.bincount(np.array(faces).ravel(), minlength=len(vertices))
        interior = np.ones(len(vertices), bool)
        if boundary:
            interior[np.asarray(boundary).ravel()] = False
        x, y, z = vertices.T
        front = (y < -0.28) & (abs(x) < 0.59) & (z > -0.64) & (z < 0.59) & interior
        result.update(
            front_vertices=int(front.sum()),
            front_valence_3=int(np.sum(front & (val == 3))),
            front_valence_ge7=int(np.sum(front & (val >= 7))),
            front_valence_4_fraction=float(np.mean(val[front] == 4)),
        )
    return result


def author(folder, spec, g):
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.view_settings.view_transform = "Standard"
    for j, part in enumerate(spec["parts"]):
        name = part["name"]
        v = g[f"p{j}"]
        f = g[f"f{j}"]
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(v.tolist(), [], f.tolist())
        if mesh.validate():
            raise ValueError(name)
        mesh.polygons.foreach_set("use_smooth", np.ones(len(f), bool))
        mesh.attributes.new("_TH_VID", "FLOAT", "POINT").data.foreach_set(
            "value", np.arange(len(v), dtype="f")
        )
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = (*(np.array(part["color"]) ** 2.2), 1.0)
        if f"u{j}" in g:
            uv = mesh.uv_layers.new(name="EyeAtlas")
            uv.data.foreach_set("uv", g[f"u{j}"][f].ravel())
            img = bpy.data.images.new(name + ".rgba", 128, 128, alpha=True)
            img.file_format = "PNG"
            img.pixels.foreach_set((g[f"a{j}"][::-1].astype("f") / 255).ravel())
            img.pack()
            mat.use_nodes = True
            mat.surface_render_method = "DITHERED"
            tree = mat.node_tree
            tex = tree.nodes.new("ShaderNodeTexImage")
            tex.image = img
            tex.extension = "CLIP"
            bsdf = tree.nodes.get("Principled BSDF")
            for port, slot in [("Color", "Base Color"), ("Alpha", "Alpha")]:
                tree.links.new(tex.outputs[port], bsdf.inputs[slot])
        mesh.materials.append(mat)
        if f"n{j}" in g:
            mesh.normals_split_custom_set_from_vertices(g[f"n{j}"].tolist())
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        if part["keys"]:
            obj.shape_key_add(name="Basis")
            for key, delta in zip(part["keys"], g[f"d{j}"], strict=True):
                shape = obj.shape_key_add(name=key, from_mix=False)
                shape.data.foreach_set("co", (v + delta).ravel())
    controls = bpy.data.objects["TotalCranium"]
    for obj in bpy.context.scene.objects:
        if not obj.data.shape_keys:
            continue
        for key in obj.data.shape_keys.key_blocks[1:]:
            name = key.name.removesuffix(".Arc") + ".Blink" if key.name.endswith(".Arc") else key.name
            if name not in controls:
                controls[name] = 0.0
                controls.id_properties_ui(name).update(min=0.0, max=1.0)
            driver = key.driver_add("value").driver
            var = driver.variables.new()
            var.name = "w"
            var.type = "SINGLE_PROP"
            var.targets[0].id = controls
            var.targets[0].data_path = f'["{name}"]'
            driver.expression = "4*w*(1-w)" if key.name.endswith(".Arc") else "w"
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "head.blend"))


def audit(folder, spec, g, kind):
    import bpy

    scene = bpy.context.scene
    names = [s["name"] for s in spec["parts"]]
    if set(names) != {o.name for o in scene.objects if o.type == "MESH"}:
        raise ValueError("Object drift")
    objects = [scene.objects[n] for n in names]
    offsets = np.cumsum([0, *[len(g[f"p{i}"]) for i in range(len(names))]])
    ids = []
    triangles = []
    normals = []
    atlas = {}
    nm = 0
    n_dot = 1.0
    uv_err = 0.0
    for j, obj in enumerate(objects):
        mesh = obj.data
        v = g[f"p{j}"]
        raw = np.array([a.value for a in mesh.attributes["_TH_VID"].data])
        ix = raw.astype(int)
        if not np.array_equal(raw, ix) or not np.array_equal(np.unique(ix), np.arange(len(v))):
            raise ValueError("Lost vertex identity")
        ids.append(ix)
        mesh.calc_loop_triangles()
        tri = ix[np.array([t.vertices[:] for t in mesh.loop_triangles])]
        triangles.append(tri)
        nm += topology(tri, v)["nonmanifold"]
        quads = g[f"f{j}"]
        if kind == "blend":
            if any(len(f.vertices) != 4 for f in mesh.polygons) or not np.array_equal(
                ix[np.array([q.vertices[:] for q in mesh.polygons])], quads
            ):
                raise ValueError("Quad drift")
        else:
            check_triangulation(quads, tri)
        if not j:
            skin = topology(quads, v, True)
            if skin["boundary"] != 16 + 32 * spec["socket_count"]:
                raise ValueError("Skin boundary")
        keys = [] if not mesh.shape_keys else [key.name for key in mesh.shape_keys.key_blocks[1:]]
        if set(keys) != set(spec["parts"][j]["keys"]):
            raise ValueError(f"Missing morph {obj.name}")
        loops = np.array([a.vertex_index for a in mesh.loops])
        vn = np.asarray([a.vector[:] for a in mesh.corner_normals])
        if f"n{j}" in g:
            n_dot = min(n_dot, float((vn * g[f"n{j}"][ix[loops]]).sum(1).min()))
        normal = np.zeros_like(v)
        normal[ix[loops]] = vn
        normals.append(normal)
        if f"u{j}" in g:
            uv = np.array([item.uv[:] for item in mesh.uv_layers[0].data])
            uv_err = max(uv_err, float(np.max(abs(uv - g[f"u{j}"][ix[loops]]))))
            texture = next(n for n in mesh.materials[0].node_tree.nodes if n.type == "TEX_IMAGE")
            rgba = np.array(texture.image.pixels[:]).reshape(128, 128, 4)[::-1]
            if not texture.outputs["Alpha"].is_linked:
                raise ValueError("Alpha not wired")
            atlas[f"a{j}"] = np.rint(rgba * 255).astype("uint8")
            if np.max(abs(rgba[:, :, 3] - g[f"a{j}"][:, :, 3] / 255)) > 0.01:
                raise ValueError("Atlas alpha mismatch")
    frames = []
    leak = {}
    errors = []
    activity = {}
    degenerate = 0
    neck = 0.0
    for label, weights in spec["poses"].items():
        if kind == "blend":
            controls = objects[0]
            for name in tuple(controls.keys()):
                if name.startswith(("Eye_", "Brow_")):
                    controls[name] = weights.get(name, 0.0)
            controls.update_tag()
        else:
            for obj in objects:
                if obj.data.shape_keys:
                    for k in obj.data.shape_keys.key_blocks[1:]:
                        k.value = weights.get(k.name, 0.0)
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        frame = []
        for j, obj in enumerate(objects):
            ev = obj.evaluated_get(graph)
            xyz = np.empty((len(ids[j]), 3), "f")
            ev.data.vertices.foreach_get("co", xyz.ravel())
            mat = np.array(ev.matrix_world)
            xyz = xyz @ mat[:3, :3].T + mat[:3, 3]
            rest = g[f"p{j}"]
            expected = rest.copy()
            for k, d in zip(spec["parts"][j]["keys"], g[f"d{j}"], strict=True):
                expected += weights.get(k, 0) * d
            errors.append(float(np.max(abs(expected[ids[j]] - xyz))))
            decoded = np.empty_like(rest)
            decoded[ids[j]] = xyz
            frame.append(decoded)
            a, b, c0 = decoded[triangles[j]].transpose(1, 0, 2)
            degenerate += int((np.linalg.norm(np.cross(b - a, c0 - a), axis=1) < 1.0e-11).sum())
        frames.append(np.vstack(frame))
        neck = max(neck, float(np.max(abs(frame[0][:16] - spec["neck_ring_3d"]))))
        if label.endswith(".Blink:1.0"):
            key = label.split(":")[0]
            other = [
                float(np.max(abs(p - g[f"p{j}"])))
                for j, p in enumerate(frame)
                if names[j].startswith("Eye_") and names[j].split(".")[0] != key.split(".")[0]
            ]
            for alt, delta in zip(spec["parts"][0]["keys"], g["d0"], strict=True):
                if alt.endswith(".Blink") and key != alt:
                    mask = np.linalg.norm(delta, axis=-1) > 0
                    other.append(float(np.max(abs((frame[0] - g["p0"])[mask]))))
            leak[key] = max(other, default=0.0)
            activity[key] = float(np.max(abs(frames[-1] - frames[0])))
    if kind == "glb":
        np.savez_compressed(
            folder / "frames.npz",
            frames=np.array(frames),
            tri=np.vstack([t + offsets[i] for i, t in enumerate(triangles)]),
            offsets=offsets,
            part=np.repeat(np.arange(len(names)), list(map(len, triangles))),
            normals=np.vstack(normals),
            **atlas,
        )
    return dict(
        pose_count=len(frames),
        max_error=max(errors),
        nonmanifold=nm,
        degenerate=degenerate,
        **{k: v for k, v in skin.items() if k != "nonmanifold"},
        neck_max=neck,
        blink_leak=leak,
        activity=activity,
        min_normal_dot=n_dot,
        max_uv_error=uv_err,
        atlas_count=len(atlas),
        source_quads=sum(len(g[f"f{j}"]) for j in range(len(names))),
        faces="quads" if kind == "blend" else "verified two triangles per authored quad",
    )


def check_triangulation(q, tri):
    def oriented(t):
        i = int(np.argmin(t))
        return t[i], t[(i + 1) % 3], t[(i + 2) % 3]

    lookup = {
        oriented(t): (i, b)
        for i, (a, b0, c0, d) in enumerate(q)
        for b, t in enumerate([(a, b0, c0), (a, c0, d), (b0, c0, d), (b0, d, a)])
    }
    bits = np.zeros(len(q), np.uint8)
    for t in tri:
        i, half = lookup[oriented(t)]
        bits[i] |= 1 << half
    if len(tri) != 2 * len(q) or not np.isin(bits, [3, 12]).all():
        raise ValueError("Corrupt triangulation or winding")


def blender(folder):
    import bpy

    g = c.load_npz_strict(folder / "geometry.npz")
    spec = read(folder / "replay.json")
    author(folder, spec, g)
    bpy.ops.wm.open_mainfile(filepath=str(folder / "head.blend"), load_ui=False, use_scripts=False)
    result = {"blend": audit(folder, spec, g, "blend")}
    for obj in bpy.context.scene.objects:
        if obj.data.shape_keys:
            for k in obj.data.shape_keys.key_blocks[1:]:
                k.driver_remove("value")
                k.value = 0.0
    bpy.context.view_layer.update()
    bpy.ops.export_scene.gltf(
        filepath=str(folder / "head.glb"),
        export_format="GLB",
        export_morph=True,
        export_attributes=True,
        export_apply=False,
        export_animations=False,
    )
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(
        filepath=str(folder / "head.glb"), merge_vertices=False, disable_bone_shape=True
    )
    result["glb"] = audit(folder, spec, g, "glb")
    c.atomic_write_json(folder / "audit.json", result)


def run_blender(folder, script=__file__):
    user = OUT / "blender_cpu"
    user.mkdir(exist_ok=True, parents=True)
    env = dict(os.environ, BLENDER_USER_RESOURCES=str(user), BLENDER_USER_EXTENSIONS=str(user / "extensions"))
    with (folder / "blender.log").open("w") as log:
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
                str(script),
                "--",
                str(folder),
            ],
            cwd=ROOT,
            check=True,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )


def packet(row):
    path = ROOT / Path(row["packet_dir"].replace(chr(92), "/"))
    meta = read(path / "constructive.json")
    if (
        c.sha256_file(path / "constructive.npz") != meta["payload_sha256"]
        or c.sha256_file(ROOT / meta["source_image"]) != meta["image_sha256"]
    ):
        raise ValueError("Packet hash mismatch")
    return meta, c.load_npz_strict(path / "constructive.npz")


def generate(pair):
    root, row = pair
    folder = root / row["packet_id"]
    folder.mkdir(parents=True, exist_ok=True)
    prepare(folder, *packet(row))
    run_blender(folder)


def baseline(name, work):
    from tools import eval_same_face_identity as m4

    published = ROOT / read(BASE / "report.json")["run"] / name
    if published.is_dir():
        return published
    folder = work / "m4" / name
    if not (folder / "frames.npz").exists():
        folder.mkdir(parents=True, exist_ok=True)
        meta, data, *_ = m4.packet(name)
        parts, info = m4.dyn.assemble(meta, data)
        c.atomic_write_json(folder / "packet.json", meta)
        m4.save_inputs(folder, parts, info)
        run_blender(folder, m4.__file__)
    return folder


def batch(work):
    from concurrent.futures import ThreadPoolExecutor

    rows = read(INPUT / "summary.json")["packets"]
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(generate, [(work, r) for r in rows]))
    for name in {r["packet_id"].split("__")[0] for r in rows}:
        baseline(name, work)


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1.0e-12)


def shadow_normals(tri, v):
    q = v[tri]
    normals = np.zeros_like(v)
    face = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])
    for j in tri.T:
        np.add.at(normals, j, face)
    return unit(normals)


def chart_metrics(q, v, n):
    valid = (q >= 0).all(1)
    faces = q[valid]
    score = topology(faces, v, True)
    edges = np.unique(
        np.sort(np.stack([faces, np.roll(faces, 1, axis=1)], axis=-1).reshape(-1, 2), axis=1), axis=0
    )
    a, b = edges.T
    mean = np.zeros_like(v)
    np.add.at(mean, a, n[b])
    np.add.at(mean, b, n[a])
    x, y, z = v.T
    mask = (y < -0.28) & (abs(x) < 0.59) & (z > -0.64) & (z < 0.59) & (np.linalg.norm(mean, axis=1) > 0.0)
    theta = np.degrees(np.arccos(np.clip((unit(mean) * unit(n)).sum(1), -1, 1)))
    score["normal_laplacian_p95_deg"] = float(np.percentile(theta[mask], 95))
    return score


class Replay:
    def __init__(self, folder, m4=False):
        self.path = folder
        self.old = m4
        self.g = c.load_npz_strict(folder / "frames.npz")
        self.spec = read(folder / "replay.json")
        self.geo = c.load_npz_strict(folder / "geometry.npz")
        self.tri = self.g["tri"]
        self.parts = self.g["part"]
        self.names = [p["name"] for p in self.spec["parts"]]
        v = self.g["frames"][0]
        self.n = shadow_normals(self.tri, v) if m4 else self.g["normals"]
        if m4:
            cam = read(folder / "packet.json")["camera"]
            p = np.array(cam["projection_gl"])
            self.scale = p[0, 0] * 0.5
            self.offset = np.array([0.5, 0.5]) + p[:2, 3] * [0.5, -0.5]
            self.yaw = 0.0
        else:
            chart = self.spec["chart"]
            self.scale = chart["scale"]
            self.offset = np.array(chart["offset"])
            self.yaw = chart["yaw_rad"]
        n = len(self.geo["p0"])
        self.stats = chart_metrics(self.geo["f0"], v[:n], self.n[:n])

    def draw(self, size=880, wire=False, source=False, closed=False, yaw=None, zoom=0.48, focus=(0.0, 0.0)):
        from PIL import Image

        from total_head.texture.albedo import rasterize

        v = self.g["frames"][-1 if closed else 0].astype(float)
        yaw = self.yaw if yaw is None else yaw
        sn, cs = np.sin(yaw), np.cos(yaw)
        dx, dy, z = v.T
        xyz = np.stack([cs * dx + sn * dy, -z, cs * dy - sn * dx], axis=-1)
        xy = xyz * (self.scale if source else zoom)
        xy[:, :2] += self.offset if source else 0.5 - zoom * np.array(focus)
        xy *= size
        index, bary, _ = rasterize(xy, self.tri, size, size)
        exposed = np.zeros_like(index, bool)
        rows, cols = np.where(index >= 0)
        ids = index[rows, cols]
        tri = self.tri[ids]
        weights = bary[rows, cols]
        parts = self.parts[ids]
        if self.old:
            rgb = self.g["colors"][self.g["mat"][ids]].astype(float)
        else:
            rgb = np.asarray([p["color"] for p in self.spec["parts"]])[parts] * 255.0
        ink = np.array([s.endswith(".Lash") for s in self.names])[parts]
        brow = np.array(
            [s.startswith("Brow_") and s not in self.spec.get("amodal_brows", []) for s in self.names]
        )[parts]
        optic = np.array([s.startswith("Eye_") and not s.endswith(".Lash") for s in self.names])[parts]
        normal = unit(np.einsum("ni,nij->nj", weights, self.n[tri]))
        light = np.clip(normal @ unit(np.array([-0.48, -0.71, 0.61])), 0, 1)
        if wire:
            rgb[:] = [198, 186, 178]
            rgb[parts != 0] = [119, 181, 183]
            segments = []
            for j, offset in enumerate(self.g["offsets"][:-1]):
                face = self.geo[f"f{j}"]
                for count in (3, 4):
                    ii = face[(face >= 0).sum(1) == count, :count] + offset
                    segments.append(np.stack([ii, np.roll(ii, -1, axis=1)], -1).reshape(-1, 2))
            pairs = np.vstack(segments)
            edgekeys = np.unique(np.min(pairs, 1) * len(v) + np.max(pairs, 1))
            for k in range(3):
                a, b = tri[:, (k + 1) % 3], tri[:, (k + 2) % 3]
                p = xy[a, :2] - xy[b, :2]
                q = xy[tri[:, k], :2] - xy[b, :2]
                dist = (
                    abs(p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0])
                    * weights[:, k]
                    / np.maximum(np.linalg.norm(p, axis=1), 1.0e-12)
                )
                visible = (dist < np.where(parts == 0, 0.00099, 0.00063) * size) & np.isin(
                    np.minimum(a, b) * len(v) + np.maximum(a, b), edgekeys
                )
                rgb[visible] = [37, 48, 55]
        rgb[parts == 0] *= 0.66 + 0.34 * light[parts == 0, None]
        for j, name in enumerate(self.names):
            if wire or not name.endswith(".Decal"):
                continue
            pick = parts == j
            uv = np.einsum("ni,nij->nj", weights[pick], self.geo[f"u{j}"][tri[pick] - self.g["offsets"][j]])
            i, h = np.clip((uv * 128).astype(int), 0, 127).T
            tex = self.g[f"a{j}"][127 - h, i]
            alpha = tex[:, 3, None] / 255
            rgb[pick] = alpha * tex[:, :3] + (1 - alpha) * np.array(self.spec["parts"][0]["color"]) * 255 * (
                0.66 + 0.34 * light[pick, None]
            )
            ink[pick] = (alpha[:, 0] > 0.5) & (tex[:, :3].mean(1) < 85)
            optic[pick] = (alpha[:, 0] > 0.5) & ~ink[pick]
        image = np.zeros((size, size, 3), "uint8")
        image[:] = [33, 42, 54]
        image[rows, cols] = np.clip(rgb, 0, 255)
        exposed[rows, cols] = optic
        masks = {}
        for key, val in [("lash", ink), ("brow", brow)]:
            masks[key] = np.zeros_like(index, bool)
            masks[key][rows, cols] = val
        return Image.fromarray(image), masks, int(exposed.sum())


def targets(d, size, corrected=False):
    from PIL import Image, ImageDraw

    from total_head.constructive.total_brow import profile
    from total_head.constructive.total_eye import frame_evidence

    def paint(pairs):
        canvas = Image.new("L", (size, size))
        draw = ImageDraw.Draw(canvas)
        for a, b in pairs:
            draw.polygon(list(map(tuple, np.vstack([a, b[::-1]]) * size)), fill=1)
        return np.asarray(canvas, bool)

    lashes = []
    for j, upper in enumerate(d["eye_aperture_upper_2d"]):
        outer = d["eye_lash_outer_2d"][j]
        if corrected:
            (upper, _, outer), _ = frame_evidence(d, j)
        lashes.append((upper, outer))
    return {
        "lash": paint(lashes),
        "brow": paint(
            [
                profile(d, i)[[0, -1]]
                for i in range(len(d["brow_color_rgb"]))
                if not d["brow_amodal_completed"][i]
            ]
        ),
    }


def iou(a, b):
    if not a.any():
        return None
    return float((a & b).sum() / (a | b).sum())


def evaluate(view, d):
    refs = targets(d, 1024)
    refined = targets(d, 1024, True)
    _, masks, _ = view.draw(size=1024, source=True)
    stats = dict(view.stats)
    stats["visible_iou"] = {key: iou(refs[key], masks[key]) for key in refs}
    stats["orientation_corrected_lash_iou"] = iou(refined["lash"], masks["lash"])
    if not view.old:
        stats["closed_exposed_optics_px"] = view.draw(1024, source=True, closed=True)[-1]
    return stats


def gate(audit, eyes, decal_count):
    expected = {f"Eye_{i}.Blink" for i in range(eyes)}
    for kind in ["blend", "glb"]:
        r = audit[kind]
        if (
            r["nonmanifold"]
            or r["front_valence_3"]
            or r["front_valence_ge7"]
            or r["degenerate"]
            or not 0 <= r["max_error"] < 2e-6
            or r["neck_max"] != 0
            or not 0.9999 <= r["min_normal_dot"]
            or r["atlas_count"] != decal_count
            or not 0 <= r["max_uv_error"] < 1e-6
            or r["front_vertices"] < 1
            or set(r["blink_leak"]) != expected
            or set(r["activity"]) != expected
            or any(r["blink_leak"].values())
            or not all(0.001 < val < 1 for val in r["activity"].values())
        ):
            raise ValueError(f"{kind} replay failure: {r}")


def review(row, work):
    m, d = packet(row)
    folder = work / row["packet_id"]
    new = Replay(folder)
    old = Replay(baseline(row["packet_id"].split("__")[0], work), True)
    if read(old.path / "packet.json")["image_sha256"] != m["image_sha256"]:
        raise ValueError("M4 image mismatch")
    audit = read(folder / "audit.json")
    gate(audit, m["num_eyes"], int((d["eye_mode_id"] == 0).sum()))
    m4 = evaluate(old, d)
    m5 = evaluate(new, d)
    if m5["closed_exposed_optics_px"] != 0:
        raise ValueError("Closed aperture leaks")
    report = {
        "status": "pass",
        "asset_status": "review_required",
        "engine_status": "pending",
        "image_sha256": m["image_sha256"],
        "input_sha256": m["payload_sha256"],
        "source_image": m["source_image"],
        "eye_mode": row["eye_mode"],
        "num_eyes": m["num_eyes"],
        "num_brows": m["num_brows"],
        "M4": m4,
        "M5": m5,
        "roundtrip": audit,
        "chart": new.spec["chart"],
        "packet_points": len(d["cranium_pts_3d"]),
        "skin_quads": len(new.geo["f0"]),
        "artist_part_vertices_reused": 0,
        "artist_part_faces_reused": 0,
        "quad_fraction": 1.0,
        "m4_glb_sha256": c.sha256_file(old.path / "head.glb"),
        "m4_source": old.path.relative_to(work).as_posix()
        if old.path.is_relative_to(work)
        else old.path.relative_to(ROOT).as_posix(),
        "files": {
            n: c.sha256_file(folder / n)
            for n in ["head.blend", "head.glb", "replay.json", "geometry.npz", "audit.json", "frames.npz"]
        },
        **{
            k: new.spec[k]
            for k in (
                "vertical",
                "atlas_restations",
                "amodal_brows",
                "lash_aligned_strokes",
                "sdf_fit_abs_median",
                "sdf_fit_abs_p95",
            )
        },
    }
    return report, old, new


def sheet(work, cases):
    from PIL import Image, ImageDraw, ImageFont

    col = 370
    row = col + 74
    top = 172
    canvas = Image.new("RGB", (7 * col + 16, top + row * len(cases) + 90), "#111a25")
    draw = ImageDraw.Draw(canvas)

    def label(x, y, msg, size=20, color="#d5e0eb", bold=False):
        family = "segoeuib" if bold else "segoeui"
        font = ImageFont.truetype(str(__import__("total_core.paths", fromlist=["resolve_system_font"]).resolve_system_font(family + ".ttf")), size)
        draw.text((x, y), msg, font=font, fill=color)

    label(20, 10, "TOTALHEAD    /    M5     +     DIRECT CONSTRUCTION", 38, "#f3f6fb", True)
    label(
        20,
        73,
        "Seven evidence packets   /   Blender 5.2 GLB replay   /   authored quad edges   /   source-mask IoU at 4x   /   mouth disabled",
        23,
        "#91adc5",
    )
    for i, name in enumerate(
        [
            "T8   /   Source",
            "M4   /   Quad flow",
            "M5   /   Quad flow",
            "M4   /   Shading",
            "M5   /   Shading",
            "M5   /   34 degrees",
            "M5   /   Closed",
        ]
    ):
        label(18 + i * col, 127, name, 23, "#82dece" if "M5" in name else "#c7d5e8", True)
    for idx, (case, old, new) in enumerate(cases):
        y = top + idx * row
        sid = Path(case["source_image"]).stem
        src = Image.open(ROOT / case["source_image"]).convert("RGB")
        draw.rectangle((9, y - 1, canvas.width - 9, y + row - 8), fill="#192433")

        def view(model, wire=False, closed=False):
            return model.draw(size=760, wire=wire, zoom=0.68, closed=closed, focus=(0, 0.025), yaw=0)[0]

        tiles = [
            src,
            view(old, True),
            view(new, True),
            view(old),
            view(new),
            new.draw(size=760, yaw=np.radians(34), zoom=0.484)[0],
            view(new, closed=True),
        ]
        for j, img in enumerate(tiles):
            canvas.paste(img.resize((col - 5, col - 5), Image.Resampling.LANCZOS), (12 + j * col, y))
        label(20, y + col + 8, sid + "    /    " + case["eye_mode"], 21, "#ecf4fe", True)
        a, b = case["M4"], case["M5"]
        label(
            20 + col * 2,
            y + col + 8,
            f"V3    {a['front_valence_3']}   >   {b['front_valence_3']}       |       N95    {a['normal_laplacian_p95_deg']:.2f}   >   {b['normal_laplacian_p95_deg']:.2f} deg",
            20,
            "#97d7d0",
        )

        def score(metric, previous=a, current=b):
            x, z = previous["visible_iou"][metric], current["visible_iou"][metric]
            return "unobserved" if x is None else f"{x:.3f}   >   {z:.3f}"

        label(
            20 + col * 3.5, y + col + 8, "LASH    " + score("lash") + "          BROW    " + score("brow"), 20
        )
        label(
            20 + col * 5.5,
            y + col + 8,
            f"{case['skin_quads']:,} Skin quads     /     {case['num_eyes']} eyes     /     leak 0",
            20,
            "#97d7d0",
        )
    label(
        20,
        canvas.height - 83,
        "V3: interior frontal poles.   N95: P95 angle to one-ring mean normal.   IoU: visible ink vs raw T8 ribbons, not held-out ground truth.   Diagnostic lighting.",
        21,
        "#aac5da",
    )
    label(
        20,
        canvas.height - 47,
        "M5 restations from atlas: foreshortened far eye and upright forehead eye.   Mirrored amodal brows excluded from IoU.   3/4 source metrics use the calibrated chart.",
        20,
        "#aac5da",
    )
    canvas.save(work / "sheet.png")


def publish(work):
    import shutil

    rows = read(INPUT / "summary.json")["packets"]
    if len(rows) != 7 or len({r["packet_id"] for r in rows}) != 7:
        raise ValueError("Expected seven unique T8 cases")
    cases = [review(r, work) for r in rows]
    sheet(work, cases)
    results = {r["packet_id"]: case[0] for r, case in zip(rows, cases, strict=True)}

    def avg(variant, field):
        values = [r[variant]["visible_iou"][field] for r in results.values()]
        return float(np.mean([v for v in values if v is not None]))

    summary = {
        variant: {
            "lash_iou_mean": avg(variant, "lash"),
            "brow_iou_mean": avg(variant, "brow"),
            "frontal_valence3_total": sum(r[variant]["front_valence_3"] for r in results.values()),
            "normal_laplacian_p95_deg_mean": float(
                np.mean([r[variant]["normal_laplacian_p95_deg"] for r in results.values()])
            ),
        }
        for variant in ("M4", "M5")
    }
    final = OUT / "runs" / work.name
    final.parent.mkdir(exist_ok=True)
    report = {
        "schema": "total.head.constructive_m5.eval/1",
        "status": "pass",
        "scope": "T9 geometry PoC",
        "run": final.relative_to(ROOT).as_posix(),
        "mouth_enabled": False,
        "engine_status": "pending",
        "asset_status": "review_required",
        "case_count": len(results),
        "eye_count": sum(r["num_eyes"] for r in results.values()),
        "summary": summary,
        "poses_per_format": sum(r["roundtrip"]["glb"]["pose_count"] for r in results.values()),
        "input_summary_sha256": c.sha256_file(INPUT / "summary.json"),
        "sheet_sha256": c.sha256_file(work / "sheet.png"),
        "method": {
            "source": "T8 oriented points, weights, exact neck boundary, contours and RGBA evidence only. No artist geometry reads in M5. The packet includes predicted coarse support and a supplied neck; not a lineage independence claim.",
            "sdf": "Robust directional RBF implicit fit with first-order distance normalization. Reported residuals are radial support errors in canonical units. Custom normals are analytic field gradient directions.",
            "registration": "Eye midpoint and separation refine the packet weak camera. Each reconstruction uses its own image registration; not a fixed-camera ablation.",
            "topology": "Quad valence on the authored shell verified against reimported triangle pairs. Interior front: |x|<.59, y<-.28, -.64<z<.59. Open neck, aperture waterlines and card perimeters are intentional. Nonmanifold counts duplicate directed edges and disconnected vertex fans.",
            "shade": "Angle between vertex normal and normalized one-ring mean over the frontal region. GLB custom normals vs M4 area-weighted smooth baseline. Equal directional light; diagnostic materials.",
            "iou": "1024x1024 visible z-buffer ink vs packet 32-station upper/outer and 24-station +/- vertical width ribbons. Decal ink: alpha > .5 and mean sRGB8 <85. Unobserved brows are null. Atlas-based axis corrections reported separately. Input fit, not independent manual masks.",
            "animation": "Each Blink swept at .25/.5/.75/1 plus simultaneous closure, each gaze and brow at 1. Blender: use TotalCranium object custom properties, including across separate meshes. GLB: apply the same named key to every mesh and drive matching Arc=4*w*(1-w) where present. Leak: max displacement of nonowner eye nodes and other blink supports. No exhaustive collision or engine acceptance.",
            "scope": "Seven equally weighted packets including three modes of one portrait; six packets have brow evidence. M4 controls not in the archive use unchanged M4 assembly and export. Comparison-only baselines do not seed any M5 vertices.",
        },
        "cases": results,
    }
    c.atomic_write_json(work / "report.json", report)
    work.rename(final)
    for name in ["sheet.png", "report.json"]:
        tmp = OUT / (final.name + name)
        shutil.copyfile(final / name, tmp)
        tmp.replace(OUT / name)
    print(final, summary)


def main():
    import tempfile
    import uuid

    OUT.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        work = Path(temp) / uuid.uuid4().hex[:16]
        batch(work)
        publish(work)


if __name__ == "__main__":
    if "--" in sys.argv:
        blender(Path(sys.argv[-1]))
    else:
        main()
