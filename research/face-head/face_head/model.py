import torch
from torch import nn
from torch.nn import functional as F


class FaceHead(nn.Module):
    def __init__(self, feature_dim, channels, output_dim, width=192, queries=8):
        super().__init__()
        self.channels = channels
        self.output_dim = output_dim
        self.input = nn.Sequential(nn.LayerNorm(feature_dim), nn.Linear(feature_dim, width))
        self.queries = nn.Parameter(torch.randn(queries, width) * 0.02)
        self.pool = nn.MultiheadAttention(width, 4, batch_first=True)
        self.decode = nn.Sequential(nn.LayerNorm(queries * width), nn.Linear(queries * width, width), nn.GELU())
        self.outputs = nn.ModuleList(nn.Linear(width, output_dim) for _ in range(channels))
        for layer in self.outputs:
            nn.init.zeros_(layer.bias)
            nn.init.normal_(layer.weight, std=0.001)

    def forward(self, features):
        tokens = self.input(features)
        queries = self.queries.unsqueeze(0).expand(tokens.size(0), -1, -1)
        pooled, _ = self.pool(queries, tokens, tokens, need_weights=False)
        shared = self.decode(pooled.flatten(1))
        return torch.stack([layer(shared) for layer in self.outputs], dim=1)


def masked_loss(prediction, target, mask):
    channel_loss = F.smooth_l1_loss(prediction.float(), target, beta=1.0, reduction="none").mean(-1)
    weights = mask.float()
    return (channel_loss * weights).sum() / weights.sum()
