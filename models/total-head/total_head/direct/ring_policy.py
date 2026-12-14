"""A small shared contextual policy for conforming edits of closed artist strips."""

import hashlib
import math
from array import array
from statistics import fmean

from .strips import chart, directional, edge, length, midpoint

COST = 0.055
SOURCE = "4b616d0f39c1e9b7547218d481c2b3486562005b35594ab8488735d47b2b79c0"


def fingerprint(faces):
    return hashlib.sha256(array("q", faces).tobytes()).hexdigest()


def point_sets(states, nv, stride):
    if len(states) != 12 * stride * 3:
        raise ValueError("Expected all twelve globe states")
    for offset in range(0, len(states), 3 * stride):
        yield [tuple(states[i : i + 3]) for i in range(offset, offset + 3 * nv, 3)]


def pair_rings(rings, pts):
    # Mirror in the reference release once. Refuse ambiguous or unmatched pairs.
    signatures = []
    for ring in rings:
        p = [pts[v] for e in ring for v in e]
        desc = [fmean(z) for z in zip(*p, strict=True)]
        desc.extend(max(z) - min(z) for z in zip(*p, strict=True))
        signatures.append(desc)
    nearest = {}
    for i, d in enumerate(signatures):
        reflected = [-d[0], *d[1:]]
        errors = [
            (sum((x - y) ** 2 for x, y in zip(reflected, other, strict=True)), j)
            for j, other in enumerate(signatures)
            if len(rings[i]) == len(rings[j])
        ]
        err, j = min(errors)
        if err < 0.0001:
            nearest[i] = j
    return [
        sorted({i, j}) for i, j in nearest.items() if j >= i and nearest.get(j) == i
    ]


def features(points, quads):
    raw = [directional(points, q) for q in quads]
    ratios, spread = zip(*raw, strict=True)
    mean = fmean(ratios)
    width = fmean(spread)
    sd = math.sqrt(fmean((r - mean) ** 2 for r in ratios))
    return (1.0, mean, sd, width, mean * sd, mean * width, min(ratios), max(ratios))


def normal(a, b, c, d):
    u, v, w = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    x, y, z = d[0] - b[0], d[1] - b[1], d[2] - b[2]
    return v * z - w * y, w * x - u * z, u * y - v * x


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def shape_energy(q):
    a, b, c, d = q
    u, v = length(a, b) + length(c, d), length(b, c) + length(d, a)
    return math.log(max(u, 1.0e-10) / max(v, 1.0e-10)) ** 2


def effect(points, quads):
    before = after = 0.0
    worst = 0.0
    valid = True
    for quad in quads:
        a, b, c, d = (points[i] for i in quad)
        u, v = midpoint(a, b), midpoint(c, d)
        ref = normal(a, b, c, d)
        ref2 = dot(ref, ref)
        before += shape_energy((a, b, c, d))
        # Both sets of bilinear patch parameters have the same coverage.
        for child in ((a, u, v, d), (u, b, c, v)):
            n = normal(*child)
            if ref2 < 1.0e-22 or dot(n, ref) <= 0.05 * ref2:
                valid = False
            after += 0.5 * shape_energy(child)
        # Max point displacement at a split diagonal relative to the old
        # fixed 0-2 triangulation occurs at the centre of the parent face.
        worst = max(worst, length(midpoint(a, c), midpoint(b, d)) * 0.5)
    return before / len(quads), after / len(quads), valid, worst


def measure(states, stride, nv, charts, pairs, mask=None):
    # Each design is one whole loop or a symmetric pair of loops.
    groups = [[q for index in ids for q in charts[index]] for ids in pairs]
    info = []
    for pose, pts in enumerate(point_sets(states, nv, stride)):
        for i, quads in enumerate(groups):
            if not pose:
                info.append(
                    {
                        "x": features(pts, quads),
                        "before": [],
                        "after": [],
                        "valid": True,
                        "deviation": 0.0,
                    }
                )
            if mask is not None and i not in mask:
                continue
            record = info[i]
            before, after, ok, dev = effect(pts, quads)
            record["before"].append(before)
            record["after"].append(after)
            record["valid"] &= ok
            record["deviation"] = max(record["deviation"], dev)
    for r in info:
        if not r["before"]:
            continue
        gains = [b - a for b, a in zip(r["before"], r["after"], strict=True)]
        r["gain"] = 0.75 * fmean(gains) + 0.25 * min(gains)
        r["reward"] = r["gain"] - COST
    return info


