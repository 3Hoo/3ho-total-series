"""Unit tests for semantic slot_ids patching, CFG 2*N batching, and symmetric L/R horizontal flip."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import torch
from peft import LoraConfig, get_peft_model
from PIL import Image

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from head_dataset import apply_horizontal_flip_sample
from slot_patch import patch_partcrafter_slot_embedding


class _DummyBlock(torch.nn.Module):
    def forward(self, x, attention_kwargs=None):
        return x


class _DummyPartTransformer(torch.nn.Module):
    """Mimics PartCrafterDiTModel's part_embedding indexing for tensor and int CFG paths."""

    def __init__(self, num_parts_max: int = 32, dim: int = 16):
        super().__init__()
        self.part_embedding = torch.nn.Embedding(num_parts_max, dim)
        with torch.no_grad():
            for i in range(num_parts_max):
                self.part_embedding.weight[i].fill_(float(i + 1) * 10.0)
        self.proj = torch.nn.Linear(dim, dim)
        self.blk = _DummyBlock()

    def forward(self, hidden_states, timestep=None, encoder_hidden_states=None, attention_kwargs=None, **kwargs):
        num_parts = attention_kwargs["num_parts"]
        if isinstance(num_parts, torch.Tensor):
            embs = [
                self.part_embedding(torch.arange(int(np_i), device=hidden_states.device))
                for np_i in num_parts
            ]
            emb = torch.cat(embs, dim=0)
        else:
            emb = self.part_embedding(torch.arange(hidden_states.shape[0], device=hidden_states.device))
        return self.proj(hidden_states + emb.unsqueeze(1))


def test_hflip_slot_swap():
    img = Image.new("RGB", (8, 8), (0, 0, 0))
    img.putpixel((0, 0), (255, 0, 0))  # left pixel -> flips to x=7
    slot_ids = np.array([0, 1, 2, 4], dtype=np.int64)
    surf = np.zeros((4, 2, 6), dtype=np.float32)
    surf[0, :, 0] = 0.0   # Skin centered
    surf[1, :, 0] = 0.3   # Eye_L (+X)
    surf[1, :, 3] = 0.8   # normal nx > 0
    surf[2, :, 0] = -0.3  # Eye_R (-X)
    surf[2, :, 3] = -0.8  # normal nx < 0
    surf[3, :, 0] = 0.0   # Oral

    f_img, f_slots, f_surf = apply_horizontal_flip_sample(img, slot_ids, surf)
    assert f_img.getpixel((7, 0)) == (255, 0, 0)
    assert f_slots.tolist() == [0, 1, 2, 4]
    # Old Eye_R (-0.3) negated to +0.3 became new Eye_L (index 1)
    assert np.allclose(f_surf[1, :, 0], 0.3)
    assert np.allclose(f_surf[1, :, 3], 0.8)
    # Old Eye_L (+0.3) negated to -0.3 became new Eye_R (index 2)
    assert np.allclose(f_surf[2, :, 0], -0.3)
    assert np.allclose(f_surf[2, :, 3], -0.8)


def test_slot_patch_tensor_and_cfg():
    m = _DummyPartTransformer()
    # Zero proj so forward outputs exact part_embedding values
    with torch.no_grad():
        m.proj.weight.copy_(torch.eye(16))
        m.proj.bias.zero_()
    patch_partcrafter_slot_embedding(m)

    # 1. Variable-part training batch: head0 has [0,1,2,4], head1 has [0,1,2,3,4]
    hs = torch.zeros(9, 4, 16)
    num_parts = torch.tensor([4, 5], dtype=torch.long)
    slot_ids = torch.tensor([0, 1, 2, 4, 0, 1, 2, 3, 4], dtype=torch.long)
    out = m(hs, attention_kwargs={"num_parts": num_parts, "slot_ids": slot_ids})
    got = out[:, 0, 0].tolist()
    assert got == [10.0, 20.0, 30.0, 50.0, 10.0, 20.0, 30.0, 40.0, 50.0], f"Unexpected {got}"

    # 2. CFG inference: num_parts=5 (int), hs batch=10 [uncond(5), cond(5)]
    hs_cfg = torch.zeros(10, 4, 16)
    slot_eval = torch.tensor([0, 1, 2, 3, 4], dtype=torch.long)
    out_cfg = m(hs_cfg, attention_kwargs={"num_parts": 5, "slot_ids": slot_eval})
    got_cfg = out_cfg[:, 0, 0].tolist()
    assert got_cfg == [10.0, 20.0, 30.0, 40.0, 50.0] * 2, f"Unexpected CFG {got_cfg}"

    # 3. PEFT LoRA + modules_to_save=["part_embedding"] compatibility + grad check
    m2 = _DummyPartTransformer()
    peft_m = get_peft_model(
        m2,
        LoraConfig(r=4, lora_alpha=4, target_modules=["proj"], modules_to_save=["part_embedding"]),
    )
    patch_partcrafter_slot_embedding(peft_m)
    hs2 = torch.zeros(4, 3, 16)
    out2 = peft_m(
        hs2,
        attention_kwargs={
            "num_parts": torch.tensor([4]),
            "slot_ids": torch.tensor([0, 1, 2, 4]),
        },
    )
    out2.sum().backward()
    emb_w = peft_m.base_model.model.part_embedding.modules_to_save["default"].weight
    assert emb_w.grad is not None
    # Slots 0,1,2,4 received gradient; slot 3 received zero gradient!
    assert emb_w.grad[0].abs().sum() > 0
    assert emb_w.grad[3].abs().sum() == 0
    assert emb_w.grad[4].abs().sum() > 0


def test_vectorized_fps():
    import sys
    sys.modules.pop("torch_cluster", None)
    from slot_patch import install_torch_cluster_fps_shim
    install_torch_cluster_fps_shim()
    import torch_cluster

    torch.manual_seed(0)
    pts_b0 = torch.randn(32, 3)
    pts_b1 = torch.randn(32, 3)
    pts_cat = torch.cat([pts_b0, pts_b1], dim=0)
    batch = torch.tensor([0] * 32 + [1] * 32, dtype=torch.long)

    idx_batched = torch_cluster.fps(pts_cat, batch, ratio=0.25, random_start=False)
    idx_single0 = torch_cluster.fps(pts_b0, torch.zeros(32, dtype=torch.long), ratio=0.25, random_start=False)
    idx_single1 = torch_cluster.fps(pts_b1, torch.zeros(32, dtype=torch.long), ratio=0.25, random_start=False) + 32

    assert idx_batched.shape == (16,)
    assert torch.equal(idx_batched[:8], idx_single0)
    assert torch.equal(idx_batched[8:], idx_single1)
    assert len(set(idx_batched[:8].tolist())) == 8
    assert len(set(idx_batched[8:].tolist())) == 8


if __name__ == "__main__":
    test_hflip_slot_swap()
    test_slot_patch_tensor_and_cfg()
    test_vectorized_fps()
    print("ALL SLOT CONTRACT TESTS PASSED!")
