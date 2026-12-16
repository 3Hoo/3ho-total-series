"""CPU-only compositional socket and identity audit. SAM observations are not independent labels."""

import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from total_head import contracts as c
from total_head.assembly import masters
from total_head.assembly import sockets_dynamic as dyn

CACHE = ROOT / "runs/m4_sam3_cache"
OUT = ROOT / "runs/m4_identity_socket_eval"
CASES = (
    "vipe_1509_v0",
    "nonstd_cyclops_1eye",
    "nonstd_triclops_3eye_horiz",
    "nonstd_triclops_3eye_vert90",
    "ict_0000_v0",
    "injected",
    "h3_injected",
)
EXPECTED = (2, 1, 3, 3, 2, 3, 3)


def mask_boundary(cache, box, channel):
    from scipy.ndimage import binary_erosion

    x, y, w, h = np.rint(np.asarray(box) / 2).astype(int)
    mask = cache["sem_masks"][channel, y:h, x:w].astype(bool) & ~cache["sem_masks"][4, y:h, x:w].astype(bool)
    v, u = np.where(mask & ~binary_erosion(mask))
    points = np.c_[2 * (x + u) + 1, 2 * (y + v) + 1].astype(float)
    if not len(points):
        return None
    angles = np.arctan2(*(points - points.mean(0)).T[::-1])
    return points[np.argsort(angles)]


def preserve_canthi(contour, boundary):
    result = contour.copy()
    for sign in (-1, 1):
        x = sign * boundary[:, 0]
        extreme = boundary[x == x.max()]
        corner = extreme[extreme[:, 1].argmin()]
        nearest = np.argmin(np.linalg.norm(result - corner, axis=1))
        result[nearest] = corner
    return result


def packet(name):
    if name == "h3_injected":
        source = ROOT / "runs/m4_h3_dt_refiner/eval_packets/vipe_1509_v0_user_3eye_ears"
        meta = masters.read_json(source / "compositional.json")
        data = c.load_npz_strict(source / "compositional.npz")
        observed, reference, image, cache = packet(CASES[0])
        merged, slots = dyn.bind_observations(meta, data, observed, reference)
        merged["network_packet_sha256"] = c.sha256_file(source / "compositional.npz")
        merged["network_source"] = source.relative_to(ROOT).as_posix()
        return merged, slots, image, cache
    sid = CASES[0] if name in ("injected", "blank") else name
    special = sid.startswith("nonstd")
    path = CACHE / ("nonstandard_eval" if special else "views") / (sid + ".npz")
    image = (
        path.with_suffix(".png")
        if special
        else ROOT / "data" / sid.split("_")[0] / "renders" / (sid + ".png")
    )
    d = c.load_npz_strict(path)
    globe = int(sid.startswith("ict"))
    eyes = np.where((d["inst_part_type"] == 1) & (d["inst_score"] >= 0.5))[0]
    boxes = d["inst_box"] * 256
    centers = (boxes[:, :2] + boxes[:, 2:]) / 2
    primary = eyes[centers[eyes, 1] >= centers[eyes, 1].max() - 16]
    mid = centers[primary].mean(0)
    scale = max(96.0, np.ptp(centers[primary, 0]) / 0.59)
    if globe:
        scale = max(scale, 112.0)
    origin = mid - [0, 0.142 * scale]
    if d["sem_masks"][2].any():
        mouth_y = 2 * np.where(d["sem_masks"][2])[0].mean() + 1
        origin[1] += 0.5 * (mouth_y - 0.534 * scale - origin[1])
    projection = np.diag([scale / 128, scale / 128, -0.2, 1.0])
    projection[:2, 3] = (origin - 128) * [1 / 128, -1 / 128]
    cam = {
        "width_px": 256,
        "height_px": 256,
        "model": "weak_perspective_gl_v1",
        "confidence": 0.5,
        "projection_gl": projection.tolist(),
        "camera_to_canonical": [[1, 0, 0, 0], [0, 0, -1, -3], [0, 1, 0, 0], [0, 0, 0, 1]],
    }
    rows = []

    def add(kind, box, pts=None, score=1.0, injected=False, angle=0):
        pts = np.zeros((16, 2)) if pts is None else pts
        x, y = ((np.asarray(box)[:2] + np.asarray(box)[2:]) / 2 - origin) / scale
        rows.append(
            (
                kind,
                globe,
                score,
                np.asarray(box) / 256,
                np.asarray(pts) / 256,
                int(injected),
                [x, -0.5, -y, 0, 0, angle, 0],
            )
        )

    add(0, [0, 0, 256, 256])
    if name != "blank":
        for i in sorted(eyes, key=lambda i: (i not in primary, centers[i, 0])):
            x, y, w, h = boxes[i]
            angle = np.pi / 2 if h - y > 1.15 * (w - x) else 0.0
            points = d["inst_contour16"][i] * 256
            if angle == 0:
                points = preserve_canthi(points, mask_boundary(d, boxes[i], 0))
            add(1, boxes[i], points, d["inst_score"][i], angle=angle)
        mouth = False
        ears = set()
        for i in range(int(d["num_instances"].item())):
            kind = d["inst_part_type"][i]
            if d["inst_score"][i] < 0.5 or kind not in (2, 3, 4):
                continue
            x, y, w, h = (boxes[i] / 2).astype(int)
            if kind == 3:
                if mouth or not d["sem_masks"][2, y:h, x:w].any():
                    continue
                mouth = True
            if kind == 2 and d["sem_masks"][0, y:h, x:w].any():
                continue
            if kind == 4:
                ears.add(centers[i, 0] > 128)
            add(kind, boxes[i], d["inst_contour16"][i] * 256, d["inst_score"][i])
        brows = [row for row in rows if row[0] == 2]
        inferred = []
        if len(primary) == 2 and len(brows) == 1:
            pts = brows[0][4].copy() * 256
            pts[:, 0] = 2 * mid[0] - pts[:, 0]
            inferred.append(len(rows))
            add(2, np.r_[pts.min(0), pts.max(0)], pts)
        if not mouth:
            add(3, [*origin, *origin] + np.array([-12, 49, 12, 53]))
        for sign in (-1, 1):
            if (sign > 0) not in ears:
                add(4, [*mid, *mid] + np.array([sign * 60 - 6, -12, sign * 60 + 6, 12]))
        if name == "injected":
            i = eyes[0]
            ctr = mid - [0, 51]
            add(
                1,
                np.r_[ctr, ctr] + (boxes[i] - np.tile(centers[i], 2)) * 0.70,
                ctr + (d["inst_contour16"][i] * 256 - centers[i]) * 0.70,
                0.0,
                True,
            )
            add(4, [139, 47, 164, 71], score=0.0, injected=True)
    meta = {
        "mirrored_brow_slots": inferred if name != "blank" else [],
        "schema": c.COMPOSITIONAL_SCHEMA_V1,
        "num_max_slots": len(rows),
        "run_id": "sam3_observed",
        "sample_id": name,
        "image_sha256": c.sha256_file(image),
        "camera": cam,
        "cache_sha256": c.sha256_file(path),
    }
    keys = (
        "slot_part_type",
        "slot_subtype",
        "slot_exist_prob",
        "slot_box_2d",
        "slot_contour_2d",
        "slot_user_injected",
        "slot_sim3_pose",
    )
    arrays = {
        k: np.array(x, dtype=t)
        for k, x, t in zip(
            keys, zip(*rows, strict=True), ("i4", "i4", "f4", "f4", "f4", "u1", "f4"), strict=True
        )
    }
    return meta, arrays, image, d


