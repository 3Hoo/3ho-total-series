"""Resolve independent surface edits and carry untouched maps into the next texture set."""

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path

import cv2
import numpy as np

from total_core import validate_license_gate

from .bake import _input, _original, _read, _reference, _spec, _srgb, publish_batch, resolve_guides
from .camera import build_views
from .geometry import Scene, load_scene, targets
from .projection import _linear
from .repair import producer_geometry


_FIELDS = {"glb", "views", "source_license", "glb_sha256", "scene_index", "part", "slot", "slots",
           "surface_ids", "uv_set", "size", "base_color", "texture_set", "map_license", "padding_px",
           "blend", "uv_layer"}
_ID = ("surface_id", "material_index", "slot", "part", "uv_set")


def decode(raw, channels):
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None or image.dtype != np.uint8 or image.ndim != channels:
        raise ValueError("Expected 8-bit texture data")
    if channels == 3 and image.shape[-1] != 3:
        raise ValueError("Expected an RGB texture")
    return image


def _licenses(report, scene):
    if "observations" in report:
        views = report["observations"]
        expected = {v.view_id for v in build_views(*scene.bounds, 64)}
        if report["missing"] != 0 or len(views) != 10 or {v["view_id"] for v in views} != expected:
            raise ValueError("Incomplete baked texture")
        licenses = [v["source_license"] for v in views]
    else:
        licenses = report["source_licenses"]
    if not isinstance(licenses, list) or not licenses:
        raise ValueError("Missing map licenses")
    for value in licenses:
        validate_license_gate(value, scope="asset_source")
    return set(licenses)


def _map_key(row):
    return row["surface_id"], row["semantic"]


def _prior(root, doc, scene):
    if doc["schema"] != "total.texture.set/1" or doc["glb_sha256"] != scene.source["glb_sha256"]:
        raise ValueError("Texture set GLB mismatch")
    rows = {}
    by_id = {s["surface_id"]: s for s in scene.surfaces}
    for row in doc["maps"]:
        key = _map_key(row)
        s = by_id.get(row["surface_id"])
        if (key in rows or s is None or row["scene_index"] != scene.source["scene_index"]
                or any(row[k] != s[k] for k in _ID if k != "uv_set")
                or row["semantic"] not in ("base_color", "normal")
                or row["color_space"] != ("sRGB" if row["semantic"] == "base_color" else "linear")
                or (row["semantic"] == "normal" and row["normal_space"] != "OpenGL_+Y")):
            raise ValueError("Mismatched or duplicate surface map")
        report = json.loads(_read(root, row["report"]))
        if (report["glb_sha256"] != doc["glb_sha256"] or report["scene_index"] != row["scene_index"]
                or any(row[k] != report[k] for k in _ID)):
            raise ValueError("Map report target mismatch")
        rows[key] = row, _licenses(report, scene)
    return rows


@dataclass
class SurfaceJob:
    scene: Scene
    surface: dict
    base: Path
    spec: dict
    original: dict
    guide_dir: Path | None
    prior_dir: Path | None
    prior: dict
    licenses: set
    report: dict

    @property
    def triangles(self):
        return np.flatnonzero(self.scene.surface_ids == self.scene.surfaces.index(self.surface))

    def geometry(self, **options):
        ids = self.triangles
        return producer_geometry(self.original.get("blend"), self.original.get("blend_sha256"),
                                 self.surface["part"], self.original.get("layer") or self.surface["uv_set"],
                                 self.scene.corners[ids], vertices=self.scene.vertices[ids], **options)

    def _map(self, semantic):
        if semantic in self.spec:
            ref = _reference(self.base, self.spec[semantic])
            license_id = ref.get("source_license", self.spec.get("map_license"))
            validate_license_gate(license_id, scope="asset_source")
            self.licenses.add(license_id)
            space = "sRGB" if semantic == "base_color" else "linear"
            if (any(k in ref and ref[k] != self.report[k] for k in (*_ID, "glb_sha256", "scene_index"))
                    or ref.get("color_space", space) != space
                    or (semantic == "normal" and ref.get("normal_space", "OpenGL_+Y") != "OpenGL_+Y")):
                raise ValueError("External map does not match target, UV or color space")
            return _input(self.base, ref)
        entry = self.prior.get((self.surface["surface_id"], semantic))
        if entry is not None:
            row, licenses = entry
            if row["uv_set"] != self.surface["uv_set"]:
                raise ValueError("Map UV differs from selected coordinates")
            self.licenses.update(licenses)
            return _read(self.prior_dir, row)
        return None

    def rgb(self, semantic, size=None):
        raw = self._map(semantic)
        if raw is not None:
            rgb = decode(raw, 3)[..., ::-1]
        else:
            model = self.scene.model
            if model is None:
                raise ValueError("Provide the mesh or an explicit source map")
            index = self.surface["material_index"]
            material = model.materials[index] if index is not None else {}
            pbr = material.get("pbrMetallicRoughness", {})
            color = semantic == "base_color"
            texture = pbr.get("baseColorTexture") if color else material.get("normalTexture")
            factor = np.asarray(pbr.get("baseColorFactor", [1] * 4)[:3])
            if texture:
                if (self.surface["uv_set"] != f"TEXCOORD_{texture.get('texCoord', 0)}"
                        or texture.get("extensions") or texture.get("scale", 1) != 1):
                    raise ValueError("Provide a map matching the selected UV and normal convention")
                image = model.images[model.textures[texture["index"]]["source"]]
                bgr = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR)
                if bgr is None:
                    raise ValueError("Unreadable embedded texture")
                rgb = bgr[..., ::-1]
                if color and np.any(factor != 1):
                    rgb = _srgb(np.clip(_linear(rgb) * factor, 0, 1))[..., ::-1]
            else:
                if self.prior_dir is not None and color:
                    raise ValueError("Texture set does not contain the selected surface")
                dim = size or self.spec.get("size", 1024)
                value = _srgb(factor)[::-1] if color else [128, 128, 255]
                rgb = np.broadcast_to(np.uint8(value), (dim, dim, 3)).copy()
            ok, encoded = cv2.imencode(".png", rgb[..., ::-1])
            if not ok:
                raise ValueError("Failed to encode initial map")
            raw = encoded.tobytes()
        if size is None:
            size = self.spec.get("size")
        if rgb.shape[0] != rgb.shape[1] or (size is not None and rgb.shape[0] != size):
            raise ValueError("Expected matching square maps")
        self.report[semantic + "_sha256"] = sha256(raw).hexdigest()
        return raw, rgb

    def ao(self):
        raw = self._map("ao")
        self.report["ao"] = sha256(raw).hexdigest()
        return decode(raw, 2).astype(np.float32) / 255


