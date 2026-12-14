"""Track 2A Benchmark Runner: DeepMesh (MIT, 0.5B + DPO) zero-shot on TotalHead highpoly benchmark heads."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import types
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
import trimesh

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bench_retopo_common import (  # noqa: E402
    BENCH_DIR,
    INPUTS_DIR,
    compute_mesh_metrics,
    load_obj_vf,
    postprocess_tris_to_quads_blender,
    prepare_benchmark_inputs,
    run_e2e_uv_v3,
    save_obj_vf,
)
from total_head.contracts import fit_canonical_box  # noqa: E402
from total_head.geometry import faces_to_padded_quads  # noqa: E402

EXT_DIR = BENCH_DIR / "external"
PYDEPS_DIR = EXT_DIR / "_pydeps"
DEEPMESH_DIR = EXT_DIR / "DeepMesh"
WEIGHT_PATH = BENCH_DIR / "weights/DeepMesh/pytorch_model.bin"
OUT_DIR = BENCH_DIR / "track2a/deepmesh"


def _install_pure_pytorch_shims() -> None:
    """Inject pure-PyTorch shims for xformers.ops.SwiGLU, dropout_layer_norm/FusedRMSNorm, and rotary_emb."""
    # 1) xformers.ops.SwiGLU shim matching w1, w2, w3 parameter names
    class _ShimSwiGLU(nn.Module):
        def __init__(
            self,
            in_features: int,
            hidden_features: int,
            out_features: int | None = None,
            bias: bool = False,
            _pack_weights: bool = False,
        ) -> None:
            super().__init__()
            out_f = out_features if out_features is not None else in_features
            self.w1 = nn.Linear(in_features, hidden_features, bias=bias)
            self.w2 = nn.Linear(in_features, hidden_features, bias=bias)
            self.w3 = nn.Linear(hidden_features, out_f, bias=bias)

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            return self.w3(F.silu(self.w1(x)) * self.w2(x))

    xf_mod = types.ModuleType("xformers")
    xf_ops = types.ModuleType("xformers.ops")
    xf_ops.SwiGLU = _ShimSwiGLU
    xf_mod.ops = xf_ops
    sys.modules["xformers"] = xf_mod
    sys.modules["xformers.ops"] = xf_ops

    # 2) rotary_emb pure-PyTorch shim matching Tri Dao's apply_rotary(x1, x2, cos, sin, o1, o2, conj)
    rot_mod = types.ModuleType("rotary_emb")

    def _apply_rotary(
        x1: torch.Tensor,
        x2: torch.Tensor,
        cos_s: torch.Tensor,
        sin_s: torch.Tensor,
        o1: torch.Tensor,
        o2: torch.Tensor,
        conj: bool = False,
    ) -> None:
        c = cos_s.unsqueeze(0).to(dtype=x1.dtype, device=x1.device)
        s = sin_s.unsqueeze(0).to(dtype=x1.dtype, device=x1.device)
        if conj:
            s = -s
        new1 = x1 * c - x2 * s
        new2 = x2 * c + x1 * s
        o1.copy_(new1)
        o2.copy_(new2)

    rot_mod.apply_rotary = _apply_rotary
    sys.modules["rotary_emb"] = rot_mod

    # 3) dropout_layer_norm + lit_gpt.rmsnorm pure-PyTorch FusedRMSNorm shim
    dln_mod = types.ModuleType("dropout_layer_norm")
    sys.modules["dropout_layer_norm"] = dln_mod

    rms_mod = types.ModuleType("lit_gpt.rmsnorm")

    class _PureRMSNorm(nn.Module):
        def __init__(self, size: int, dim: int = -1, eps: float = 1e-5) -> None:
            super().__init__()
            self.weight = nn.Parameter(torch.ones(size))
            self.eps = float(eps)
            self.dim = int(dim)

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            xf = x.float()
            rms = xf * torch.rsqrt(xf.pow(2).mean(dim=self.dim, keepdim=True) + self.eps)
            return (rms * self.weight.float()).to(dtype=x.dtype)

    rms_mod.RMSNorm = _PureRMSNorm
    rms_mod.FusedRMSNorm = _PureRMSNorm
    sys.modules["lit_gpt.rmsnorm"] = rms_mod


def _to_deepmesh_frame(pts: np.ndarray) -> np.ndarray:
    """Pass TotalHead (+Z up, -Y front, +X char-left) directly as Z-up frame matching BPT/Michelangelo."""
    return np.asarray(pts, dtype=np.float32)


def _from_deepmesh_frame(pts: np.ndarray) -> np.ndarray:
    """Inverse of _to_deepmesh_frame (undo [-0.95, 0.95] normalization factor)."""
    return (np.asarray(pts, dtype=np.float32) / 0.95).astype(np.float32)


def _sample_deepmesh_pc(in_obj: Path, n_pts: int = 16384, seed: int = 42) -> np.ndarray:
    mesh = trimesh.load(str(in_obj), force="mesh", process=False)
    v = np.asarray(mesh.vertices, dtype=np.float32)
    f = np.asarray(mesh.faces, dtype=np.int32)
    v_dm = _to_deepmesh_frame(v)
    lo, hi = v_dm.min(axis=0), v_dm.max(axis=0)
    center = 0.5 * (lo + hi)
    scale = float((hi - lo).max())
    v_dm = (v_dm - center) / max(scale, 1e-6) * 2.0 * 0.95
    m_dm = trimesh.Trimesh(vertices=v_dm, faces=f, process=False)
    pts, fidx = m_dm.sample(50000, return_index=True)
    nrms = m_dm.face_normals[fidx]
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(pts), size=n_pts, replace=False)
    return np.concatenate([pts[idx], nrms[idx]], axis=-1).astype(np.float16)


@torch.no_grad()
def _generate_single(gpt: torch.nn.Module, pc_dm: np.ndarray, max_steps: int, temperature: float) -> Tuple[np.ndarray, bool, int]:
    gpt.eval()
    gpt.reset_cache()
    if hasattr(gpt.transformer, "h"):
        def _clear_hg(hg):
            hg.pre_kv_caches = []
            if hg.hourglass is not None:
                hg.post_kv_caches = []
                _clear_hg(hg.hourglass)
        _clear_hg(gpt.transformer.h)

    def _patch_fast_kvcache(hg) -> None:
        # Pre-allocate KV cache directly in bf16 and replace per-step .to()+index_select with zero-copy slicing when possible
        orig_build = hg.build_kv_caches

        def _bf16_build(idx, max_seq_length, rope_cache_length, n_layer):
            caches = orig_build(idx, max_seq_length, rope_cache_length, n_layer)
            return [(ck.to(dtype=torch.bfloat16), cv.to(dtype=torch.bfloat16)) for ck, cv in caches]

        hg.build_kv_caches = _bf16_build
        if hg.hourglass is not None:
            _patch_fast_kvcache(hg.hourglass)

    if hasattr(gpt.transformer, "h"):
        _patch_fast_kvcache(gpt.transformer.h)

    device = torch.device("cuda")
    cond_pc = torch.from_numpy(pc_dm).unsqueeze(0).to(device=device, dtype=torch.bfloat16)
    prompt = torch.tensor([[4736]], dtype=torch.long, device=device)
    pc_arg = cond_pc
    window_size = 9000
    hit_eos = False

    def _add_gumbel(logits: torch.Tensor, temp: float) -> torch.Tensor:
        if temp <= 1e-5:
            return logits.to(torch.float64)
        l64 = logits.to(torch.float64)
        noise = torch.rand_like(l64, dtype=torch.float64).clamp(min=1e-12)
        g = (-torch.log(noise)) ** temp
        return l64.exp() / g

    t_gen0 = time.perf_counter()
    for cur_pos in range(1, max_steps):
        if cur_pos >= 9001 and (cur_pos - 9001) % 4500 == 0:
            start = 4500 + ((cur_pos - 9001) // 4500) * 4500
        else:
            start = cur_pos - 1
        input_pos = torch.arange(cur_pos, dtype=torch.long, device=device)
        prompt_input = prompt[:, start:cur_pos]
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            logits = gpt(prompt_input, pc=pc_arg, start=start, window_size=window_size, input_pos=input_pos)[:, -1]
        pc_arg = None
        scores = _add_gumbel(logits, temperature)
        next_tok = torch.argmax(scores, dim=-1, keepdim=True)
        prompt = torch.cat([prompt, next_tok], dim=-1)
        if cur_pos % 1000 == 0:
            el = time.perf_counter() - t_gen0
            print(f"    step {cur_pos}/{max_steps} ({cur_pos/max(el,1e-3):.1f} tok/s)", flush=True)
        if int(next_tok.item()) == 4737:
            hit_eos = True
            break

    code = prompt[0, 1:].cpu().numpy().astype(np.int64)
    if hit_eos and len(code) > 0:
        code = code[:-1]
    return code, hit_eos, int(len(code))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=18000)
    ap.add_argument("--temperature", type=float, default=0.5)
    ap.add_argument("--cases", type=str, default="amarillo,rain,raccoon")
    ap.add_argument("--skip-uv", action="store_true")
    args = ap.parse_args()

    inputs = prepare_benchmark_inputs(force=False)
    selected = [c.strip() for c in args.cases.split(",") if c.strip()]

    # Inject paths & shims before importing DeepMesh modules
    sys.path.insert(0, str(PYDEPS_DIR))
    sys.path.insert(0, str(DEEPMESH_DIR))
    os.chdir(str(DEEPMESH_DIR))
    _install_pure_pytorch_shims()

    from lit_gpt.config import Config  # noqa: E402
    from lit_gpt.model_cache import GPTCache  # noqa: E402
    from sft.datasets.data_utils import to_mesh  # noqa: E402
    from sft.datasets.serializaiton import deserialize  # noqa: E402

    cfg = Config.from_name("Diff_LLaMA_551M")
    cfg.padded_vocab_size = (2 * 4**3) + (8**3) + (16**3) + 1 + 1  # 4738
    cfg.block_size = 270000
    model = GPTCache(cfg)
    sd = torch.load(str(WEIGHT_PATH), map_location="cpu", weights_only=False)
    missing, unexpected = model.load_state_dict(sd, strict=False)
    print(f"[DeepMesh] Loaded weights: missing={len(missing)}, unexpected={len(unexpected)}")
    if missing:
        print("  missing sample:", missing[:8])
    model = model.to(device="cuda", dtype=torch.bfloat16).eval()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_json = OUT_DIR / "deepmesh_summary.json"
    results: Dict[str, Dict] = json.loads(out_json.read_text(encoding="utf-8")) if out_json.exists() else {}

    for cid in selected:
        inp_obj = Path(inputs[cid]["obj"])
        ref_v, ref_f = load_obj_vf(inp_obj)
        pc_dm = _sample_deepmesh_pc(inp_obj, n_pts=16384, seed=42)

        torch.cuda.reset_peak_memory_stats()
        t0 = time.perf_counter()
        code, hit_eos, tok_len = _generate_single(model, pc_dm, max_steps=args.steps, temperature=args.temperature)
        dt = time.perf_counter() - t0
        peak_gb = float(torch.cuda.max_memory_allocated() / (1024**3))

        # Keep only tokens within valid vocabulary before deserializing
        valid_mask = (code >= 0) & (code < 4737)
        if not np.all(valid_mask):
            bad_pos = int(np.argmax(~valid_mask))
            code = code[:bad_pos]

        raw_obj = OUT_DIR / f"{cid}_raw.obj"
        quad_obj = OUT_DIR / f"{cid}_quad.obj"

        try:
            verts_dm = deserialize(code) if len(code) > 0 else np.zeros((0, 3), dtype=np.float32)
        except Exception as e:
            print(f"[DeepMesh] deserialize failed for {cid}: {e}")
            verts_dm = np.zeros((0, 3), dtype=np.float32)

        if len(verts_dm) >= 3 and len(verts_dm) % 3 == 0:
            faces_raw = np.arange(1, len(verts_dm) + 1, dtype=np.int32).reshape(-1, 3)
            dm_mesh = to_mesh(verts_dm, faces_raw, transpose=False, post_process=True)
            v_th = _from_deepmesh_frame(np.asarray(dm_mesh.vertices, dtype=np.float32))
            f_th = np.asarray(dm_mesh.faces, dtype=np.int32)
            # Re-center & rescale using input hp box dimensions rather than fit_canonical_box on partial meshes
            ref_lo, ref_hi = ref_v.min(axis=0), ref_v.max(axis=0)
            ref_c = 0.5 * (ref_lo + ref_hi)
            ref_s = float((ref_hi - ref_lo).max()) * 0.5
            v_th = v_th * ref_s + ref_c[None, :]
            save_obj_vf(raw_obj, v_th, f_th)
            raw_m = compute_mesh_metrics(v_th, faces_to_padded_quads(f_th.tolist()), ref_v, ref_f)

            postprocess_tris_to_quads_blender(raw_obj, quad_obj)
            qv, qf = load_obj_vf(quad_obj)
            save_obj_vf(quad_obj, qv, qf)
            quad_m = compute_mesh_metrics(qv, qf, ref_v, ref_f)

            uv_m = {} if args.skip_uv else run_e2e_uv_v3(quad_obj, OUT_DIR / "uv" / cid, f"deepmesh_{cid}")
        else:
            raw_m = compute_mesh_metrics(np.zeros((0, 3)), np.zeros((0, 4)), ref_v, ref_f)
            quad_m = dict(raw_m)
            uv_m = {"uv_ok": False}

        rec = {
            "model": "DeepMesh (MIT, 0.5B + DPO)",
            "case_id": cid,
            "tok_len": tok_len,
            "eos": bool(hit_eos),
            "runtime_s": round(dt, 2),
            "peak_vram_gb": round(peak_gb, 2),
            "raw_obj": str(raw_obj),
            "quad_obj": str(quad_obj),
            "raw": raw_m,
            "quad": quad_m,
            "uv": uv_m,
        }
        results[cid] = rec
        print(
            f"[DeepMesh | {cid}] eos={hit_eos} tok={tok_len} time={dt:.1f}s vram={peak_gb:.2f}GB | "
            f"raw_f={raw_m['faces']} nm={raw_m['non_manifold_edges']} ch={raw_m['chamfer_l1']} | "
            f"quad_f={quad_m['faces']} qr={quad_m['quad_ratio']} nm={quad_m['non_manifold_edges']} | "
            f"uv_isl={uv_m.get('uv_islands', '-')}"
        )

    out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("Saved:", out_json)


if __name__ == "__main__":
    main()
