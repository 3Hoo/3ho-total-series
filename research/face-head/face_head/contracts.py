import hashlib
import re
from pathlib import Path

import numpy as np

POSES = ("blink_l", "blink_r", "jaw_open", "smile")
STYLES = ("realistic", "anime", "western_stylized")
DINO_REVISION = "ed25f3a31f01632728cabb09d1542f84ab7b0056"
ENCODER = {
    "repo": "facebook/dinov2-small",
    "revision": DINO_REVISION,
    "resolution": 224,
    "tokens": 256,
    "width": 384,
}
UNIT_SCALE = 1000.0


def digest(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def text(value):
    return isinstance(value, str) and bool(value.strip())


def pinned(root, entry):
    raw = Path(entry["path"])
    if raw.is_absolute() or ".." in raw.parts:
        raise ValueError(f"Expected a path inside the manifest directory: {raw}")
    path = (root / raw).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Path escapes manifest directory: {raw}")
    expected = entry["sha256"]
    if not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError(f"Missing or invalid SHA-256: {raw}")
    if not path.is_file() or digest(path) != expected:
        raise ValueError(f"Missing file or SHA-256 mismatch: {raw}")
    return path


def approve(approval, purpose):
    if approval["quality"] != "accepted" or approval["purpose"] != purpose or approval["rights"] != "confirmed":
        raise ValueError(f"Production quality and explicit {purpose} rights are required")
    if not all(text(approval.get(key)) for key in ("quality_evidence", "rights_evidence")):
        raise ValueError("Approval requires separate quality and rights evidence")


def topology(item):
    vertices = np.asarray(item["vertices"], dtype=np.float32)
    offsets, indices = item["offsets"], item["indices"]
    if vertices.ndim != 2 or vertices.shape[1] != 3 or len(vertices) < 3 or not np.isfinite(vertices).all():
        raise ValueError("Expected finite canonical vertices [V,3]")
    if not np.issubdtype(offsets.dtype, np.integer) or not np.issubdtype(indices.dtype, np.integer):
        raise ValueError("Topology must use integer indices")
    if offsets.ndim != 1 or indices.ndim != 1 or len(offsets) < 2 or offsets[0] != 0 or offsets[-1] != len(indices) or np.any(np.diff(offsets.astype(np.int64)) < 3):
        raise ValueError("Invalid face offsets")
    if indices.min() < 0 or indices.max() >= len(vertices):
        raise ValueError("Face index outside vertex range")
    if any(len(set(face)) != len(face) for face in np.split(indices, offsets[1:-1])):
        raise ValueError("Repeated vertex within a face")
    return vertices, offsets, indices


def target(path, reference=None):
    with np.load(path, allow_pickle=False) as item:
        rest, offsets, indices = topology(item)
        if reference is not None and (
            rest.shape != reference[0].shape
            or not np.array_equal(offsets, reference[1])
            or not np.array_equal(indices, reference[2])
        ):
            raise ValueError(f"{path}: canonical vertex and polygon order must match the template")
        rows = [rest.reshape(-1)]
        mask = [True]
        for pose in POSES:
            if pose in item.files:
                posed = item[pose].astype(np.float32)
                if posed.shape != rest.shape or not np.isfinite(posed).all() or np.array_equal(posed, rest):
                    raise ValueError(f"{path}: invalid or unchanged {pose} target")
                rows.append((posed - rest).reshape(-1))
                mask.append(True)
            else:
                rows.append(np.zeros(rest.size, dtype=np.float32))
                mask.append(False)
    return (rest, offsets, indices), np.stack(rows), np.array(mask, dtype=np.bool_)

