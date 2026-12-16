# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["numpy>=2", "scipy", "pillow", "numba", "embreex", "shapely>=2"]
# ///
"""M2 CPU bake and Blender 5.2 clean-scene replay for approved assemblies."""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import eval_stage1 as ev
from total_head import contracts as c
from total_head.assembly import calibration, masters
from total_head.rig import assembly_blender as rig

OUT = ROOT / "runs/m2_rig_texture_eval"
MASTER = ROOT / "runs/masters_v1/mint_v1"
M1 = ROOT / "runs/m1_assembly_eval/runs/aeaac2abfcd7"
MAPS = (*c.EXPORT_PART_SLOTS, "FaceSDF_Map", "ILM_Mask_Map")


def blender(mode, work, packet):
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
            str(Path(__file__)),
            "--",
            mode,
            str(work),
            str(packet),
        ],
        check=True,
        cwd=ROOT,
        env={
            **os.environ,
            "BLENDER_USER_RESOURCES": str(OUT / "blender_user"),
            "BLENDER_USER_EXTENSIONS": str(OUT / "blender_user/extensions"),
        },
    )


def source(packet):
    import bpy

    cat, a, loops = masters.load_approved(MASTER)
    cage = c.load_npz_strict(packet / "cage.npz")
    bpy.ops.wm.open_mainfile(filepath=str(MASTER / "source.blend"), load_ui=False, use_scripts=False)
    objects = ev.scene_objects()
    ids = [np.array(cat["object_vid"][o.name]) for o in objects]
    for obj, idx in zip(objects, ids, strict=True):
        xyz = cage["V"][idx]
        obj.data.vertices.foreach_set("co", xyz.ravel())
        for i, key in enumerate(obj.data.shape_keys.key_blocks):
            target = xyz if not i else xyz + cage["delta"][c.EXPORT_CONTROL_TO_ID[key.name], idx]
            key.data.foreach_set("co", np.ascontiguousarray(target).ravel())
        obj.data.update()
    bpy.context.view_layer.update()
    return cat, a, loops, cage, objects, ids


def prepare(work, packet, oracle):
    import bpy

    from total_head.uv.relax_blender import bake_chart, relax

    bpy.ops.wm.open_mainfile(filepath=str(MASTER / "source.blend"), load_ui=False, use_scripts=False)
    chart = bake_chart(ev.scene_objects()[0])
    _, a, _, cage, objects, ids = source(packet)
    if not np.array_equal(cage["uv"], a["uv0"]):
        raise ValueError("Stale master UV")
    labels = np.array([o.data.materials[f.material_index].name for o in objects for f in o.data.polygons])
    if np.any(np.diff(cage["face_slot"].astype(int)) < 0):
        raise ValueError("Unordered face slots")
    result, info = relax(objects[0], a["V0"][ids[0]])
    cage["uv"][cage["face_slot"] == 0] = result
    c.atomic_save_npz(work / "layout.npz", {"uv": cage["uv"], "labels": labels, "chart": chart})
    c.atomic_write_json(work / "uv.json", info)
    if oracle:
        calibration.style_reference()

        def pigment(mat, node, key):
            n = bpy.data.materials[mat].node_tree.nodes[node]
            color = (n.outputs if key is None else n.inputs)[key or 0].default_value
            linear = np.array(color[:3])
            return np.rint(
                255 * np.where(linear > 0.0031308, 1.055 * linear ** (1 / 2.4) - 0.055, 12.92 * linear)
            )

        iris = pigment("eyepupil_MTL", "RGB", None)
        c.atomic_save_npz(
            work / "artist.npz",
            {
                "skin": pigment("head_Skin_MTL", "Group.001", None),
                "iris": np.stack([iris, iris]),
                "white": pigment("eyepupil_MTL", "Mix", "A"),
                "ink": pigment("eyelash_MTL", "Emission", 0),
                "oral": pigment("tongue_MTL", "RGB", None),
            },
        )


