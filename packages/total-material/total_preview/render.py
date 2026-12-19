"""A 1024px material sheet with a fixed-camera light sweep."""

from dataclasses import dataclass
import math

import cv2
import moderngl as gl
import numpy as np

from . import shaders
from total_material._textures import SEMANTICS
from total_material.scene import Scene

AZIMUTHS = tuple(range(-135, 136, 45))
_MODES = {"pbr": 0, "trim": 0, "npr_body": 1, "npr_face": 2, "npr_unlit": 3}
_MAPS = SEMANTICS


@dataclass(frozen=True)
class View:
    name: str
    yaw: float
    pitch: float
    azimuth: float
    zoom: float = 1.0


def _camera(bounds, view, aspect, face):
    lo, hi = bounds
    center = (lo + hi) * 0.5
    extent = (hi - lo) * 0.5
    yaw, pitch = map(math.radians, (view.yaw, view.pitch))
    direction = np.array([math.sin(yaw)*math.cos(pitch), -math.cos(yaw)*math.cos(pitch), math.sin(pitch)])
    right = np.array([math.cos(yaw), math.sin(yaw), 0])
    rotation = np.stack((right, np.cross(direction, right), direction))
    f = 1 / math.tan(math.radians(13))
    radius = np.linalg.norm(extent)
    if not radius > 0:
        raise ValueError("Empty scene bounds")
    if face:
        center[2] += extent[2] * 0.04
        distance = max(extent[2] * 5.2, 0.42)
    else:
        width, height, depth = np.abs(rotation) @ extent
        distance = max(width/aspect, height) * f * 1.07 + depth
    eye = center + distance * direction
    near, far = max(distance - 1.2*radius, radius*0.01), distance + 1.2*radius
    projection = np.array([
        [view.zoom*f/aspect, 0, 0, 0], [0, view.zoom*f, 0, 0],
        [0, 0, -(far+near)/(far-near), -2*near*far/(far-near)], [0, 0, -1, 0],
    ])
    modelview = np.eye(4)
    modelview[:3, :3] = rotation
    modelview[:3, 3] = -rotation @ eye
    return (projection @ modelview).T.astype("f4").tobytes(), tuple(eye)


def _studio(ctx):
    v, u = np.mgrid[0:128, 0:256].astype("f4")
    theta = (u + 0.5) * (2*np.pi/256) - np.pi
    phi = (v + 0.5) * (np.pi/128)
    rays = np.stack((np.cos(theta)*np.sin(phi), np.sin(theta)*np.sin(phi), np.cos(phi)), axis=-1)
    image = 0.13 + (rays[:, :, 2:3] + 1) * np.array([0.16, 0.20, 0.27], "f4")
    for direction, power, rgb in [((-1, -1, 1), 16, (2.2, 2.3, 2.5)), ((1, 1, 0.65), 32, (4, 3.4, 2.9))]:
        unit = np.asarray(direction, "f4") / np.linalg.norm(direction)
        image += np.maximum(rays @ unit, 0)[:, :, None]**power * rgb
    env = ctx.texture((256, 128), 3, image.tobytes(), dtype="f4")
    env.repeat_y = False
    env.build_mipmaps()
    return env


def _upload(ctx, data, srgb):
    pixels = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if pixels is None or pixels.dtype != np.uint8 or (pixels.ndim == 3 and pixels.shape[2] not in (3, 4)):
        raise ValueError("Expected an 8-bit texture")
    rgba = cv2.cvtColor(pixels, cv2.COLOR_BGR2RGBA if pixels.ndim == 3 else cv2.COLOR_GRAY2RGBA)
    tex = ctx.texture((rgba.shape[1], rgba.shape[0]), 4, rgba.tobytes(),
                      internal_format=0x8C43 if srgb else 0x8058)
    tex.build_mipmaps()
    return tex


def _prepare(ctx, program, scene, maps):
    for i, name in enumerate(_MAPS):
        program["normalMap" if name == "normal" else name] = i
    env = _studio(ctx)
    env.use(len(_MAPS))
    program["studio"] = len(_MAPS)
    materials = {s.key: s for s in scene.materials.slots}
    white = ctx.texture((1, 1), 4, bytes([255]*4))
    neutral = ctx.texture((1, 1), 4, bytes((128, 128, 255, 255)))
    textures = {}
    draws = []
    for surface in scene.surfaces:
        slot = materials[surface.key]
        bound = [neutral if key == "normal" else white for key in _MAPS]
        for ref in slot.textures:
            key = (ref.source, ref.path, ref.color_space)
            if key not in textures:
                textures[key] = _upload(ctx, maps[key[:2]], ref.color_space == "sRGB")
            bound[_MAPS.index(ref.semantic)] = textures[key]
        attributes = ["position", "normal", *(f"attr_uv_{name}" for name in _MAPS)]
        layout = "3f 3f" + " 2f" * len(_MAPS)
        vao = ctx.vertex_array(program, [(ctx.buffer(surface.vertices), layout, *attributes)], ctx.buffer(surface.indices))
        draws.append((vao, slot, bound))
    return env, draws


