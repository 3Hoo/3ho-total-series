"""Blender 5.2 Armature Builder, Shape-Key Baker, GLB/Blend Exporter, and 5-Pose Audit Renderer."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, Optional

import numpy as np

from total_head.rig.landmarks import detect_facial_landmarks
from total_head.rig.skinning import STANDARD_EXPR_CHANNELS, compute_rig_bones_and_weights

BLENDER_EXE = Path(__import__("total_core.paths", fromlist=["resolve_blender_bin"]).resolve_blender_bin())


def build_facial_rig_blender(
    npz_path: Path,
    out_dir: Path,
    stem: str,
    uv_blend_path: Optional[Path] = None,
    render_poses: bool = True,
) -> Dict:
    """Attach TotalHead_Rig armature + top-4 skinning + 9 baked Shape Keys on UV-unwrapped multi-part head."""
    out_dir.mkdir(parents=True, exist_ok=True)
    d = np.load(npz_path, allow_pickle=False)
    verts = d["vertices"].astype(np.float32)
    faces = d["faces"].astype(np.int32)
    fp = d["face_parts"].astype(np.uint8)

    landmarks = detect_facial_landmarks(verts, faces, fp)
    rig_data = compute_rig_bones_and_weights(verts, faces, fp, landmarks)

    lm_json = out_dir / f"{stem}_landmarks.json"
    lm_json.write_text(json.dumps(landmarks, indent=2), encoding="utf-8")

    out_blend = (out_dir / f"{stem}_rigged.blend").resolve()
    out_glb = (out_dir / f"{stem}_rigged.glb").resolve()
    out_poses_png = (out_dir / f"{stem}_rig_poses.png").resolve()
    stats_json = (out_dir / f"{stem}_rig_stats.json").resolve()

    tmp = Path(tempfile.mkdtemp(prefix="th_rig_"))
    weights_npz = tmp / "rig_weights.npz"
    save_kw = {
        "vertices": verts,
        "faces": faces,
        "face_parts": fp,
    }
    for pname, idx_arr in rig_data["part_vertex_indices"].items():
        save_kw[f"idx_{pname}"] = idx_arr.astype(np.int32)
        save_kw[f"w_{pname}"] = rig_data["part_weights"][pname].astype(np.float32)
    np.savez_compressed(weights_npz, **save_kw)

    rig_meta_json = tmp / "rig_meta.json"
    rig_meta_json.write_text(
        json.dumps(
            {
                "bones": rig_data["bones"],
                "bone_names": rig_data["bone_names"],
                "pose_library": rig_data["pose_library"],
                "channels": STANDARD_EXPR_CHANNELS,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    shots_dir = (tmp / "pose_shots").resolve()
    shots_dir.mkdir(exist_ok=True)
    use_uv_blend = bool(uv_blend_path is not None and uv_blend_path.exists())

    bscript = f"""
import bpy, json, math
import numpy as np
from pathlib import Path
from mathutils import Euler, Matrix, Vector

meta = json.loads(Path({str(rig_meta_json.resolve())!r}).read_text(encoding="utf-8"))
bones_def = meta["bones"]
bone_names = meta["bone_names"]
pose_lib = meta["pose_library"]
channels = meta["channels"]

w_npz = np.load({str(weights_npz.resolve())!r}, allow_pickle=False)
g_verts = w_npz["vertices"].astype(np.float32)
g_faces = w_npz["faces"]
g_fp = w_npz["face_parts"]

part_specs = [
    (0, "Skin", (0.89, 0.74, 0.66, 1.0)),
    (1, "Eye_L", (0.20, 0.44, 0.80, 1.0)),
    (2, "Eye_R", (0.20, 0.44, 0.80, 1.0)),
    (3, "Brow_Lash", (0.07, 0.05, 0.05, 1.0)),
    (4, "Oral", (0.56, 0.22, 0.22, 1.0)),
]

if {use_uv_blend!r}:
    bpy.ops.wm.open_mainfile(filepath={str(uv_blend_path.resolve()) if use_uv_blend else ""!r})
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc_init = bpy.context.scene
    for pid, pname, _col in part_specs:
        m = g_fp == pid
        if not m.any():
            continue
        sub_f = g_faces[m]
        used = np.unique(sub_f[sub_f >= 0])
        rm = {{int(ov): i for i, ov in enumerate(used)}}
        polys = [[rm[int(x)] for x in r if x >= 0] for r in sub_f]
        me = bpy.data.meshes.new(pname)
        me.from_pydata(g_verts[used].tolist(), [], polys)
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        o = bpy.data.objects.new(pname, me)
        sc_init.collection.objects.link(o)