def build(work, packet):
    import bpy

    from total_head.export_blender import export_assembly

    cat, a, loops, cage, objects, ids = source(packet)
    layout = c.load_npz_strict(work / "layout.npz")
    bake = c.load_npz_strict(work / "bake.npz")["uv1"]
    asset = work / "asset"
    bh = c.sha256_file(asset / "bindings.json")
    for k, (obj, idx) in enumerate(zip(objects, ids, strict=True)):
        me = obj.data
        mask = cage["face_slot"] == k
        valid = cage["faces"][mask] >= 0
        me.uv_layers[0].data.foreach_set("uv", layout["uv"][mask][valid].ravel())
        uv = me.uv_layers.new(name="BakeUV")
        uv.data.foreach_set("uv", bake[mask][valid].ravel())
        me.uv_layers.active_index = 0
        me.uv_layers[0].active_render = True
        attr = me.attributes.new("_TH_VID", "FLOAT", "POINT")
        attr.data.foreach_set("value", idx.astype(np.float32))
        obj["bindings_sha256"] = bh
    root, weights, arcs = rig.rig(objects, ids, cage, loops, cat)
    expected = rig.face_normals(objects[0])
    images = {}
    for name in MAPS:
        img = bpy.data.images.load(str(asset / (name + ".png")))
        img.colorspace_settings.name = "Non-Color" if name.endswith("_Map") else "sRGB"
        img.pack()
        img.filepath = "//" + name + ".png"
        images[name] = img
    export_assembly(objects, root, images, asset)
    c.atomic_save_npz(work / "rig.npz", {"weights": weights, "arcs": arcs, "normals": expected})
    verify(work, cat, a, loops, cage, layout, bake, bh)


def bake_maps(work, packet, intent, image):
    from PIL import Image

    from total_head.texture import albedo, eyes_cards, face_sdf

    layout = c.load_npz_strict(work / "layout.npz")
    cage = c.load_npz_strict(packet / "cage.npz")
    h = c.load_npz_strict(packet / "sculpt.npz")
    bind = masters.read_json(packet / "bindings.json")
    meta = masters.read_json(intent / "intent.json")
    d = c.load_npz_strict(intent / "intent.npz")
    c.validate_intent_bundle(meta, d, len(cage["V"]), meta["topology_sha256"])
    c.validate_assembly_bundle(h, cage, bind, meta["topology_sha256"])
    if (
        c.sha256_file(intent / "intent.npz") != meta["payload_sha256"]
        or masters.read_json(packet / "solve.json")["payload_sha256"] != meta["payload_sha256"]
    ):
        raise ValueError("Wrong M1 payload")
    asset = work / "asset"
    asset.mkdir()
    cage["uv"] = layout["uv"]
    uv = eyes_cards.bake_uv(cage, layout["labels"], layout["chart"])
    c.atomic_save_npz(work / "bake.npz", {"uv1": uv})
    cam = meta["camera"]
    if image is None:
        pal = c.load_npz_strict(work / "artist.npz")
        colors = np.array([pal.pop("skin"), *pal["iris"], pal["ink"], pal["oral"]])
        rgb = colors[d["masks"][:5].argmax(0)].astype(np.uint8)
        rgb[d["depth"] == 0] = 0
    else:
        if c.sha256_file(image) != meta["image_sha256"]:
            raise ValueError("Unpaired image")
        rgb = np.asarray(Image.open(image).convert("RGB"))
    obs = albedo.observe(work, rgb, d, cam, h)
    if image is not None:
        pal = eyes_cards.image_palette(rgb, obs[1], d["lm_px"])
    cards = eyes_cards.make_maps(asset, uv, cage["faces"], cage["face_slot"], pal)
    _, _, loops = masters.load_approved(MASTER)
    arcs = [cage["V"][loops[name]] for name in ("upper_lip", "lower_lip")]
    sdf, skin = face_sdf.bake(
        asset,
        h,
        uv[cage["face_slot"] == 0],
        layout["labels"][cage["face_slot"] == 0] == "Body.Mouth",
        obs,
        rgb,
        cam,
        pal["oral"],
        arcs,
    )
    bind.update(
        appearance="unlit_npr",
        materials=list(c.EXPORT_PART_SLOTS),
        texcoord=1,
        textures={
            key: {
                "path": key + ".png",
                "colorspace": "Non-Color" if key.endswith("_Map") else "sRGB",
                "sha256": c.sha256_file(asset / (key + ".png")),
            }
            for key in MAPS
        },
        parameters={
            "Base Texture": {name: name + ".png" for name in c.EXPORT_PART_SLOTS},
            "FaceSDF_Map": "FaceSDF_Map.png",
            "ILM_Mask_Map": "ILM_Mask_Map.png",
            "Curve Atlas Shadow": {
                "range_degrees": [-180, 180],
                "positive_x": "R",
                "negative_x": "G",
                "light": "smoothstep(-0.025,0.025,threshold-abs(azimuth_deg)/180)",
                "shadow_multiplier_linear": [0.62, 0.52, 0.64],
            },
        },
        ilm={"R": "toon shadow receiver", "G": "front region", "B": "oral interior and registered lip rim"},
        cutout={"Eyebrow_Eyelash": 0.5},
        bones=list(rig.BONES),
        correctives={name: {"control": "Blink_" + name[-1], "weight": "4*w*(1-w)"} for name in rig.ARC_NAMES},
        geometry_space="canonical",
        master_sha256=masters.read_json(MASTER / "catalog.json")["master_sha256"],
    )
    c.atomic_write_json(asset / "bindings.json", bind)
    c.atomic_write_json(work / "textures.json", {"skin": skin, "cards": cards, "sdf": sdf})