def _carry(root, rows, prior, directory, output):
    written = {_map_key(row) for row in rows}
    for key, (row, _) in prior.items():
        if key in written:
            continue
        copied = dict(row)
        copied["report"] = dict(row["report"])
        for ref in (copied, copied["report"]):
            raw = _read(directory, ref)
            path = (directory / ref["path"]).resolve()
            if path.drive == output.resolve().drive:
                ref["path"] = Path(os.path.relpath(path, output.resolve())).as_posix()
            else:
                ref["path"] = ref["sha256"] + path.suffix
                (root / ref["path"]).write_bytes(raw)
        rows.append(copied)


def apply_layers(request, output, fields, render):
    if output.exists():
        raise FileExistsError(output)
    base, spec = _spec(request, _FIELDS | fields)
    spec.setdefault("padding_px", 3)
    if type(spec["padding_px"]) is not int or not 2 <= spec["padding_px"] <= 4:
        raise ValueError("Expected 2 to 4 pixels of padding")
    if "size" in spec and (type(spec["size"]) is not int or not 1 <= spec["size"] <= 2048):
        raise ValueError("Invalid texture size")
    if "slot" in spec and "slots" in spec:
        raise ValueError("Specify slots once")
    prior_dir = None
    doc = None
    map_uvs = {}
    if "texture_set" in spec:
        ref = _reference(base, spec["texture_set"], "textures.json")
        prior_dir = (base / ref["path"]).parent
        doc = json.loads(_input(base, ref))
        if spec.setdefault("source_license", doc["source_license"]) != doc["source_license"]:
            raise ValueError("Source license disagrees with texture set")
        for row in doc["maps"]:
            if map_uvs.setdefault(row["surface_id"], row["uv_set"]) != row["uv_set"]:
                raise ValueError("Conflicting UV sets on one surface")
            spec.setdefault("scene_index", row["scene_index"])
    guide_dir = None
    if "views" in spec:
        guide_dir, guide_ref, scene, selected = resolve_guides(base, spec, map_uvs)
    else:
        scene = load_scene(base / spec["glb"], source_license=spec["source_license"],
                           expected_sha256=spec.get("glb_sha256"), scene_index=spec.get("scene_index"),
                           slots=[spec["slot"]] if "slot" in spec else spec.get("slots"),
                           surface_ids=spec.get("surface_ids"), uv_set=spec.get("uv_set"), map_uvs=map_uvs)
        selected = targets(scene.surfaces, part=spec.get("part"))
    prior = _prior(prior_dir, doc, scene) if doc is not None else {}
    if spec.get("glb_sha256", scene.source["glb_sha256"]) != scene.source["glb_sha256"]:
        raise ValueError("Mesh hash disagrees with guides")
    if spec.get("scene_index", scene.source["scene_index"]) != scene.source["scene_index"]:
        raise ValueError("Scene index disagrees with guides")
    original = _original(base, spec)

    def operation(stage, surface):
        if surface["alpha_mode"] != "OPAQUE" or surface["uv_set"] is None:
            raise ValueError("Expected an opaque surface with UV coordinates")
        report = {k: surface[k] for k in _ID}
        report.update(glb_sha256=scene.source["glb_sha256"], scene_index=scene.source["scene_index"],
                      topology="verified_original" if original else "glb_triangles",
                      padding_px=spec["padding_px"])
        if original:
            report["blend_sha256"] = original["blend_sha256"]
        if guide_dir:
            report["views_sha256"] = guide_ref["sha256"]
        job = SurfaceJob(scene, surface, base, spec, original, guide_dir, prior_dir,
                         prior, {scene.source["source_license"]}, report)
        return report, render(job, stage)

    def carry(root, maps):
        _carry(root, maps, prior, prior_dir, output)

    return publish_batch(output, scene, selected, operation, carry)
