"""Point-Cloud / Highpoly Mesh -> Native Quad Head Inference for TotalHead-AR."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from total_head.ar.model import TotalHeadARNet  # noqa: E402
from total_head.ar.symmetry import mirror_half_to_full  # noqa: E402
from total_head.ar.tokenizer import QuadStripTokenizer  # noqa: E402
from total_head.contracts import fit_canonical_box  # noqa: E402
from total_head.geometry import faces_to_padded_quads, load_obj_mesh  # noqa: E402


def load_input_point_cloud(input_path: Path, n_pts: int = 4096, seed: int = 2026) -> np.ndarray:
    """Load (n_pts, 6) [xyz, normal] canonical point cloud from .npz or .obj/.ply/.glb highpoly."""
    rng = np.random.default_rng(seed)
    suf = input_path.suffix.lower()
    if suf == ".npz":
        d = dict(np.load(input_path, allow_pickle=False))
        for key in ("hp_pts_nrms", "pts_nrms"):
            if key in d:
                arr = d[key].astype(np.float32)
                sel = rng.choice(len(arr), size=n_pts, replace=(len(arr) < n_pts))
                return arr[sel]
        raise KeyError(f"Expected hp_pts_nrms or pts_nrms in {input_path}")

    if suf == ".obj":
        v_raw, raw_f, _, _ = load_obj_mesh(input_path)
        faces = faces_to_padded_quads(raw_f)
    else:
        import open3d as o3d

        mesh = o3d.io.read_triangle_mesh(str(input_path))
        v_raw = np.asarray(mesh.vertices, dtype=np.float32)
        tris = np.asarray(mesh.triangles, dtype=np.int32)
        faces = np.full((len(tris), 4), -1, dtype=np.int32)
        faces[:, :3] = tris

    box = fit_canonical_box(v_raw, margin=1.05)
    v = box.to_canonical(v_raw)
    tris = []
    for f in faces:
        if f[3] < 0:
            tris.append([int(f[0]), int(f[1]), int(f[2])])
        else:
            tris.append([int(f[0]), int(f[1]), int(f[2])])
            tris.append([int(f[0]), int(f[2]), int(f[3])])
    tarr = np.asarray(tris, dtype=np.int32)
    v0, v1, v2 = v[tarr[:, 0]], v[tarr[:, 1]], v[tarr[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    norms = np.linalg.norm(fn, axis=1, keepdims=True)
    probs = (0.5 * norms[:, 0]) / max(float((0.5 * norms[:, 0]).sum()), 1e-10)
    idx = rng.choice(len(tarr), size=n_pts, replace=True, p=probs)
    r1 = np.sqrt(rng.random((n_pts, 1), dtype=np.float32))
    r2 = rng.random((n_pts, 1), dtype=np.float32)
    pts = (1.0 - r1) * v0[idx] + (r1 * (1.0 - r2)) * v1[idx] + (r1 * r2) * v2[idx]
    unit_n = fn[idx] / np.maximum(norms[idx], 1e-8)
    return np.concatenate([pts, unit_n], axis=1).astype(np.float32)


def polish_surface_projection(
    verts: np.ndarray,
    faces: np.ndarray,
    face_parts: np.ndarray,
    target_pts: np.ndarray,
    max_snap: float = 0.012,
) -> np.ndarray:
    """Gently snap skin vertices (<= max_snap) toward target_pts to soften 1/128 grid quantization."""
    if len(verts) == 0 or max_snap <= 0.0 or len(target_pts) == 0:
        return verts
    out = verts.copy()
    skin_verts = set()
    for f, fp in zip(faces, face_parts):
        if int(fp) == 0:
            skin_verts.update(int(x) for x in f if x >= 0)
    if not skin_verts:
        return out
    idx = sorted(skin_verts)
    sv = torch.from_numpy(out[idx]).float()
    tp = torch.from_numpy(target_pts[:, :3]).float()
    d2 = torch.cdist(sv, tp)
    nn = tp[d2.argmin(dim=1)]
    delta = nn - sv
    dist = delta.norm(dim=-1, keepdim=True).clamp_min(1e-8)
    clamped = delta * torch.clamp(dist, max=max_snap) / dist
    out[idx] = (sv + clamped).numpy().astype(np.float32)
    return out


def run_ar_inference(
    ckpt_path: Path,
    input_path: Path,
    out_npz: Path,
    temperature: float = 0.30,
    top_p: float = 0.90,
    top_k: int = 50,
    max_snap: float = 0.010,
    sym_mode: str = "half",
    target_quads: Optional[int] = None,
    quad_bucket: Optional[str] = None,
) -> Dict:
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    cfg = dict(ck["config"])
    if "use_quad_cond" not in cfg:
        cfg["use_quad_cond"] = any(k.startswith("quad_cond_") for k in ck["model"].keys())
    tok_meta = ck.get("tokenizer", {"resolution": 128, "block_size": 8, "offset_size": 16, "half_mode": True})

    tok = QuadStripTokenizer(
        resolution=int(tok_meta["resolution"]),
        block_size=int(tok_meta["block_size"]),
        offset_size=int(tok_meta["offset_size"]),
        half_mode=bool(tok_meta.get("half_mode", True)),
    )
    net = TotalHeadARNet(**cfg).to(dev).eval()
    net.load_state_dict(ck["model"])

    pc = load_input_point_cloud(input_path, n_pts=4096)
    pc_t = torch.from_numpy(pc[None]).to(dev)

    t0 = time.perf_counter()
    with torch.amp.autocast("cuda", dtype=torch.bfloat16) if dev.type == "cuda" else torch.no_grad():
        seq = net.generate(
            pc_t,
            tok,
            max_new_tokens=int(cfg["max_seq_len"]) - 3,
            temperature=temperature,
            top_p=top_p,
            top_k=top_k,
            sym_mode=sym_mode,
            target_quads=target_quads,
            quad_bucket=quad_bucket,
        )
    gen_s = time.perf_counter() - t0
    eos_hit = len(seq) > 0 and seq[-1] == tok.EOS_TOKEN

    actual_sym = tok.detect_sym_mode(seq)
    hv, hf, hp = tok.decode(seq)
    if actual_sym == "half":
        fv, ff, fp = mirror_half_to_full(hv, hf, hp, seam_tol=0.004)
    else:
        fv, ff, fp = hv, hf, hp

    fv = polish_surface_projection(fv, ff, fp, pc, max_snap=max_snap)
    expr_zeros = np.zeros((10, len(fv), 3), dtype=np.float32)

    out_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_npz,
        archetype=np.asarray("totalhead_ar"),
        sym_mode=np.asarray(actual_sym),
        target_quads=np.asarray(int(target_quads) if target_quads is not None else 0, dtype=np.int32),
        vertices=fv.astype(np.float32),
        faces=ff.astype(np.int32),
        face_parts=fp.astype(np.uint8),
        expr_deltas=expr_zeros,
        tokens=np.asarray(seq, dtype=np.int32),
        half_verts=hv.astype(np.float32),
        half_faces=hf.astype(np.int32),
        half_parts=hp.astype(np.uint8),
    )
    return {
        "out_npz": str(out_npz),
        "sym_mode": actual_sym,
        "target_quads": int(target_quads) if target_quads is not None else None,
        "seq_len": len(seq),
        "eos_terminated": eos_hit,
        "gen_time_s": round(gen_s, 3),
        "full_verts": int(len(fv)),
        "full_faces": int(len(ff)),
        "full_quads": int((ff[:, 3] >= 0).sum()) if len(ff) else 0,
        "full_tris": int((ff[:, 3] < 0).sum()) if len(ff) else 0,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ckpt", type=Path)
    ap.add_argument("input_mesh", type=Path)
    ap.add_argument("out_npz", type=Path)
    ap.add_argument("--temp", type=float, default=0.30)
    ap.add_argument("--top-p", type=float, default=0.90)
    ap.add_argument("--top-k", type=int, default=50)
    ap.add_argument("--snap", type=float, default=0.010)
    ap.add_argument("--sym", choices=("half", "full"), default="half")
    ap.add_argument("--target-quads", type=int, default=None)
    ap.add_argument("--quad-bucket", choices=("auto", "low", "mid", "high"), default=None)
    a = ap.parse_args()
    info = run_ar_inference(
        a.ckpt,
        a.input_mesh,
        a.out_npz,
        temperature=a.temp,
        top_p=a.top_p,
        top_k=a.top_k,
        max_snap=a.snap,
        sym_mode=a.sym,
        target_quads=a.target_quads,
        quad_bucket=a.quad_bucket,
    )
    print(info)


if __name__ == "__main__":
    main()