def check_images(objects, asset, glb):
    import bpy

    records = {}
    for obj in objects:
        nodes = obj.active_material.node_tree.nodes
        images = [node.image for node in nodes if node.type == "TEX_IMAGE"]
        for img in images:
            if img.packed_file is None:
                raise ValueError("Missing packed image")
            name = Path(img.name).stem
            if hashlib.sha256(img.packed_file.data).hexdigest() != c.sha256_file(asset / (name + ".png")):
                raise ValueError("Embedded texture drift: " + name)
            records[name] = [list(img.size), img.colorspace_settings.name]
        if obj.name not in records:
            raise ValueError("Missing slot texture: " + obj.name)
    if glb:
        for name in MAPS[-2:]:
            img = bpy.data.images.load(str(asset / (name + ".png")))
            img.colorspace_settings.name = masters.read_json(asset / "bindings.json")["textures"][name][
                "colorspace"
            ]
            records[name] = [list(img.size), img.colorspace_settings.name]
    for name in MAPS:
        size = 2048 if name == "Skin" or name.endswith("_Map") else 1024
        if records[name] != [[size, size], "Non-Color" if name.endswith("_Map") else "sRGB"]:
            raise ValueError("Texture metadata mismatch: " + name)
    return records


def match_attributes(objects, ids, ref, skin_ids):
    weights = []
    for obj in objects:
        (arm,) = [mod.object for mod in obj.modifiers if mod.type == "ARMATURE"]
        if not set(rig.BONES) <= set(arm.data.bones.keys()):
            raise ValueError("Incomplete skeleton")
        for v in obj.data.vertices:
            row = np.zeros(len(rig.BONES))
            for g in v.groups:
                row[rig.BONES.index(obj.vertex_groups[g.group].name)] = g.weight
            weights.append(row)
    error = float(np.max(abs(np.array(weights) - ref["weights"][np.concatenate(ids)])))
    if error > 1e-5:
        raise ValueError("Skinning drift")
    for i in (1, 2):
        if not np.all(ref["weights"][ids[i], i + 1] == 1):
            raise ValueError("Non-rigid eye weights")
    me = objects[0].data
    if not me.has_custom_normals:
        raise ValueError("Lost custom normals")
    normals = np.array([n.vector[:] for n in me.corner_normals])
    indices = np.searchsorted(skin_ids, ids[0][np.array([l.vertex_index for l in me.loops])])
    agreement = float(np.min((normals * ref["normals"][indices]).sum(1)))
    if agreement < 0.999:
        raise ValueError(f"Normal drift: {agreement}")
    return error, agreement