COLORS = {
    "Skin": [211, 183, 189],
    "Sclera": [245, 242, 246],
    "Iris": [161, 91, 194],
    "Rim": [76, 42, 107],
    "Pupil": [39, 27, 61],
    "Lash": [35, 26, 54],
    "Highlight": [255, 253, 251],
    "Teeth": [250, 235, 224],
    "Tongue": [156, 65, 74],
    "Cavity": [95, 37, 55],
}


def save_inputs(folder, parts, info):
    from tools.eval_stage1 import pose_set

    data = {}
    specs = []
    names = sorted(set().union(*(p.actions for p in parts)))
    count = len(info["eye_loops"])
    poses = []
    for label, controls in pose_set():
        weights = {}
        for k, w in controls.items():
            key = c.EXPORT_CONTROL_CHANNELS[k]
            if key not in names and k in (0, 1) and count:
                key = f"Eye_{min(1 - k, count - 1)}.Blink"
            if key in names:
                weights[key] = w
        poses.append([label, weights])
    for key in names:
        if "." in key:
            for w in [0.25, 0.5, 0.75, 1.0] if key.endswith(".Blink") else [1.0]:
                poses.append([f"{key}:{w}", {key: w}])
    if count:
        poses.append(["AllClosed", {f"Eye_{i}.Blink": 1.0 for i in range(count)}])
    for j, p in enumerate(parts):
        keys = list(p.actions)
        specs.append({"name": p.name, "keys": keys})
        data[f"p{j}"] = p.v.astype("f")
        data[f"d{j}"] = np.asarray([p.actions[k] for k in keys], np.float32)
        data[f"f{j}"] = p.f.astype("i")
        data[f"m{j}"] = np.array([list(COLORS).index(x) for x in p.materials], np.int32)
    np.savez_compressed(folder / "geometry.npz", **data)
    c.atomic_write_json(folder / "replay.json", dict(parts=specs, poses=poses, **info))


def contacts(xyz, tris, names):
    from mathutils.bvhtree import BVHTree

    trees = [
        BVHTree.FromPolygons(v.tolist(), t.tolist(), all_triangles=True)
        for v, t in zip(xyz, tris, strict=True)
    ]
    hits = {}
    skin = tris[0]
    intersect = [
        (a, b) for a, b in trees[0].overlap(trees[0]) if a < b and not set(skin[a]).intersection(skin[b])
    ]
    if intersect:
        hits["self"] = len(intersect)
    for i, tree in enumerate(trees):
        for j in range(i):
            pairs = tree.overlap(trees[j])
            if pairs:
                hits[names[i] + ":" + names[j]] = len(pairs)
    return hits


