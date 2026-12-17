"""Publish immutable part definitions and consume them without the producer workspace."""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .look import apply_look, material_recipe
from .recipe import build_ue_recipe
from .scene import load_scene


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def relative(base, name):
    if not isinstance(name, str) or not name or Path(name).anchor or "\\" in name or ":" in name:
        raise ValueError("Expected a relative path using forward slashes")
    return (base / name).resolve(strict=True)


def checked(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch: {path.name}")
    return data


def view_settings(request):
    view = {}
    for key, default, limit in (("yaw", -18, 180), ("pitch", 3, 90), ("azimuth", 38, 180)):
        value = request.get(key, default)
        if type(value) not in (float, int) or not -limit <= value <= limit:
            raise ValueError(f"Invalid {key}, expected degrees in [-{limit}, {limit}]")
        view[key] = float(value)
    return view


def _freeze(materials, roots):
    blobs, paths = {}, {}

    def capture(tex):
        key = tex.source, tex.path
        if key not in paths:
            root = roots[tex.source]
            path = relative(root, tex.path)
            if not path.is_relative_to(root):
                raise ValueError(f"Texture outside source: {tex.path}")
            data = path.read_bytes()
            if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError(f"Expected PNG: {tex.path}")
            digest = sha256(data).hexdigest()
            paths[key] = digest
            blobs[digest] = data
        digest = paths[key]
        if tex.sha256 and tex.sha256 != digest:
            raise ValueError(f"SHA-256 mismatch: {tex.path}")
        return replace(tex, path=f"textures/{digest}.png", sha256=digest)

    slots = tuple(replace(s, textures=tuple(map(capture, s.textures))) for s in materials.slots)
    return replace(materials, slots=slots), blobs


def publish(out, scene, blobs, view, recipe, marker, manifest, source=None):
    import cv2
    from total_preview.render import render_sheet

    if out.exists():
        raise FileExistsError(f"Use a new output version: {out}")
    maps = {(t.source, t.path): blobs[t.sha256] for s in scene.materials.slots for t in s.textures}
    sheet, report = render_sheet(scene, maps, **view)
    ok, png = cv2.imencode(".png", sheet, [cv2.IMWRITE_PNG_COMPRESSION, 2])
    if not ok:
        raise ValueError("Sheet encoding failed")
    report.update(asset_id=scene.materials.asset_id, bounds_m=[v.tolist() for v in scene.bounds],
                  size=[sheet.shape[1], sheet.shape[0]])
    if scene.materials.glb_sha256:
        report["glb_sha256"] = scene.materials.glb_sha256
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as work:
        stage = Path(work) / "version"
        (stage / "textures").mkdir(parents=True)
        for digest, data in blobs.items():
            (stage / f"textures/{digest}.png").write_bytes(data)
        if source:
            (stage / "source").mkdir()
            for name, data in source.items():
                (stage / "source" / name).write_bytes(data)
        recipe["engine_status"] = "pending"
        for key, name, data in (("sheet", "sheet.png", png.tobytes()), ("report", "report.json", encode(report))):
            (stage / name).write_bytes(data)
            recipe[key] = dict(path=name, sha256=sha256(data).hexdigest())
        payload = encode(recipe)
        (stage / "bindings.json").write_bytes(payload)
        if manifest is not None:
            manifest.update(bindings_sha256=sha256(payload).hexdigest(), engine_status="pending")
            (stage / marker).write_bytes(encode(manifest))
        stage.rename(out)
    return report


def define(request_file: Path, out: Path, *, legacy=False):
    if out.exists():
        raise FileExistsError(f"Use a new output version: {out}")
    request_file = request_file.resolve(strict=True)
    raw = request_file.read_bytes()
    request = json.loads(raw)
    allowed = {"glb", "texture_set", "yaw", "pitch", "azimuth"}
    if not legacy:
        allowed.add("settings")
    if not isinstance(request, dict) or set(request) - allowed:
        raise ValueError("Unexpected material request fields")
    view = view_settings(request)
    glb = relative(request_file.parent, request["glb"])
    roots = {"producer": glb.parent}
    source = {name: (glb.parent / name).read_bytes() for name in ("asset.json", "bindings.json")}
    inputs = {"request": sha256(raw).hexdigest()}
    inputs.update({Path(k).stem: sha256(v).hexdigest() for k, v in source.items()})
    texture_set = None
    if "texture_set" in request:
        path = relative(request_file.parent, request["texture_set"])
        data = path.read_bytes()
        inputs["texture_set"] = sha256(data).hexdigest()
        texture_set = json.loads(data)
        roots["override"] = path.parent
    scene = load_scene(glb, json.loads(source["asset.json"]), json.loads(source["bindings.json"]),
                       texture_set=texture_set, texture_set_dir=roots.get("override"))
    materials, blobs = _freeze(scene.materials, roots)
    scene = replace(scene, materials=materials)
    if legacy:
        recipe = build_ue_recipe(materials)
        for instance in recipe["instances"]:
            if "LightAzimuthDeg" in instance["scalars"]:
                instance["scalars"]["LightAzimuthDeg"] = view["azimuth"]
        recipe["inputs"] = inputs
        return publish(out, scene, blobs, view, recipe, None, None)
    settings = request.get("settings", [])
    materials = apply_look(materials, settings)
    scene = replace(scene, materials=materials)
    source["scene.glb"] = checked(glb, materials.glb_sha256)
    recipe = material_recipe(materials, namespace="part", azimuth=view["azimuth"])
    definition = dict(schema="total.material.definition/1", glb_sha256=materials.glb_sha256,
                      inputs=inputs, view=view, settings=settings)
    return publish(out, scene, blobs, view, recipe, "material.json", definition, source)

def load_definition(path, digest):
    data = json.loads(checked(path, digest))
    if data["schema"] != "total.material.definition/1" or data["engine_status"] != "pending":
        raise ValueError("Expected a Stage 4 material definition")
    base = path.parent
    recipe = json.loads(checked(base / "bindings.json", data["bindings_sha256"]))
    for key in ("sheet", "report"):
        name = {"sheet": "sheet.png", "report": "report.json"}[key]
        if recipe[key]["path"] != name:
            raise ValueError("Unexpected evidence path")
        checked(base / name, recipe.pop(key)["sha256"])
    source = base / "source"
    asset, bindings = (json.loads(checked(source / f"{name}.json", data["inputs"][name]))
                       for name in ("asset", "bindings"))
    refs = {}
    overrides = []
    blobs = {}
    for instance in recipe["instances"]:
        part, slot = instance["part"], instance["slot"]
        for semantic, texture in instance["textures"].items():
            key = texture["sha256"]
            if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
                raise ValueError("Invalid texture SHA-256")
            if texture["path"] != f"textures/{key}.png":
                raise ValueError("Unexpected texture path")
            if key not in blobs:
                blobs[key] = checked(base / texture["path"], key)
            refs[part, slot, semantic] = texture
            if texture["source"] == "override":
                overrides.append(dict(texture, part=part, slot=slot, semantic=semantic))
    texture_set = dict(schema="total.texture.set/1", glb_sha256=data["glb_sha256"], maps=overrides)
    scene = load_scene(source / "scene.glb", asset, bindings, texture_set=texture_set, texture_set_dir=base)
    if scene.materials.glb_sha256 != data["glb_sha256"]:
        raise ValueError("Source GLB mismatch")

    def bind(slot):
        textures = []
        for tex in slot.textures:
            ref = refs[slot.part, slot.slot, tex.semantic]
            if tex.sha256 and tex.sha256 != ref["sha256"]:
                raise ValueError("Producer map SHA-256 mismatch")
            textures.append(replace(tex, path=ref["path"], sha256=ref["sha256"]))
        return replace(slot, textures=tuple(textures))

    materials = replace(scene.materials, slots=tuple(map(bind, scene.materials.slots)))
    materials = apply_look(materials, data["settings"])
    if material_recipe(materials, namespace="part", azimuth=data["view"]["azimuth"]) != recipe:
        raise ValueError("Recipe does not match the source bundle")
    return replace(scene, materials=materials), blobs