sc = bpy.context.scene

# Assign clean clay/part materials if missing (preserve UV layers!)
for pid, pname, col in part_specs:
    o = bpy.data.objects.get(pname)
    if o is None or o.type != "MESH":
        continue
    if len(o.data.materials) == 0:
        mat = bpy.data.materials.new(pname + "_Mat")
        mat.use_nodes = True
        mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = col
        mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.55 if pid == 0 else 0.35
        o.data.materials.append(mat)

# Create TotalHead_Rig Armature
arm_data = bpy.data.armatures.new("TotalHead_Rig")
arm_data.display_type = "STICK"
arm_obj = bpy.data.objects.new("TotalHead_Rig", arm_data)
arm_obj.show_in_front = True
sc.collection.objects.link(arm_obj)
bpy.context.view_layer.objects.active = arm_obj
arm_obj.select_set(True)

bpy.ops.object.mode_set(mode="EDIT")
ebones = arm_data.edit_bones
created_eb = {{}}
for bd in bones_def:
    eb = ebones.new(bd["name"])
    eb.head = Vector(bd["head"])
    eb.tail = Vector(bd["tail"])
    eb.roll = float(bd["roll"])
    if bd["parent"] and bd["parent"] in created_eb:
        eb.parent = created_eb[bd["parent"]]
    created_eb[bd["name"]] = eb
bpy.ops.object.mode_set(mode="OBJECT")

# Parent each part object to TotalHead_Rig and assign top-4 weights
part_objs = []
for pid, pname, _col in part_specs:
    o = bpy.data.objects.get(pname)
    if o is None or o.type != "MESH":
        continue
    o.parent = arm_obj
    arm_mod = o.modifiers.new("Armature", "ARMATURE")
    arm_mod.object = arm_obj
    arm_mod.use_vertex_groups = True

    idx_key = f"idx_{{pname}}"
    w_key = f"w_{{pname}}"
    if idx_key not in w_npz or w_key not in w_npz:
        continue
    expected_used = w_npz[idx_key]
    pw = w_npz[w_key]
    vgroups = {{bname: o.vertex_groups.new(name=bname) for bname in bone_names}}

    n_obj_v = len(o.data.vertices)
    if n_obj_v == len(expected_used):
        w_mapped = pw
    else:
        # KD-tree nearest fallback if vertex count differed
        from scipy.spatial import cKDTree
        ov = np.array([vt.co[:] for vt in o.data.vertices], dtype=np.float32)
        ev = g_verts[expected_used]
        _, nn = cKDTree(ev).query(ov, k=1)
        w_mapped = pw[nn]

    for vi in range(n_obj_v):
        row = w_mapped[vi]
        nz = np.flatnonzero(row > 1e-4)
        for bi_col in nz:
            vgroups[bone_names[int(bi_col)]].add([vi], float(row[int(bi_col)]), "REPLACE")

    if not o.data.shape_keys:
        o.shape_key_add(name="Basis", from_mix=False)
    part_objs.append((pname, o))

# Ensure Armature is active and all PoseBones start in XYZ Euler
def reset_pose():
    for pb in arm_obj.pose.bones:
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)
    bpy.context.view_layer.update()

def apply_world_pose(pose_dict):
    for bname, tf in pose_dict.items():
        pb = arm_obj.pose.bones.get(bname)
        if pb is None:
            continue
        pb.rotation_mode = "XYZ"
        rx, ry, rz = [math.radians(a) for a in tf.get("rot_deg", [0.0, 0.0, 0.0])]
        r_world = Euler((rx, ry, rz), "XYZ").to_matrix()
        b_rot = pb.bone.matrix_local.to_3x3()
        b_inv = b_rot.inverted()
        r_basis = b_inv @ r_world @ b_rot
        pb.rotation_euler = r_basis.to_euler("XYZ")
        t_world = Vector(tf.get("trans", [0.0, 0.0, 0.0]))
        pb.location = b_inv @ t_world
    bpy.context.view_layer.update()