def blender(folder):
    import bpy

    spec = masters.read_json(folder / "replay.json")
    geo = c.load_npz_strict(folder / "geometry.npz")
    names = [x["name"] for x in spec["parts"]]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.view_settings.view_transform = "Standard"
    palette = COLORS.copy()
    if any(n.endswith(".Globe") for n in names):
        palette.update(Skin=[210, 188, 167], Iris=[88, 112, 118], Lash=[57, 47, 54])
    mats = []
    for name, color in palette.items():
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = (*((np.array(color) / 255) ** 2.2), 1.0)
        mats.append(mat)
    for j, part in enumerate(spec["parts"]):
        mesh = bpy.data.meshes.new(part["name"])
        v = geo[f"p{j}"]
        mesh.from_pydata(v.tolist(), [], [q[q >= 0].tolist() for q in geo[f"f{j}"]])
        if mesh.validate():
            raise ValueError("Invalid authored faces")
        mesh.polygons.foreach_set("use_smooth", np.ones(len(mesh.polygons), bool))
        ids = mesh.attributes.new("_TH_VID", "FLOAT", "POINT")
        ids.data.foreach_set("value", np.arange(len(v), dtype="f"))
        for mat in mats:
            mesh.materials.append(mat)
        mesh.polygons.foreach_set("material_index", geo[f"m{j}"])
        obj = bpy.data.objects.new(part["name"], mesh)
        bpy.context.scene.collection.objects.link(obj)
        if part["keys"]:
            obj.shape_key_add(name="Basis")
            for k, d in zip(part["keys"], geo[f"d{j}"], strict=True):
                morph = obj.shape_key_add(name=k, from_mix=False)
                morph.data.foreach_set("co", (v + d).ravel())
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "head.blend"))
    bpy.ops.wm.open_mainfile(filepath=str(folder / "head.blend"), load_ui=False, use_scripts=False)

    def audit(target):
        from collections import Counter

        objects = [bpy.context.scene.objects[k] for k in names]
        ids = []
        triangles = []
        material = []
        errors = []
        missing = 0
        degenerate = 0
        for j, obj in enumerate(objects):
            mesh = obj.data
            raw = np.array([k.value for k in mesh.attributes["_TH_VID"].data])
            ix = raw.astype(int)
            n = len(geo[f"p{j}"])
            if not np.array_equal(ix, raw) or not np.array_equal(np.unique(ix), np.arange(n)):
                raise ValueError("Corrupt vertex mapping")
            ids.append(ix)
            mesh.calc_loop_triangles()
            tri = ix[np.array([t.vertices[:] for t in mesh.loop_triangles])]
            triangles.append(tri)
            material.append(
                [list(COLORS).index(mesh.materials[t.material_index].name) for t in mesh.loop_triangles]
            )
            edges = Counter((i, jj) for row in tri for i, jj in zip(row, np.roll(row, 1), strict=True))
            missing += sum(v > 1 for v in edges.values())
            if j == 0:
                allowed = 16 + 32 * len(spec["eye_loops"])
                if sum((b, a) not in edges for a, b in edges) != allowed:
                    raise ValueError("Broken shell port")
            if target == "blend" and j == 0 and any(len(p.vertices) != 4 for p in mesh.polygons):
                raise ValueError("Skin quad loss")
            keys = [k.name for k in mesh.shape_keys.key_blocks[1:]] if mesh.shape_keys else []
            if set(keys) != set(spec["parts"][j]["keys"]):
                raise ValueError(f"Channel loss: {obj.name} {keys}")
        frames = []
        conflicts = {}
        leakage = {}
        motion = 0.0
        lid_activity = {}
        for label, weights in spec["poses"]:
            for obj in objects:
                if obj.data.shape_keys:
                    for k in obj.data.shape_keys.key_blocks[1:]:
                        k.value = weights.get(k.name, 0.0)
            bpy.context.view_layer.update()
            graph = bpy.context.evaluated_depsgraph_get()
            xyz = []
            for j, obj in enumerate(objects):
                posed = obj.evaluated_get(graph)
                co = np.empty((len(ids[j]), 3), dtype="f")
                posed.data.vertices.foreach_get("co", co.ravel())
                matrix = np.asarray(posed.matrix_world)
                co = co @ matrix[:3, :3].T + matrix[:3, 3]
                expected = geo[f"p{j}"].copy()
                for key, d in zip(spec["parts"][j]["keys"], geo[f"d{j}"], strict=True):
                    expected += weights.get(key, 0) * d
                errors.append(float(np.max(abs(expected[ids[j]] - co))))
                decoded = np.zeros_like(expected)
                decoded[ids[j]] = co
                xyz.append(decoded)
            motion = max(motion, float(np.max(abs((xyz[0] - geo["p0"])[spec["neck"]]))))
            for i, r in enumerate(spec["eye_loops"]):
                key = f"Eye_{i}.Blink"
                if label == key + ":1.0":
                    disp = np.linalg.norm(xyz[0] - geo["p0"], axis=1)
                    lid_activity[key] = float(disp[r].max())
                    other = [float(disp[b].max()) for k, b in enumerate(spec["eye_loops"]) if k != i]
                    other.extend(
                        float(abs(v - geo[f"p{j}"]).max())
                        for j, v in enumerate(xyz)
                        if names[j].startswith("Eye_") and not names[j].startswith(f"Eye_{i}.")
                    )
                    leakage[key] = max(other, default=0.0)
            hits = contacts(xyz, triangles, names)
            if hits:
                conflicts[label] = hits
            for point, t in zip(xyz, triangles, strict=True):
                q = point[t]
                area = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])
                degenerate += int((np.linalg.norm(area, axis=1) < 1e-11).sum())
            if target == "glb":
                frames.append(np.vstack(xyz))
        if target == "glb":
            offsets = np.cumsum([0, *[len(geo[f"p{j}"]) for j in range(len(objects))]])
            np.savez_compressed(
                folder / "frames.npz",
                frames=np.asarray(frames),
                tri=np.vstack([q + offsets[j] for j, q in enumerate(triangles)]),
                mat=np.concatenate(material),
                colors=np.array(list(palette.values())),
                offsets=offsets,
                part=np.repeat(np.arange(len(objects)), list(map(len, triangles))),
            )
        return {
            "max_error": max(errors),
            "socket_max_motion": motion,
            "pose_count": len(spec["poses"]),
            "nonmanifold": missing,
            "degenerate": degenerate,
            "contacts": conflicts,
            "leak": leakage,
            "activity": lid_activity,
        }

    result = {"blend": audit("blend")}
    bpy.ops.export_scene.gltf(
        filepath=str(folder / "head.glb"),
        export_format="GLB",
        export_attributes=True,
        export_morph=True,
        export_animations=False,
        export_apply=False,
    )
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(
        filepath=str(folder / "head.glb"), merge_vertices=False, disable_bone_shape=True
    )
    result["glb"] = audit("glb")
    c.atomic_write_json(folder / "audit.json", result)


