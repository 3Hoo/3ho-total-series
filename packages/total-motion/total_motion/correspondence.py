from hashlib import sha256
from pathlib import Path

from scipy.spatial.transform import Rotation

from .clip import _load_clip
from .kinematics import _rest_world
from .provenance import Catalog, fields, label, parse

UE5_SOMA30 = Path(__file__).with_name("profiles") / "ue5_soma30.json"


def _parents(data):
    names = data["skeleton"]["names"]
    return {name: names[p] if p >= 0 else None
            for name, p in zip(names, data["skeleton"]["parents"], strict=True)}


def _rows(rows, width):
    if not isinstance(rows, list) or any(not isinstance(r, list) or len(r) != width for r in rows):
        raise ValueError(f"expected rows of length {width}")
    return rows


def _binding(data, links, bilateral):
    rest = _rest_world(data)
    index = {name: i for i, name in enumerate(data["skeleton"]["names"])}
    for left, right in bilateral:
        if rest[index[links[left]], 0] <= rest[index[links[right]], 0]:
            raise ValueError("expected anatomical left on canonical +X side of right")
    return {target: rest[index[name]] for target, name in links.items()}


def compile_map(
    clip: str | Path,
    *,
    profile: str | Path,
    catalog: str | Path,
    counterpart: str | Path | None = None,
) -> dict:
    approved = Catalog(catalog)
    source, source_report = _load_clip(clip, approved)
    target, target_report = (None, None) if counterpart is None else _load_clip(counterpart, approved)
    return _map_clips(source, source_report, Path(profile).read_bytes(), target, target_report)


def _map_clips(source, source_report, raw, counterpart=None, target_report=None):
    spec = parse(raw)
    fields(spec, "schema", "source_root", "source_anchor", "target_root", "joints", "limbs", "bilateral")
    parents = _parents(source)
    root = label(spec["source_root"])
    target_root = label(spec["target_root"])
    if spec["schema"] != "total.motion.correspondence/1" or root not in parents or parents[root] is not None:
        raise ValueError("invalid profile or source root")
    forward, reverse, inventory = {}, {}, []
    seen = set()
    for target, joint, parent in _rows(spec["joints"], 3):
        if label(target) in seen:
            raise ValueError("duplicate target name")
        seen.add(target)
        inventory.append(target)
        if joint is None and parent is None:
            continue
        if label(joint) not in parents or joint in forward or parents[joint] != parent:
            raise ValueError("missing, duplicate or misparented source joint")
        forward[joint] = target
        reverse[target] = joint
    if not inventory or inventory[0] != target_root or target_root not in reverse:
        raise ValueError("map the first target joint as root")
    anchor = label(spec["source_anchor"])
    if reverse[target_root] != anchor:
        raise ValueError("target root must map to the declared source anchor")
    if anchor != root and (parents[anchor] != root or root in forward):
        raise ValueError("motion root must be separate from the mapped anchor")
    for joint in forward:
        if joint != anchor and parents[joint] not in forward:
            raise ValueError("disconnected correspondence")
    limbs = []
    claimed = set()
    for chain in _rows(spec["limbs"], 3):
        if any(label(n) not in reverse or n in claimed for n in chain):
            raise ValueError("missing or overlapping limb correspondence")
        mapped = [reverse[n] for n in chain]
        if mapped[0] == root or [parents[n] for n in mapped[1:]] != mapped[:2]:
            raise ValueError("expected direct limb hierarchy")
        claimed.update(chain)
        limbs.append({"source": mapped, "target": chain})
    sides = _rows(spec["bilateral"], 2)
    if any(label(n) not in reverse for pair in sides for n in pair):
        raise ValueError("unmapped bilateral joint")
    a = _binding(source, reverse, sides)
    offsets = None
    target_names = inventory
    if counterpart is not None:
        other = _parents(counterpart)
        target_names = list(other)
        if not set(inventory) <= other.keys() or other[target_root] is not None:
            raise ValueError("missing target joints or incorrect target root")
        for name, joint in reverse.items():
            if name != target_root and other[name] != forward[parents[joint]]:
                raise ValueError("target hierarchy mismatch")
        b = _binding(counterpart, {n: n for n in reverse}, sides)
        offsets = {}
        for name in reverse:
            delta = Rotation.from_quat(a[name][3:]).inv() * Rotation.from_quat(b[name][3:])
            offsets[name] = {
                "forward_xyzw": delta.as_quat(canonical=True).tolist(),
                "reverse_xyzw": delta.inv().as_quat(canonical=True).tolist(),
            }
    return {
        "schema": "total.motion.map/1",
        "profile_sha256": sha256(raw).hexdigest(),
        "source": source_report,
        "counterpart": target_report,
        "target_order": inventory,
        "forward": forward,
        "reverse": reverse,
        "root": {"source": root, "anchor": anchor, "target": target_root, "split": anchor != root},
        "unmapped_source": [n for n in parents if n != root and n not in forward],
        "unmapped_target": [n for n in target_names if n not in reverse],
        "limbs": limbs,
        "world_rest_offsets": offsets,
    }
