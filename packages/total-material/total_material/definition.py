"""Resolve a scene once and share its effective materials with review and assembly."""

from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from total_core import load_glb, validate_license_gate

from ._textures import checked_bytes, texture
from .look import apply_look, material_recipe
from .materials import MaterialInputs, SlotMaterial
from .scene import bind_scene, load_scene


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False, default=os.fspath) + "\n").encode()


def request_data(request):
    if isinstance(request, dict):
        return Path.cwd(), request
    path = Path(request).resolve(strict=True)
    return path.parent, json.loads(path.read_bytes())


def view_settings(request):
    view = {}
    for key, default, limit in (("yaw", -18, 180), ("pitch", 3, 90), ("azimuth", 38, 180)):
        value = request.get(key, default)
        if type(value) not in (float, int) or not -limit <= value <= limit:
            raise ValueError(f"Invalid {key}, expected degrees in [-{limit}, {limit}]")
        view[key] = float(value)
    return view


def _publish_maps(stage, blobs):
    if blobs:
        (stage / "textures").mkdir()
    for name, data in blobs.items():
        (stage / name).write_bytes(data)


def publish(out, scene, blobs, view, recipe, marker=None, manifest=None, mesh=None):
    import cv2
    from total_preview.render import render_sheet

    if out.exists():
        raise FileExistsError(out)
    maps = {(t.source, t.path): blobs[t.path] for s in scene.materials.slots for t in s.textures}
    sheet, report = render_sheet(scene, maps, **view)
    ok, png = cv2.imencode(".png", sheet, [cv2.IMWRITE_PNG_COMPRESSION, 2])
    if not ok:
        raise ValueError("Sheet encoding failed")
    report.update(asset_id=scene.materials.asset_id, bounds_m=[v.tolist() for v in scene.bounds],
                  size=[sheet.shape[1], sheet.shape[0]])
    if scene.materials.glb_sha256:
        report["glb_sha256"] = scene.materials.glb_sha256
    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as work:
        stage = Path(work) / "result"
        stage.mkdir()
        _publish_maps(stage, blobs)
        if mesh is not None:
            if mesh.drive == out.drive:
                manifest["mesh"] = Path(os.path.relpath(mesh, out)).as_posix()
            else:
                manifest["mesh"] = "scene.glb"
                data = checked_bytes(mesh.parent, {"path": mesh.name, "sha256": scene.materials.glb_sha256})
                (stage / "scene.glb").write_bytes(data)
        recipe["engine_status"] = "pending"
        for key, name, data in (("sheet", "sheet.png", png.tobytes()), ("report", "report.json", encode(report))):
            (stage / name).write_bytes(data)
            recipe[key] = dict(path=name, sha256=sha256(data).hexdigest())
        payload = encode(recipe)
        (stage / "recipe.json").write_bytes(payload)
        if marker is not None:
            manifest.update(recipe_sha256=sha256(payload).hexdigest(), engine_status="pending")
            (stage / marker).write_bytes(encode(manifest))
        stage.rename(out)
    return report


def define(request_file, out: Path):
    if out.exists():
        raise FileExistsError(out)
    root, request = request_data(request_file)
    allowed = {"glb", "texture_set", "source_license", "glb_sha256", "scene_index", "spec", "settings",
               "yaw", "pitch", "azimuth"}
    if not isinstance(request, dict) or set(request) - allowed:
        raise ValueError("Unexpected material request fields")
    view = view_settings(request)
    glb = (root / request["glb"]).resolve(strict=True)
    spec = request.get("spec", {})
    spec_root = root
    if isinstance(spec, (str, Path)):
        path = (root / spec).resolve(strict=True)
        spec = json.loads(path.read_bytes())
        spec_root = path.parent
    textures = root / request["texture_set"] if "texture_set" in request else None
    scene, blobs, texture_digest = load_scene(
        glb, source_license=request.get("source_license"), spec=spec, texture_set=textures, root=spec_root,
        scene_index=request.get("scene_index"), expected_sha256=request.get("glb_sha256"))
    materials = apply_look(scene.materials, request.get("settings", []))
    recipe = material_recipe(materials, namespace="part", azimuth=view["azimuth"])
    definition = dict(schema="total.material.definition/1", materials=asdict(materials), view=view,
                      spec_sha256=sha256(encode(spec)).hexdigest(), texture_set_sha256=texture_digest)
    return publish(out, replace(scene, materials=materials), blobs, view, recipe, "material.json", definition, glb)