def replay_arcs(objects, ids, cage, ref, loops, glb, bind):
    import bpy

    arm = next(o for o in bpy.context.scene.objects if o.type == "ARMATURE")
    flat = np.concatenate(ids)
    graph = bpy.context.evaluated_depsgraph_get()
    errors = {}
    visuals = {}
    neck = 0.0
    for label, pose in ev.pose_set():
        controls = {name: pose.get(k, 0.0) for k, name in enumerate(c.EXPORT_CONTROL_CHANNELS)}
        if glb:
            for name, rule in bind["correctives"].items():
                if rule["weight"] != "4*w*(1-w)":
                    raise ValueError("Unknown corrective")
                w = controls[rule["control"]]
                controls[name] = 4 * w * (1 - w)
            for obj in objects:
                for key in obj.data.shape_keys.key_blocks[1:]:
                    key.value = controls[key.name]
        else:
            for name, w in controls.items():
                arm[name] = w
            arm.update_tag()
        bpy.context.view_layer.update()
        points = []
        for obj in objects:
            mesh = obj.evaluated_get(graph)
            points.extend(mesh.matrix_world @ v.co for v in mesh.data.vertices)
        points = np.asarray(points)
        predicted = cage["V"].astype(float)
        for k, w in pose.items():
            predicted += w * cage["delta"][k]
            if k < 2:
                predicted += 4 * w * (1 - w) * ref["arcs"][k]
        errors[label] = float(abs(points - predicted[flat]).max())
        ring = np.isin(flat, loops["neck"])
        neck = max(neck, float(abs(points[ring] - cage["V"][flat[ring]]).max()))
        if label in (
            "Blink_L:0.0",
            "Blink_L:0.5",
            "Blink_L:1.0",
            "JawOpen:1.0",
            "Smile+BrowUp",
            "LookLeft:1.0",
        ):
            visuals[label] = points
    if max(errors.values()) > ev.TOL or neck > ev.TOL:
        raise ValueError(f"Pose error {max(errors.items(), key=lambda x: x[1])}, neck {neck}")
    return errors, neck, visuals


def verify(work, cat, a, loops, cage, layout, bake, bh):
    import bpy

    asset = work / "asset"
    bind = masters.read_json(asset / "bindings.json")
    ref = c.load_npz_strict(work / "rig.npz")
    fitted = dict(a, V0=cage["V"], delta0=cage["delta"], uv0=layout["uv"])
    reports = {}
    baseline = None
    for kind in ("blend", "glb"):
        glb = kind == "glb"
        if glb:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.gltf(
                filepath=str(asset / "head.glb"), merge_vertices=False, disable_bone_shape=True
            )
        else:
            bpy.ops.wm.open_mainfile(filepath=str(asset / "head.blend"), load_ui=False, use_scripts=False)
            if bpy.context.scene.view_settings.view_transform != "Standard":
                raise ValueError("Expected Standard")
        objects = ev.scene_objects()
        ids = ev.identity(objects, len(cage["V"]))
        images = check_images(objects, asset, glb)
        weight_error, dot = match_attributes(objects, ids, ref, np.array(cat["object_vid"]["Skin"]))
        arc, neck, visuals = replay_arcs(objects, ids, cage, ref, loops, glb, bind)
        fixed = np.isin(np.concatenate(ids), np.concatenate([ids[0], ids[3]]))
        drag = float(abs(visuals["LookLeft:1.0"][fixed] - visuals["Blink_L:0.0"][fixed]).max())
        if drag > ev.TOL:
            raise ValueError("Gaze dragged skin or lashes")
        if not glb:
            rig.set_drivers(objects[0].parent, objects, False)
        for o in objects:
            o.data.uv_layers.active_index = 0
        score, baseline = ev.score_scene(objects, fitted, loops, bh, baseline)
        if score["status"] != "pass":
            c.atomic_write_json(work / "failure.json", score)
            raise ValueError("Linear controls failed: " + kind)
        for o in objects:
            o.data.uv_layers.active_index = 1
        keys, uv = ev.surface(objects, ids, dict(fitted, uv0=bake), glb)
        if not glb:
            reference = uv
        if not np.allclose(uv, reference, rtol=0, atol=ev.TOL):
            raise ValueError("TEXCOORD_1 drift")
        skin = keys[:, 0] == 0
        tri = cage["V"][keys[skin, 1:]]
        y = tri[:, :, 1].mean(1)
        front = y < (y.max() + y.min()) / 2
        td = ev.texel_ratio(tri, uv[skin], [front, ~front])
        if td < masters.read_json(work / "uv.json")["master_rest_TD"]:
            raise ValueError("Bake density regression")
        score.update(
            bake_TD_front_over_back=td,
            normal_min_dot=dot,
            weight_max_error=weight_error,
            gaze_skin_lash_drag=drag,
            eye_weight=1.0,
            arc_pose_max_error=max(arc.values()),
            arc_pose_count=len(arc),
            socket_max_motion=neck,
            textures=images,
            shader_inputs="sidecar" if glb else "packed",
            arc_peak=float(abs(ref["arcs"]).max()),
        )
        reports[kind] = score
        if glb:
            tris = []
            coords = []
            slots = []
            offset = 0
            for i, obj in enumerate(objects):
                me = obj.data
                for t in me.loop_triangles:
                    tris.append(np.array(t.vertices) + offset)
                    coords.append([me.uv_layers[1].data[j].uv[:] for j in t.loops])
                    slots.append(i)
                offset += len(me.vertices)
            views = {
                name: visuals[key]
                for name, key in zip(
                    ("neutral", "half", "blink", "jaw", "look", "smile"),
                    (
                        "Blink_L:0.0",
                        "Blink_L:0.5",
                        "Blink_L:1.0",
                        "JawOpen:1.0",
                        "LookLeft:1.0",
                        "Smile+BrowUp",
                    ),
                    strict=True,
                )
            }
            c.atomic_save_npz(
                work / "visual.npz",
                dict(views, tri=np.array(tris), uv=np.array(coords), slot=np.array(slots)),
            )
    reports["version"] = bpy.app.version_string
    c.atomic_write_json(work / "replay.json", reports)


