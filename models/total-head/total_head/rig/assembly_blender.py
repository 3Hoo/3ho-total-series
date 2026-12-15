"""Armature and head-local morph rig for the approved anime_sheet assembly."""

import heapq

import numpy as np

from total_head import contracts as c

ARC_NAMES = ("LidArc_L", "LidArc_R")
BONES = ("neck", "head", "eye.L", "eye.R")


def normalized(v):
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


def face_normals(obj):
    me = obj.data
    xyz = np.array([v.co[:] for v in me.vertices])
    original = np.array([v.normal[:] for v in me.vertices])
    lo, hi = xyz.min(0), xyz.max(0)
    radii = (hi - lo) * 0.5
    origin = (lo + hi) * 0.5
    # Transfer the gradient of the fitted ellipsoid directly; no proxy mesh is authored.
    target = normalized((xyz - origin) / (radii * radii))
    front = (origin[1] - xyz[:, 1]) / radii[1]
    blend = np.clip((front - 0.28) / 0.38, 0, 1) * np.clip((xyz[:, 2] - lo[2]) / (radii[2] * 0.35), 0, 1)
    blend *= np.clip((1 - abs(xyz[:, 0] - origin[0]) / radii[0]) * 4, 0, 1)
    blend = blend * blend * (3 - 2 * blend)
    normals = normalized(original * (1 - blend[:, None]) + target * blend[:, None])
    me.normals_split_custom_set_from_vertices(normals.tolist())
    return normals


def neck_weights(xyz, edges, ring):
    graph = [[] for _ in xyz]
    for a, b in edges:
        length = np.linalg.norm(xyz[a] - xyz[b])
        graph[a].append((b, length))
        graph[b].append((a, length))
    distance = np.full(len(xyz), np.inf)
    distance[ring] = 0
    queue = [(0, int(i)) for i in ring]
    heapq.heapify(queue)
    while queue:
        d, i = heapq.heappop(queue)
        if d > distance[i]:
            continue
        for j, cost in graph[i]:
            if d + cost < distance[j]:
                distance[j] = d + cost
                heapq.heappush(queue, (distance[j], j))
    t = np.clip(1 - distance / (0.19 * np.ptp(xyz[:, 2])), 0, 1)
    w = t * t * (3 - 2 * t)
    return np.where(w < 1e-3, 0.0, np.where(w > 1.0 - 1e-3, 1.0, w))


def lid_arc(white, delta):
    x, y, z = white[white[:, 1] < np.quantile(white[:, 1], 0.4)].T
    design = np.stack([x * x, z * z, x * z, x, z, np.ones_like(x)], axis=1)
    curvature = np.linalg.lstsq(design, y, rcond=None)[0][1]
    if not np.isfinite(curvature) or curvature <= 0:
        raise ValueError("Cannot estimate signed sagittal eye curvature")
    out = np.zeros_like(delta)
    out[:, 1] = -0.25 * curvature * delta[:, 2] ** 2
    return out


def rig(objects, ids, cage, loops, cat):
    import bpy

    arm = bpy.data.armatures.new("TotalHead")
    root = bpy.data.objects.new("TotalHead", arm)
    bpy.context.collection.objects.link(root)
    bpy.context.view_layer.objects.active = root
    root.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    v = cage["V"]
    neck = v[loops["neck"]].mean(0)
    centers = [neck, neck + [0, 0, 0.3], *(v[i].mean(0) for i in ids[1:3])]
    for j, (name, pos) in enumerate(zip(BONES, centers, strict=True)):
        bone = arm.edit_bones.new(name)
        bone.head = pos
        bone.tail = pos + np.array([0, 0, 0.3 if j == 0 else 0.16])
        if j:
            bone.parent = arm.edit_bones[BONES[0 if j == 1 else 1]]
    bpy.ops.object.mode_set(mode="OBJECT")
    weights = np.zeros((len(v), len(BONES)), np.float32)
    weights[:, 1] = 1
    indices = ids[0]
    t = neck_weights(
        v[indices], [e.vertices[:] for e in objects[0].data.edges], np.searchsorted(indices, loops["neck"])
    )
    weights[indices, 0] = t
    weights[indices, 1] = 1 - t
    arcs = []
    for k, side in enumerate(("L", "R")):
        weights[ids[k + 1], 1] = 0
        weights[ids[k + 1], k + 2] = 1
        start, stop = cat["source_spans"]["Body.Eye." + side]
        arc = lid_arc(v[start:stop], cage["delta"][k])
        arc[np.concatenate([ids[1], ids[2], ids[4]])] = 0
        arcs.append(arc)
    for obj, index in zip(objects, ids, strict=True):
        obj.vertex_groups.clear()
        for j, name in enumerate(BONES):
            group = obj.vertex_groups.new(name=name)
            for i, w in enumerate(weights[index, j]):
                if w > 0:
                    group.add([i], float(w), "REPLACE")
        obj.parent = root
        mod = obj.modifiers.new("TotalHead", "ARMATURE")
        mod.object = root
        for name, delta in zip(ARC_NAMES, arcs, strict=True):
            if np.any(abs(delta[index]) > 1e-7):
                key = obj.shape_key_add(name=name, from_mix=False)
                key.data.foreach_set("co", np.ascontiguousarray(v[index] + delta[index]).ravel())
    return root, weights, np.stack(arcs)