def _tile(ctx, program, draws, bounds, face, view, size, npr):
    w, h = (2 * n for n in size)
    camera, eye = _camera(bounds, view, w/h, face)
    program["camera"].write(camera)
    program["eye"] = eye
    ctx.viewport = (0, 0, w, h)
    ctx.clear(0.13, 0.15, 0.18, 0.0)
    for vao, slot, textures in draws:
        program["azimuth"] = slot.light_azimuth(view.azimuth)
        ctx.enable_only(gl.DEPTH_TEST if slot.two_sided else gl.DEPTH_TEST | gl.CULL_FACE)
        program["mode"] = _MODES[slot.workflow]
        program["cutoff"] = slot.alpha_cutoff or 0.0
        program["strength"] = slot.normal_strength if any(t.semantic == "normal" for t in slot.textures) else 0.
        program["baseFactor"] = slot.base_factor
        program["emissiveFactor"] = slot.emissive_factor
        program["roughnessFactor"] = slot.roughness
        program["metallicFactor"] = slot.metallic
        program["aoStrength"] = slot.ao_strength
        program["packedAO"] = slot.packed_ao
        program["tint"] = slot.tint
        program["roughnessBias"] = slot.roughness_bias
        program["green"] = -1.0 if any(t.normal_space == "DirectX_-Y" for t in slot.textures) else 1.0
        for unit, texture in enumerate(textures):
            texture.use(unit)
        vao.render()
    buf = ctx.fbo.read(viewport=(0, 0, w, h), components=4)
    rgba = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)[::-1]
    coverage = rgba[:, :, 3]
    if not coverage.any():
        raise ValueError(f"{view.name}: empty preview")
    tile = np.ascontiguousarray(rgba[:, :, 2::-1])
    if npr:
        edge = cv2.dilate(coverage, np.ones((5, 5), np.uint8)) > coverage
        tile[edge] = (21, 15, 20)
    return cv2.resize(tile, size, interpolation=cv2.INTER_AREA)


def _label(image, text, origin, size=0.45, color=(203, 196, 185)):
    cv2.putText(image, text, origin, cv2.FONT_HERSHEY_SIMPLEX, size, color, 1, cv2.LINE_AA)


def _balance(tile):
    h, w = tile.shape[:2]
    lum = tile[int(h*.40):int(h*.65)] @ np.array((0.0722, 0.7152, 0.2126), dtype="f4")
    return float((lum[:, int(w*.52):int(w*.68)].mean() - lum[:, int(w*.32):int(w*.48)].mean()) / 255)


def render_sheet(scene: Scene, maps, *, yaw=-18.0, pitch=3.0, azimuth=38.0):
    face = scene.materials.glb_sha256 is not None and any(s.workflow == "npr_face" for s in scene.materials.slots)
    npr = any(s.workflow.startswith("npr_") for s in scene.materials.slots)
    views = [View("FULL", 0, 3, azimuth), View("DETAIL", yaw, pitch, azimuth, 1.5)]
    views += [View(f"LIGHT  {a:+d}", yaw, pitch, a) for a in AZIMUTHS]
    views.append(View("REVERSE", 180, 4, azimuth))
    sheet = np.full((1024, 1024, 3), (28, 24, 22), np.uint8)
    _label(sheet, scene.materials.asset_id, (16, 31), 0.66, (245, 244, 241))
    _label(sheet, "NPR   /   STANDARD" if npr else "PBR   /   ACES FILMIC", (785, 30), color=(174, 212, 101))
    bounds = scene.bounds
    with gl.create_standalone_context(require=330) as ctx:
        program = ctx.program(vertex_shader=shaders.VERTEX, fragment_shader=shaders.FRAGMENT)
        env, draws = _prepare(ctx, program, scene, maps)
        fbo = ctx.simple_framebuffer((1024, 828), components=4)
        fbo.use()
        lights, records = {}, []
        for i, view in enumerate(views):
            if i < 2:
                x, y, w, h = i*512, 48, 512, 414
            else:
                x, y, w, h = (i-2)%4*256, 496+(i-2)//4*264, 256, 236
            tile = _tile(ctx, program, draws, bounds, face, view, (w, h), npr)
            if view.name.startswith("LIGHT"):
                lights[view.azimuth] = tile
            sheet[y:y+h, x:x+w] = tile
            _label(sheet, view.name, (x+12, y+h+19))
            record = {**vars(view), "rect": [x, y, w, h]}
            if scene.materials.glb_sha256 is None:
                record["face_azimuths"] = [s.light_azimuth(view.azimuth) for s in scene.materials.slots
                                            if s.workflow == "npr_face"]
            records.append(record)
        delta = float(cv2.absdiff(lights[-90], lights[90]).mean())
        if delta == 0 and any(s.workflow != "npr_unlit" for s in scene.materials.slots):
            raise ValueError("No light response")
        report = {"gpu": ctx.info["GL_RENDERER"], "driver": ctx.info["GL_VERSION"],
                  "views": records, "light_delta_rgb255": delta}
        if face:
            balance = {str(a): _balance(tile) for a, tile in lights.items()}
            report["cheek_balance"] = balance
            report["cheek_delta"] = balance["90"] - balance["-90"]
        return sheet, report
