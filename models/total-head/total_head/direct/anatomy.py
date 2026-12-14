"""A shared coordinate chart for heads without common vertex IDs.

Rows describe lateral and sagittal extent and depth center in units of head half-height.
Only differentiable features of the decoder outputs are used at inference.
"""

import torch

BANDS = 7


def profile(skin):
    """Smooth extrema around horizontal sections. Relative heights are intrinsic."""
    z = skin[..., 2]
    middle = (z.amax(1) + z.amin(1)) * 0.5
    height = ((z.amax(1) - z.amin(1)) * 0.5).clamp_min(1e-5)
    t = (z - middle[:, None]) / height[:, None]
    bands = torch.linspace(-0.85, 0.85, BANDS, device=z.device, dtype=z.dtype)
    kernel = -0.5 * ((t[..., None] - bands) / 0.135).square()
    x = skin[..., 0] / height[:, None]
    y = skin[..., 1] / height[:, None]

    def extreme(values):
        logits = kernel + values[..., None] * 18
        return (logits.softmax(1) * values[..., None]).sum(1)

    left, right = extreme(x), extreme(-x)
    back, front = extreme(y), extreme(-y)
    return torch.stack(
        [
            ((left + right) * 0.5).clamp_min(0.03).log(),
            ((back + front) * 0.5).clamp_min(0.03).log(),
            (back - front) * 0.5,
        ],
        dim=-1,
    )


def compose(vertices, n, target):
    """Synthesize all positions with the same smooth, positive-scale field.
    Coordinates at every height share a transform, including detached parts and keys.
    """
    skin = vertices[:, 0, :n]
    current = profile(skin)
    z = skin[..., 2]
    middle = ((z.amax(1) + z.amin(1)) * 0.5)[:, None, None]
    height = ((z.amax(1) - z.amin(1)) * 0.5).clamp_min(1e-5)[:, None, None]
    x, y, z = vertices.unbind(-1)
    t = (z - middle) / height
    bands = torch.linspace(-0.85, 0.85, BANDS, device=z.device, dtype=z.dtype)
    basis = (-0.5 * ((t[..., None] - bands) / 0.26).square()).softmax(-1)
    residual = target - current
    diff = basis @ residual[:, None]
    sx, sy, cy = diff.unbind(-1)
    baseline = (basis @ current[:, None, :, 2:]).squeeze(-1) * height
    # Bound extrapolation even on unfamiliar layouts.
    x = x * sx.clamp(-0.5, 0.5).exp()
    y = (
        baseline
        + (y - baseline) * sy.clamp(-0.5, 0.5).exp()
        + cy.clamp(-0.24, 0.24) * height
    )
    return torch.stack([x, y, z], -1)
