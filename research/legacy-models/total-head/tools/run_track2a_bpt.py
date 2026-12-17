"""Track 2A Benchmark Runner: BPT (MIT, 500M) zero-shot on TotalHead highpoly benchmark heads."""

from __future__ import annotations

import argparse
import json
import os
import pickle
import sys
import time
import types
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import torch
import trimesh
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bench_retopo_common import (  # noqa: E402
    BENCH_DIR,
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
BPT_DIR = EXT_DIR / "bpt"
WEIGHT_PATH = BENCH_DIR / "weights/bpt/bpt-8-16-500m.pt"
OUT_DIR = BENCH_DIR / "track2a/bpt"


def _load_bpt_checkpoint(ckpt_path: Path) -> Dict[str, torch.Tensor]:
    """Load BPT checkpoint safely without requiring deepspeed to be installed."""

    class _DummyObj:
        def __init__(self, *a, **kw):
            pass

        def __setstate__(self, state):
            pass

    def _dummy_type(name: str):
        return type(name, (_DummyObj,), {"__new__": lambda cls, *a, **kw: _DummyObj(*a, **kw)})

    class _SafeUnpickler(pickle.Unpickler):
        def find_class(self, mod: str, name: str):
            if "deepspeed" in mod:
                return _dummy_type(name)
            return super().find_class(mod, name)

    pm = types.ModuleType("bpt_safe_pickle")
    pm.Unpickler = _SafeUnpickler
    pm.load = pickle.load
    pkg = torch.load(str(ckpt_path), map_location="cpu", weights_only=False, pickle_module=pm)
    return pkg["model"] if isinstance(pkg, dict) and "model" in pkg else pkg


def _sample_bpt_pc(in_obj: Path, axis_mode: str = "th_zup", n_pts: int = 4096, seed: int = 42) -> np.ndarray:
    mesh = trimesh.load(str(in_obj), force="mesh", process=False)
    v = np.asarray(mesh.vertices, dtype=np.float32)
    f = np.asarray(mesh.faces, dtype=np.int32)
    if axis_mode == "zup_rot":
        # TotalHead (+Z up, -Y front) -> rotated (-Y, X, Z) matching Objaverse +Y up -> [2,0,1]
        v = np.stack([-v[:, 1], v[:, 0], v[:, 2]], axis=1).astype(np.float32)
    lo, hi = v.min(axis=0), v.max(axis=0)
    center = 0.5 * (lo + hi)
    scale = float((hi - lo).max())
    v = (v - center) / max(scale, 1e-6) * 2.0 * 0.95
    m = trimesh.Trimesh(vertices=v, faces=f, process=False)
    pts, fidx = m.sample(50000, return_index=True)
    nrms = m.face_normals[fidx]
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(pts), size=n_pts, replace=False)
    return np.concatenate([pts[idx], nrms[idx]], axis=-1).astype(np.float16)


