"""Contract and gradient verification tests for total_head.intent (pure numerical tensors; no dummy 3D scene)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from total_head import contracts as c
from total_head.intent import (
    MasterGeometryContext,
    TotalHeadIntentNet,
    active_expression_and_contact_loss,
    build_intent_packet_from_output,
    calibrated_vertex_shape_loss,
    compute_uv_hilbert_order,
    occlusion_masked_curve_projection_loss,
    uv_differential_loss,
)


def _make_grid_lattice_tensors() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    # 5x5 numerical parametric patch + 4 isolated slot quads for non-geometry tensor & autograd testing.
    xs, zs = np.meshgrid(np.linspace(-0.4, 0.4, 5), np.linspace(-0.4, 0.4, 5))
    ys = -0.2 * np.ones_like(xs)
    skin_v = np.stack([xs.ravel(), ys.ravel(), zs.ravel()], axis=-1).astype(np.float32)

    skin_faces = []
    skin_uv = []
    for r in range(4):
        for col in range(4):
            i0 = r * 5 + col
            i1 = i0 + 1
            i2 = i0 + 6
            i3 = i0 + 5
            skin_faces.append([i0, i1, i2, i3])
            u0, u1 = col / 4.0, (col + 1) / 4.0
            v0_uv, v1_uv = r / 4.0, (r + 1) / 4.0
            skin_uv.append([[u0, v0_uv], [u1, v0_uv], [u1, v1_uv], [u0, v1_uv]])

    extra_v = []
    extra_f = []
    extra_uv = []
    extra_slots = []
    base = skin_v.shape[0]
    for slot_id in (1, 2, 3, 4):
        off = float(slot_id) * 0.05
        q_v = np.array(
            [
                [-0.05 + off, -0.15, -0.05],
                [0.05 + off, -0.15, -0.05],
                [0.05 + off, -0.15, 0.05],
                [-0.05 + off, -0.15, 0.05],
            ],
            dtype=np.float32,
        )
        idx = base + (slot_id - 1) * 4
        extra_v.append(q_v)
        extra_f.append([idx, idx + 1, idx + 2, idx + 3])
        extra_uv.append([[0.0, 0.0], [0.2, 0.0], [0.2, 0.2], [0.0, 0.2]])
        extra_slots.append(slot_id)

    v0 = np.concatenate([skin_v, *extra_v], axis=0)
    faces = np.asarray(skin_faces + extra_f, dtype=np.int32)
    slots = np.asarray([0] * len(skin_faces) + extra_slots, dtype=np.uint8)
    uv0 = np.asarray(skin_uv + extra_uv, dtype=np.float32)
    loops = {
        "neck": np.array([0, 1, 2, 3, 4], dtype=np.int64),
        "upper_lid_l": np.array([15, 16, 17], dtype=np.int64),
        "lower_lid_l": np.array([10, 11, 12], dtype=np.int64),
        "upper_lid_r": np.array([17, 18, 19], dtype=np.int64),
        "lower_lid_r": np.array([12, 13, 14], dtype=np.int64),
    }
    return v0, faces, slots, uv0, loops


def test_uv_hilbert_permutation_bijection() -> None:
    v0, faces, _, uv0, _ = _make_grid_lattice_tensors()
    perm, inv_perm = compute_uv_hilbert_order(v0.shape[0], faces, uv0)
    assert perm.shape == (v0.shape[0],)
    assert set(perm.tolist()) == set(range(v0.shape[0]))
    np.testing.assert_array_equal(perm[inv_perm], np.arange(v0.shape[0]))


def test_intent_forward_backward_and_packet_validation() -> None:
    torch.manual_seed(7)
    v0, faces, slots, uv0, loops = _make_grid_lattice_tensors()
    n_verts = v0.shape[0]
    delta0 = np.zeros((10, n_verts, 3), dtype=np.float32)
    delta0[0, loops["upper_lid_l"], 2] = -0.18
    delta0[1, loops["upper_lid_r"], 2] = -0.18
    delta0[2, loops["neck"], 2] = -0.05

    topo_sha = c.compute_topology_sha256(faces, slots)
    ctx = MasterGeometryContext(
        master_id="unit_lattice",
        topology_sha256=topo_sha,
        v0=v0,
        faces=faces,
        face_slot=slots,
        uv0=uv0,
        delta0=delta0,
        loops=loops,
    )

    net = TotalHeadIntentNet(dino_dim=64, d_model=48, num_heads=4, num_patches=16)
    patches = torch.randn(2, 16, 64)
    cls_tok = torch.randn(2, 64)
    arch_lm = torch.linspace(-0.2, 0.2, c.NUM_LANDMARK_PTS * 3).view(c.NUM_LANDMARK_PTS, 3)

    out = net(
        patches=patches,
        cls_tok=cls_tok,
        master=ctx,
        arch_landmarks=arch_lm,
        arch_id=0,
        image_hw=(128, 128),
        mask_hw=(32, 32),
    )

    gt_verts = ctx.v0[None, :, :].expand(2, -1, -1) + 0.01 * torch.randn(2, n_verts, 3)
    gt_lm_px = torch.full((2, c.NUM_LANDMARK_PTS, 2), 64.0)
    occ_mask = torch.sigmoid(out["mask_logits"][:, c.OCCLUSION_MASK_INDEX])

    l_shape = calibrated_vertex_shape_loss(out["pred_verts"], gt_verts, out["v_log_var"], ctx.vert_slots)
    l_uv = uv_differential_loss(ctx, out["pred_verts"], gt_verts)
    l_proj = occlusion_masked_curve_projection_loss(
        out["pred_verts"],
        out["lm_px"],
        gt_lm_px,
        occ_mask,
        out["camera_to_canonical"],
        out["projection_gl"],
        ctx,
        image_hw=(128, 128),
    )
    motion_terms = active_expression_and_contact_loss(ctx, out["pred_verts"], out["pred_expr"])
    total_loss = l_shape + l_uv + l_proj + sum(motion_terms.values())
    assert torch.isfinite(total_loss)
    total_loss.backward()

    grad_norms = [p.grad.norm().item() for p in net.parameters() if p.grad is not None]
    assert len(grad_norms) > 10 and all(np.isfinite(g) for g in grad_norms)

    meta, arrays = build_intent_packet_from_output(
        out=out,
        master=ctx,
        run_id="test_run",
        sample_id="sample_0",
        image_sha256="0" * 64,
        checkpoint_sha256="1" * 64,
        image_hw=(128, 128),
        archetype="anime_sheet",
        batch_index=0,
    )
    assert meta["schema"] == c.INTENT_SCHEMA_V1
    assert arrays["masks"].shape == (6, 128, 128)
    assert arrays["dv"].shape == (n_verts, 3)
    assert arrays["expr_res"].shape == (10, n_verts, 3)


if __name__ == "__main__":
    test_uv_hilbert_permutation_bijection()
    test_intent_forward_backward_and_packet_validation()
    print("TEST_INTENT_MODEL_OK")