def generate(base, name):
    meta, data, _, _ = packet(name)
    count = np.count_nonzero(data["slot_part_type"][dyn.active(meta, data)] == 1)
    if name != "blank" and count != EXPECTED[CASES.index(name)]:
        raise ValueError("Detection count mismatch")
    return export_packet(meta, data, base / name)


def export_packet(meta, data, destination):
    import tempfile

    destination = Path(destination).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp) / "candidate"
        folder.mkdir()
        build(folder, meta, data)
        audit = assess(folder, measure_identity=False)
        c.atomic_write_json(folder / "assembly.json", audit)
        folder.rename(destination)
    return destination


def build(folder, meta, data):
    import subprocess

    parts, info = dyn.assemble(meta, data)
    np.savez_compressed(folder / "packet.npz", **data)
    c.atomic_write_json(
        folder / "packet.json", {**meta, "payload_sha256": c.sha256_file(folder / "packet.npz")}
    )
    save_inputs(folder, parts, info)
    user = OUT / "blender_cpu"
    user.mkdir(exist_ok=True)
    env = dict(os.environ, BLENDER_USER_RESOURCES=str(user), BLENDER_USER_EXTENSIONS=str(user / "extensions"))
    with (folder / "blender.log").open("w") as f:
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
                str(folder),
            ],
            check=True,
            env=env,
            stdout=f,
            stderr=subprocess.STDOUT,
        )
    return folder


def ict_control():
    import torch
    from PIL import Image

    from total_head.intent.predict import (
        TotalHeadIntentNet,
        build_intent_packet_from_output,
        load_master_context,
    )

    ckpt = ROOT / "runs/intent_v2_calibrated_anime_sheet/best.pt"
    dst = OUT / "ict_control/intent"
    image = ROOT / "data/ict/renders/ict_0000_v0.png"
    tokens = c.load_npz_strict(ROOT / "data/ict/tokens/ict_0000.npz")
    cat, ctx, lm = load_master_context(dyn.MASTER, torch.device("cpu"))
    net = TotalHeadIntentNet().eval()
    missing, unexpected = net.load_state_dict(
        torch.load(ckpt, map_location="cpu", weights_only=False)["model_state"], strict=False
    )
    if unexpected or any(
        not k.startswith(("highres_rgb_stem.", "dino_up64.", "proj_local_out.")) for k in missing
    ):
        raise ValueError("Unrecognised v2 weights")
    if torch.count_nonzero(net.proj_local_out[-1].weight) or torch.count_nonzero(net.proj_local_out[-1].bias):
        raise ValueError("v3 local features enabled for v2 control")
    rgb = np.array(
        Image.open(image).convert("RGB").resize((128, 128), Image.Resampling.BILINEAR), dtype=np.float32
    )
    with torch.inference_mode():
        y = net(
            patches=torch.tensor(tokens["patches"][:1], dtype=torch.float32),
            cls_tok=torch.tensor(tokens["cls"][:1], dtype=torch.float32),
            master=ctx,
            arch_landmarks=lm,
            arch_id=c.ARCHETYPE_TO_ID[cat["archetype"]],
            image_hw=(256, 256),
            mask_hw=(128, 128),
            rgb_128=torch.tensor(rgb.transpose(2, 0, 1)[None] / 255),
        )
        meta, d = build_intent_packet_from_output(
            out=y,
            master=ctx,
            run_id="m4_ict_control",
            sample_id=image.stem,
            image_sha256=c.sha256_file(image),
            checkpoint_sha256=c.sha256_file(ckpt),
            image_hw=(256, 256),
            archetype=cat["archetype"],
            batch_index=0,
        )
    dst.mkdir(parents=True, exist_ok=True)
    meta["payload_sha256"] = c.sha256_file(c.atomic_save_npz(dst / "intent.npz", d))
    c.atomic_write_json(dst / "intent.json", meta)


