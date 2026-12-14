import numpy as np
import torch
from torch import nn

from .contracts import target
from .model import FaceHead


def perimeter_edges(offsets, indices):
    following = np.roll(indices, -1)
    following[offsets[1:] - 1] = indices[offsets[:-1]]
    pairs = np.stack((indices, following))
    return np.unique(np.concatenate((pairs, pairs[::-1]), axis=1), axis=1)


def template_inputs(path):
    (rest, offsets, indices), rows, mask = target(path)
    if not mask.all():
        raise ValueError("Vertex decoder requires all template pose channels")
    extent = float(np.ptp(rest, axis=0).max())
    if extent <= 0:
        raise ValueError("Template has no spatial extent")
    descriptors = rows.reshape(len(rows), len(rest), 3).copy()
    descriptors[0] -= rest.mean(axis=0)
    descriptors = (descriptors / extent).transpose(1, 0, 2).reshape(len(rest), -1)
    edges = perimeter_edges(offsets, indices)
    return torch.from_numpy(descriptors), torch.from_numpy(edges.astype(np.int64))


class VertexHead(nn.Module):
    def __init__(self, feature_dim, channels, output_dim, width, context):
        super().__init__()
        descriptors, edges = context
        if descriptors.shape != (output_dim // 3, 3 * channels) or descriptors.numel() != output_dim * channels:
            raise ValueError("Template descriptor size differs from decoder output")
        self.channels = channels
        self.register_buffer("descriptors", descriptors, persistent=False)
        self.register_buffer("edges", edges, persistent=False)
        degree = torch.bincount(edges[1], minlength=len(descriptors)).float().clamp_min(1)
        self.register_buffer("degree", degree, persistent=False)
        self.image = nn.Sequential(nn.LayerNorm(feature_dim), nn.Linear(feature_dim, width))
        self.query = nn.Sequential(nn.Linear(descriptors.shape[-1], width), nn.GELU(), nn.Linear(width, width))
        self.attend = nn.MultiheadAttention(width, 4, batch_first=True)
        self.decode = nn.Sequential(nn.LayerNorm(width * 2), nn.Linear(width * 2, width), nn.GELU(), nn.Linear(width, 3 * channels))

    def forward(self, features):
        image = self.image(features)
        query = self.query(self.descriptors).expand(image.shape[0], -1, -1)
        context, _ = self.attend(query, image, image, need_weights=False)
        local = query + context
        src, dst = self.edges
        neighbors = torch.zeros_like(local, dtype=torch.float32).index_add_(1, dst, local[:, src].float()) / self.degree[:, None]
        delta = self.decode(torch.cat((local, neighbors.to(local.dtype)), dim=-1))
        return delta.reshape(len(features), -1, self.channels, 3).transpose(1, 2).flatten(2)


def build_model(arch, *, template=None, context=None):
    if "decoder" not in arch:
        return FaceHead(**arch)
    options = dict(arch)
    if options.pop("decoder") != "vertex":
        raise ValueError("Unknown FaceHead decoder")
    if context is None:
        if template is None:
            raise ValueError("Vertex decoder requires its template")
        context = template_inputs(template)
    return VertexHead(**options, context=context)