def set_drivers(root, objects, enable, controls=None):
    if controls is None:
        key_names = {
            key.name
            for obj in objects
            if obj.data.shape_keys
            for key in obj.data.shape_keys.key_blocks[1:]
        }
        has_ext = any(ch in key_names for ch in c.EXPORT_CONTROL_CHANNELS_M7_18[len(c.EXPORT_CONTROL_CHANNELS) :])
        controls = c.EXPORT_CONTROL_CHANNELS_M7_18 if has_ext else c.EXPORT_CONTROL_CHANNELS
    for name in controls:
        root[name] = 0.0
        root.id_properties_ui(name).update(min=0.0, max=1.0)
    for obj in objects:
        if not obj.data.shape_keys:
            continue
        for key in obj.data.shape_keys.key_blocks[1:]:
            if not enable:
                key.driver_remove("value")
                key.value = 0.0
                continue
            arc = key.name in ARC_NAMES
            control = "Blink_" + key.name[-1] if arc else key.name
            if control not in controls:
                continue
            driver = key.driver_add("value").driver
            var = driver.variables.new()
            var.name = "w"
            var.type = "SINGLE_PROP"
            var.targets[0].id = root
            var.targets[0].data_path = '["' + control + '"]'
            driver.expression = "4*w*(1-w)" if arc else "w"


def connect_maps(obj, images, preview):
    import bpy

    obj.data.materials.clear()
    mat = bpy.data.materials.new(obj.name + "_NPR")
    if obj.name == "Hair":
        mat.use_backface_culling = False
    obj.data.materials.append(mat)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    link = mat.node_tree.links.new

    def node(kind, x, y):
        n = nodes.new("ShaderNode" + kind)
        n.location = x, y
        return n

    uv = node("UVMap", -1120, 210)
    uv.uv_map = "BakeUV"

    def tex(name, y):
        n = node("TexImage", -900, y)
        n.image = images[name]
        n.label = name
        link(uv.outputs[0], n.inputs[0])
        return n

    base = tex(obj.name, 520)
    color = base.outputs[0]
    card = obj.name == "Eyebrow_Eyelash"
    out = node("OutputMaterial", 1090, 200)
    if preview and obj.name == "Skin":
        sdf = tex("FaceSDF_Map", 120)
        ilm = tex("ILM_Mask_Map", -300)
        light = node("Value", -620, -480)
        light.name = light.label = "Light azimuth degrees"
        light.outputs[0].default_value = 38
        split = node("SeparateColor", -590, 130)
        link(sdf.outputs[0], split.inputs[0])

        def math_node(op, a, b, x, y):
            n = node("Math", x, y)
            n.operation = op
            for i, value in enumerate((a, b)):
                if isinstance(value, (float, int)):
                    n.inputs[i].default_value = value
                else:
                    link(value, n.inputs[i])
            return n.outputs[0]

        angle = light.outputs[0]
        sign = math_node("LESS_THAN", angle, 0, -380, -180)
        delta = math_node("SUBTRACT", split.outputs[1], split.outputs[0], -380, 140)
        side = math_node("MULTIPLY", delta, sign, -190, 60)
        threshold = math_node("ADD", split.outputs[0], side, 0, 100)
        mag = math_node("ABSOLUTE", angle, 0, -380, -370)
        fraction = math_node("DIVIDE", mag, 180, -190, -300)
        edge = math_node("SUBTRACT", threshold, fraction, 190, 70)
        ramp = node("MapRange", 370, 110)
        ramp.interpolation_type = "SMOOTHSTEP"
        ramp.inputs[1].default_value = -0.025
        ramp.inputs[2].default_value = 0.025
        link(edge, ramp.inputs[0])
        shadow = node("MixRGB", 590, 330)
        shadow.blend_type = "MULTIPLY"
        shadow.inputs[2].default_value = (0.62, 0.52, 0.64, 1)
        control = node("SeparateColor", -550, -650)
        link(ilm.outputs[0], control.inputs[0])
        dark = math_node("SUBTRACT", 1, ramp.outputs[0], 570, -80)
        link(math_node("MULTIPLY", dark, control.outputs[0], 760, -120), shadow.inputs[0])
        link(color, shadow.inputs[1])
        color = shadow.outputs[0]
    if preview:
        shader = node("Emission", 810, 360)
        link(color, shader.inputs[0])
        if card:
            transparent = node("BsdfTransparent", 550, 30)
            mix = node("MixShader", 850, 50)
            cut = node("Math", 250, 150)
            cut.operation = "GREATER_THAN"
            cut.inputs[1].default_value = 0.5
            link(base.outputs[1], cut.inputs[0])
            link(cut.outputs[0], mix.inputs[0])
            link(transparent.outputs[0], mix.inputs[1])
            link(shader.outputs[0], mix.inputs[2])
            shader = mix
    else:
        shader = node("BsdfPrincipled", 650, 300)
        link(color, shader.inputs["Base Color"])
        if card:
            link(base.outputs[1], shader.inputs["Alpha"])
    link(shader.outputs[0], out.inputs[0])