def probability(weights, x):
    z = sum(a * b for a, b in zip(weights, x, strict=True))
    return 1 / (1 + math.exp(-max(-40.0, min(40.0, z))))


def uv_area(q):
    return 0.5 * sum(
        p[0] * r[1] - p[1] * r[0] for p, r in zip(q, q[1:] + q[:1], strict=True)
    )


def split_corners(uv, index, rotation):
    i = index * 8
    corners = [tuple(uv[i + 2 * j : i + 2 * j + 2]) for j in range(4)]
    quad = corners[rotation:] + corners[:rotation]
    a, b, c, d = quad
    u = tuple((x + y) / 2 for x, y in zip(a, b, strict=True))
    v = tuple((x + y) / 2 for x, y in zip(c, d, strict=True))
    left, right = [a, u, v, d], [u, b, c, v]
    return quad, left, right


def valid_uv(uv, rows):
    for i, r in rows:
        original, a, b = split_corners(uv, i, r)
        u, v, w = (uv_area(q) for q in (original, a, b))
        if u * v <= 0 or u * w <= 0 or abs(u - v - w) > 1e-9:
            return False
    return True


def select(policy, states, faces, uv, parts):
    _, nv, nf = parts[0]
    if policy["faces"] != fingerprint(faces):
        raise ValueError("Different artist connectivity")
    points, rings, owners, charts = chart(states, nv, faces, nf)
    if len(rings) != policy["count"]:
        raise ValueError("Invalid loop inventory")
    pairs = policy["pairs"]
    candidates = []
    for i, ids in enumerate(pairs):
        quads = [q for idx in ids for q in charts[idx]]
        score = probability(policy["weights"], features(points, quads))
        if score > policy.get("threshold", 0.5):
            candidates.append((score, i))
    checked = measure(
        states, sum(r[1] for r in parts), nv, charts, pairs, {i for _, i in candidates}
    )
    used = {}
    chosen = []
    for score, i in sorted(candidates, reverse=True):
        ids = pairs[i]
        rows = [row for idx in ids for row in owners[idx]]
        record = checked[i]
        if (
            not record["valid"]
            or record["reward"] <= 0
            or record["deviation"] > policy["max_deviation"]
        ):
            continue
        if len({j for j, _ in rows}) != len(rows) or any(j in used for j, _ in rows):
            continue
        if not valid_uv(uv, rows) or len(used) + len(rows) > policy["capacity"]:
            continue
        used.update(rows)
        chosen.append(
            {
                "loops": ids,
                "probability": score,
                "added": len(rows),
                "gain": record["gain"],
                "deviation": record["deviation"],
                "before": fmean(record["before"]),
                "after": fmean(record["after"]),
            }
        )
    return used, chosen


def split_plan(faces, uv, count, rotations, nvertices):
    new_vertices = {}
    children = []
    for i, r in sorted(rotations.items()):
        raw = faces[i * 4 : i * 4 + 4]
        a, b, c, d = (*raw[r:], *raw[:r])
        u = new_vertices.setdefault(edge(a, b), nvertices + len(new_vertices))
        v = new_vertices.setdefault(edge(c, d), nvertices + len(new_vertices))
        _, l, h = split_corners(uv, i, r)
        children.append((i, (a, u, v, d), (u, b, c, v), l, h))
    if len(new_vertices) != len(children) or any(i >= count for i in rotations):
        raise ValueError("Expected complete, closed disjoint strips")
    return list(new_vertices), children
