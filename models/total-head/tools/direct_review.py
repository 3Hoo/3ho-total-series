"""Clay review of the saved prediction with distinct part colors. No source geometry."""

import sys
from pathlib import Path

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1 :]
wire = "--wire" in args
for arg in (s for s in args if s != "--wire"):
    folder = Path(arg).resolve()
    bpy.ops.wm.open_mainfile(filepath=str(folder / "head.blend"), load_ui=False)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 10
    scene.cycles.use_denoising = True
    scene.render.resolution_x = scene.render.resolution_y = 640
    scene.render.resolution_percentage = 100
    scene.world = bpy.data.worlds.new("Review")
    scene.world.color = (0.14, 0.16, 0.2)
    palette = {
        "Skin": (0.6, 0.49, 0.39),
        "Nose": (0.57, 0.4, 0.33),
        "Eye": (0.29, 0.65, 0.69),
        "Brow": (0.07, 0.04, 0.03),
        "Lash": (0.06, 0.03, 0.02),
        "Mouth": (0.24, 0.045, 0.06),
        "Freckles": (0.17, 0.08, 0.04),
    }
    for obj in scene.objects:
        label = obj.name.split(".")[0]
        mat = bpy.data.materials.new(obj.name)
        mat.diffuse_color = (*palette.get(label, (0.36, 0.51, 0.58)), 1)
        mat.use_nodes = True
        mat.node_tree.nodes.get("Principled BSDF").inputs[
            "Base Color"
        ].default_value = mat.diffuse_color
        obj.data.materials.append(mat)
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 2.3
    camera.location = (1.4, -6, 0.35)
    camera.rotation_euler = (-camera.location).to_track_quat("-Z", "Y").to_euler()
    for i, (pos, power) in enumerate(
        [((-2, -3, 3), 300), ((3, -2, 1), 145), ((1, 2, 3), 280)]
    ):
        light = bpy.data.objects.new(
            f"Light{i}", bpy.data.lights.new(f"Light{i}", "AREA")
        )
        scene.collection.objects.link(light)
        light.location = Vector(pos)
        light.rotation_euler = (-light.location).to_track_quat("-Z", "Y").to_euler()
        light.data.energy = power
        light.data.size = 3
    if wire:
        # Mark only the actual predicted edges. No triangulation overlays.
        scene.render.resolution_x = scene.render.resolution_y = 1080
        scene.render.use_freestyle = True
        settings = bpy.context.view_layer.freestyle_settings
        lines = (
            settings.linesets[0]
            if len(settings.linesets)
            else settings.linesets.new("Native edges")
        )
        lines.select_by_edge_types = True
        lines.select_edge_mark = True
        lines.select_silhouette = False
        lines.select_border = False
        lines.select_crease = False
        if not lines.linestyle:
            lines.linestyle = bpy.data.linestyles.new("Topology")
        lines.linestyle.thickness = 0.9
        lines.linestyle.color = (0.016, 0.026, 0.044)
        lines.linestyle.alpha = 0.76
        bpy.ops.object.select_all(action="DESELECT")
        for obj in scene.objects:
            if obj.type == "MESH":
                obj.select_set(True)
                bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.mark_freestyle_edge(clear=False)
        bpy.ops.object.mode_set(mode="OBJECT")
    scene.render.filepath = str(folder / ("wire.png" if wire else "clay.png"))
    bpy.ops.render.render(write_still=True)