def render(data, maps, pose, angle, yaw=0, close=False):
    from PIL import Image

    from total_head.texture.albedo import rasterize
    from total_head.texture.face_sdf import shade

    p = data[pose]
    size = 640
    sn, cs = np.sin(np.deg2rad(yaw)), np.cos(np.deg2rad(yaw))
    x, y, z = p.T
    view = np.stack([cs * x - sn * y, -z, sn * x + cs * y], axis=1)
    view[:, :2] = (view[:, :2] + [0, -0.24 if close else 0]) * size * (0.71 if close else 0.48) + size / 2
    t, b, _ = rasterize(view, data["tri"], size, size)
    valid = t >= 0
    ids = t[valid]
    slots = data["slot"][ids]
    coord = np.einsum("ij,ijk->ik", b[valid], data["uv"][ids])

    def fetch(name, mask):
        im = maps[name]
        u, v = np.clip(coord[mask], 0, 0.999999).T
        return im[-1 - (v * len(im)).astype(int), (u * len(im)).astype(int)]

    colors = np.empty((len(ids), 3), np.float32)
    for i, name in enumerate(c.EXPORT_PART_SLOTS):
        mask = slots == i
        rgba = fetch(name, mask)
        colors[mask] = rgba[:, :3]
        if i == 3 and (rgba[:, 3] < 128).any():
            raise ValueError("Card clipped within artwork")
        if i == 0:
            value = fetch("FaceSDF_Map", mask)[:, int(angle < 0)] / 255
            receiver = fetch("ILM_Mask_Map", mask)[:, 0] / 255
            dark = receiver * (1 - shade(value, angle))
            colors[mask] *= (1 - dark[:, None] * [0.38, 0.48, 0.36]) ** (1 / 2.2)
    canvas = np.empty((size, size, 3), np.uint8)
    canvas[:] = [39, 46, 58]
    canvas[valid] = np.rint(colors).astype(np.uint8)
    return Image.fromarray(canvas)


def sheet(work, cases):
    from PIL import Image, ImageDraw, ImageFont

    canvas = Image.new("RGB", (1800, 100 + 680 * len(cases)), (17, 22, 30))
    draw = ImageDraw.Draw(canvas)

    def text(x, y, label, size=19, color="#d9e3ef"):
        draw.text((x, y), label, font=ImageFont.truetype(str(__import__("total_core.paths", fromlist=["resolve_system_font"]).resolve_system_font("segoeui.ttf")), size), fill=color)

    def put(i, y, im, title):
        x = 22 + 294 * i
        canvas.paste(im.resize((278, 278), Image.Resampling.LANCZOS), (x, y))
        text(x, y + 279, title)

    text(22, 8, "TOTALHEAD    /    M2     +     FACIAL RIG   &   NPR LIGHT SWEEP", 32)
    text(
        22,
        54,
        "Clean GLB reimport   /   CPU preview using BakeUV and binding maps    •    RGB inputs at left    •    Unreal pending",
    )
    for j, case in enumerate(cases):
        folder = work / case
        data = c.load_npz_strict(folder / "visual.npz")
        maps = {name: np.asarray(Image.open(folder / "asset" / (name + ".png"))) for name in MAPS}
        title = {
            "oracle": "StyleC   /   native material palette + GT slot projection",
            "ai": "VIPE 1509   /   Intent v1",
            "calibrated": "VIPE 1509   /   Intent v2",
        }[case]
        y = 98 + 680 * j
        text(22, y, title, 21, "#ffbe62")
        y += 36
        put(
            0, y, Image.open(folder / "input.png"), "Source" if case != "oracle" else "Diagnostic slot colors"
        )
        for i, angle in enumerate((-80, -48, 0, 48, 80)):
            put(i + 1, y, render(data, maps, "neutral", angle), f"Light   {angle:+d} deg")
        y += 314
        rgb = np.asarray(Image.open(folder / "input.png")).copy()
        used = np.array(Image.open(folder / "sources.png")) > 0
        rgb[used] = [30, 252, 174]
        put(0, y, Image.fromarray(rgb), f"Green   /   {used.sum():,} source pixels")
        for i, (pose, label) in enumerate(
            [
                ("half", "Blink_L   /   0.50"),
                ("blink", "Blink_L   /   1.00"),
                ("jaw", "JawOpen"),
                ("smile", "Smile + BrowUp"),
                ("look", "LookLeft   /   yaw +32"),
            ]
        ):
            put(i + 1, y, render(data, maps, pose, 36, 32 if pose == "look" else 0, True), label)
    canvas.save(work / "sheet.png")


