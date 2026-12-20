"""PyTorch forward/backward verification for UnifiedRetopoNet (run with PyTorch-enabled Python)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_PKG = Path(__file__).resolve().parents[1]
if str(ROOT_PKG) not in sys.path:
    sys.path.insert(0, str(ROOT_PKG))

import torch

from total_retopo.neural.model import MultiViewDINOv2Fusion, UnifiedRetopoNet


def main() -> None:
    torch.manual_seed(0)
    b, n = 2, 128
    xyz = torch.randn(b, n, 3)
    normals = torch.randn(b, n, 3)
    normals = normals / normals.norm(dim=-1, keepdim=True).clamp(min=1e-6)
    feats = torch.randn(b, n, 12)

    for preset in ("lite", "pro_6000ada"):
        model = UnifiedRetopoNet(in_ch=12, preset=preset, use_multiview_dino=False)
        rosy, dens, hard_l, loop_l = model(xyz, normals, feats)
        assert rosy.shape == (b, 2, n), f"{preset}: bad rosy shape {rosy.shape}"
        assert torch.allclose(rosy.norm(dim=1), torch.ones(b, n), atol=1e-4)
        assert dens.shape == (b, n) and float(dens.min()) >= 0.0 and float(dens.max()) <= 1.0
        assert hard_l.shape == (b, n) and loop_l.shape == (b, n)

        loss = rosy.pow(2).mean() + dens.mean() + hard_l.pow(2).mean() + loop_l.pow(2).mean()
        loss.backward()
        assert any(p.grad is not None for p in model.parameters()), f"{preset}: missing gradients"

    # Also verify optional MultiView DINOv2 fusion path for pro_6000ada
    model_dino = UnifiedRetopoNet(in_ch=12, preset="pro_6000ada", use_multiview_dino=True, dino_dim=768)
    assert isinstance(model_dino.visual_fusion, MultiViewDINOv2Fusion)
    vis = torch.randn(b, n, 768)
    rosy_d, dens_d, hard_d, loop_d = model_dino(xyz, normals, feats, vis_feats=vis)
    assert rosy_d.shape == (b, 2, n)
    (rosy_d.sum() + dens_d.sum() + hard_d.sum() + loop_d.sum()).backward()
    print("OK: UnifiedRetopoNet (lite, pro_6000ada, pro_6000ada+DINOv2) forward & backward verified.")


if __name__ == "__main__":
    main()
