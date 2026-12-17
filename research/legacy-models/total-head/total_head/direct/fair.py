"""Local differential smoothing of the stylized cheeks and chin on the reviewed skin graph."""

import numpy as np
from scipy.sparse import coo_matrix, diags

from .contour import smooth


def zone(reference):
    x, y, z = reference.T
    # Pin eye rims and the ear cartilage. Mouth lining is locked separately.
    chin = smooth((-z - 0.80) / 0.15) * smooth((-y - 0.045) / 0.20)
    cheek = smooth((abs(x) - 0.21) / 0.25) * smooth((-z - 0.27) / 0.25)
    temple = (
        smooth((abs(x) - 0.60) / 0.16)
        * smooth((y + 0.40) / 0.19)
        * smooth((0.94 - z) / 0.28)
    )
    return np.maximum.reduce((chin, cheek, temple)) * smooth((0.23 - y) / 0.26)


def relaxation(f, m, ref, steps=7):
    q = f[:2392]
    r = np.array(m["skin_region"][:2392])
    mask = zone(ref)
    pin = np.unique(q[r != 0])
    mask[pin[pin >= 0]] = 0.0
    # Use the author's spacing for the mean-value residual to avoid
    # stretching the shorter original edges under a large change of aspect.
    u = q[r == 0]
    both = u[:, 3] >= 0
    edges = np.vstack(
        [u[:, :2], u[:, 1:3], u[both, 2:], u[both][:, [3, 0]], u[~both][:, [2, 0]]]
    )
    i, j = edges.T
    w = 1.0 / np.maximum(np.linalg.norm(ref[i] - ref[j], axis=1), 0.004)
    graph = coo_matrix((w, (i, j)), shape=(len(ref),) * 2).tocsr()
    graph = graph + graph.T
    avg = diags(1.0 / np.asarray(graph.sum(1)).ravel().clip(min=1e-8)) @ graph

    def relax(d):
        delta = d.copy()
        for _ in range(steps):
            delta += 0.58 * mask[:, None] * (avg @ delta - delta)
        return delta

    return relax