# Bake all 9 STANDARD_EXPR_CHANNELS first (with ONLY Basis present so prior keys never leak)
baked_coords = {{ch: {{}} for ch in channels}}
channel_max_disp = {{}}
for ch in channels:
    reset_pose()
    p_dict = pose_lib.get(ch, {{}})
    apply_world_pose(p_dict)
    deps = bpy.context.evaluated_depsgraph_get()
    max_d = 0.0
    for pname, o in part_objs:
        ev_o = o.evaluated_get(deps)
        ev_mesh = ev_o.to_mesh()
        coords = np.empty(len(ev_mesh.vertices) * 3, dtype=np.float32)
        ev_mesh.vertices.foreach_get("co", coords)
        base_coords = np.empty(len(o.data.vertices) * 3, dtype=np.float32)
        o.data.vertices.foreach_get("co", base_coords)
        disp = np.linalg.norm((coords - base_coords).reshape(-1, 3), axis=1)
        cur_max = float(disp.max()) if len(disp) else 0.0
        if cur_max > max_d:
            max_d = cur_max
        baked_coords[ch][pname] = coords
        ev_o.to_mesh_clear()
    channel_max_disp[ch] = round(max_d, 5)

reset_pose()
for ch in channels:
    for pname, o in part_objs:
        kb = o.shape_key_add(name=ch, from_mix=False)
        kb.value = 0.0
        kb.data.foreach_set("co", baked_coords[ch][pname].tolist())
    bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath={str(out_blend)!r})
bpy.ops.export_scene.gltf(
    filepath={str(out_glb)!r},
    export_format="GLB",
    export_apply=False,
    export_skins=True,
    export_morph=True,
    export_texcoords=True,
)

if {bool(render_poses)!r}:
    sc.render.engine = "BLENDER_EEVEE"
    sc.eevee.taa_render_samples = 12
    sc.render.resolution_x = 256
    sc.render.resolution_y = 256
    sc.render.image_settings.file_format = "PNG"
    if not sc.world:
        w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
    for nm, loc, en in [("Key", (-1.8, -2.5, 1.8), 170.0), ("Fill", (2.0, -2.0, 0.5), 95.0), ("Rim", (0.0, 2.2, 1.6), 95.0)]:
        if nm not in bpy.data.objects:
            ld = bpy.data.lights.new(nm, "AREA"); ld.energy = en; ld.size = 2.0
            lo = bpy.data.objects.new(nm, ld); sc.collection.objects.link(lo); lo.location = loc
            lo.rotation_euler = (Vector((0,0,0)) - lo.location).normalized().to_track_quat("-Z", "Y").to_euler()
    cam_d = bpy.data.cameras.new("RigCam"); cam_d.lens = 54.0
    cam_o = bpy.data.objects.new("RigCam", cam_d); sc.collection.objects.link(cam_o); sc.camera = cam_o
    rad = math.radians(20.0)
    cam_o.location = (3.0 * math.sin(rad), -3.0 * math.cos(rad), 0.04)
    cam_o.rotation_euler = (Vector((0,0,0)) - cam_o.location).normalized().to_track_quat("-Z", "Y").to_euler()

    # Build lightweight wireframe bone-stick visualizer mesh for Shot 0 ("Rest+Rig") ONLY
    stick_verts = []
    stick_faces = []
    for pb in arm_obj.pose.bones:
        p0 = pb.bone.head_local
        p1 = pb.bone.tail_local
        d_b = (p1 - p0)
        if d_b.length < 1e-4:
            continue
        perp = d_b.cross(Vector((0.0, -1.0, 0.0)))
        if perp.length < 1e-4:
            perp = d_b.cross(Vector((1.0, 0.0, 0.0)))
        perp = perp.normalized() * 0.011
        b0 = len(stick_verts)
        stick_verts.extend([p0 - perp, p1 - perp, p1 + perp, p0 + perp])
        stick_faces.append([b0, b0 + 1, b0 + 2, b0 + 3])
    stick_me = bpy.data.meshes.new("BoneSticks")
    stick_me.from_pydata([v[:] for v in stick_verts], [], stick_faces)
    stick_mat = bpy.data.materials.new("Stick_Mat"); stick_mat.use_nodes = True
    stick_bsdf = stick_mat.node_tree.nodes["Principled BSDF"]
    stick_bsdf.inputs["Base Color"].default_value = (0.15, 0.92, 0.88, 1.0)
    if "Emission Color" in stick_bsdf.inputs:
        stick_bsdf.inputs["Emission Color"].default_value = (0.15, 0.92, 0.88, 1.0)
        stick_bsdf.inputs["Emission Strength"].default_value = 0.8
    stick_me.materials.append(stick_mat)
    stick_obj = bpy.data.objects.new("BoneSticks", stick_me)
    stick_obj.show_in_front = True
    sc.collection.objects.link(stick_obj)

    # Slight semi-transparency on Skin for Shot 0 so inner bones + eye pivots read clearly
    skin_o = bpy.data.objects.get("Skin")
    orig_alpha = 1.0
    skin_bsdf = None
    if skin_o and len(skin_o.data.materials) > 0:
        mat0 = skin_o.data.materials[0]
        if mat0 and mat0.use_nodes and "Principled BSDF" in mat0.node_tree.nodes:
            skin_bsdf = mat0.node_tree.nodes["Principled BSDF"]
            if "Alpha" in skin_bsdf.inputs:
                orig_alpha = float(skin_bsdf.inputs["Alpha"].default_value)

    shots = [
        ("Rest_Rig", {{}}, True),
        ("JawOpen", {{"JawOpen": 1.0}}, False),
        ("Blink", {{"Blink_L": 1.0, "Blink_R": 1.0}}, False),
        ("Smile", {{"Smile_L": 1.0, "Smile_R": 1.0}}, False),
        ("LookLeft", {{"LookLeft": 1.0}}, False),
    ]
    for sname, svals, show_sticks in shots:
        reset_pose()
        for cname, cval in svals.items():
            for _pn, po in part_objs:
                if po.data.shape_keys and cname in po.data.shape_keys.key_blocks:
                    po.data.shape_keys.key_blocks[cname].value = cval
        stick_obj.hide_render = not show_sticks
        if skin_bsdf is not None and "Alpha" in skin_bsdf.inputs:
            skin_bsdf.inputs["Alpha"].default_value = 0.62 if show_sticks else orig_alpha
        sc.render.filepath = str(Path({str(shots_dir)!r}) / f"{{sname}}.png")
        bpy.ops.render.render(write_still=True)
        for cname in svals:
            for _pn, po in part_objs:
                if po.data.shape_keys and cname in po.data.shape_keys.key_blocks:
                    po.data.shape_keys.key_blocks[cname].value = 0.0

