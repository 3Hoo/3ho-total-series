"""TotalHeadARNet: Point-Cloud-Conditioned Native Quad Autoregressive Transformer with KV-Cache & FSM decoding."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from torch.utils.checkpoint import checkpoint

from .pc_encoder import RMSNorm, SwiGLU, VecSetPointEncoder
from .tokenizer import QuadStripTokenizer


def precompute_rope_freqs(head_dim: int, max_seq_len: int, theta: float = 10000.0) -> Tuple[torch.Tensor, torch.Tensor]:
    freqs = 1.0 / (theta ** (torch.arange(0, head_dim, 2, dtype=torch.float32) / head_dim))
    t = torch.arange(max_seq_len, dtype=torch.float32)
    angles = torch.outer(t, freqs)  # (T, head_dim // 2)
    return angles.cos(), angles.sin()


def apply_rope(x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor, offset: int = 0) -> torch.Tensor:
    """Apply 1D RoPE to x of shape (B, H, L, head_dim)."""
    L = x.shape[2]
    c = cos[offset : offset + L].to(dtype=x.dtype, device=x.device)[None, None, :, :]
    s = sin[offset : offset + L].to(dtype=x.dtype, device=x.device)[None, None, :, :]
    x0 = x[..., 0::2]
    x1 = x[..., 1::2]
    out0 = x0 * c - x1 * s
    out1 = x0 * s + x1 * c
    return torch.stack([out0, out1], dim=-1).flatten(-2)


class ARDecoderBlock(nn.Module):
    def __init__(self, d_model: int, num_heads: int, ffn_dim: int, dropout: float = 0.0) -> None:
        super().__init__()
        self.num_heads = num_heads
        self.head_dim = d_model // num_heads
        self.dropout = dropout

        # 1. Causal self-attention
        self.sa_norm = RMSNorm(d_model)
        self.sa_qkv = nn.Linear(d_model, d_model * 3, bias=False)
        self.sa_o = nn.Linear(d_model, d_model, bias=False)

        # 2. Cross-attention to point cloud VecSet tokens
        self.ca_q_norm = RMSNorm(d_model)
        self.ca_kv_norm = RMSNorm(d_model)
        self.ca_q = nn.Linear(d_model, d_model, bias=False)
        self.ca_kv = nn.Linear(d_model, d_model * 2, bias=False)
        self.ca_o = nn.Linear(d_model, d_model, bias=False)

        # 3. SwiGLU FFN
        self.ffn_norm = RMSNorm(d_model)
        self.ffn = SwiGLU(d_model, ffn_dim)

    def precompute_cross_kv(self, pc_tokens: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        B, M, D = pc_tokens.shape
        kv = self.ca_kv(self.ca_kv_norm(pc_tokens)).view(B, M, 2, self.num_heads, self.head_dim)
        k_c = kv[:, :, 0].transpose(1, 2).contiguous()
        v_c = kv[:, :, 1].transpose(1, 2).contiguous()
        return k_c, v_c

    def forward(
        self,
        x: torch.Tensor,
        pc_tokens: torch.Tensor,
        rope_cos: torch.Tensor,
        rope_sin: torch.Tensor,
        pos_offset: int = 0,
        sa_kv_cache: Optional[Tuple[torch.Tensor, torch.Tensor]] = None,
        cross_kv_cache: Optional[Tuple[torch.Tensor, torch.Tensor]] = None,
    ) -> Tuple[torch.Tensor, Tuple[torch.Tensor, torch.Tensor]]:
        B, L, D = x.shape

        # Causal self-attention
        h_sa = self.sa_norm(x)
        qkv = self.sa_qkv(h_sa).view(B, L, 3, self.num_heads, self.head_dim)
        q = apply_rope(qkv[:, :, 0].transpose(1, 2), rope_cos, rope_sin, offset=pos_offset)
        k = apply_rope(qkv[:, :, 1].transpose(1, 2), rope_cos, rope_sin, offset=pos_offset)
        v = qkv[:, :, 2].transpose(1, 2)

        if sa_kv_cache is not None:
            k_past, v_past = sa_kv_cache
            k = torch.cat([k_past, k], dim=2)
            v = torch.cat([v_past, v], dim=2)
        new_sa_cache = (k, v)

        # Full training / prefill uses causal mask when L == k_len and no past cache
        is_causal = sa_kv_cache is None and L > 1
        dp = self.dropout if self.training else 0.0
        sa_out = F.scaled_dot_product_attention(q, k, v, dropout_p=dp, is_causal=is_causal)
        x = x + self.sa_o(sa_out.transpose(1, 2).contiguous().view(B, L, D))

        # Cross-attention to VecSet point cloud latents
        q_c = self.ca_q(self.ca_q_norm(x)).view(B, L, self.num_heads, self.head_dim).transpose(1, 2)
        if cross_kv_cache is not None:
            k_c, v_c = cross_kv_cache
        else:
            k_c, v_c = self.precompute_cross_kv(pc_tokens)
        ca_out = F.scaled_dot_product_attention(q_c, k_c, v_c, dropout_p=dp, is_causal=False)
        x = x + self.ca_o(ca_out.transpose(1, 2).contiguous().view(B, L, D))

        # SwiGLU FFN
        x = x + self.ffn(self.ffn_norm(x))
        return x, new_sa_cache


class TotalHeadARNet(nn.Module):
    """Point-cloud-conditioned decoder-only Transformer generating compressed quad-strip tokens."""

    def __init__(
        self,
        vocab_size: int = 4626,
        d_model: int = 512,
        n_layers: int = 12,
        n_heads: int = 8,
        ffn_dim: int = 1365,
        max_seq_len: int = 8192,
        pc_latents: int = 256,
        pc_self_layers: int = 4,
        dropout: float = 0.05,
        use_checkpoint: bool = False,
        use_quad_cond: bool = True,
    ) -> None:
        super().__init__()
        self.vocab_size = vocab_size
        self.d_model = d_model
        self.n_layers = n_layers
        self.n_heads = n_heads
        self.ffn_dim = ffn_dim
        self.max_seq_len = max_seq_len
        self.pc_latents = pc_latents
        self.pc_self_layers = pc_self_layers
        self.use_checkpoint = use_checkpoint
        self.use_quad_cond = use_quad_cond

        self.pc_encoder = VecSetPointEncoder(
            d_model=d_model,
            num_latents=pc_latents,
            num_heads=n_heads,
            self_layers=pc_self_layers,
        )
        if use_quad_cond:
            self.quad_cond_base = nn.Parameter(torch.zeros(1, 1, d_model))
            self.quad_cond_mlp = nn.Sequential(
                nn.Linear(2, d_model),
                nn.SiLU(),
                nn.Linear(d_model, d_model),
            )
            nn.init.zeros_(self.quad_cond_mlp[-1].weight)
            nn.init.zeros_(self.quad_cond_mlp[-1].bias)
        self.tok_emb = nn.Embedding(vocab_size, d_model)
        nn.init.normal_(self.tok_emb.weight, std=0.02)

        self.blocks = nn.ModuleList(
            [ARDecoderBlock(d_model=d_model, num_heads=n_heads, ffn_dim=ffn_dim, dropout=dropout) for _ in range(n_layers)]
        )
        self.out_norm = RMSNorm(d_model)
        self.lm_head = nn.Linear(d_model, vocab_size, bias=False)
        nn.init.normal_(self.lm_head.weight, std=0.02)

        cos, sin = precompute_rope_freqs(d_model // n_heads, max_seq_len + 64)
        self.register_buffer("rope_cos", cos, persistent=False)
        self.register_buffer("rope_sin", sin, persistent=False)

    def config_dict(self) -> Dict:
        return {
            "vocab_size": self.vocab_size,
            "d_model": self.d_model,
            "n_layers": self.n_layers,
            "n_heads": self.n_heads,
            "ffn_dim": self.ffn_dim,
            "max_seq_len": self.max_seq_len,
            "pc_latents": self.pc_latents,
            "pc_self_layers": self.pc_self_layers,
            "use_quad_cond": self.use_quad_cond,
        }

    def encode_condition(
        self,
        pts_nrms: torch.Tensor,
        target_quads: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        pc_tokens = self.pc_encoder(pts_nrms)
        if self.use_quad_cond:
            B = pts_nrms.shape[0]
            if target_quads is None:
                q_feat = torch.zeros((B, 2), device=pts_nrms.device, dtype=torch.float32)
            else:
                tq = target_quads.to(device=pts_nrms.device, dtype=torch.float32).reshape(B)
                has_t = (tq > 0).float()
                log_q = torch.where(tq > 0, torch.log1p(tq.clamp_min(0.0)) / 10.0, torch.zeros_like(tq))
                q_feat = torch.stack([log_q, has_t], dim=-1)
            cond_tok = self.quad_cond_base.to(dtype=pc_tokens.dtype) + self.quad_cond_mlp(
                q_feat.to(dtype=pc_tokens.dtype)
            ).unsqueeze(1)
            pc_tokens = torch.cat([cond_tok, pc_tokens], dim=1)
        return pc_tokens

    def forward(
        self,
        pts_nrms: torch.Tensor,
        input_ids: torch.Tensor,
        target_ids: Optional[torch.Tensor] = None,
        target_quads: Optional[torch.Tensor] = None,
        pad_id: int = 0,
        label_smoothing: float = 0.02,
    ) -> Dict[str, torch.Tensor]:
        pc_tokens = self.encode_condition(pts_nrms, target_quads=target_quads)
        x = self.tok_emb(input_ids)
        for blk in self.blocks:
            if self.use_checkpoint and self.training and torch.is_grad_enabled():
                x, _ = checkpoint(
                    blk,
                    x,
                    pc_tokens,
                    self.rope_cos,
                    self.rope_sin,
                    0,
                    None,
                    None,
                    use_reentrant=False,
                )
            else:
                x, _ = blk(x, pc_tokens, self.rope_cos, self.rope_sin, pos_offset=0)
        logits = self.lm_head(self.out_norm(x))
        out: Dict[str, torch.Tensor] = {"logits": logits}
        if target_ids is not None:
            loss = F.cross_entropy(
                logits.float().reshape(-1, self.vocab_size),
                target_ids.reshape(-1),
                ignore_index=pad_id,
                label_smoothing=label_smoothing,
            )
            out["loss"] = loss
        return out

    @torch.inference_mode()
    def generate(
        self,
        pts_nrms: torch.Tensor,
        tokenizer: QuadStripTokenizer,
        max_new_tokens: int = 8192,
        temperature: float = 0.35,
        top_p: float = 0.9,
        top_k: int = 50,
        sym_mode: str = "half",
        target_quads: Optional[int] = None,
        quad_bucket: Optional[str] = None,
    ) -> List[int]:
        """Autoregressively generate a quad-head token sequence (B=1) with 3-token prefix KV-cache & FSM mask."""
        if pts_nrms.shape[0] != 1:
            raise ValueError("generate() expects batch size 1")
        dev = pts_nrms.device
        bucket = quad_bucket if quad_bucket is not None else tokenizer.quad_count_to_bucket(target_quads)
        tq_tensor = (
            torch.tensor([float(target_quads)], dtype=torch.float32, device=dev)
            if (target_quads is not None and int(target_quads) > 0)
            else None
        )
        pc_tokens = self.encode_condition(pts_nrms, target_quads=tq_tensor)
        cross_kv = [blk.precompute_cross_kv(pc_tokens) for blk in self.blocks]
        sa_caches: List[Optional[Tuple[torch.Tensor, torch.Tensor]]] = [None] * len(self.blocks)

        fsm = tokenizer.init_fsm_state()
        seq: List[int] = tokenizer.build_prompt_tokens(sym_mode=sym_mode, quad_bucket=bucket)
        for pid in seq:
            fsm = tokenizer.advance_fsm(fsm, pid)
        cur_tok = torch.tensor([seq], dtype=torch.long, device=dev)
        pos_offset = 0

        limit = min(max_new_tokens, self.max_seq_len - len(seq))
        for _ in range(limit):
            x = self.tok_emb(cur_tok)
            for li, blk in enumerate(self.blocks):
                x, sa_caches[li] = blk(
                    x,
                    pc_tokens,
                    self.rope_cos,
                    self.rope_sin,
                    pos_offset=pos_offset,
                    sa_kv_cache=sa_caches[li],
                    cross_kv_cache=cross_kv[li],
                )
            pos_offset += cur_tok.shape[1]
            logits = self.lm_head(self.out_norm(x[:, -1, :])).float()[0]  # (vocab_size,)

            valid_mask = torch.as_tensor(tokenizer.valid_token_mask(fsm), dtype=torch.bool, device=dev)
            logits = logits.masked_fill(~valid_mask, -1e9)

            if temperature <= 0.0:
                next_id = int(logits.argmax(dim=-1).item())
            else:
                scaled = logits / float(temperature)
                if top_k > 0:
                    k_eff = min(int(top_k), int(valid_mask.sum().item()))
                    if k_eff > 0:
                        kth = torch.topk(scaled, k_eff).values[-1]
                        scaled = scaled.masked_fill(scaled < kth, -1e9)
                probs = F.softmax(scaled, dim=-1)
                if 0.0 < top_p < 1.0:
                    sorted_p, sorted_idx = torch.sort(probs, descending=True)
                    cum_p = torch.cumsum(sorted_p, dim=-1)
                    drop = (cum_p - sorted_p) > top_p
                    sorted_p = sorted_p.masked_fill(drop, 0.0)
                    sorted_p = sorted_p / sorted_p.sum().clamp_min(1e-8)
                    picked = int(torch.multinomial(sorted_p, 1).item())
                    next_id = int(sorted_idx[picked].item())
                else:
                    next_id = int(torch.multinomial(probs, 1).item())

            seq.append(next_id)
            fsm = tokenizer.advance_fsm(fsm, next_id)
            if next_id == tokenizer.EOS_TOKEN:
                break
            cur_tok = torch.tensor([[next_id]], dtype=torch.long, device=dev)

        return seq