def _recipe(base, data):
    if data["engine_status"] != "pending":
        raise ValueError("Invalid material review state")
    recipe = json.loads(checked_bytes(base, {"path": "recipe.json", "sha256": data["recipe_sha256"]}))
    for key, name in (("sheet", "sheet.png"), ("report", "report.json")):
        if recipe[key]["path"] != name:
            raise ValueError("Unexpected evidence path")
        checked_bytes(base, recipe[key])
    return recipe


def load_definition(path, digest=None):
    path = Path(path)
    if path.is_dir():
        path /= "material.json"
    raw = path.read_bytes()
    actual = sha256(raw).hexdigest()
    if digest is not None and digest != actual:
        raise ValueError("Material SHA-256 mismatch")
    data = json.loads(raw)
    if data["schema"] != "total.material.definition/1":
        raise ValueError("Expected a Stage 4 material definition")
    base = path.parent
    recipe = _recipe(base, data)
    recipe.pop("report")
    recipe.pop("sheet")
    inputs = data["materials"]
    validate_license_gate(inputs["source_license"], scope="asset_source")
    model = load_glb(base / data["mesh"], scene_index=inputs["scene_index"],
                     expected_sha256=inputs["glb_sha256"])
    blobs, slots = {}, []
    for row in inputs.pop("slots"):
        maps = []
        for ref in row.pop("textures"):
            key = ref["path"]
            if not key.startswith("textures/") or Path(key).name != key[len("textures/"):]:
                raise ValueError("Invalid material map path")
            raw = blobs[key] if key in blobs else checked_bytes(base, ref)
            channels = ref.pop("channels")
            if channels:
                ref["channels"] = dict(channels)
            mapped = texture(ref["semantic"], ref, ref["uv_set"], ref["source"], ref["licenses"], raw, blobs)
            if mapped.path != key:
                raise ValueError("Map path does not match digest")
            maps.append(mapped)
        slots.append(SlotMaterial(**row, textures=tuple(maps)))
    materials = MaterialInputs(**inputs, slots=tuple(slots))
    if material_recipe(materials, namespace="part", azimuth=data["view"]["azimuth"]) != recipe:
        raise ValueError("Recipe disagrees with material definition")
    return bind_scene(model, materials), blobs, actual, data["view"]


def preview(request, out):
    root, spec = request_data(request)
    if "material" not in spec:
        return define(request, out)
    if spec.keys() - {"material", "yaw", "pitch", "azimuth"}:
        raise ValueError("Unexpected preview settings")
    scene, blobs, _, view = load_definition(root / spec["material"])
    view = view_settings(view | spec)
    recipe = material_recipe(scene.materials, namespace="part", azimuth=view["azimuth"])
    return publish(out, scene, blobs, view, recipe)


def export_recipe(request, out):
    if out.exists():
        raise FileExistsError(out)
    root, spec = request_data(request)
    if set(spec) != {"material"}:
        raise ValueError("Expected material or assembly folder")
    base = root / spec["material"]
    if not base.is_dir():
        base = base.parent
    marker = "material.json" if (base / "material.json").exists() else "handoff.json"
    data = json.loads((base / marker).read_bytes())
    recipe = _recipe(base, data)
    blobs = {}
    for instance in recipe["instances"]:
        for ref in instance["textures"].values():
            key = ref["path"]
            if (not re.fullmatch("[a-f0-9]{64}", ref["sha256"])
                    or key not in {f'textures/{ref["sha256"]}.{ext}' for ext in ("jpg", "png")}):
                raise ValueError("Invalid texture path")
            blobs[key] = checked_bytes(base, ref)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as scratch:
        stage = Path(scratch) / "export"
        stage.mkdir()
        _publish_maps(stage, blobs)
        for name in ("sheet.png", "report.json", "recipe.json"):
            (stage / name).write_bytes((base / name).read_bytes())
        stage.rename(out)
    return recipe
