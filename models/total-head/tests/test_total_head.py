"""Pure numerical tensor unit tests for TotalHead (no toy 3D meshes)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.contracts import CanonicalBox, NUM_LANDMARK_PTS, ict_to_blender  # noqa: E402
from total_head.lora import (  # noqa: E402
    extract_lora_state,
    freeze_non_lora,
    inject_lora,
    merge_all_lora,
)
from total_head.losses import (  # noqa: E402
    compute_edge_length_loss,
    compute_laplacian_smoothness,
    eyelid_closure_and_clearance_loss,
    part_chamfer_and_normal_loss,
    sample_pred_surface_points,
)
from total_head.model import TotalHeadNet  # noqa: E402


class TestTotalHead(unittest.TestCase):
    def test_canonical_roundtrip(self) -> None:
        pts = np.array([[1.0, -2.0, 3.0], [-0.5, 1.5, 0.2]], dtype=np.float32)
        box = CanonicalBox(center=np.array([0.2, -0.1, 1.0], dtype=np.float32), scale=2.5)
        roundtrip = box.to_world(box.to_canonical(pts))
        np.testing.assert_allclose(roundtrip, pts, atol=1e-6)

        ict = np.array([[0.3, 1.2, 0.8]], dtype=np.float32)
        bl = ict_to_blender(ict)
        self.assertAlmostEqual(float(bl[0, 0]), 0.3, places=6)
        self.assertAlmostEqual(float(bl[0, 1]), -0.8, places=6)
        self.assertAlmostEqual(float(bl[0, 2]), 1.2, places=6)

    def test_forward_backward_and_losses(self) -> None:
        torch.manual_seed(7)
        net = TotalHeadNet(dino_dim=1024, d_model=96, num_heads=4)
        B, V = 2, 48
        patches = torch.randn(B, 256, 1024)
        cls_tok = torch.randn(B, 1024)
        yaw = torch.tensor([0.0, 35.0])

        arch_verts = torch.randn(V, 3) * 0.5
        arch_normals = torch.nn.functional.normalize(torch.randn(V, 3), dim=-1)
        arch_parts = torch.zeros(V, dtype=torch.long)
        arch_parts[:8] = 1
        arch_parts[8:16] = 2
        arch_edges = torch.stack([torch.arange(0, V - 1), torch.arange(1, V)], dim=-1)
        arch_lm = torch.randn(NUM_LANDMARK_PTS, 3) * 0.4
        arch_expr = torch.randn(10, V, 3) * 0.01

        tris = torch.stack([torch.arange(0, V - 2), torch.arange(1, V - 1), torch.arange(2, V)], dim=-1)
        tri_parts = torch.zeros(len(tris), dtype=torch.long)
        tri_parts[:4] = 1

        out = net(patches, cls_tok, yaw, arch_verts, arch_normals, arch_parts, arch_edges, arch_lm, 0, arch_expr)
        self.assertEqual(out["arch_logits"].shape, (B, 2))
        self.assertEqual(out["pred_landmarks"].shape, (B, NUM_LANDMARK_PTS, 3))
        self.assertEqual(out["pred_verts"].shape, (B, V, 3))
        self.assertEqual(out["pred_expr"].shape, (B, 10, V, 3))

        surf = sample_pred_surface_points(out["pred_verts"], tris, tri_parts, n_pts=64)
        gt_pts = torch.randn(B, 64, 3) * 0.5
        gt_nrms = torch.nn.functional.normalize(torch.randn(B, 64, 3), dim=-1)
        gt_parts = torch.zeros(B, 64, dtype=torch.long)
        gt_parts[:, :16] = 1

        loss = (
            part_chamfer_and_normal_loss(surf["pts"], surf["nrms"], surf["parts"], gt_pts, gt_nrms, gt_parts)
            + compute_edge_length_loss(out["pred_verts"], arch_verts, arch_edges)
            + compute_laplacian_smoothness(out["pred_disp"], arch_edges)
            + eyelid_closure_and_clearance_loss(out["pred_verts"], out["pred_expr"], arch_parts)
        )
        self.assertTrue(torch.isfinite(loss))
        loss.backward()
        grad_norms = [p.grad.abs().sum().item() for p in net.parameters() if p.grad is not None]
        self.assertGreater(sum(grad_norms), 0.0)

    def test_lora_freeze_and_exact_merge_equivalence(self) -> None:
        torch.manual_seed(11)
        net = TotalHeadNet(dino_dim=1024, d_model=96, num_heads=4)
        replaced = inject_lora(net, rank=4, alpha=8.0, target_names=("q_proj", "v_proj", "patch_proj", "1", "2"))
        self.assertGreater(replaced, 0)
        trainable, total = freeze_non_lora(net)
        self.assertGreater(trainable, 0)
        self.assertLess(trainable, total)

        # Put non-zero weights into lora_b so adapter is active
        with torch.no_grad():
            for n, p in net.named_parameters():
                if "lora_b" in n:
                    p.normal_(std=0.05)

        net.eval()
        patches = torch.randn(1, 256, 1024)
        cls_tok = torch.randn(1, 1024)
        yaw = torch.tensor([0.0])
        V = 24
        av = torch.randn(V, 3)
        an = torch.nn.functional.normalize(torch.randn(V, 3), dim=-1)
        ap = torch.zeros(V, dtype=torch.long)
        ae = torch.stack([torch.arange(0, V - 1), torch.arange(1, V)], dim=-1)
        alm = torch.randn(NUM_LANDMARK_PTS, 3)

        with torch.no_grad():
            out_before = net(patches, cls_tok, yaw, av, an, ap, ae, alm, 1)["pred_verts"].clone()
            lora_sd = extract_lora_state(net)
            self.assertGreater(len(lora_sd), 0)
            merge_all_lora(net)
            out_after = net(patches, cls_tok, yaw, av, an, ap, ae, alm, 1)["pred_verts"]
        torch.testing.assert_close(out_before, out_after, atol=1e-5, rtol=1e-5)

    def test_checkpoint_save_resume_parity(self) -> None:
        torch.manual_seed(19)
        net = TotalHeadNet(dino_dim=1024, d_model=96, num_heads=4)
        opt = torch.optim.AdamW(net.parameters(), lr=1e-3)
        with tempfile.TemporaryDirectory() as td:
            ckpt = Path(td) / "ckpt.pt"
            torch.save({"model": net.state_dict(), "opt": opt.state_dict()}, ckpt)
            loaded = torch.load(ckpt, map_location="cpu", weights_only=True)
            net2 = TotalHeadNet(dino_dim=1024, d_model=96, num_heads=4)
            net2.load_state_dict(loaded["model"])
            for p1, p2 in zip(net.parameters(), net2.parameters()):
                torch.testing.assert_close(p1, p2)

    def test_cuda_bf16_autocast_forward(self) -> None:
        if not torch.cuda.is_available():
            return
        dev = torch.device("cuda")
        net = TotalHeadNet(dino_dim=1024, d_model=96, num_heads=4).to(dev)
        V = 32
        av = torch.randn(V, 3, device=dev)
        an = torch.nn.functional.normalize(torch.randn(V, 3, device=dev), dim=-1)
        ap = torch.zeros(V, dtype=torch.long, device=dev)
        ap[:6] = 1
        ae = torch.stack([torch.arange(0, V - 1, device=dev), torch.arange(1, V, device=dev)], dim=-1)
        alm = torch.randn(NUM_LANDMARK_PTS, 3, device=dev)
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            out = net(
                torch.randn(2, 256, 1024, device=dev),
                torch.randn(2, 1024, device=dev),
                torch.tensor([0.0, 35.0], device=dev),
                av, an, ap, ae, alm, 0,
            )
        out["pred_verts"].float().sum().backward()


if __name__ == "__main__":
    unittest.main()
