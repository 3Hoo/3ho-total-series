"""Render EEVEE review shots of the current material (own camera + key sun + brighter world; the scene is restored).

blender-asset-qa's review_shots.py uses Workbench, which cannot show Ucupaint's procedural layers.
  --object Suzanne --out //review/v1.png [--views front tq top] [--res 560]
Writes <out>_<view>.png per view and returns their paths.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _yp  # noqa: E402,F401  (sets up _bpyx import path)
from _bpyx import cli, parser  # noqa: E402

import bpy  # noqa: E402
from mathutils import Euler, Vector  # noqa: E402

DIRS = {"front": (0, -1, 0.15), "tq": (1, -0.92, 0.55), "top": (0.003, -0.35, 1),
        "back": (0, 1, 0.15), "left": (-1, 0, 0.15), "right": (1, 0, 0.15)}


def run(object=None, out="//review/review.png", views=None, res=560, **_):
    ob = bpy.data.objects[object] if object else bpy.context.view_layer.objects.active
    bpy.context.view_layer.update()
    pts = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    center = sum(pts, Vector()) / 8
    dist = max((p - center).length for p in pts) * 2.3  # fills the frame at 60 mm

    sc, r = bpy.context.scene, bpy.context.scene.render
    keep = (sc.camera, r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage,
            r.filepath, sc.eevee.taa_render_samples)
    bg = next((n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND"), None) if sc.world else None
    keep_bg = (tuple(bg.inputs[0].default_value), bg.inputs[1].default_value) if bg else None
    cam = bpy.data.objects.new("_review_cam", bpy.data.cameras.new("_review_cam"))
    sun = bpy.data.objects.new("_review_sun", bpy.data.lights.new("_review_sun", "SUN"))
    outs = []
    try:
        sc.collection.objects.link(cam)
        sc.collection.objects.link(sun)
        cam.data.lens = 60
        sun.data.energy = 3.0
        sun.rotation_euler = Euler((math.radians(50), 0, math.radians(-35)))
        r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage = "BLENDER_EEVEE", res, res, 100
        sc.eevee.taa_render_samples = 16
        if bg:
            bg.inputs[0].default_value, bg.inputs[1].default_value = (0.45, 0.47, 0.52, 1), 1.0
        base = bpy.path.abspath(out)
        os.makedirs(os.path.dirname(base) or ".", exist_ok=True)
        for v in views or ["front", "tq", "top"]:
            d = Vector(DIRS[v]).normalized()
            cam.location = center + d * dist
            cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
            sc.camera = cam
            r.filepath = base.replace(".png", f"_{v}.png")
            bpy.ops.render.render(write_still=True)
            outs.append(r.filepath)
    finally:
        (sc.camera, r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage,
         r.filepath, sc.eevee.taa_render_samples) = keep
        if bg:
            bg.inputs[0].default_value, bg.inputs[1].default_value = keep_bg
        for o, coll in ((cam, bpy.data.cameras), (sun, bpy.data.lights)):
            data = o.data
            bpy.data.objects.remove(o)
            coll.remove(data)
    return {"ok": True, "files": outs}


if __name__ == "__main__":
    p = parser(__doc__)
    p.add_argument("--object")
    p.add_argument("--out", default="//review/review.png")
    p.add_argument("--views", nargs="*", default=None, help=f"subset of {list(DIRS)}")
    p.add_argument("--res", type=int, default=560)
    cli(run, p)