def audit(work, intent):
    import json
    import struct

    import shapely
    from PIL import Image
    from scipy import ndimage as ndi

    from total_head.texture import albedo, face_sdf

    asset = work / "asset"
    result = masters.read_json(work / "textures.json")
    chart = c.load_npz_strict(work / "layout.npz")["chart"]
    polygons = shapely.polygons(chart)
    if not shapely.is_valid(polygons).all():
        raise ValueError("Invalid bake chart")
    i, j = shapely.STRtree(polygons).query(polygons)
    overlap = shapely.area(shapely.intersection(polygons[i[i < j]], polygons[j[i < j]]))
    result["skin_bake_overlap_pairs"] = int(np.sum(overlap > 1e-10))
    raw = (asset / "head.glb").read_bytes()
    gltf = json.loads(raw[20 : 20 + struct.unpack_from("<I", raw, 12)[0]])
    if len(gltf["meshes"]) != 5 or len(gltf["skins"]) < 1:
        raise ValueError("Incomplete skinned assembly")
    for m in gltf["materials"]:
        if "KHR_materials_unlit" not in m["extensions"] or "normalTexture" in m or "occlusionTexture" in m:
            raise ValueError("Non-NPR material")
    (mat,) = [m for m in gltf["materials"] if m["name"].startswith("Eyebrow_Eyelash")]
    if mat["alphaMode"] != "MASK" or mat["alphaCutoff"] != 0.5:
        raise ValueError("Cutout lost")
    maps = {name: np.asarray(Image.open(asset / (name + ".png"))) for name in MAPS}
    rgba = maps["Eyebrow_Eyelash"]
    visual = c.load_npz_strict(work / "visual.npz")
    cover = albedo.uv_raster(visual["uv"][visual["slot"] == 3], 1024)[0] >= 0
    opaque = rgba[:, :, 3] > 127
    cards = result["cards"]
    cards.update(
        missing=int(np.sum(cover & ~opaque)),
        background=int(np.sum(opaque & ~ndi.binary_dilation(cover, iterations=3))),
        fringe_rgb_delta=int(np.ptp(rgba[:, :, :3].reshape(-1, 3), axis=0).max()),
    )
    if any(cards[name] for name in ("missing", "background", "fringe_rgb_delta")):
        raise ValueError(f"Invalid alpha coverage: {cards}")
    source = np.asarray(Image.open(work / "sources.png")) > 0
    masks = albedo.normalized_masks(c.load_npz_strict(intent / "intent.npz"), source.shape)
    if np.any(source & ((masks[5] >= 0.1) | (masks[0] <= 0.7) | (masks[1:5].max(0) >= 0.45))):
        raise ValueError("Disallowed source pixels")
    ilm = maps["ILM_Mask_Map"]
    visible = (ilm[:, :, 0] == 255) & (ilm[:, :, 2] == 0)
    delta = maps["Skin"][visible].astype(float) - result["skin"]["palette_srgb8"]
    outside = int(np.count_nonzero(np.linalg.norm(delta, axis=1) > 11))
    result["skin"]["out_of_palette_texels"] = outside
    if outside or result["skin_bake_overlap_pairs"]:
        raise ValueError("Skin map quality failure")
    sdf = maps["FaceSDF_Map"][visible, :2]
    levels = [np.unique(sdf[:, i]) for i in (0, 1)]
    grid = np.stack([np.resize(row, 256) for row in levels], axis=1).astype(float) / 255
    result["sdf"].update(
        face_sdf.check_sweep(grid),
        distinct_thresholds=len(np.unique(sdf)),
        asymmetric_texels=int(np.sum(sdf[:, 0] != sdf[:, 1])),
    )
    if result["sdf"]["asymmetric_texels"] == 0:
        raise ValueError("Collapsed SDF")
    result["uv"] = masters.read_json(work / "uv.json")
    result["roundtrip"] = masters.read_json(work / "replay.json")
    bind = masters.read_json(asset / "bindings.json")
    if json.dumps(bind["cartoon"], sort_keys=True) != json.dumps(
        c.UNREAL_CARTOON_BINDING_DEFAULTS, sort_keys=True
    ):
        raise ValueError("Unreal material contract drift")
    if len(bind["sockets"][0]["ring_order"]) != 16 or bind["engine_status"] != "pending":
        raise ValueError("Invalid assembly handoff")
    meta = masters.read_json(intent / "intent.json")
    manifest = {
        key: bind[key]
        for key in (
            "schema",
            "target_engine",
            "engine_status",
            "sockets",
            "master_id",
            "sample_id",
            "scale_source",
            "scale_m",
            "center_m",
        )
    }
    manifest.update(
        status="review_required",
        input=meta,
        files={p.name: c.sha256_file(p) for p in sorted(asset.iterdir())},
    )
    c.validate_asset_manifest(manifest)
    c.atomic_write_json(asset / "asset.json", manifest)
    result.update(status="pass", input=meta, asset_sha256=c.sha256_file(asset / "asset.json"))
    return result