out_stats = {{
    "num_bones": len(bones_def),
    "bone_names": bone_names,
    "channels": channels,
    "channel_max_disp": channel_max_disp,
    "rigged_blend": {str(out_blend)!r},
    "rigged_glb": {str(out_glb)!r},
    "rig_poses_png": {str(out_poses_png)!r},
    "landmarks_json": {str(lm_json.resolve())!r},
}}
Path({str(stats_json)!r}).write_text(json.dumps(out_stats, indent=2), encoding="utf-8")
"""
    spy = tmp / "build_rig.py"
    spy.write_text(bscript, encoding="utf-8")
    subprocess.run(
        [str(BLENDER_EXE), "--factory-startup", "-b", "--python-exit-code", "1", "--python", str(spy)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )

    stats = json.loads(stats_json.read_text(encoding="utf-8"))
    if render_poses:
        from PIL import Image, ImageDraw

        tiles = ["Rest_Rig", "JawOpen", "Blink", "Smile", "LookLeft"]
        sz = 256
        strip = Image.new("RGB", (len(tiles) * sz, sz), (18, 20, 24))
        draw = ImageDraw.Draw(strip)
        for ci, nm in enumerate(tiles):
            im = Image.open(shots_dir / f"{nm}.png").convert("RGB")
            strip.paste(im, (ci * sz, 0))
            draw.rectangle([ci * sz + 4, 4, ci * sz + 185, 22], fill=(0, 0, 0))
            lbl = f"{stem} | {nm}" if ci == 0 else nm
            draw.text((ci * sz + 8, 6), lbl[:28], fill=(240, 240, 240))
        strip.save(out_poses_png)
    stats["glb_bytes"] = int(out_glb.stat().st_size) if out_glb.exists() else 0
    return stats