def render(g, frame=0, yaw=0, zoom=0.48, focus=(0, 0), size=540, wire=False):
    from PIL import Image

    from total_head.texture.albedo import rasterize

    v = g["frames"][frame].astype(float)
    tri = g["tri"]
    x, y, z = v.T
    sn, cs = np.sin(np.radians(yaw)), np.cos(np.radians(yaw))
    xyz = np.c_[cs * x - sn * y, -z, sn * x + cs * y]
    view = xyz * zoom * size
    view[:, :2] += size * (0.5 - zoom * np.array(focus))
    index, bary, _ = rasterize(view, tri, size, size)
    mask = index >= 0
    ids = index[mask]
    q = xyz[tri]
    n = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])
    nn = np.zeros_like(xyz)
    for col in tri.T:
        np.add.at(nn, col, n)
    nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-10)
    normals = np.einsum("ij,ijk->ik", bary[mask], nn[tri[ids]])
    light = np.clip(normals @ [-0.35, -0.53, -0.78], 0, 1)
    mat = g["mat"][ids]
    color = g["colors"][mat].astype(float)
    color[mat == 0] *= 0.67 + 0.33 * light[mat == 0, None]
    if wire:
        color[bary[mask].min(1) < 0.04] *= 0.42
    canvas = np.zeros((size, size, 3), np.uint8)
    canvas[:] = [39, 46, 58]
    canvas[mask] = color.clip(0, 255).astype("u1")
    return Image.fromarray(canvas)


def aperture_replay(g, spec):
    from total_head.texture.albedo import rasterize

    result = []
    for i, loop in enumerate(spec["eye_loops"]):
        key = f"Eye_{i}.Blink"
        frame = next(j for j, (label, _) in enumerate(spec["poses"]) if label == key + ":1.0")
        part = next(
            j
            for j, p in enumerate(spec["parts"])
            if p["name"].startswith(f"Eye_{i}.") and not p["name"].endswith("Lash")
        )
        counts = []
        for j in (0, frame):
            v = g["frames"][j]
            pix = np.c_[(v[:, 0] * 0.46 + 0.5) * 1024, (0.5 - v[:, 2] * 0.46) * 1024, v[:, 1]]
            owner, _, _ = rasterize(pix, g["tri"], 1024, 1024)
            counts.append(int(((owner >= 0) & (g["part"][owner] == part)).sum()))
        q = g["frames"][frame, loop]
        gap = np.linalg.norm(q[1:16] - q[:16:-1], axis=1)
        width = np.linalg.norm(q[0] - q[16])
        result.append(
            {
                "channel": key,
                "closed_gap_p95_W": float(np.percentile(gap, 95) / width),
                "open_pixels": counts[0],
                "closed_pixels": counts[1],
            }
        )
    return result


def measure_visible(g, spec, cam, data, cache):
    from scipy.ndimage import binary_erosion
    from scipy.spatial import cKDTree

    from total_head.assembly import solve
    from total_head.texture.albedo import rasterize

    front = g["frames"][0]
    points, depth = solve.project(front, cam)
    index, _, _ = rasterize(np.c_[points * 4, depth], g["tri"], 1024, 1024)
    results = []
    for j, slot in enumerate(spec["slots"]["eye_socket"]):
        if data["slot_user_injected"][slot]:
            continue
        part = next(
            i
            for i, p in enumerate(spec["parts"])
            if p["name"].startswith(f"Eye_{j}.") and not p["name"].endswith("Lash")
        )
        mask = (index >= 0) & (g["part"][index] == part)
        y, x = np.where(mask & ~binary_erosion(mask))
        ref = mask_boundary(cache, data["slot_box_2d"][slot] * 256, 0)
        pixel = (np.c_[x, y] + 0.5) / 4
        if not len(pixel):
            raise ValueError("Occluded or missing reference eye")
        results.append(
            float((cKDTree(pixel).query(ref)[0].mean() + cKDTree(ref).query(pixel)[0].mean()) * 0.5)
        )
    return results