def main():
    from total_head.assembly.solve import solve

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--ai", type=Path, default=ROOT / "runs/intent_v1_anime_sheet/eval_packets/vipe_1509_v0"
    )
    parser.add_argument("--image", type=Path, default=ROOT / "data/vipe/renders/vipe_1509_v0.png")
    parser.add_argument("--calibrated", type=Path)
    args = parser.parse_args()
    cases = {"oracle": M1 / "oracle_intent", "ai": args.ai.resolve()}
    if args.calibrated:
        cases["calibrated"] = args.calibrated.resolve()
    runs = OUT / "runs"
    runs.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        work = Path(temp) / "release"
        work.mkdir()
        results = {}
        for case, intent in cases.items():
            print("M2", case, intent, flush=True)
            packet = solve(MASTER, intent, OUT / "assembly")
            dest = work / case
            dest.mkdir()
            blender(case, dest, packet)
            bake_maps(dest, packet, intent, None if case == "oracle" else args.image)
            blender("build", dest, packet)
            results[case] = audit(dest, intent)
            results[case]["assembly"] = packet.relative_to(ROOT).as_posix()
        sheet(work, cases)
        digest = hashlib.sha256("".join(r["asset_sha256"] for r in results.values()).encode()).hexdigest()[
            :16
        ]
        final = runs / digest
        for name, result in results.items():
            result["asset"] = (final / name / "asset").relative_to(ROOT).as_posix()
        report = {
            "status": "pass",
            "schema": c.INTENT_SCHEMA_V1,
            "engine_status": "pending",
            "asset_status": "review_required",
            "run": final.relative_to(ROOT).as_posix(),
            "sheet_sha256": c.sha256_file(work / "sheet.png"),
            "scope": "CPU / Blender and clean GLB replay. Oracle RGB = native palette on GT slot masks. AI contamination checks use masks, depth and palette; no independent pixel GT. GLB base textures embedded; SDF, ILM and arc mapping supplied by sidecars.",
            **results,
        }
        c.atomic_write_json(work / "report.json", report)
        work.rename(final)
        scratch = Path(temp) / "sheet.png"
        shutil.copyfile(final / "sheet.png", scratch)
        os.replace(scratch, OUT / "sheet.png")
        c.atomic_write_json(OUT / "report.json", report)
        print("M2 PASS", final, flush=True)


if __name__ == "__main__":
    if "--" in sys.argv:
        mode, base, packet = sys.argv[sys.argv.index("--") + 1 :]
        if mode == "build":
            build(Path(base), Path(packet))
        else:
            prepare(Path(base), Path(packet), mode == "oracle")
    else:
        main()
