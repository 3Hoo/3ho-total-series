"""Unit and contract tests for M4 Compositional Dynamic/Promptable Slot Net (H1, H2, H3) and SAM 3 Identity Losses."""

from __future__ import annotations

from pathlib import Path
import sys

import torch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head import contracts as c  # noqa: E402
from total_head.intent.compositional_net import (  # noqa: E402
    CompositionalTotalHeadNet,
    build_compositional_packet_from_output,
    compute_projected_identity_ratios_torch,
    sam3_contour_dt_and_ratio_loss,
)


def test_sam3_identity_dt_and_ratios_gradients() -> None:
    lm = torch.rand(2, 58, 2, requires_grad=True)
    dt = torch.rand(2, 4, 128, 128)
    occ = (torch.rand(2, 1, 128, 128) > 0.7).float()
    gt_r = torch.tensor([[8.5, 0.55, 0.62, 0.28, 0.44, 0.36], [-4.0, 0.45, 0.50, 0.24, 0.41, 0.38]])
    rv = torch.ones((2, 6))

    ratios = compute_projected_identity_ratios_torch(lm)
    assert ratios.shape == (2, 6)
    losses = sam3_contour_dt_and_ratio_loss(lm, dt, occ, gt_r, rv)
    total = losses["dt"] + losses["ratios"]
    total.backward()
    assert lm.grad is not None and torch.isfinite(lm.grad).all()


def test_compositional_h2_and_h3_with_user_injected_slots() -> None:
    bsz = 2
    patches = torch.randn(bsz, 256, 1024)
    cls_tok = torch.randn(bsz, 1024)
    rgb128 = torch.rand(bsz, 3, 128, 128)

    user_slots = [
        [
            {"part_type": "eye_socket", "subtype": "anime_sheet", "box_2d": [0.44, 0.36, 0.56, 0.48], "rot_deg": 90.0},
            {"part_type": "ear_appendage", "subtype": "furry_muzzle", "box_2d": [0.22, 0.08, 0.36, 0.26], "rot_deg": -20.0},
        ],
        [],
    ]

    for use_refiner in (False, True):
        net = CompositionalTotalHeadNet(q_max=16, use_stage2_dt_refiner=use_refiner)
        out = net(patches=patches, cls_tok=cls_tok, rgb_128=rgb128, user_injected_slots=user_slots)
        assert out["slot_exist_prob"].shape == (bsz, 16)
        assert out["slot_contour_2d"].shape == (bsz, 16, 16, 2)
        assert out["slot_local_actions"].shape == (bsz, 16, c.MAX_INSTANCE_LOCAL_ACTIONS, 16, 3)

        # User-injected slots on sample 0 must be placed into 2 inactive slots, forced active, and typed accurately
        u_idx = torch.nonzero(out["slot_user_injected"][0] > 0, as_tuple=False).view(-1)
        assert int(u_idx.numel()) == 2
        assert torch.all(out["slot_exist_prob"][0, u_idx] == 1.0)
        u_types = {int(out["slot_type_logits"][0, i].argmax().item()) for i in u_idx}
        assert u_types == {c.DYNAMIC_PART_TYPE_TO_ID["eye_socket"], c.DYNAMIC_PART_TYPE_TO_ID["ear_appendage"]}

        if use_refiner:
            assert out["dt_pred"] is not None and out["dt_pred"].shape == (bsz, 4, 128, 128)
            assert out["grad_pred"] is not None and out["grad_pred"].shape == (bsz, 4, 2, 128, 128)

        loss = out["slot_contour_2d"].sum() + out["slot_exist_logits"].sum()
        if out["dt_pred"] is not None:
            loss = loss + out["dt_pred"].sum()
        loss.backward()

        meta, arrays = build_compositional_packet_from_output(
            out=out,
            run_id="test_m4",
            sample_id="triclops_user_inject",
            image_sha256="a" * 64,
            checkpoint_sha256="b" * 64,
            image_hw=(256, 256),
            batch_index=0,
        )
        c.validate_compositional_slot_packet(meta, arrays)


if __name__ == "__main__":
    test_sam3_identity_dt_and_ratios_gradients()
    test_compositional_h2_and_h3_with_user_injected_slots()
    print("TEST_COMPOSITIONAL_M4_OK")
