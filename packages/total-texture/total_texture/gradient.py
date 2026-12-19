"""Linear color ramps from measured surface signals."""

from hashlib import sha256
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

from .bake import publish_color
from .guides import _file, _png
from .layers import apply_layers
from .projection import _target
from .ramp import apply_ramps


def _signals(scene, owner, bary, geometry):
    valid = owner >= 0
    sid = scene.surface_ids[owner[valid][0]]
    indices = np.flatnonzero(scene.surface_ids == sid)
    corners = scene.corners[indices]
    fields = [("z", corners[:, :, 2])]
    if geometry is not None:
        fields.append(("curvature", geometry["curvature"][geometry["vertices"]]))
    local = np.searchsorted(indices, owner[valid])
    signals = {}
    for name, per_corner in fields:
        values = np.zeros(valid.shape, dtype=np.float32)
        values[valid] = np.einsum("ij,ij->i", bary[valid], per_corner[local])
        signals[name] = values
    return signals


def _padding_samples(scene, target, valid, pad):
    occupied = valid.copy()
    for surface in scene.surfaces:
        if (surface is not target and surface["material_index"] == target["material_index"]
                and surface["uv_set"] == target["uv_set"]):
            owner, _ = _target(scene, surface, len(valid))
            occupied |= owner >= 0
    distance, nearest = distance_transform_edt(~occupied, return_indices=True)
    return ~occupied & (distance <= pad) & valid[nearest[0], nearest[1]], nearest


def gradient(request: Path | dict, output: Path):
    return apply_layers(request, output, {"ramps", "ao"}, _gradient)


def _gradient(job, stage):
    scene, surface, report = job.scene, job.surface, job.report
    source, original = job.rgb("base_color")
    size = original.shape[0]
    pad = report["padding_px"]
    owner, bary = _target(scene, surface, size)
    valid = owner >= 0
    ramps = job.spec["ramps"]
    if isinstance(ramps, (str, Path)):
        raw = (job.base / ramps).read_bytes()
        report["ramps_sha256"] = sha256(raw).hexdigest()
        ramps = json.loads(raw)
    if not isinstance(ramps, list) or not ramps:
        raise ValueError("Expected a list of ramps")
    requested = {row["signal"] for row in ramps}
    needs_ao = "ao" in requested
    self_ao = needs_ao and "ao" not in job.spec
    if not needs_ao and "ao" in job.spec:
        raise ValueError("Unused AO input")
    geometry = None
    if "curvature" in requested or self_ao or job.original:
        geometry = job.geometry(dihedrals=True, ao_size=size if self_ao else 0)
        report["curvature"] = "signed_low_mesh_dihedral_radians"
    signals = _signals(scene, owner, bary, geometry)
    report["ao"] = None
    if self_ao:
        if not geometry["ao_valid"][valid].all():
            raise ValueError("Incomplete AO coverage")
        signals["ao"] = geometry["ao"]
        report["ao"] = "isolated_cycles_self_bake"
    elif needs_ao:
        signals["ao"] = job.ao()
        if signals["ao"].shape != valid.shape:
            raise ValueError("AO must match target size")
    if needs_ao:
        values = signals["ao"][valid]
        if values.min() < -1e-6 or values.max() > 1 + 1e-6 or np.ptp(values) < 1e-6:
            raise ValueError("Invalid or flat AO")
        np.clip(signals["ao"], 0, 1, out=signals["ao"])
    changed = apply_ramps(original, signals, valid, ramps)
    if not np.array_equal(original, changed):
        border, nearest = _padding_samples(scene, surface, valid, pad)
        changed[border] = changed[nearest[0][border], nearest[1][border]]
    difference = cv2.absdiff(original, changed)
    modified = np.any(difference, axis=-1)
    report.update(source_licenses=sorted(job.licenses), z="canonical_m", ramps=ramps, valid=int(valid.sum()),
                  changed=int((modified & valid).sum()), padding_changed=int((modified & ~valid).sum()))
    np.savez(stage / "signals.npz", valid=valid, **signals)
    report["signals"] = _file(stage / "signals.npz")
    tiles = [original[..., ::-1], difference[..., ::-1], changed[..., ::-1]]
    report["sheet"] = _png(stage / "sheet.png", np.hstack(
        [cv2.resize(tile, (512, 512), interpolation=cv2.INTER_AREA) for tile in tiles]))
    return publish_color(stage, report, changed[..., ::-1], original=source if not difference.any() else None)
