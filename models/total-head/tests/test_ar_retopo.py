"""Pure numerical/graph unit tests for TotalHead-AR (no toy 3D renders)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from total_head.ar.model import TotalHeadARNet  # noqa: E402
from total_head.ar.symmetry import extract_half_head, mirror_half_to_full  # noqa: E402
from total_head.ar.tokenizer import QuadStripTokenizer  # noqa: E402


def _make_grid_half_mesh() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Create a pure numerical multi-part half-head quad+tri mesh (6x6 skin quads + 2x2 eye quads + 4 tris)."""
    # 7x7 grid on X in [0.0, 0.8], Y in [-0.6, 0.4], Z in [-0.7, 0.7]
    xs = np.linspace(0.0, 0.8, 7, dtype=np.float32)
    zs = np.linspace(-0.7, 0.7, 7, dtype=np.float32)
    verts = []
    for iz, z in enumerate(zs):
        for ix, x in enumerate(xs):
            y = -0.45 + 0.5 * (x * x) + 0.12 * (z * z)
            verts.append([x, y, z])
    faces = []
    parts = []
    for iz in range(6):
        for ix in range(6):
            v0 = iz * 7 + ix
            v1 = v0 + 1
            v2 = v1 + 7
            v3 = v0 + 7
            if ix == 5 and iz < 2:
                # Emit 2 triangles on right-most bottom edge to test mixed quad+tri
                faces.append([v0, v1, v2, -1])
                parts.append(0)
                faces.append([v0, v2, v3, -1])
                parts.append(0)
            else:
                faces.append([v0, v1, v2, v3])
                parts.append(0)

    # Separate eye_left (part 1) 3x3 vertices -> 2x2 quads strictly X > 0.2
    eye_base = len(verts)
    for iz in range(3):
        for ix in range(3):
            verts.append([0.28 + 0.08 * ix, -0.48, -0.05 + 0.08 * iz])
    for iz in range(2):
        for ix in range(2):
            v0 = eye_base + iz * 3 + ix
            faces.append([v0, v0 + 1, v0 + 4, v0 + 3])
            parts.append(1)

    return np.asarray(verts, dtype=np.float32), np.asarray(faces, dtype=np.int32), np.asarray(parts, dtype=np.uint8)


