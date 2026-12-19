import json
import re
from graphlib import TopologicalSorter
from hashlib import sha256
from pathlib import Path, PureWindowsPath

from total_core import validate_license_gate


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate JSON key")
    return obj


def parse(raw: bytes) -> dict:
    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except RecursionError as exc:
        raise ValueError("excessive JSON nesting") from exc
    if not isinstance(obj, dict):
        raise ValueError("expected a JSON object")
    return obj


def fields(obj, *keys):
    if not isinstance(obj, dict) or obj.keys() != set(keys):
        raise ValueError(f"expected exactly: {', '.join(keys)}")


def label(value):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError("expected a nonempty trimmed label")
    value.encode("utf-8")
    return value


def local_path(directory: Path, name: str) -> Path:
    relative = PureWindowsPath(label(name))
    if relative.anchor or ".." in relative.parts:
        raise ValueError("expected a request-local path")
    root = directory.resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("path resolves outside the request directory")
    return path


class Catalog:
    def __init__(self, path: str | Path):
        raw = Path(path).read_bytes()
        self.sha256 = sha256(raw).hexdigest()
        self.entries = parse(raw)


def check_lineage(digest: str, catalog: Catalog, *, video_role: str | None = None) -> dict:
    entries = catalog.entries
    ancestor_role = "extract" if video_role is None else video_role
    graph = {}
    pending = [digest]
    while pending:
        key = pending.pop()
        if key in graph:
            continue
        if not re.fullmatch("[0-9a-f]{64}", key) or key not in entries:
            raise ValueError("unapproved motion or missing ancestor")
        record = entries[key]
        keys = ("kind", "usage", "license", "evidence", "parents")
        if isinstance(record, dict) and "video_roles" in record:
            fields(record, *keys, "video_roles")
            roles = record["video_roles"]
            required = video_role if key == digest else ancestor_role
            if (not isinstance(roles, list) or required not in roles
                    or any(r not in ("target", "reference", "extract") for r in roles)):
                raise ValueError("video role not authorized")
        else:
            fields(record, *keys)
            if key == digest and video_role is not None:
                raise ValueError("missing video role approval")
        kind = record["kind"]
        if record["usage"] != "production" or kind not in ("original", "licensed", "derived"):
            raise ValueError("motion source not authorized for production")
        label(record["evidence"])
        license_id = label(record["license"])
        validate_license_gate(license_id, scope="asset_source")
        if license_id == "GPL-3.0-CLI-ISOLATED":
            raise ValueError("tool isolation is not a motion license")
        parents = record["parents"]
        if not isinstance(parents, list) or not all(isinstance(p, str) for p in parents):
            raise ValueError("expected parent hashes")
        if (kind == "derived") != bool(parents) or len(parents) != len(set(parents)):
            raise ValueError("invalid motion ancestry")
        graph[key] = parents
        pending.extend(parents)
    order = list(TopologicalSorter(graph).static_order())
    return {
        "catalog_sha256": catalog.sha256,
        "lineage": [{"sha256": key, **entries[key]} for key in order],
    }