def identity_scores(folder, g, spec):
    from PIL import Image

    from total_head.assembly import contour_lock as lock
    from total_head.assembly import solve

    name = folder.name
    meta = masters.read_json(folder / "packet.json")
    data = c.load_npz_strict(folder / "packet.npz")
    _, _, image, cache = packet(CASES[0] if name == "h3_injected" else name)
    cam = meta["camera"]
    px = solve.project(g["frames"][0], cam)[0]
    eyes = spec["slots"]["eye_socket"]
    observed = [j for j, i in enumerate(eyes) if not data["slot_user_injected"][i]]
    reference = [mask_boundary(cache, data["slot_box_2d"][eyes[j]] * 256, 0) for j in observed]
    mouth = None
    if spec["slots"]["oral_nasal"] and cache["sem_masks"][2].any():
        row = spec["slots"]["oral_nasal"][0]
        mouth = mask_boundary(cache, data["slot_box_2d"][row] * 256, 2)
    rgb = np.asarray(Image.open(image).convert("RGB").resize((128, 128)), float) / 255
    y, x = np.where(np.linalg.norm(rgb - rgb[0, 0], axis=2) > 0.045)
    extent = np.maximum([np.ptp(x), np.ptp(y)], 32) * 2
    valid = cache["ratio_valid"].astype(bool)
    target = cache["identity_ratios"]

    def compare(pred, lip):
        ratios = lock.identity(pred, lip if mouth is not None else None, extent)
        # Cache boxes span entire pixels; loops trace pixel centers.
        ratios[3] += 2 / extent[0]
        keyed = dict(zip(c.SAME_FACE_IDENTITY_METRICS, ratios, strict=True))
        errors = {
            k: float(abs(value - float(t))) if ok and value is not None else None
            for (k, value), ok, t in zip(keyed.items(), valid, target, strict=True)
        }
        eye_errors = [lock.symmetric_error(a, b) for a, b in zip(reference, pred, strict=True)]
        return {
            "values": keyed,
            "absolute_errors": errors,
            "eye_mean_px": float(np.mean(eye_errors)),
            "eye_px": eye_errors,
            "mouth_px": None if mouth is None else lock.symmetric_error(mouth, lip),
        }

    pred = [px[spec["eye_loops"][j]] for j in observed]
    lip = px[spec["lip_loop"]]
    scores = {
        "cache": dict(
            zip(
                c.SAME_FACE_IDENTITY_METRICS,
                [float(v) if ok else None for v, ok in zip(target, valid, strict=True)],
                strict=True,
            )
        ),
        "m4": compare(pred, lip),
        "glb_visible_eye_boundary_px": measure_visible(g, spec, cam, data, cache),
        "m3": None,
        "m3_same_camera": None,
        "mint_same_camera": None,
    }
    archive = masters.read_json(ROOT / "runs/m3_final_eval/report.json")
    _, a, l = masters.load_approved(dyn.MASTER)

    def fixed(v, camera):
        points = solve.project(v, camera)[0]
        e = [points[np.r_[l["upper_lid_" + s], l["lower_lid_" + s][-2:0:-1]]] for s in ("r", "l")]
        return compare(e, points[np.r_[l["upper_lip"], l["lower_lip"][-2:0:-1]]])

    if len(reference) == 2:
        scores["mint_same_camera"] = fixed(a["V0"], cam)
    if name in archive["cases"]:
        row = archive["cases"][name]
        baseline = ROOT / archive["run"] / name / row["selected"]
        old = row["audit"]["input"]
        if old["image_sha256"] != meta["image_sha256"]:
            raise ValueError("Different source portrait")
        v = c.load_npz_strict(baseline / "posed.npz")["frames"][0]
        scores["m3"] = fixed(v, old["camera"])
        scores["m3_same_camera"] = fixed(v, cam)
        scores["m3_run"] = archive["run"]
    if name == "ict_0000_v0":
        v, old = solve_control()
        scores["v2_m3_precritic_cage"] = fixed(v, old)
        scores["v2_m3_precritic_same_camera"] = fixed(v, cam)
    return scores


def solve_control():
    from total_head.assembly import solve

    dst = OUT / "ict_control"
    intent = dst / "intent"
    camera = masters.read_json(intent / "intent.json")
    if camera["image_sha256"] != c.sha256_file(ROOT / "data/ict/renders/ict_0000_v0.png") or camera[
        "checkpoint_sha256"
    ] != c.sha256_file(ROOT / "runs/intent_v2_calibrated_anime_sheet/best.pt"):
        raise ValueError("Control revision mismatch")
    root = solve.solve(dyn.MASTER, intent, dst / "assembly")
    return c.load_npz_strict(root / "cage.npz")["V"], camera["camera"]


def gate(audit, apertures, eyes):
    for kind in ("blend", "glb"):
        record = audit[kind]
        if (
            record["pose_count"] < 62
            or not 0 <= record["max_error"] <= 1e-6
            or record["nonmanifold"]
            or record["contacts"]
            or record["degenerate"]
            or not 0 <= record["socket_max_motion"] <= 1e-6
        ):
            raise ValueError(f"{kind} replay failed")
        for i in range(eyes):
            key = f"Eye_{i}.Blink"
            if record["leak"].get(key) != 0 or not 0.002 < record["activity"].get(key, 0) < 1.0:
                raise ValueError(f"{kind} invalid unilateral control: {key}")
    if len(apertures) != eyes or any(
        not 0 <= r["closed_gap_p95_W"] <= 0.02 or r["open_pixels"] <= 0 or r["closed_pixels"]
        for r in apertures
    ):
        raise ValueError("Incomplete closure")


