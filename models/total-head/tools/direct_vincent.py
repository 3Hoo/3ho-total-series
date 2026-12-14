"""Capture Blender Studio Vincent v1. Only original high resolution objects."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
FILE = Path(bpy.data.filepath)
SHA = "4b616d0f39c1e9b7547218d481c2b3486562005b35594ab8488735d47b2b79c0"
if hashlib.sha256(FILE.read_bytes()).hexdigest() != SHA or SHA in (
    ROOT / "runs/evaluator_alignment_v1/split_snapshot.json"
).read_text(encoding="utf8"):
    raise ValueError("Not the train-only Vincent v1 release")
OUT = ROOT / "runs/direct/vincent"
OUT.mkdir(exist_ok=True, parents=True)
scene = bpy.context.scene
objects = bpy.data.objects
rig = objects["RIG-Vincent"]
bones = rig.pose.bones
head = objects["GEO-vincent_head"]
eyes = [
    objects["GEO-vincent_eyeball" + s] for s in ("_L", "_R", "_cornea_L", "_cornea_R")
]
mesh = [head, *eyes]
for o in mesh:
    for m in o.modifiers:
        m.show_viewport = m.show_render and m.type != "SUBSURF"
bpy.context.view_layer.update()


def snapshot():
    dg = bpy.context.evaluated_depsgraph_get()
    result = []
    for obj in mesh:
        o = obj.evaluated_get(dg)
        if len(o.data.vertices) != len(obj.data.vertices):
            raise ValueError(obj.name)
        a = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", a)
        m = np.asarray(o.matrix_world, dtype=np.float32)
        result.append(a.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])
    return np.concatenate(result)


def components(o):
    adj = [[] for v in o.data.vertices]
    for e in o.data.edges:
        a, b = e.vertices
        adj[a].append(b)
        adj[b].append(a)
    seen = set()
    groups = []
    for i in range(len(adj)):
        if i in seen:
            continue
        ids = set()
        stack = [i]
        while stack:
            j = stack.pop()
            if j in ids:
                continue
            ids.add(j)
            stack += adj[j]
        groups.append(sorted(ids))
        seen.update(ids)
    return sorted(groups, key=len, reverse=True)


def probe():
    p = snapshot()
    ids = components(head)
    for i, k in enumerate(ids):
        x = p[k]
        print(
            "VI",
            i,
            len(x),
            x.mean(0).round(4),
            np.ptp(x, axis=0).round(4),
            Counter(
                head.vertex_groups[g.group].name
                for j in k
                for g in head.data.vertices[j].groups
                if g.weight > 0.1
            ).most_common(5),
        )
    for o in eyes:
        print("VI", o.name, [len(g) for g in components(o)])
    print("VI", p.min(0), p.max(0))
    for name, prop, val in [
        ("eyelid_up_ctrl_L", "location", (0, 0, -0.025)),
        ("eyelid_low_ctrl_L", "location", (0, 0, 0.008)),
        ("mouth_ctrl", "location", (0, 0, -0.03)),
        ("mouth_ctrl", "location", (0, -0.025, 0)),
        ("mouth_corner_L", "location", (-0.004, 0, 0.016)),
        ("look", "location", (-0.14, 0, 0)),
        ("head_scale", "scale", (1.15, 1, 1)),
        ("head_mid_ctrl", "scale", (1.15, 1, 1)),
        ("lattice_eye_L", "location", (-0.005, 0, 0.004)),
        ("toon_eye_out_L", "location", (-0.005, 0, 0)),
        ("chin_ctrl", "location", (0, 0, -0.008)),
        ("brow_ctrl_L", "location", (0, 0, 0.007)),
    ]:
        old = getattr(bones[name], prop).copy()
        setattr(bones[name], prop, val)
        bpy.context.view_layer.update()
        d = snapshot() - p
        print(
            "VI",
            name,
            val,
            "max",
            np.abs(d).max(0).round(4),
            "eye",
            np.abs(d[4308:]).max(0).round(4),
            "groups",
            [
                (i, np.round(d[k, 2].mean().item(), 4).item())
                for i, k in enumerate(ids)
                if abs(d[k, 2].mean()) > 0.002
            ][:6],
        )
        setattr(bones[name], prop, old)
        bpy.context.view_layer.update()


if "--probe" in sys.argv:
    probe()

POSES = [
    "Neutral",
    "Blink_L",
    "Blink_R",
    "JawOpen",
    "Smile_L",
    "Smile_R",
    "LookLeft",
    "LookRight",
    "LookUp",
    "LookDown",
    "BrowUp_L",
    "BrowUp_R",
]


def pose(i):
    for j, side in enumerate("LR"):
        bones["eyelid_up_ctrl_" + side].location.z = -0.025 if i == 1 + j else 0
        bones["eyelid_low_ctrl_" + side].location.z = 0.0075 if i == 1 + j else 0
        bones["mouth_corner_" + side].location = (
            ((-1) ** (j + 1) * 0.005, 0, 0.015) if i == 4 + j else (0, 0, 0)
        )
        bones["brow_ctrl_" + side].location.z = 0.010 if i == 10 + j else 0
    bones["mouth_ctrl"].location.z = -0.024 if i == 3 else 0
    bones["look"].location = (
        0.155 * ((i == 7) - (i == 6)),
        0,
        0.135 * ((i == 8) - (i == 9)),
    )
    bpy.context.view_layer.update()


def setup():
    from mathutils import Vector

    for o in scene.objects:
        if o.type in ("MESH", "CURVE", "LIGHT", "FONT", "SURFACE", "VOLUME"):
            o.hide_render = o not in mesh and o.name != "GEO-vincent_hair"
    scene.camera = cam = bpy.data.objects.new(
        "Direct Camera", bpy.data.cameras.new("Direct")
    )
    scene.collection.objects.link(cam)
    cam.data.type = "ORTHO"
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 5
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 5
    scene.render.resolution_x = scene.render.resolution_y = 336
    scene.render.resolution_percentage = 100
    scene.render.use_compositing = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False
    scene.world = bpy.data.worlds.new("Direct World")
    scene.world.color = (0.14, 0.16, 0.18)
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0
    scene.view_settings.gamma = 1
    lights = []
    for i, (a, b, c, w) in enumerate(
        [(-0.7, -0.85, 2.3, 29), (0.47, -0.51, 1.64, 7), (0.28, 0.45, 2.0, 28)]
    ):
        light = bpy.data.objects.new(
            f"Direct Light {i}", bpy.data.lights.new(f"Direct Light {i}", "AREA")
        )
        scene.collection.objects.link(light)
        light.location = Vector((a, b, c))
        light.rotation_euler = (
            (Vector((0, 0, 1.53)) - light.location).to_track_quat("-Z", "Y").to_euler()
        )
        light.data.energy = w
        light.data.size = 0.65
        lights.append(light)
    return cam, lights


def render(camera, center, scale, angle, path, tilt=0.035):
    from mathutils import Vector

    yaw = np.deg2rad(angle)
    camera.data.ortho_scale = scale * 2.43
    delta = Vector((np.sin(yaw), -np.cos(yaw), tilt))
    camera.location = Vector(center) + delta
    camera.rotation_euler = (-delta).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


if "--preview" in sys.argv:
    cam, lights = setup()
    p = snapshot()
    for k in (0, 1, 3, 6):
        pose(k)
        render(cam, [0, -0.065, 1.476], 0.22, 0, OUT / f"study_{k}.png")

NAMES = [
    "Skin",
    "Brow.L",
    "Brow.R",
    "Teeth.Upper",
    "Teeth.Lower",
    "Eye.L",
    "Eye.R",
    "Cornea.L",
    "Cornea.R",
]
REGIONS = [
    "Lid.Upper.L",
    "Lid.Lower.L",
    "Lid.Upper.R",
    "Lid.Lower.R",
    "Lip.Upper",
    "Lip.Lower",
    "Tongue",
]
N_TRAIN = 72
N_DEV = 12
N_TEST = 12


def topology():
    comp = components(head)
    if list(map(len, comp)) != [2924] + [41] * 32 + [36] * 2:
        raise ValueError("Native components changed")
    groups = {
        "Skin": comp[0],
        "Brow.L": comp[-2],
        "Brow.R": comp[-1],
        "Teeth.Upper": [],
        "Teeth.Lower": [],
    }
    for k in comp[1:-2]:
        g = [
            head.vertex_groups[e.group].name
            for i in k
            for e in head.data.vertices[i].groups
            if e.weight > 0.1
        ]
        up = any(a.startswith("teeth_up") for a in g)
        low = any(a.startswith("teeth_low") for a in g)
        if up == low:
            raise ValueError("Ambiguous teeth")
        groups["Teeth.Upper" if up else "Teeth.Lower"] += k
    parts, order, faces, uv, uv_valid, materials = [], [], [], [], [], []
    for index, label in enumerate(NAMES):
        o = head if index < 5 else eyes[index - 5]
        ids = groups[label] if index < 5 else list(range(len(o.data.vertices)))
        inverse = {i: j for j, i in enumerate(ids)}
        offset = (
            0 if index < 5 else sum(len(obj.data.vertices) for obj in mesh[: index - 4])
        )
        order.extend(offset + i for i in ids)
        nf = len(faces)
        layer = o.data.uv_layers.active
        for f in o.data.polygons:
            if f.vertices[0] not in inverse:
                continue
            faces.append(
                [inverse[v] for v in f.vertices] + [-1] * (4 - len(f.vertices))
            )
            uv.append(
                [list(layer.data[j].uv) for j in f.loop_indices]
                + [[0, 0]] * (4 - len(f.vertices))
                if layer
                else [[0, 0]] * 4
            )
            uv_valid.append(bool(layer))
            materials.append(f.material_index)
        parts.append([label, len(ids), len(faces) - nf])
    if sorted(order) != list(range(len(snapshot()))) or len(faces) != sum(
        len(o.data.polygons) for o in mesh
    ):
        raise ValueError("Missing source geometry")
    w = np.zeros((len(comp[0]), len(REGIONS)), np.float32)
    for j, idx in enumerate(comp[0]):
        for g in head.data.vertices[idx].groups:
            n = head.vertex_groups[g.group].name
            if "def" not in n:
                continue
            if n.startswith(("eyelid_up_", "eyelid_low_")):
                slot = 2 * int(n.endswith("_R")) + int(n.startswith("eyelid_low_"))
            elif n.startswith(("lip_up", "lip_low")):
                slot = 4 + int(n.startswith("lip_low"))
            elif n.startswith("tongue_"):
                slot = 6
            else:
                continue
            w[j, slot] += g.weight
    if min(w.max(0)) < 0.5:
        raise ValueError(w.max(0))
    print("VINCENT", parts, "regions", (w > 0.35).sum(0), w.max(0), flush=True)
    return (
        parts,
        np.array(order),
        {
            "faces": np.array(faces),
            "uv": np.array(uv, np.float32),
            "uv_valid": np.array(uv_valid),
            "material": np.array(materials),
            "lid": w.clip(0, 1),
        },
    )


def shape(params):
    width, depth, height, eye_spacing, eye_raise, chin, nose, eye_scale, brow = params
    bones["head_scale"].scale = (1 + width, 1 + depth, 1 + height)
    for j, s in enumerate("LR"):
        bones["lattice_eye_" + s].location = ((2 * j - 1) * eye_spacing, 0, eye_raise)
        bones["lattice_eye_" + s].scale = (1 + eye_scale, 1 + eye_scale, 1 + eye_scale)
        bones["brow_ctrl_2_L" if not j else "brow_ctrl_2_R"].location.z = brow
    bones["chin_ctrl"].location.z = chin
    bones["nose_ctrl"].location.y = nose
    bpy.context.view_layer.update()


def normalized(order):
    controls = []
    for i in range(len(POSES)):
        pose(i)
        controls.append(snapshot()[order])
    v = np.stack(controls)
    center = (v[0].max(0) + v[0].min(0)) / 2
    scale = np.abs(v - center).max()
    return (v - center) / scale, center, scale


def schedule(index):
    rng = np.random.default_rng(25063 + index)
    q = rng.uniform(-1, 1, 9) * [
        0.22,
        0.13,
        0.095,
        0.009,
        0.009,
        0.011,
        0.009,
        0.105,
        0.005,
    ]
    if index == 0:
        q[:] = 0
    # Fully balanced on each block of twelve identities and each view.
    base = np.random.default_rng(8412 + index // 12).permutation(12)[index % 12]
    return q, [
        (int((base + k) % 12), float(rng.uniform(lo, hi)))
        for k, lo, hi in [(0, -8, 8), (5, 14, 33), (9, -33, -14)]
    ]


def capture(count):
    cam, lights = setup()
    parts, order, arrays = topology()
    target = OUT / "controls"
    target.mkdir(exist_ok=True)
    for i in range(count):
        params, views = schedule(i)
        geom = target / f"rig_{i:03d}.npz"
        if geom.exists() and all(
            (OUT / f"frame_{3 * i + j:04d}.png").exists() for j in range(3)
        ):
            with np.load(geom, allow_pickle=False) as z:
                if not np.array_equal(z["params"], params) or not np.array_equal(
                    z["views"], views
                ):
                    raise ValueError("Schedule changed")
            continue
        shape(params)
        states, center, scale = normalized(order)
        if not np.isfinite(states).all():
            raise ValueError(i)
        if i == 0:
            source = {
                "id": "vincent-v1",
                "family": "studio-vincent",
                "license": "CC-BY-4.0",
                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                "source_sha256": SHA,
                "credit": "Vincent / Blender Cloud, Blender Foundation. Rig by Juan Pablo Bouza. Published by Andy Goralczyk.",
                "source_url": "https://studio.blender.org/characters/vincent/v1/",
                "changes": "High-resolution control cage. Separated brows, teeth, globes, corneas. Welded lid, lip and tongue groups. Sampled poses, normalized and rendered with varied native rig controls.",
                "parts": parts,
                "poses": POSES,
                "lid_groups": REGIONS,
                "scale": float(scale),
                "center": center.tolist(),
                "train": [f"frame_{j:04d}.png" for j in range(3 * N_TRAIN)],
                "view_dev": [
                    f"frame_{j:04d}.png"
                    for j in range(3 * N_TRAIN, 3 * (N_TRAIN + N_DEV))
                ],
                "test": [
                    f"frame_{j:04d}.png"
                    for j in range(
                        3 * (N_TRAIN + N_DEV), 3 * (N_TRAIN + N_DEV + N_TEST)
                    )
                ],
                "counts": [N_TRAIN, N_DEV, N_TEST],
                "uv_missing": ["Cornea.L", "Cornea.R"],
            }
            (OUT / "source.json").write_text(
                json.dumps(source, indent=2), encoding="utf8"
            )
            np.savez_compressed(OUT / "topology.npz", **arrays, order=order)
        np.savez_compressed(
            geom,
            vertices=states,
            params=params,
            center=center,
            scale=scale,
            views=views,
        )
        for j, (action, angle) in enumerate(views):
            k = 3 * i + j
            pose(action)
            actual = (snapshot()[order] - center) / scale
            if np.abs(actual - states[action]).max() > 1e-4:
                raise ValueError(f"Pose drift {k}")
            rng = np.random.default_rng(1419 + k)
            objects["GEO-vincent_hair"].hide_render = bool(rng.random() < 0.25)
            lights[0].data.energy = rng.uniform(20, 39)
            lights[1].data.energy = rng.uniform(6, 12)
            scene.world.color = tuple(rng.uniform(0.07, 0.43, 3))
            stem = OUT / f"frame_{k:04d}"
            render(
                cam,
                center + [0, 0, 0.012 * scale / 0.22],
                scale,
                angle,
                stem.with_suffix(".png"),
                rng.uniform(-0.05, 0.065),
            )
            np.savez(
                stem.with_suffix(".npz"), sample=i, action=action, yaw=angle, source=SHA
            )
        print("VINCENT", i, flush=True)


if "--capture" in sys.argv:
    capture(int(sys.argv[sys.argv.index("--capture") + 1]))


def balanced_actions():
    # Fill missing expressions for each admitted train setting. Do not sample dev/test.
    dest = OUT / "actions"
    dest.mkdir(exist_ok=True)
    cam, lights = setup()
    scene.cycles.samples = 3
    parts, order, arrays = topology()
    f = arrays["faces"].copy()
    i = j = 0
    for _, nv, nf in parts:
        t = f[j : j + nf]
        t[t[:, 3] < 0, 3] = t[t[:, 3] < 0, 0]
        t += i
        i += nv
        j += nf

    def normals(v):
        a, b, c, d = [v[:, x] for x in f.T]
        n = np.cross(c - a, d - b)
        return n / np.linalg.norm(n, axis=-1, keepdims=True).clip(1e-12)

    with np.load(OUT / "controls/rig_000.npz") as z:
        ref = normals(z["vertices"])
    count = 0
    for i in range(N_TRAIN):
        with np.load(OUT / "controls" / f"rig_{i:03d}.npz") as z:
            v, center, scale, views = z["vertices"], z["center"], z["scale"], z["views"]
            if not ((normals(v) * ref).sum(-1) > 0.05).all():
                continue
            shape(z["params"])
        for action in range(len(POSES)):
            if action in views[:, 0]:
                continue
            stem = dest / f"frame_{count:04d}"
            count += 1
            if stem.with_suffix(".npz").exists() and stem.with_suffix(".png").exists():
                with np.load(stem.with_suffix(".npz")) as check:
                    if int(check["sample"]) != i or int(check["action"]) != action:
                        raise ValueError("Action schedule mismatch")
                continue
            rng = np.random.default_rng(66389 + count)
            pose(action)
            if np.abs((snapshot()[order] - center) / scale - v[action]).max() > 1e-4:
                raise ValueError("Action changed")
            angle = rng.uniform(-33, 33)
            objects["GEO-vincent_hair"].hide_render = bool(rng.random() < 0.25)
            lights[0].data.energy = rng.uniform(20, 39)
            lights[1].data.energy = rng.uniform(6, 12)
            scene.world.color = tuple(rng.uniform(0.07, 0.43, 3))
            render(
                cam,
                center + [0, 0, 0.012 * scale / 0.22],
                scale,
                angle,
                stem.with_suffix(".png"),
                rng.uniform(-0.05, 0.065),
            )
            np.savez(
                stem.with_suffix(".npz"), sample=i, action=action, yaw=angle, source=SHA
            )
    print("ACTIONS", count)


if "--actions" in sys.argv:
    balanced_actions()