class TestTotalHeadAR(unittest.TestCase):
    def test_quad_strip_tokenizer_lossless_roundtrip_half_and_full(self) -> None:
        tok = QuadStripTokenizer(resolution=128, block_size=8, offset_size=16, half_mode=True)
        self.assertEqual(tok.vocab_size, 4626)
        verts, faces, parts = _make_grid_half_mesh()

        # 1. Half mode + QUAD_LOW
        codes_h = tok.encode(verts, faces, parts, sym_mode="half", quad_bucket="low")
        self.assertEqual(codes_h[:3].tolist(), [tok.BOS_TOKEN, tok.SYM_HALF, tok.QUAD_LOW])
        self.assertEqual(int(codes_h[-1]), tok.EOS_TOKEN)
        self.assertEqual(tok.detect_sym_mode(codes_h), "half")
        self.assertLess(len(codes_h), 265)

        dec_v, dec_f, dec_p = tok.decode(codes_h)
        self.assertEqual(len(dec_f), len(faces))
        orig_quads = int((faces[:, 3] >= 0).sum())
        dec_quads = int((dec_f[:, 3] >= 0).sum())
        self.assertEqual(dec_quads, orig_quads)
        self.assertEqual(sorted(dec_p.tolist()), sorted(parts.tolist()))

        tol = 1.0 / (tok.resolution - 1) + 1e-5
        d_mat = np.linalg.norm(dec_v[:, None, :] - verts[None, :, :], axis=-1)
        self.assertLessEqual(float(d_mat.min(axis=1).max()), tol * 2.0)

        # 2. Full asymmetric mode + QUAD_HIGH (spans X in [-0.8, +0.8] asymmetrically)
        full_v, full_f, full_p = mirror_half_to_full(verts, faces, parts, seam_tol=0.004)
        asym_v = full_v.copy()
        asym_v[asym_v[:, 0] < -0.2, 2] += 0.12  # explicit left-right asymmetry
        codes_f = tok.encode(asym_v, full_f, full_p, sym_mode="full", quad_bucket="high")
        self.assertEqual(codes_f[:3].tolist(), [tok.BOS_TOKEN, tok.SYM_FULL, tok.QUAD_HIGH])
        self.assertEqual(int(codes_f[-1]), tok.EOS_TOKEN)
        self.assertEqual(tok.detect_sym_mode(codes_f), "full")

        dec_fv, dec_ff, dec_fp = tok.decode(codes_f)
        self.assertEqual(len(dec_ff), len(full_f))
        self.assertEqual(sorted(dec_fp.tolist()), sorted(full_p.tolist()))
        self.assertLess(float(dec_fv[:, 0].min()), -0.5)
        self.assertGreater(float(dec_fv[:, 0].max()), 0.5)
        d_asym = np.linalg.norm(dec_fv[:, None, :] - asym_v[None, :, :], axis=-1)
        self.assertLessEqual(float(d_asym.min(axis=1).max()), tol * 4.0)
        self.assertEqual(tok.quad_count_to_bucket(800), "low")
        self.assertEqual(tok.quad_count_to_bucket(1500), "mid")
        self.assertEqual(tok.quad_count_to_bucket(2800), "high")
        self.assertEqual(tok.quad_count_to_bucket(None), "auto")

    def test_half_head_mirror_seam_manifold(self) -> None:
        half_v, half_f, half_p = _make_grid_half_mesh()
        full_v, full_f, full_p = mirror_half_to_full(half_v, half_f, half_p, seam_tol=0.004)

        # Seam vertices (7 verts along X=0) must be shared cleanly -> total verts = 2*len(half_v) - 7
        self.assertEqual(len(full_v), 2 * len(half_v) - 7)
        self.assertEqual(len(full_f), 2 * len(half_f))
        self.assertEqual(int((full_p == 1).sum()), int((half_p == 1).sum()))
        self.assertEqual(int((full_p == 2).sum()), int((half_p == 1).sum()))

        # Extract back half-head -> exact recovery of face count and seam vertices
        re_v, re_f, re_p = extract_half_head(full_v, full_f, full_p, seam_tol=0.004)
        self.assertEqual(len(re_f), len(half_f))
        self.assertTrue(np.all(re_v[:, 0] >= 0.0))

    def test_fsm_grammar_mask_validity_with_v2_prompts(self) -> None:
        tok = QuadStripTokenizer(resolution=128, block_size=8, offset_size=16, half_mode=True)
        rng = np.random.default_rng(42)
        for sym_mode, bucket in (("half", "mid"), ("full", "auto")):
            fsm = tok.init_fsm_state()
            seq = tok.build_prompt_tokens(sym_mode=sym_mode, quad_bucket=bucket)
            for t in seq:
                fsm = tok.advance_fsm(fsm, t)
            self.assertEqual(fsm.phase, "EXPECT_PART_OR_EOS")
            for step in range(80):
                mask = tok.valid_token_mask(fsm)
                valid_ids = np.flatnonzero(mask)
                self.assertGreater(len(valid_ids), 0)
                if tok.EOS_TOKEN in valid_ids and step > 25:
                    nxt = tok.EOS_TOKEN
                else:
                    nxt = int(rng.choice(valid_ids))
                seq.append(nxt)
                fsm = tok.advance_fsm(fsm, nxt)
                if nxt == tok.EOS_TOKEN:
                    break
            v, f, p = tok.decode(seq)
            self.assertEqual(len(f), len(p))
            self.assertEqual(tok.detect_sym_mode(seq), sym_mode)

    def test_ar_model_forward_backward_and_kv_cache_parity(self) -> None:
        torch.manual_seed(99)
        tok = QuadStripTokenizer(resolution=128, block_size=8, offset_size=16, half_mode=True)
        net = TotalHeadARNet(
            vocab_size=tok.vocab_size,
            d_model=128,
            n_layers=3,
            n_heads=4,
            ffn_dim=256,
            max_seq_len=256,
            pc_latents=32,
            pc_self_layers=2,
            dropout=0.0,
        ).eval()

        B, N, L = 2, 128, 24
        pts_nrms = torch.cat([torch.randn(B, N, 3) * 0.5, torch.nn.functional.normalize(torch.randn(B, N, 3), dim=-1)], dim=-1)
        seq = torch.randint(tok.COORD_START, tok.vocab_size, (B, L))
        seq[:, 0] = tok.BOS_TOKEN
        seq[:, 1] = tok.SYM_HALF
        seq[:, 2] = tok.QUAD_MID
        tq = torch.tensor([1400.0, 0.0], dtype=torch.float32)

        # 1. Verify 3-token prompt prefill + KV-cache step-by-step logits match full causal forward pass (eval mode, B=1)
        with torch.no_grad():
            full_logits = net(pts_nrms[:1], seq[:1], target_quads=tq[:1])["logits"]  # (1, L, V)
            pc_tokens = net.encode_condition(pts_nrms[:1], target_quads=tq[:1])
            cross_kv = [blk.precompute_cross_kv(pc_tokens) for blk in net.blocks]
            sa_caches = [None] * len(net.blocks)
            step_logits = []

            # Prefill prompt [BOS, SYM, QUAD]
            x_p = net.tok_emb(seq[:1, :3])
            for li, blk in enumerate(net.blocks):
                x_p, sa_caches[li] = blk(
                    x_p, pc_tokens, net.rope_cos, net.rope_sin, pos_offset=0, sa_kv_cache=sa_caches[li], cross_kv_cache=cross_kv[li]
                )
            prefill_logits = net.lm_head(net.out_norm(x_p))  # (1, 3, V)
            step_logits.extend([prefill_logits[:, k, :] for k in range(3)])

            for pos in range(3, L):
                x = net.tok_emb(seq[:1, pos : pos + 1])
                for li, blk in enumerate(net.blocks):
                    x, sa_caches[li] = blk(
                        x, pc_tokens, net.rope_cos, net.rope_sin, pos_offset=pos, sa_kv_cache=sa_caches[li], cross_kv_cache=cross_kv[li]
                    )
                step_logits.append(net.lm_head(net.out_norm(x[:, -1, :])))
            cat_logits = torch.stack(step_logits, dim=1)
        torch.testing.assert_close(full_logits, cat_logits, atol=1e-4, rtol=1e-4)

        # 2. Verify CUDA BF16 forward/backward pass with target_quads gradient flow
        if torch.cuda.is_available():
            dev = torch.device("cuda")
            net_c = TotalHeadARNet(
                vocab_size=tok.vocab_size,
                d_model=128,
                n_layers=3,
                n_heads=4,
                ffn_dim=256,
                max_seq_len=256,
                pc_latents=32,
                pc_self_layers=2,
                dropout=0.0,
                use_checkpoint=True,
                use_quad_cond=True,
            ).to(dev).train()
            pc_c = pts_nrms.to(dev)
            inp_c = seq[:, :-1].to(dev)
            tgt_c = seq[:, 1:].clone().to(dev)
            tgt_c[:, :2] = tok.PAD_TOKEN
            tq_c = tq.to(dev)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                out = net_c(pc_c, inp_c, tgt_c, target_quads=tq_c)
            self.assertTrue(torch.isfinite(out["loss"]))
            out["loss"].backward()
            grad_sum = sum(p.grad.abs().sum().item() for p in net_c.parameters() if p.grad is not None)
            self.assertGreater(grad_sum, 0.0)
            q_grad = sum(p.grad.abs().sum().item() for p in net_c.quad_cond_mlp.parameters() if p.grad is not None)
            self.assertGreater(q_grad, 0.0)

            # 3. Verify FSM-guided generate() executes cleanly in both half and full modes
            net_c.eval()
            gen_h = net_c.generate(pc_c[:1], tok, max_new_tokens=32, temperature=0.8, sym_mode="half", target_quads=1400)
            self.assertEqual(gen_h[:3], [tok.BOS_TOKEN, tok.SYM_HALF, tok.QUAD_MID])
            self.assertGreater(len(gen_h), 4)

            gen_f = net_c.generate(pc_c[:1], tok, max_new_tokens=32, temperature=0.8, sym_mode="full", target_quads=None)
            self.assertEqual(gen_f[:3], [tok.BOS_TOKEN, tok.SYM_FULL, tok.QUAD_AUTO])
            self.assertGreater(len(gen_f), 4)

    def test_pointer_quad_tokenizer_lossless_roundtrip_and_fsm(self) -> None:
        from total_head.ar.pointer_tokenizer import PointerQuadTokenizer

        tok = PointerQuadTokenizer(resolution=128, block_size=8, offset_size=16, max_ptr=256, half_mode=True)
        self.assertEqual(tok.vocab_size, 4883)
        verts, faces, parts = _make_grid_half_mesh()

        seq, st = tok.encode_with_stats(verts, faces, parts, sym_mode="half", quad_bucket="low")
        self.assertGreater(st["ptr_hits"], 20)
        self.assertGreater(st["attach_faces"], 30)
        self.assertEqual(seq[:3].tolist(), [tok.BOS_TOKEN, tok.SYM_HALF, tok.QUAD_LOW])
        self.assertEqual(int(seq[-1]), tok.EOS_TOKEN)

        # Verify FSM accepts every encoded token step-by-step
        fsm = tok.init_fsm_state()
        for t in seq[:3]:
            fsm = tok.advance_fsm(fsm, int(t))
        for t in seq[3:]:
            mask = tok.valid_token_mask(fsm)
            self.assertTrue(bool(mask[int(t)]), f"FSM rejected encoded token {t} at phase={fsm.phase}")
            fsm = tok.advance_fsm(fsm, int(t))
        self.assertEqual(fsm.phase, "DONE")

        dec_v, dec_f, dec_p = tok.decode(seq)
        self.assertEqual(len(dec_f), len(faces))
        self.assertEqual(sorted(dec_p.tolist()), sorted(parts.tolist()))
        tol = 1.0 / (tok.resolution - 1) + 1e-5
        d_mat = np.linalg.norm(dec_v[:, None, :] - verts[None, :, :], axis=-1)
        self.assertLessEqual(float(d_mat.min(axis=1).max()), tol * 2.0)

        # Verify on real held-out Amarillo half-head
        am_p = ROOT / "data/ar_corpus_v2/samples/heldout_amarillo.npz"
        if am_p.exists():
            ad = np.load(am_p, allow_pickle=False)
            hv, hf, hp = ad["half_verts"], ad["half_faces"], ad["half_parts"]
            am_seq, am_st = tok.encode_with_stats(hv, hf, hp, sym_mode="half", quad_bucket="mid")
            self.assertGreater(am_st["ptr_hits"], 100)
            fsm_a = tok.init_fsm_state()
            for t in am_seq[:3]:
                fsm_a = tok.advance_fsm(fsm_a, int(t))
            for t in am_seq[3:]:
                self.assertTrue(bool(tok.valid_token_mask(fsm_a)[int(t)]))
                fsm_a = tok.advance_fsm(fsm_a, int(t))
            dv, df, dp = tok.decode(am_seq)
            self.assertEqual(len(df), am_st["attach_faces"] + am_st["seed_faces"])
            self.assertGreaterEqual(len(df), int(0.98 * len(hf)))
            self.assertEqual(len(dp), len(df))


if __name__ == "__main__":
    unittest.main()
