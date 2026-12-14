"""Station-preserving loft for the variable-width ink profiles."""

import numpy as np

from .cranium_sdf import Part, grid


def ribbon(name, color, xy, base, raised=None):
    rows, cols = xy.shape[:2]
    f = grid(np.arange(rows * cols).reshape(rows, cols))
    q = xy.reshape(-1, 2)[f]
    u = q[:, 1] - q[:, 0]
    v = q[:, 3] - q[:, 0]
    if np.median(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]) < 0:
        f = f[:, ::-1]
    moves = {} if raised is None else {name + ".BrowUp": (raised - base).reshape(-1, 3)}
    return Part(name, color, base.reshape(-1, 3), f, moves)


def profile(data, i):
    q = data["brow_centerline_2d"][i]
    width = data["brow_halfwidth_2d"][i]
    return q[None] + np.linspace(-1, 1, 5)[:, None, None] * width[None, :, None] * [0, 1]


def synthesize(chart, data, eyes):
    out = []
    for i, color in enumerate(data["brow_color_rgb"]):
        xy = chart.xy(profile(data, i))
        depth = 0.018 + 0.005 * (1 - np.linspace(-1, 1, 5)[:, None] ** 2)
        pt = chart.surface(xy, depth)
        raised = chart.surface(xy + [0, 0.042], depth)
        part = ribbon(f"Brow_{i}", color, xy, pt, raised)
        # SAM may label a second stroke along the lash as a brow. Keep the
        # measured ribbon and its local control, but do not leave it behind on blink.
        for e in eyes:
            distance = np.linalg.norm(xy[2, :, None] - e.outer[None], axis=-1).min(1)
            if np.median(distance) > 0.105 * e.width:
                continue
            run = 1 if e.vertical else 0
            idx = np.argsort(e.upper[:, run])
            end = e.arc(e.upper, e.lower, 1.0)[0]
            shut = xy.copy()
            position = np.interp(xy[2, :, run], e.upper[idx, run], end[idx, 1 - run])
            if e.mode == 0:
                along = (xy[2, :, run] - e.center[run]) / e.span[run]
                position = e.center[1 - run] + e.direction[1 - run] * (0.021 - 0.055 * along**2)
            shut[:, :, 1 - run] = position + 0.20 * (xy[:, :, 1 - run] - xy[2, :, 1 - run])
            part.moves[e.key] = (chart.surface(shut, depth) - pt).reshape(-1, 3)
            break
        out.append(part)
    independent = [i for i, p in enumerate(out) if len(p.moves) == 1]
    primary = [e for e in eyes if not e.vertical]
    if len(independent) == 1 and len(primary) == 2:
        i = independent[0]
        xy = chart.xy(profile(data, i))
        xy[..., 0] = sum(e.center[0] for e in primary) - xy[..., 0]
        raised = chart.surface(xy + [0, 0.042], 0.020)
        out.append(ribbon(f"Brow_{len(out)}", out[i].color, xy, chart.surface(xy, 0.020), raised))
    return out
