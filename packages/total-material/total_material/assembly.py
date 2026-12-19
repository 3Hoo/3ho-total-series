"""Material calibration of supplied placements; transforms are not solved here."""

from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path

import numpy as np

from .definition import load_definition, publish, request_data, view_settings
from .look import apply_look, material_recipe
from .materials import MaterialInputs, _name
from .scene import Scene


def _placement(matrix):
    if not isinstance(matrix, list):
        raise ValueError("Expected a 4x4 placement")
    transform = np.asarray(matrix)
    if (transform.shape != (4, 4) or transform.dtype.kind not in "iuf"
            or any(isinstance(x, bool) for row in matrix for x in row)
            or not np.isfinite(transform).all() or not np.array_equal(transform[3], [0, 0, 0, 1])):
        raise ValueError("Expected a finite 4x4 placement in canonical metres")
    basis = transform[:3, :3].astype(float)
    if np.linalg.slogdet(basis)[0] <= 0 or np.linalg.cond(basis) >= 1 / np.finfo(np.float32).eps:
        raise ValueError("Reflected or singular at rendering precision")
    return basis, transform[:3, 3]


def _place(surface, prefix, basis, translation):
    vertices = surface.vertices.copy()
    vertices[:, :3] = vertices[:, :3] @ basis.T + translation
    normals = vertices[:, 3:6] @ np.linalg.inv(basis)
    vertices[:, 3:6] = normals / np.linalg.norm(normals, axis=1, keepdims=True)
    if not np.isfinite(vertices).all():
        raise ValueError("Invalid placement geometry")
    return replace(surface, part=prefix + surface.part, vertices=vertices)


def calibrate(request_file: Path, out: Path):
    if out.exists():
        raise FileExistsError(out)
    root, spec = request_data(request_file)
    if not isinstance(spec, dict) or set(spec) - {"assembly_id", "placements", "yaw", "pitch", "azimuth"}:
        raise ValueError("Unexpected assembly fields")
    assembly = _name(spec["assembly_id"], "assembly_id")
    placements = spec["placements"]
    if not isinstance(placements, list) or not placements:
        raise ValueError("Expected a nonempty placement list")
    view = view_settings(spec)
    surfaces, slots, instances, records = [], [], [], []
    masters, blobs, definitions = {}, {}, {}
    used = set()
    for row in placements:
        if not isinstance(row, dict) or set(row) - {"id", "material", "transform", "overrides"}:
            raise ValueError("Invalid placement")
        key = _name(row["id"], "placement id")
        if key.casefold() in used:
            raise ValueError(f"Duplicate placement: {key}")
        used.add(key.casefold())
        ref = row["material"]
        if isinstance(ref, str):
            ref = {"path": ref}
        path = (root / ref["path"]).resolve(strict=True)
        if path not in definitions:
            scene, textures, digest, _ = load_definition(path, ref.get("sha256"))
            definitions[path] = scene, digest
            blobs.update(textures)
        scene, digest = definitions[path]
        if ref.get("sha256", digest) != digest:
            raise ValueError("Material SHA-256 mismatch")
        look = apply_look(scene.materials, row.get("overrides", []))
        basis, translation = _placement(row["transform"])
        azimuth = view["azimuth"]
        if any(s.workflow == "npr_face" for s in look.slots):
            if not (np.allclose(basis[2, :2], 0) and np.allclose(basis[:2, 2], 0)
                    and basis[2, 2] > 0 and abs(basis[:, 0] @ basis[:, 1]) < 1e-8):
                raise ValueError("FaceSDF requires an upright placement without shear")
            angle = math.degrees(math.atan2(basis[1, 0], basis[0, 0]))
        else:
            angle = 0.0
        namespace = json.dumps([assembly, key], ensure_ascii=False)
        look = replace(look, slots=tuple(replace(s, face_yaw=angle) for s in look.slots))
        recipe = material_recipe(look, namespace=namespace, azimuth=azimuth)
        for master in recipe["masters"]:
            if masters.setdefault(master["name"], master) != master:
                raise ValueError("Conflicting master definitions")
        for instance in recipe["instances"]:
            instances.append(dict(instance, placement=key))
        records.append(dict(id=key, material_sha256=digest, asset_id=look.asset_id,
                            glb_sha256=look.glb_sha256, scene_index=look.scene_index, source_license=look.source_license,
                            transform=row["transform"],
                            overrides=row.get("overrides", [])))
        prefix = f"{len(key)}:{key}:"
        surfaces.extend(_place(s, prefix, basis, translation) for s in scene.surfaces)
        slots.extend(replace(s, part=prefix + s.part) for s in look.slots)
    combined = Scene(tuple(surfaces), MaterialInputs(assembly, None, tuple(slots)))
    recipe = dict(schema="total.material.assembly/1", assembly_id=assembly,
                  placements=records, masters=list(masters.values()), instances=instances)
    handoff = dict(schema="total.material.handoff/1", assembly_id=assembly, request_sha256=sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest(),
                   view=view, placements=records)
    return publish(out, combined, blobs, view, recipe, "handoff.json", handoff)