def assess(folder, measure_identity=True):
    spec = masters.read_json(folder / "replay.json")
    audit = masters.read_json(folder / "audit.json")
    frames = c.load_npz_strict(folder / "frames.npz")
    eyes = len(spec["eye_loops"])
    closure = aperture_replay(frames, spec)
    gate(audit, closure, eyes)
    geo = c.load_npz_strict(folder / "geometry.npz")
    rings = dyn.loops_of(geo["f0"])
    if sorted(map(len, rings)) != [16] + [32] * eyes:
        raise ValueError("Unexpected Skin boundary")
    _, master, loops = masters.load_approved(dyn.MASTER)
    if not np.array_equal(geo["p0"][spec["neck"]], master["V0"][loops["neck"]]):
        raise ValueError("Neck changed")
    keys = spec["parts"][0]["keys"]
    if eyes == 2:
        left = int(np.argmax([geo["p0"][r, 0].mean() for r in spec["eye_loops"]]))
        for i in range(eyes):
            side = "L" if i == left else "R"
            if not np.array_equal(
                geo["d0"][keys.index("Blink_" + side)], geo["d0"][keys.index(f"Eye_{i}.Blink")]
            ):
                raise ValueError("Blink alias changed")
    data = c.load_npz_strict(folder / "packet.npz")
    meta = masters.read_json(folder / "packet.json")
    indices = dyn.active(meta, data)
    if sorted(i for group in spec["slots"].values() for i in group) != indices.tolist():
        raise ValueError("Active slot lost")
    result = {
        "status": "pass",
        "run_id": meta["run_id"],
        "eye_count": eyes,
        "slots": spec["slots"],
        "controls": keys,
        "injected": np.flatnonzero(data["slot_user_injected"]).tolist(),
        "mirrored_brows": meta.get("mirrored_brow_slots", []),
        "skin_quads": len(geo["f0"]),
        "eye_roll_deg": np.degrees(data["slot_sim3_pose"][spec["slots"]["eye_socket"], 5]).tolist(),
        "neck_length": len(spec["neck"]),
        "closure": closure,
        "roundtrip": audit,
        "identity": identity_scores(folder, frames, spec) if eyes and measure_identity else None,
        "asset_status": "review_required",
        "engine_status": "pending",
        "files": {
            n: c.sha256_file(folder / n)
            for n in (
                "packet.json",
                "packet.npz",
                "head.blend",
                "head.glb",
                "replay.json",
                "frames.npz",
                "audit.json",
            )
        },
    }
    return result


def sheet(work, cases):
    from PIL import Image, ImageDraw, ImageFont

    from total_head.assembly import solve

    font = __import__("total_core.paths", fromlist=["resolve_system_font"]).resolve_system_font("segoeui.ttf")
    w = 292
    stride = 352
    canvas = Image.new("RGB", (w * 7 + 40, 135 + stride * len(cases)), (18, 24, 35))
    draw = ImageDraw.Draw(canvas)

    def text(x, y, value, size=18, fill="#e5eaf3"):
        draw.text((x, y), value, fill=fill, font=ImageFont.truetype(str(font), size))

    text(20, 10, "TOTALHEAD    /    M4      +      IDENTITY AND INDEPENDENT SOCKET REPLAY", 32)
    text(
        22,
        61,
        "SAM 3 evidence   •   CPU render of reimported GLB   •   mint = aperture, amber = source boundary   •   diagnostic materials, not a texture or likeness approval",
        20,
        "#95bdc9",
    )
    for i, label in enumerate(
        ("REFERENCE", "RAY LOCK", "NEUTRAL", "THREE QUARTER", "ONE BLINK", "ALL CLOSED", "JAW OPEN")
    ):
        text(20 + w * i, 100, label, 17, "#7cdfcf")
    for row, (name, case) in enumerate(cases.items()):
        folder = work / name
        y = 135 + stride * row
        g = c.load_npz_strict(folder / "frames.npz")
        spec = masters.read_json(folder / "replay.json")

        def tile(i, img, y=y):
            canvas.paste(img.resize((w - 10, w - 10), Image.Resampling.LANCZOS), (20 + w * i, y))

        def view(index=0, yaw=0, wire=False, g=g, case=case):
            return render(
                g,
                index,
                yaw,
                0.39 if case["injected"] else 0.48,
                (0, -0.12) if case["injected"] else (0, 0),
                wire=wire,
            )

        if name == "blank":
            for i, ang in enumerate((0, 30, 65, 95, 140, 180, -30)):
                tile(i, view(yaw=ang, wire=i % 2 == 1))
            text(
                20,
                y + w,
                "BlankCranium   /   artist shell   •   ports closed, neck ring preserved   •   neutral turntable + GLB triangulation",
                22,
            )
            continue
        meta = masters.read_json(folder / "packet.json")
        data = c.load_npz_strict(folder / "packet.npz")
        _, _, image, cache = packet(CASES[0] if name == "h3_injected" else name)
        src = Image.open(image).convert("RGB").resize((1024, 1024))
        tile(0, src)
        lines = ImageDraw.Draw(src)
        projected = solve.project(g["frames"][0], meta["camera"])[0]

        def trace(points, color, width, lines=lines):
            p = [tuple(x) for x in points * 4]
            lines.line([*p, p[0]], fill=color, width=width, joint="curve")

        for j, i in enumerate(spec["slots"]["eye_socket"]):
            if not data["slot_user_injected"][i]:
                trace(mask_boundary(cache, data["slot_box_2d"][i] * 256, 0), "#ffc464", 12)
            trace(projected[spec["eye_loops"][j]], "#10ffe2", 5)
        if cache["sem_masks"][2].any():
            slot = spec["slots"]["oral_nasal"][0]
            trace(mask_boundary(cache, data["slot_box_2d"][slot] * 256, 2), "#ffc464", 12)
            trace(projected[spec["lip_loop"]], "#10ffe2", 5)
        cy = int(np.mean([projected[q, 1].mean() for q in spec["eye_loops"]]) * 4)
        cy = np.clip(cy, 310, 714)
        tile(1, src.crop((202, cy - 310, 822, cy + 310)))
        tile(2, view())
        tile(3, view(yaw=33))
        selected = next(
            (j for j, i in enumerate(spec["slots"]["eye_socket"]) if data["slot_user_injected"][i]),
            len(spec["eye_loops"]) - 1,
        )
        blink = f"Eye_{selected}.Blink"
        step = next(i for i, (label, _) in enumerate(spec["poses"]) if label == blink + ":1.0")
        tile(4, view(step))
        tile(5, view(-1))
        if spec["lip_loop"]:
            tile(6, view(14))
        else:
            text(20 + w * 6, y + 120, "NO ACTIVE ORAL SLOT", 18)
        score = case["identity"]["m4"]
        text(20, y + w, name + "     /     " + str(case["skin_quads"]) + " Skin quads", 21)
        text(20 + w * 2, y + w, f"Eye residual   {score['eye_mean_px']:.3f} px    /    256", 20, "#99cddd")
        text(20 + w * 4, y + w, f"{blink}    /    other eyes: 0", 20, "#7cdfcf")
        text(20 + w * 6, y + w, "GLB + BLEND    PASS", 19)
    canvas.save(work / "sheet.png")


