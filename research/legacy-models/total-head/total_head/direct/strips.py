"""Edge-ring operations on the original production quads. No external mesh library."""

import itertools


def edge(a, b):
    return (a, b) if a < b else (b, a)


def inventory(faces, count):
    """Return non-self-crossing cycles in the opposite-edge graph of quads."""
    adjacency = {}
    blocked = set()
    owner = {}
    for i in range(count):
        a, b, c, d = faces[4 * i : 4 * i + 4]
        if d < 0:
            blocked.update((edge(a, b), edge(b, c), edge(c, a)))
            continue
        sides = (edge(a, b), edge(b, c), edge(c, d), edge(d, a))
        for j, start in enumerate(sides):
            other = sides[(j + 2) % 4]
            adjacency.setdefault(start, []).append(other)
            owner[start, other] = i
    marked = set()
    rings = []
    for first in sorted(adjacency):
        if first in marked:
            continue
        queue = [first]
        component = set()
        while queue:
            e = queue.pop()
            if e in component:
                continue
            component.add(e)
            queue.extend(adjacency[e])
        marked.update(component)
        if any(e in blocked or len(adjacency[e]) != 2 for e in component):
            continue
        if len({i for e in component for i in e}) != 2 * len(component):
            continue
        path = [first, min(adjacency[first])]
        while path[-1] != first:
            a, b = adjacency[path[-1]]
            path.append(b if a == path[-2] else a)
        unique = {owner[a, b] for a, b in itertools.pairwise(path)}
        if len(unique) == len(component) and len(unique) >= 4:
            rings.append(tuple(path[:-1]))
    return rings


def linked(rings, faces, count):
    """The two crossed edges are the first and third edges in each rotated face."""
    arcs = {}
    for i in range(count):
        a, b, c, d = faces[4 * i : 4 * i + 4]
        if d < 0:
            continue
        sides = (edge(a, b), edge(b, c), edge(c, d), edge(d, a))
        for r in (0, 1):
            x, y = sides[r], sides[r + 2]
            arcs[x, y] = arcs[y, x] = (i, r)
    return [
        tuple(arcs[e, ring[(k + 1) % len(ring)]] for k, e in enumerate(ring))
        for ring in rings
    ]


def rotation(faces, i, r):
    q = faces[4 * i : 4 * i + 4]
    return tuple(q[r:]) + tuple(q[:r])


def midpoint(a, b):
    return ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5, (a[2] + b[2]) * 0.5)


def length(a, b):
    x, y, z = a[0] - b[0], a[1] - b[1], a[2] - b[2]
    return (x * x + y * y + z * z) ** 0.5


def directional(points, quad):
    import math

    a, b, c, d = (points[j] for j in quad)
    u, v = length(a, b), length(c, d)
    w, h = length(b, c), length(a, d)
    if min(u, v, w, h) <= 1e-9:
        raise ValueError("Collapsed production edge")
    return math.log((u + v) / (w + h)), abs(u - v) / (u + v) + abs(w - h) / (w + h)


def chart(vertices, nv, faces, nf):
    rings = inventory(faces, nf)
    owners = linked(rings, faces, nf)
    quads = [[rotation(faces, i, r) for i, r in row] for row in owners]
    pts = [tuple(vertices[3 * i : 3 * i + 3]) for i in range(nv)]
    return pts, rings, owners, quads
