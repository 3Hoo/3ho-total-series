"""Render the depth of any .blend scene as a guide video for video-long-minimaxh3 or video-guide-wan22-vace.

    blender -b scene.blend --python-exit-code 1 --python render_depth_guide.py -- --out guide.mp4 --size 864x480 --fps 24

Uses the scene camera and frame range; near is white, far and empty space are black. The .blend is never saved.
--fps 24 for MiniMax H3, 16 for Wan. --near/--far fix the depth range in metres; by default it spans what the camera sees.
Needs ffmpeg on PATH.
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

import bpy
from mathutils import Vector


def depth_range(scene, camera, frames, columns=48, rows=27):
    """Nearest and farthest surface the camera really sees, from a grid of rays on a few frames."""
    depths = []
    for frame in frames:
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        world = camera.evaluated_get(graph).matrix_world
        _, right, left, top = camera.data.view_frame(scene=scene)  # top right, bottom right, bottom left, top left
        for i in range(columns):
            for j in range(rows):
                local = left.lerp(right, (i + 0.5) / columns)
                local.y = left.y + (top.y - left.y) * (j + 0.5) / rows
                if camera.data.type == "ORTHO":
                    start, ray = world @ local, world.to_3x3() @ Vector((0, 0, -1))
                else:
                    start, ray = world.translation, world.to_3x3() @ local
                hit, point, *_ = scene.ray_cast(graph, start, ray.normalized())
                if hit:
                    depths.append(-(world.inverted() @ point).z)
    if not depths:
        raise SystemExit("The scene camera sees no surface")
    return max(min(depths), camera.data.clip_start), min(max(depths), camera.data.clip_end)


def depth_material(near, far):
    """Emit inverse depth, the scale depth estimators use: 1 at near, almost 0 at far."""
    material = bpy.data.materials.new("depth_guide")
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    camera = tree.nodes.new("ShaderNodeCameraData")
    inverse = tree.nodes.new("ShaderNodeMath")
    inverse.operation = "DIVIDE"
    inverse.inputs[0].default_value = 1.0
    ramp = tree.nodes.new("ShaderNodeMapRange")
    # Never fully black, so the farthest surface still differs from empty space.
    for name, value in (("From Min", 1 / far), ("From Max", 1 / near), ("To Min", 0.05), ("To Max", 1.0)):
        ramp.inputs[name].default_value = value
    light = tree.nodes.new("ShaderNodeEmission")
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(camera.outputs["View Z Depth"], inverse.inputs[1])
    tree.links.new(inverse.outputs["Value"], ramp.inputs["Value"])
    tree.links.new(ramp.outputs["Result"], light.inputs["Color"])
    tree.links.new(light.outputs["Emission"], out.inputs["Surface"])
    return material


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--size", default="864x480")
    p.add_argument("--fps", type=int, default=24)
    p.add_argument("--near", type=float)
    p.add_argument("--far", type=float)
    a = p.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    scene = bpy.context.scene
    if scene.camera is None:
        raise SystemExit("The scene has no active camera")
    width, height = map(int, a.size.lower().split("x"))

    engines = scene.render.bl_rna.properties["engine"].enum_items.keys()
    scene.render.engine = next(e for e in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT") if e in engines)
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = width, height, 100
    scene.render.use_compositing = scene.render.use_sequencer = scene.render.use_motion_blur = False
    scene.camera.data.dof.use_dof = False

    source_fps = scene.render.fps / scene.render.fps_base
    count = max(1, round((scene.frame_end - scene.frame_start + 1) * a.fps / source_fps))
    times = [scene.frame_start + i * source_fps / a.fps for i in range(count)]
    near, far = depth_range(scene, scene.camera, range(scene.frame_start, scene.frame_end + 1, max(1, count // 24)))
    near, far = a.near if a.near is not None else near, a.far if a.far is not None else far

    scene.view_settings.view_transform = "Raw"
    scene.view_settings.look = "None"
    scene.view_settings.exposure, scene.view_settings.gamma = 0.0, 1.0
    scene.world = bpy.data.worlds.new("depth_guide")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0, 0, 0, 1)
    if hasattr(scene.render.image_settings, "media_type"):
        scene.render.image_settings.media_type = "IMAGE"
    scene.render.image_settings.file_format = "PNG"
    for layer in scene.view_layers:
        layer.material_override = depth_material(near, far)

    a.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for i, time in enumerate(times):
            scene.frame_set(int(time), subframe=time - int(time))
            scene.render.filepath = str(Path(tmp) / f"{i:05d}.png")
            bpy.ops.render.render(write_still=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(a.fps), "-i", str(Path(tmp) / "%05d.png"),
                        "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", str(a.out)], check=True)
    print(f"GUIDE_OK {a.out} {count} frames {a.fps} fps depth {near:.2f}-{far:.2f} m")


main()