def _from_bpt_frame(pts: np.ndarray, axis_mode: str) -> np.ndarray:
    if axis_mode == "zup_rot":
        return np.stack([pts[:, 1], -pts[:, 0], pts[:, 2]], axis=1).astype(np.float32)
    return pts.astype(np.float32)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--temperature", type=float, default=0.5)
    ap.add_argument("--max-seq-len", type=int, default=9600)
    ap.add_argument("--axis-mode", choices=["th_zup", "zup_rot"], default="th_zup")
    ap.add_argument("--cases", type=str, default="amarillo,rain,raccoon")
    ap.add_argument("--skip-uv", action="store_true")
    args = ap.parse_args()

    inputs = prepare_benchmark_inputs(force=False)
    selected = [c.strip() for c in args.cases.split(",") if c.strip()]

    sys.path.insert(0, str(PYDEPS_DIR))
    sys.path.insert(0, str(BPT_DIR))
    os.chdir(str(BPT_DIR))

    from model.data_utils import to_mesh  # noqa: E402
    from model.model import MeshTransformer  # noqa: E402
    from model.serializaiton import BPT_deserialize  # noqa: E402
    from utils import joint_filter  # noqa: E402

    cfg = yaml.load(open(BPT_DIR / "config/BPT-open-8k-8-16.yaml", "r"), Loader=yaml.FullLoader)
    model = MeshTransformer(
        dim=cfg["dim"],
        attn_depth=cfg["depth"],
        max_seq_len=cfg["max_seq_len"],
        dropout=cfg["dropout"],
        mode=cfg["mode"],
        num_discrete_coors=2 ** int(cfg["quant_bit"]),
        block_size=cfg["block_size"],
        offset_size=cfg["offset_size"],
        conditioned_on_pc=cfg["conditioned_on_pc"],
        use_special_block=cfg["use_special_block"],
        encoder_name=cfg["encoder_name"],
        encoder_freeze=cfg["encoder_freeze"],
    )
    sd = _load_bpt_checkpoint(WEIGHT_PATH)
    missing, unexpected = model.load_state_dict(sd, strict=False)
    print(f"[BPT] Loaded weights: missing={len(missing)}, unexpected={len(unexpected)}")
    if missing:
        print("  missing sample:", missing[:8])
    model = model.eval().to(device="cuda", dtype=torch.bfloat16)

    def _safe_joint_filter(logits: torch.Tensor, k: int = 50, p: float = 0.95) -> torch.Tensor:
        return joint_filter(logits.float(), k=k, p=p)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_json = OUT_DIR / "bpt_summary.json"
    results: Dict[str, Dict] = json.loads(out_json.read_text(encoding="utf-8")) if out_json.exists() else {}

    for cid in selected:
        inp_obj = Path(inputs[cid]["obj"])
        ref_v, ref_f = load_obj_vf(inp_obj)
        pc_np = _sample_bpt_pc(inp_obj, axis_mode=args.axis_mode, n_pts=int(cfg.get("pc_num", 4096)), seed=42)
        pc_t = torch.from_numpy(pc_np).unsqueeze(0).to(device="cuda", dtype=torch.bfloat16)

        torch.cuda.reset_peak_memory_stats()
        t0 = time.perf_counter()
        with torch.no_grad(), torch.amp.autocast("cuda", dtype=torch.bfloat16):
            codes = model.generate(
                batch_size=1,
                temperature=args.temperature,
                pc=pc_t,
                filter_logits_fn=_safe_joint_filter,
                filter_kwargs=dict(k=50, p=0.95),
                max_seq_len=args.max_seq_len,
                return_codes=True,
            )
        dt = time.perf_counter() - t0
        peak_gb = float(torch.cuda.max_memory_allocated() / (1024**3))

        raw_code = codes[0]
        hit_eos = bool((raw_code == model.eos_token_id).any().item() or (raw_code == model.pad_id).any().item())
        code_np = raw_code[(raw_code != model.pad_id) & (raw_code != model.eos_token_id)].cpu().numpy()

        raw_obj = OUT_DIR / f"{cid}_raw.obj"
        quad_obj = OUT_DIR / f"{cid}_quad.obj"

        try:
            verts_bpt = BPT_deserialize(
                code_np,
                block_size=model.block_size,
                offset_size=model.offset_size,
                use_special_block=model.use_special_block,
            )
        except Exception as e:
            print(f"[BPT] deserialize failed for {cid}: {e}")
            verts_bpt = np.zeros((0, 3), dtype=np.float32)

        if len(verts_bpt) >= 3 and len(verts_bpt) % 3 == 0:
            faces_raw = np.arange(1, len(verts_bpt) + 1, dtype=np.int32).reshape(-1, 3)
            b_mesh = to_mesh(verts_bpt, faces_raw, transpose=False, post_process=True)
            v_th = _from_bpt_frame(np.asarray(b_mesh.vertices, dtype=np.float32), args.axis_mode) / 0.95
            ref_lo, ref_hi = ref_v.min(axis=0), ref_v.max(axis=0)
            ref_c = 0.5 * (ref_lo + ref_hi)
            ref_s = float((ref_hi - ref_lo).max()) * 0.5
            v_th = (v_th * ref_s + ref_c[None, :]).astype(np.float32)
            f_th = np.asarray(b_mesh.faces, dtype=np.int32)
            save_obj_vf(raw_obj, v_th, f_th)
            raw_m = compute_mesh_metrics(v_th, faces_to_padded_quads(f_th.tolist()), ref_v, ref_f)

            postprocess_tris_to_quads_blender(raw_obj, quad_obj)
            qv, qf = load_obj_vf(quad_obj)
            save_obj_vf(quad_obj, qv, qf)
            quad_m = compute_mesh_metrics(qv, qf, ref_v, ref_f)

            uv_m = {} if args.skip_uv else run_e2e_uv_v3(quad_obj, OUT_DIR / "uv" / cid, f"bpt_{cid}")
        else:
            raw_m = compute_mesh_metrics(np.zeros((0, 3)), np.zeros((0, 4)), ref_v, ref_f)
            quad_m = dict(raw_m)
            uv_m = {"uv_ok": False}

        rec = {
            "model": "BPT (MIT, 500M)",
            "case_id": cid,
            "axis_mode": args.axis_mode,
            "tok_len": int(len(code_np)),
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
            f"[BPT | {cid}] eos={hit_eos} tok={len(code_np)} time={dt:.1f}s vram={peak_gb:.2f}GB | "
            f"raw_f={raw_m['faces']} nm={raw_m['non_manifold_edges']} ch={raw_m['chamfer_l1']} | "
            f"quad_f={quad_m['faces']} qr={quad_m['quad_ratio']} nm={quad_m['non_manifold_edges']} | "
            f"uv_isl={uv_m.get('uv_islands', '-')}"
        )

    out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("Saved:", out_json)


if __name__ == "__main__":
    main()