def publish(work):
    import shutil
    import uuid

    cases = {name: assess(work / name) for name in (*CASES, "blank")}
    base = cases[CASES[0]]["identity"]
    if not base["m4"]["eye_mean_px"] < min(base[k]["eye_mean_px"] for k in ("m3", "m3_same_camera")):
        raise ValueError("Identity did not improve after camera control")
    sheet(work, cases)
    final = OUT / "runs" / uuid.uuid4().hex[:16]
    final.parent.mkdir(exist_ok=True)
    report = {
        "schema": c.COMPOSITIONAL_SCHEMA_V1,
        "status": "pass",
        "engine_status": "pending",
        "asset_status": "review_required",
        "run": final.relative_to(ROOT).as_posix(),
        "sheet_sha256": c.sha256_file(work / "sheet.png"),
        "cases": cases,
        "scope": "Frontal sockets on Mint; ICT-FaceKit ocular and oral inserts, not a reconstructed ICT skull. Flat diagnostic materials; no M3 UV, SDF or skinning claim. Shape morphs only.",
        "lineage": {"mint": c.sha256_file(dyn.MASTER / "master.npz"), "ict": c.sha256_file(dyn.ICT)},
        "observation": "SAM 3 instance masks at 128 square, angularly ordered boundary centers scaled to 256. Hair removed; topmost extreme points preserved. Unseen mouth is an artist prior, not a measured contour. Ear side ports are anatomical priors if absent. Subtype-2 crown anchors carry real Mint ear geometry, not a furry muzzle.",
        "identity": "Mean symmetric sampled loop distance in pixels against fitting evidence, not a held-out likeness score. Cache identity definition incl. input foreground extents, not true skull width. Missing labels null. Excludes injected eyes. Each slot remains in packet order.",
        "comparisons": "VIPE: actual M3 GLB positions with native and matched cameras. ICT: OOD v2 anime model CPU cage before M3 critic, not an audited M3 globe result. Mint neutral shown separately. Native M3 lid residual rubric is not the SAM contour metric.",
        "replay": "62 standard pose rows plus local sweeps and joint closure. Absent controls are idle; two-eye aliases must not be summed with the instance key. Contacts: actual GLB triangles between different objects and nonadjacent Skin triangles, not intra-insert checks. Authorised boundaries are neck, aperture rims and open artist cards.",
        "injection": "injected: zero-probability eye and crown override. h3_injected: published model active rows + SAM registration, not raw network predictions. User slots retained unmodified.",
    }
    c.atomic_write_json(work / "report.json", report)
    work.rename(final)
    preview = OUT / (final.name + ".png")
    shutil.copyfile(final / "sheet.png", preview)
    os.replace(preview, OUT / "sheet.png")
    c.atomic_write_json(OUT / "report.json", report)
    print("M4 PASS", final)


def main():
    import argparse
    import tempfile
    from concurrent.futures import ThreadPoolExecutor

    parser = argparse.ArgumentParser()
    parser.add_argument("--ict-control", action="store_true")
    parser.add_argument("--packet", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.packet or args.out:
        if not (args.packet and args.out):
            parser.error("--packet and --out must be specified together")
        export_packet(
            masters.read_json(args.packet / "compositional.json"),
            c.load_npz_strict(args.packet / "compositional.npz"),
            args.out,
        )
        return
    if args.ict_control:
        ict_control()
        return
    OUT.mkdir(parents=True, exist_ok=True)
    if not (OUT / "ict_control/intent/intent.json").exists():
        ict_control()
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        work = Path(temp) / "candidate"
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda n: generate(work, n), [*CASES, "blank"]))
        publish(work)


if __name__ == "__main__":
    if "--" in sys.argv:
        blender(Path(sys.argv[-1]))
    else:
        main()
