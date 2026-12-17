"""Control-specific face orientation relative to the training population."""

import torch
from torch.nn import functional as F

from .mesh_io import global_faces

__all__ = ["directions", "global_faces", "orientation_loss", "reference"]


def directions(v, faces):
    a, b, c, d = faces.unbind(-1)
    area = torch.linalg.cross(v[..., c, :] - v[..., a, :], v[..., d, :] - v[..., b, :])
    return F.normalize(area, dim=-1, eps=1e-12)


@torch.no_grad()
def reference(v, faces):
    # Do not use validation or audit geometry to define expected orientation.
    s = sum(directions(batch, faces).sum(0) for batch in v[:160].split(8))
    return F.normalize(s, dim=-1)


def orientation_loss(pred, faces, ref):
    cosine = (directions(pred, faces) * ref).sum(-1)
    return F.relu(0.4 - cosine).square().mean(-1).mean()
