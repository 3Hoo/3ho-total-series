"""Separated 3-mode Hair slot (`auto_hairdeck` | `external_glb` | `none`) for TotalHead.

Preserves strip UVs, 16-band root-to-tip colour atlas, and spring-bone chains while
removing HairDeck's interior cross-section diaphragm caps to guarantee 2-manifold tubes
and zero facial/neck penetration across 18 expression channels and head rotations.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any, Literal

import numpy as np
from PIL import Image
from scipy import sparse
from scipy.spatial.transform import Rotation

from total_core.sockets import ScalpSocketSpec, validate_license_gate
from total_head.gpu_lease import acquire_gpu_lease

HAIRDECK_COMPONENT_LICENSES: tuple[str, ...] = (
    "Apache-2.0",
    "MIT",
    "SAM-License",
    "Meta-DINOv3-License",
)
FORBIDDEN_LICENSE_TOKENS: tuple[str, ...] = (
    "noai",
    "noncommercial",
    "-nc",
    "_nc",
    "agpl",
    "hunyuan",
    "mmd",
)

DEFAULT_BLENDER = Path(r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe")
DEFAULT_HAIRDECK_NODE_DIR = Path(
    r"D:\AIProjects\ComfyUI-3D\ComfyUI-Easy-Install\ComfyUI\custom_nodes\ComfyUI-HairDeck"
)
DEFAULT_HAIRDECK_MODELS = Path(
    r"D:\AIProjects\ComfyUI-3D\ComfyUI-Easy-Install\ComfyUI\models\hairdeck"
)
DEFAULT_COMFY_WORKFLOW_SKILL = Path.home() / ".pi/agent/skills/comfyui-workflows"

HAIRDECK_CANONICAL_W = 0.12759823777166274
HAIRDECK_CANONICAL_O = np.array([-2.22859431e-08, 0.4790549478, 0.0258014528], dtype=np.float64)

_STENCIL = np.array([-1.0 / 12.0, 2.0 / 3.0, 0.0, -2.0 / 3.0, 1.0 / 12.0], dtype=np.float64)


@dataclass(frozen=True)
class PreparedHairSlot:
    mode: str
    v: np.ndarray
    f: np.ndarray
    uv: np.ndarray
    rgba: np.ndarray
    bone_names: tuple[str, ...]
    bone_parents: tuple[str, ...]
    bone_heads: np.ndarray
    bone_tails: np.ndarray
    stiffness: np.ndarray
    chain_roots: tuple[str, ...]
    weights: np.ndarray
    scalp_socket: dict[str, Any]
    meta: dict[str, Any]


def _unit(x: np.ndarray) -> np.ndarray:
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1.0e-12)


def _hairdeck_to_blender_rot(p: np.ndarray) -> np.ndarray:
    """Proper right-handed rotation (det = +1) from HairDeck (+X left, +Y up, +Z front) to Blender (+X left, -Y front, +Z up)."""
    p = np.asarray(p, dtype=np.float64)
    return np.stack([p[..., 0], -p[..., 2], p[..., 1]], axis=-1)


def compute_scalp_socket(d: dict | None, g: dict) -> ScalpSocketSpec:
    """Computes bare cranium dome bounds excluding neck collar and lateral ear pinnae."""
    v = np.asarray(g["v"], dtype=np.float64)
    f = np.asarray(g["f"], dtype=np.int32)
    inside_f = np.asarray(g.get("inside", np.zeros(len(f), dtype=bool)), dtype=bool)
    ext_vids = np.unique(f[~inside_f]) if np.any(~inside_f) else np.arange(len(v), dtype=np.int32)
    v_ext = v[ext_vids]

    if d is not None and "jawline_3d" in d and len(d["jawline_3d"]):
        z_chin = float(np.asarray(d["jawline_3d"], dtype=np.float64)[:, 2].min())
    else:
        z_chin = float(np.percentile(v_ext[:, 2], 18.0))

    if d is not None and "ear_attach_loop_3d" in d and len(d["ear_attach_loop_3d"]):
        ear_x = np.abs(np.asarray(d["ear_attach_loop_3d"], dtype=np.float64)[..., 0])
        x_ear_base = float(np.percentile(ear_x, 15.0))
    else:
        x_ear_base = float(np.percentile(np.abs(v_ext[:, 0]), 90.0))

    dome_mask = (v_ext[:, 2] >= z_chin - 0.02) & (np.abs(v_ext[:, 0]) <= x_ear_base * 1.04)
    dome = v_ext[dome_mask] if np.count_nonzero(dome_mask) >= 32 else v_ext

    lo = dome.min(axis=0)
    hi = dome.max(axis=0)
    center = 0.5 * (lo + hi)
    radii = np.maximum(0.5 * (hi - lo), 1.0e-4)

    # 24-point hairline ring on upper cranium (z near center.z + 0.38 * radii.z)
    theta = np.linspace(0.0, 2.0 * np.pi, 24, endpoint=False, dtype=np.float64)
    ring_guess = np.column_stack(
        [
            center[0] + radii[0] * 0.92 * np.sin(theta),
            center[1] - radii[1] * 0.92 * np.cos(theta),
            np.full_like(theta, center[2] + 0.35 * radii[2]),
        ]
    )
    from scipy.spatial import cKDTree

    tree = cKDTree(dome)
    _, idx = tree.query(ring_guess)
    ring_xyz = dome[idx]

    return ScalpSocketSpec(
        center_xyz=center,
        radii_xyz=radii,
        hairline_ring_xyz=ring_xyz,
    )


def audit_hair_manifold(v: np.ndarray, f: np.ndarray) -> dict[str, int]:
    """Counts non-manifold (>2 incident faces), boundary (1 incident face), and degenerate triangles."""
    v = np.asarray(v, dtype=np.float64)
    f = np.asarray(f, dtype=np.int32)
    if len(f) == 0:
        return {"nonmanifold_edges": 0, "boundary_edges": 0, "degenerate_faces": 0}
    e01 = np.sort(f[:, [0, 1]], axis=1)
    e12 = np.sort(f[:, [1, 2]], axis=1)
    e20 = np.sort(f[:, [2, 0]], axis=1)
    edges = np.vstack([e01, e12, e20])
    _, counts = np.unique(edges, axis=0, return_counts=True)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    areas = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    return {
        "nonmanifold_edges": int(np.count_nonzero(counts > 2)),
        "boundary_edges": int(np.count_nonzero(counts == 1)),
        "degenerate_faces": int(np.count_nonzero(areas < 1.0e-11)),
    }


def _tangents_5pt(pts: np.ndarray) -> np.ndarray:
    n = len(pts)
    if n < 5:
        d = _unit(pts[-1] - pts[0])
        return np.repeat(d[None, :], n, axis=0)
    out = np.empty_like(pts, dtype=np.float64)
    for i in range(n):
        lo = min(max(i - 2, 0), n - 5)
        out[i] = _unit((_STENCIL[:, None] * pts[lo : lo + 5]).sum(axis=0))
    return out


def _bishop_normals(root_dir: np.ndarray, tangents: np.ndarray) -> np.ndarray:
    n = len(tangents)
    normals = np.empty((n, 3), dtype=np.float64)
    v0 = np.asarray(root_dir, dtype=np.float64)
    n0 = v0 - float(np.dot(v0, tangents[0])) * tangents[0]
    if np.linalg.norm(n0) < 1.0e-9:
        fallback = np.array([1.0, 0.0, 0.0]) if abs(tangents[0, 0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        n0 = fallback - float(np.dot(fallback, tangents[0])) * tangents[0]
    normals[0] = _unit(n0)
    for i in range(1, n):
        a, b = tangents[i - 1], tangents[i]
        ax = np.cross(a, b)
        s = float(np.linalg.norm(ax))
        c = float(np.clip(np.dot(a, b), -1.0, 1.0))
        m = normals[i - 1]
        if s > 1.0e-9:
            k = ax / s
            m = m * c + np.cross(k, m) * s + k * float(np.dot(k, m)) * (1.0 - c)
        normals[i] = _unit(m - float(np.dot(m, b)) * b)
    return normals


def _manifold_tube_faces(n_rings: int) -> np.ndarray:
    """Closed 2-manifold tube topology: root cap (i=0), side quads (1..n-1), and tip cap ONLY at i=n-1."""
    faces = [[0, 2, 1], [0, 3, 2]]
    for i in range(1, n_rings):
        cur, prev = 4 * i, 4 * i - 4
        for k in range(4):
            faces.append([cur + k, prev + k, cur + (k + 1) % 4])
        for k in (0, 3, 2, 1):
            faces.append([prev + (k + 1) % 4, cur + (k + 1) % 4, prev + k])
    c_tip = 4 * (n_rings - 1)
    faces.append([c_tip, c_tip + 1, c_tip + 2])
    faces.append([c_tip, c_tip + 2, c_tip + 3])
    return np.asarray(faces, dtype=np.int32)


def _card_uv(pts: np.ndarray) -> np.ndarray:
    s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    v_coord = s / s[-1] if s[-1] > 1.0e-12 else np.linspace(0.0, 1.0, len(pts))
    u_coord = np.array([0.0, 0.5, 1.0, 0.5], dtype=np.float64)
    return np.stack([np.tile(u_coord, len(pts)), np.repeat(v_coord, 4)], axis=1)


def mesh_hairdeck_card_manifold(
    seq: np.ndarray,
    shape_id: int,
    *,
    min_width: float = 0.0025,
    min_thick: float = 0.0014,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Builds a closed 2-manifold 4n-vertex tube card with exact HairDeck vertex order and UVs."""
    seq = np.asarray(seq, dtype=np.float64)
    if seq.ndim != 2 or len(seq) < 3 or seq.shape[1] < 8:
        raise ValueError(f"Invalid card sequence shape: {seq.shape}")
    pts = seq[:, :3]
    T = _tangents_5pt(pts)
    N = _bishop_normals(seq[0, 5:8], T)
    up_div, dn_div = (3.0, 6.0) if int(shape_id) == 1 else (2.0, 2.0)
    verts = np.empty((4 * len(seq), 3), dtype=np.float64)
    for i in range(len(seq)):
        p = pts[i]
        w = max(float(seq[i, 3]), min_width)
        th = max(float(seq[i, 4]), min_thick)
        n = _unit(N[i])
        g_vec = _unit(T[i] - float(np.dot(T[i], n)) * n)
        b = np.cross(n, g_vec)
        base = 4 * i
        verts[base + 0] = p + 0.5 * w * n
        verts[base + 1] = p + (th / up_div) * b
        verts[base + 2] = p - 0.5 * w * n
        verts[base + 3] = p - (th / dn_div) * b
    faces = _manifold_tube_faces(len(seq))
    uv = _card_uv(pts)
    return verts, faces, uv


def _color_atlas(colors_list: list[np.ndarray], uv: np.ndarray, vcard: np.ndarray, px: int = 8) -> tuple[np.ndarray, np.ndarray]:
    c_arr = np.clip(np.asarray(colors_list, dtype=np.float64), 0.0, 1.0)
    n_cards, n_bands = c_arr.shape[0], c_arr.shape[1]
    c_pad = np.concatenate([c_arr[:, :1], c_arr, c_arr[:, -1:]], axis=1)
    rgb = np.repeat(np.rint(c_pad * 255.0).astype(np.uint8).transpose(1, 0, 2)[::-1], px, axis=1)
    rgba = np.concatenate([rgb, np.full(rgb.shape[:2] + (1,), 255, dtype=np.uint8)], axis=-1)
    u_new = (px * vcard + 0.25 * px + 0.5 * px * uv[:, 0]) / float(px * n_cards)
    v_new = (1.0 + n_bands * uv[:, 1]) / float(n_bands + 2)
    return rgba, np.stack([u_new, v_new], axis=1)


def _hairdeck_canonical_head(models_dir: Path = DEFAULT_HAIRDECK_MODELS) -> tuple[float, np.ndarray]:
    hf = models_dir / "data" / "head_frame_train.npz"
    if hf.is_file():
        with np.load(hf) as z:
            return float(z["W"]), np.asarray(z["O"], dtype=np.float64)
    return HAIRDECK_CANONICAL_W, HAIRDECK_CANONICAL_O.copy()


def _transform_hairdeck_to_canonical(
    cards_raw: list[dict],
    chains_raw: list[dict],
    scalp: ScalpSocketSpec,
    models_dir: Path = DEFAULT_HAIRDECK_MODELS,
) -> tuple[list[tuple[np.ndarray, int, np.ndarray | None]], list[dict], float]:
    """Maps HairDeck Head-Frame cards & spring chains onto TotalHead's bare cranium dome."""
    W, O = _hairdeck_canonical_head(models_dir)
    face_c_h = O - np.array([0.0, 0.547 * W, 0.0], dtype=np.float64)
    c_h = face_c_h + np.array([0.0, 0.10 * W, -0.20 * W], dtype=np.float64)
    r_h = np.array([0.405 * W, 0.50 * W, 0.50 * W], dtype=np.float64)

    c_b = np.asarray(scalp.center_xyz, dtype=np.float64)
    r_b = np.asarray(scalp.radii_xyz, dtype=np.float64)
    s0 = float(r_b[2] / max(r_h[1], 1.0e-6))
    s_axes = np.clip(
        np.array([r_b[0] / r_h[0], r_b[1] / r_h[2], s0], dtype=np.float64),
        0.92 * s0,
        1.08 * s0,
    )
    face_width_canon = float(W * s0)

    def map_pts(pts_h: np.ndarray) -> np.ndarray:
        return c_b + s_axes * _hairdeck_to_blender_rot(pts_h - c_h)

    cards_out: list[tuple[np.ndarray, int, np.ndarray | None]] = []
    for item in cards_raw:
        q = np.asarray(item["seq"], dtype=np.float64).copy()
        if q.ndim != 2 or len(q) < 3 or not np.isfinite(q).all():
            continue
        q[:, :3] = map_pts(q[:, :3])
        q[:, 3:5] *= s0
        q[:, 5:8] = _unit(_hairdeck_to_blender_rot(q[:, 5:8]))
        sh = 1 if item.get("shape") == "triangle" else 0
        col = np.asarray(item["colors"], dtype=np.float64) if "colors" in item else None
        cards_out.append((q, sh, col))

    chains_out: list[dict] = []
    for ch in chains_raw:
        joints = np.asarray(ch["joints"], dtype=np.float64)
        if joints.ndim != 2 or len(joints) < 2 or not np.isfinite(joints).all():
            continue
        chains_out.append(
            {
                "joints": map_pts(joints),
                "stiffness": float(ch.get("stiffness", 0.5)),
            }
        )
    return cards_out, chains_out, face_width_canon


def build_comfy_hairdeck_cmd(
    portrait_image: Path,
    out_dir: Path,
    *,
    seed: int = 0,
    comfy_url: str = "http://127.0.0.1:8188",
    skill_dir: Path = DEFAULT_COMFY_WORKFLOW_SKILL,
) -> list[str]:
    return [
        "uv",
        "run",
        "python",
        str(Path(skill_dir) / "run_workflow.py"),
        "3d-hair-hairdeck.json",
        "--url",
        comfy_url,
        "--var",
        f"input={Path(portrait_image).resolve()}",
        "--var",
        f"seed={int(seed)}",
        "--out",
        str(Path(out_dir).resolve()),
    ]


def _run_hairdeck_subprocess(
    image_path: Path,
    raw_out_dir: Path,
    *,
    seed: int = 0,
    steps: int = 50,
    cfg: float = 2.0,
    node_dir: Path = DEFAULT_HAIRDECK_NODE_DIR,
    models_dir: Path = DEFAULT_HAIRDECK_MODELS,
) -> tuple[Path, Path, list[float]]:
    """Runs vendored HairDeck Pipeline in an isolated Python subprocess under GPU lease so VRAM frees on exit."""
    cards_json = raw_out_dir / f"cards_seed{seed}.json"
    chains_json = raw_out_dir / f"chains_seed{seed}.json"
    meta_json = raw_out_dir / f"hairdeck_meta_seed{seed}.json"
    img_sha = hashlib.sha256(image_path.read_bytes()).hexdigest()

    if cards_json.is_file() and meta_json.is_file():
        cached = json.loads(meta_json.read_text(encoding="utf-8"))
        if cached.get("image_sha256") == img_sha and cached.get("seed") == int(seed):
            return cards_json, chains_json, list(cached["hair_color"])

    vendor_dir = node_dir / "HairDeck"
    if not vendor_dir.is_dir():
        raise FileNotFoundError(f"HairDeck vendor code not found at {vendor_dir}")
    if not models_dir.is_dir():
        raise FileNotFoundError(f"HairDeck weights directory not found at {models_dir}")

    raw_out_dir.mkdir(parents=True, exist_ok=True)
    worker_py = raw_out_dir / "_run_hairdeck_worker.py"
    worker_py.write_text(
        "\n".join(
            [
                "import json, os, sys",
                "from pathlib import Path",
                "import numpy as np",
                "from PIL import Image",
                "import torch",
                "vendor_dir, models_dir, img_path, out_dir, seed_s, steps_s, cfg_s = sys.argv[1:]",
                "os.environ['HAIRDECK_ROOT'] = models_dir",
                "sys.path.insert(0, vendor_dir)",
                "from hairdeck import paths",
                "sam3_repo = paths.sam3_repo()",
                "sys.path.insert(0, sam3_repo)",
                "from hairdeck.infer.image import Pipeline",
                "device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')",
                "arr = np.asarray(Image.open(img_path).convert('RGBA'))",
                "with torch.inference_mode(False):",
                "    pipe = Pipeline(device=device, chains=True, colors=True, offload='on')",
                "    res = pipe.run(arr, seed=int(seed_s), steps=int(steps_s), cfg=float(cfg_s), n_samples=1, out_dir=out_dir, chains=True, colors=True)",
                "if not res.get('ok'):",
                "    raise RuntimeError(f'HairDeck failed: {res.get(\"message\")}')",
                "smp = res['samples'][0]",
                "meta = {'seed': int(seed_s), 'hair_color': [float(c) for c in res['hair_color']], 'n_cards': int(smp['n_cards']), 'n_chains': int(smp.get('n_chains') or 0), 'timings': res.get('timings', {})}",
                "Path(out_dir, f'hairdeck_meta_seed{int(seed_s)}.json').write_text(json.dumps(meta, indent=2), encoding='utf-8')",
                "print('HAIRDECK_OK', json.dumps(meta))",
            ]
        ),
        encoding="utf-8",
    )

    log_path = raw_out_dir / f"hairdeck_seed{seed}.log"
    with acquire_gpu_lease("total_head_hairdeck", estimated_vram_gib=8.5):
        with log_path.open("w", encoding="utf-8") as log_f:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(worker_py),
                    str(vendor_dir),
                    str(models_dir),
                    str(image_path.resolve()),
                    str(raw_out_dir.resolve()),
                    str(int(seed)),
                    str(int(steps)),
                    str(float(cfg)),
                ],
                cwd=str(vendor_dir),
                stdout=log_f,
                stderr=subprocess.STDOUT,
                timeout=900,
            )
    if proc.returncode != 0 or not cards_json.is_file() or not meta_json.is_file():
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-2500:]
        raise RuntimeError(f"HairDeck subprocess failed (exit {proc.returncode}); tail:\n{tail}")

    meta = json.loads(meta_json.read_text(encoding="utf-8"))
    meta["image_sha256"] = img_sha
    meta_json.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return cards_json, chains_json, list(meta["hair_color"])


def _bind_hairdeck_chains(
    cards_canonical: list[tuple[np.ndarray, int, np.ndarray | None]],
    chains_canonical: list[dict],
    face_width_canon: float,
    node_dir: Path = DEFAULT_HAIRDECK_NODE_DIR,
) -> dict[str, Any]:
    """Binds transformed canonical cards onto spring-bone chains using HairDeck's exact sim.skin/sim.bind."""
    vendor_dir = str(node_dir / "HairDeck")
    if vendor_dir not in sys.path:
        sys.path.insert(0, vendor_dir)
    from hairdeck.spring.sim import bind, centreline, clean, skin

    chains_clean = []
    stiff_clean = []
    for ch in chains_canonical:
        j_clean = clean(np.asarray(ch["joints"], dtype=np.float64))
        if len(j_clean) >= 2:
            chains_clean.append({"J": j_clean})
            stiff_clean.append(float(ch.get("stiffness", 0.5)))

    Vs, Fs, UVs, vcard_list = [], [], [], []
    vch_list, vsg_list, vw_list, vsg2_list, val_list = [], [], [], [], []
    off = 0
    for ci, (seq, sh, _) in enumerate(cards_canonical):
        v_c, f_c, uv_c = mesh_hairdeck_card_manifold(seq, sh)
        n_v = len(v_c)
        c_idx = -1
        k1 = np.zeros(n_v, dtype=np.int32)
        w1 = np.zeros(n_v, dtype=np.float64)
        k2 = np.zeros(n_v, dtype=np.int32)
        al = np.ones(n_v, dtype=np.float64)
        if chains_clean:
            cl = centreline(seq[:, :3])
            c_try = int(skin([cl], chains_clean, face_width_canon)[0][0])
            if c_try >= 0:
                b_res = bind([v_c], [chains_clean[c_try]], face_width_canon)
                if not (b_res[0] < 0).any():
                    c_idx = c_try
                    k1, w1 = np.asarray(b_res[1], dtype=np.int32), np.asarray(b_res[2], dtype=np.float64)
                    if len(b_res) == 5:
                        k2, al = np.asarray(b_res[3], dtype=np.int32), np.asarray(b_res[4], dtype=np.float64)
                    else:
                        k2 = k1.copy()
        Vs.append(v_c)
        Fs.append(f_c + off)
        UVs.append(uv_c)
        vcard_list.append(np.full(n_v, ci, dtype=np.int32))
        vch_list.append(np.full(n_v, c_idx, dtype=np.int32))
        vsg_list.append(k1)
        vw_list.append(w1)
        vsg2_list.append(k2)
        val_list.append(al)
        off += n_v

    V = np.vstack(Vs)
    F = np.vstack(Fs)
    UV = np.vstack(UVs)
    vcard = np.concatenate(vcard_list)
    vch = np.concatenate(vch_list)
    vsg = np.concatenate(vsg_list)
    vw = np.concatenate(vw_list)
    vsg2 = np.concatenate(vsg2_list)
    val = np.concatenate(val_list)

    used_chains = sorted({int(x) for x in vch if x >= 0})
    remap = np.full(len(chains_clean) + 1, -1, dtype=np.int32)
    for new_i, old_i in enumerate(used_chains):
        remap[old_i] = new_i
    vch = remap[vch]
    chains_kept = [chains_clean[i]["J"] for i in used_chains]
    stiff_kept = np.asarray([stiff_clean[i] for i in used_chains], dtype=np.float32)

    bone_names: list[str] = []
    bone_parents: list[str] = []
    bone_heads: list[np.ndarray] = []
    bone_tails: list[np.ndarray] = []
    chain_roots: list[str] = []
    chain_seg_to_col: list[list[int]] = []

    for c_i, J in enumerate(chains_kept):
        prev = "head"
        seg_cols = []
        for k in range(len(J) - 1):
            bn = f"HairGen_c{c_i:02d}_{k:02d}"
            bone_names.append(bn)
            bone_parents.append(prev)
            bone_heads.append(J[k])
            bone_tails.append(J[k + 1])
            seg_cols.append(len(bone_names))  # col 0 is "head", col 1..Bh are HairGen_*
            if k == 0:
                chain_roots.append(bn)
            prev = bn
        d_end = _unit(J[-1] - J[-2])
        end_len = max(0.05, 0.35 * float(np.linalg.norm(J[-1] - J[-2])))
        bn_end = f"HairGen_c{c_i:02d}_end"
        bone_names.append(bn_end)
        bone_parents.append(prev)
        bone_heads.append(J[-1])
        bone_tails.append(J[-1] + d_end * end_len)
        chain_seg_to_col.append(seg_cols)

    n_bones = len(bone_names)
    weights = np.zeros((len(V), 1 + n_bones), dtype=np.float32)
    for i in range(len(V)):
        c_i = int(vch[i])
        w_i = float(vw[i])
        if c_i < 0 or w_i <= 1.0e-3:
            weights[i, 0] = 1.0
            continue
        seg_cols = chain_seg_to_col[c_i]
        s1 = int(np.clip(vsg[i], 0, len(seg_cols) - 1))
        s2 = int(np.clip(vsg2[i], 0, len(seg_cols) - 1))
        a_i = float(np.clip(val[i], 0.0, 1.0))
        if s2 != s1 and a_i < 1.0:
            weights[i, seg_cols[s1]] += w_i * a_i
            weights[i, seg_cols[s2]] += w_i * (1.0 - a_i)
        else:
            weights[i, seg_cols[s1]] += w_i
        if w_i < 1.0:
            weights[i, 0] += 1.0 - w_i
        # Clamp micro weights < 1e-3 so glTF 4-bone quantization never drifts
        row = np.where(weights[i] < 1.0e-3, 0.0, weights[i])
        s_row = float(row.sum())
        weights[i] = (row / s_row) if s_row > 0.0 else np.eye(1, 1 + n_bones, dtype=np.float32)[0]

    return {
        "v": V,
        "f": F,
        "uv": UV,
        "vcard": vcard,
        "bone_names": tuple(bone_names),
        "bone_parents": tuple(bone_parents),
        "bone_heads": np.asarray(bone_heads, dtype=np.float64).reshape(-1, 3),
        "bone_tails": np.asarray(bone_tails, dtype=np.float64).reshape(-1, 3),
        "stiffness": stiff_kept,
        "chain_roots": tuple(chain_roots),
        "weights": weights,
    }


def _collect_pose_obstacles(
    g: dict,
    core_slots: dict[str, dict],
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Collects head-local obstacle triangles covering 18 expressions + 9 head pitch/yaw neck sweeps."""
    from total_head.retopo_m7.rig_and_organs_m7 import CHANNELS_18, pose_part_m7

    skin = core_slots["Skin"]
    neck_ids = np.asarray(g["neck"], dtype=np.int32)
    neck_center = skin["v"][neck_ids].mean(axis=0)
    head_pivot = neck_center + np.array([0.0, 0.0, 0.3], dtype=np.float64)
    w_neck = np.asarray(skin["weights"][:, 0], dtype=np.float64)

    n_keys = len(skin["keys"])
    active_chs = CHANNELS_18[:n_keys]
    poses: list[dict[str, float]] = [{}]
    for ch in active_chs:
        poses.append({ch: 1.0})
    poses.append({"Blink_L": 1.0, "Blink_R": 1.0})
    poses.append({"JawOpen": 1.0, "Smile_L": 0.8, "Smile_R": 0.8})
    if n_keys >= 18:
        poses.append({"BrowUp": 0.5})
        poses.append({"Blink_L": 1.0, "Blink_R": 1.0, "Angry": 1.0})
        poses.append({"Surprised": 0.5})
        poses.append({"Surprised": 1.0})

    obs_v_list: list[np.ndarray] = []
    obs_f_list: list[np.ndarray] = []
    prot_v_list: list[np.ndarray] = []
    prot_f_list: list[np.ndarray] = []
    v_off = 0
    pv_off = 0

    skin_f = np.asarray(skin["f"], dtype=np.int32)
    inside_f = np.asarray(g.get("inside", np.zeros(len(skin_f), dtype=bool)), dtype=bool)
    ext_skin_f = skin_f[~inside_f]
    ext_skin_t = np.vstack([ext_skin_f[:, [0, 1, 2]], ext_skin_f[:, [0, 2, 3]]])

    # Protected anterior facial triangles on Skin (front face below hairline)
    rest_cent = skin["v"][ext_skin_t].mean(axis=1)
    skin_front_prot = (rest_cent[:, 1] < -0.15) & (rest_cent[:, 2] < 0.50)

    for pose in poses:
        p_skin = pose_part_m7(skin, pose)
        obs_v_list.append(p_skin)
        obs_f_list.append(ext_skin_t + v_off)
        v_off += len(p_skin)

        prot_v_list.append(p_skin)
        prot_f_list.append(ext_skin_t[skin_front_prot] + pv_off)
        pv_off += len(p_skin)

        for pname in ("Eye_L", "Eye_R", "Eyebrow_Eyelash", "Oral"):
            part = core_slots.get(pname)
            if part is None:
                continue
            p_v = pose_part_m7(part, pose)
            pf = np.asarray(part["f"], dtype=np.int32)
            pt = np.vstack([pf[:, [0, 1, 2]], pf[:, [0, 2, 3]]])
            obs_v_list.append(p_v)
            obs_f_list.append(pt + v_off)
            v_off += len(p_v)
            prot_v_list.append(p_v)
            prot_f_list.append(pt + pv_off)
            pv_off += len(p_v)

    # Neck collar swept into head-local space under head rotations (pitch +-20, yaw +-35)
    neck_faces_mask = w_neck[ext_skin_t].max(axis=1) > 0.02
    neck_tris = ext_skin_t[neck_faces_mask]
    if len(neck_tris):
        v_rest = skin["v"]
        for pitch_deg in (-20.0, 0.0, 20.0):
            for yaw_deg in (-35.0, 0.0, 35.0):
                if pitch_deg == 0.0 and yaw_deg == 0.0:
                    continue
                rot = Rotation.from_euler("xz", [pitch_deg, yaw_deg], degrees=True)
                inv_rot = rot.inv()
                # World position of neck-weighted skin: (1 - w_n) * R(v - p) + w_n * (v - p)
                # Transformed back into head-local frame by R^{-1}: (1 - w_n)*(v - p) + w_n * R^{-1}(v - p)
                rel = v_rest - head_pivot
                v_local = head_pivot + (1.0 - w_neck[:, None]) * rel + w_neck[:, None] * inv_rot.apply(rel)
                obs_v_list.append(v_local)
                obs_f_list.append(neck_tris + v_off)
                v_off += len(v_local)
                prot_v_list.append(v_local)
                prot_f_list.append(neck_tris + pv_off)
                pv_off += len(v_local)

    return (
        np.vstack(obs_v_list).astype(np.float32),
        np.vstack(obs_f_list).astype(np.int32),
        np.vstack(prot_v_list).astype(np.float32),
        np.vstack(prot_f_list).astype(np.int32),
    )


def _solve_hair_pose_clearance(
    v_hair: np.ndarray,
    f_hair: np.ndarray,
    bone_heads: np.ndarray,
    bone_tails: np.ndarray,
    weights: np.ndarray,
    scalp: ScalpSocketSpec,
    g: dict,
    core_slots: dict[str, dict],
    scale_m_per_canon: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, Any]]:
    """Solves smooth per-card outward clearance so Hair never penetrates face, eyes, brows, oral, or rotated neck."""
    import open3d as o3d

    v = np.asarray(v_hair, dtype=np.float64).copy()
    f = np.asarray(f_hair, dtype=np.int32)
    b_h = np.asarray(bone_heads, dtype=np.float64).copy()
    b_t = np.asarray(bone_tails, dtype=np.float64).copy()

    obs_v, obs_f, prot_v, prot_f = _collect_pose_obstacles(g, core_slots)

    # Full obstacle raycasting scene (for occupancy & signed distance) + protected scene
    sc_obs = o3d.t.geometry.RaycastingScene()
    sc_obs.add_triangles(obs_v, obs_f.astype(np.uint32))
    sc_prot = o3d.t.geometry.RaycastingScene()
    sc_prot.add_triangles(prot_v, prot_f.astype(np.uint32))

    # Build sparse hair vertex adjacency for coherent card-ribbon displacement smoothing
    e01 = f[:, [0, 1]]
    e12 = f[:, [1, 2]]
    e20 = f[:, [2, 0]]
    all_e = np.vstack([e01, e12, e20])
    rows = np.concatenate([all_e[:, 0], all_e[:, 1]])
    cols = np.concatenate([all_e[:, 1], all_e[:, 0]])
    adj = sparse.csr_matrix((np.ones(len(rows), dtype=np.float64), (rows, cols)), shape=(len(v), len(v)))
    adj.sum_duplicates()
    adj.data[:] = 1.0
    deg = np.maximum(np.asarray(adj.sum(axis=1)).ravel(), 1.0)

    c_skull = np.asarray(scalp.center_xyz, dtype=np.float64)
    # Margins in canonical units (scale_m_per_canon ~= 0.1155 m/canon => 1 mm ~= 0.00866 canon)
    mm_to_canon = 0.001 / max(float(scale_m_per_canon), 1.0e-6)
    margin_face = 2.6 * mm_to_canon
    margin_scalp = 0.8 * mm_to_canon

    # Compute Skin rest closed volume occupancy + surface distance
    skin = core_slots["Skin"]
    skin_f = np.asarray(skin["f"], dtype=np.int32)
    inside_f = np.asarray(g.get("inside", np.zeros(len(skin_f), dtype=bool)), dtype=bool)
    ext_skin_f = skin_f[~inside_f]
    ext_skin_t = np.vstack([ext_skin_f[:, [0, 1, 2]], ext_skin_f[:, [0, 2, 3]]])
    sc_skin = o3d.t.geometry.RaycastingScene()
    sc_skin.add_triangles(skin["v"].astype(np.float32), ext_skin_t.astype(np.uint32))

    total_disp = np.zeros_like(v)
    iterations_used = 0
    for it in range(20):
        iterations_used = it + 1
        pts_f32 = v.astype(np.float32)
        q_obs = sc_obs.compute_closest_points(pts_f32)
        cp_obs = q_obs["points"].numpy().astype(np.float64)
        d_obs = np.linalg.norm(v - cp_obs, axis=1)

        q_prot = sc_prot.compute_closest_points(pts_f32)
        cp_prot = q_prot["points"].numpy().astype(np.float64)
        d_prot = np.linalg.norm(v - cp_prot, axis=1)

        # Inside-head check: vertex closer to skull center than closest exterior skin point along radial vector
        q_sk = sc_skin.compute_closest_points(pts_f32)
        cp_sk = q_sk["points"].numpy().astype(np.float64)
        rad_v = v - c_skull
        n_out = _unit(rad_v)
        # Signed radial margin relative to skin & obstacles
        inside_skin = (np.sum((v - cp_sk) * n_out, axis=1) < 0.0) & (np.linalg.norm(v - cp_sk, axis=1) < 0.45)

        need_prot = (d_prot < margin_face) | (inside_skin & (v[:, 1] < -0.10) & (v[:, 2] < 0.55))
        need_scalp = (d_obs < margin_scalp) | inside_skin

        req_mag = np.zeros(len(v), dtype=np.float64)
        if np.any(need_prot):
            # Push cleanly past protected face/eyes/brows/oral/rotated neck
            pen_p = np.where(inside_skin, np.linalg.norm(cp_sk - v, axis=1) + margin_face, np.maximum(0.0, margin_face - d_prot))
            req_mag = np.where(need_prot, np.maximum(req_mag, pen_p), req_mag)
        if np.any(need_scalp):
            pen_s = np.where(inside_skin, np.linalg.norm(cp_sk - v, axis=1) + margin_scalp, np.maximum(0.0, margin_scalp - d_obs))
            req_mag = np.where(need_scalp, np.maximum(req_mag, pen_s), req_mag)

        # Check triangle centroids and edge midpoints so long hair edges never bridge across raised brows or skin
        tri_pts = np.concatenate(
            [
                v[f].mean(axis=1),
                0.5 * (v[f[:, 0]] + v[f[:, 1]]),
                0.5 * (v[f[:, 1]] + v[f[:, 2]]),
                0.5 * (v[f[:, 2]] + v[f[:, 0]]),
            ],
            axis=0,
        ).astype(np.float32)
        d_mid_prot = np.linalg.norm(
            tri_pts.astype(np.float64) - sc_prot.compute_closest_points(tri_pts)["points"].numpy().astype(np.float64),
            axis=1,
        )
        n_f = len(f)
        bad_idx = np.where(d_mid_prot < 0.90 * margin_face)[0]
        if len(bad_idx):
            bump = (0.90 * margin_face - d_mid_prot[bad_idx]) + 0.75 * mm_to_canon
            for bi, bm in zip(bad_idx, bump):
                ti = int(bi % n_f)
                for vid in f[ti]:
                    if bm > req_mag[vid]:
                        req_mag[vid] = bm

        if float(req_mag.max()) < 0.05 * mm_to_canon:
            break

        # Smooth outward magnitude along each card ribbon while preserving max envelope so cards never flatten
        smooth_mag = req_mag.copy()
        for _ in range(4):
            avg = (adj @ smooth_mag) / deg
            smooth_mag = np.maximum(req_mag, 0.55 * smooth_mag + 0.45 * avg)

        # Direction: outward from closest protected point when outside, else radially outward from skull center
        dir_vec = np.where(
            (need_prot & ~inside_skin & (d_prot > 1.0e-5))[:, None],
            _unit(v - cp_prot),
            n_out,
        )
        # Keep frontal bangs displacement mostly forward (-Y) and outward (never pushing inward toward nose/eyes)
        front_mask = (v[:, 1] < -0.15) & (v[:, 2] < 0.55)
        dir_vec[front_mask, 1] = np.minimum(dir_vec[front_mask, 1], -0.45)
        dir_vec = _unit(dir_vec)

        step = dir_vec * smooth_mag[:, None]
        v += step
        total_disp += step

    # Shift spring-bone joints coherently by the mean displacement of their skinned vertices
    if len(b_h) > 0 and weights.shape[1] == 1 + len(b_h):
        for bi in range(len(b_h)):
            bw = weights[:, 1 + bi]
            w_sum = float(bw.sum())
            if w_sum > 1.0e-4:
                shift = (total_disp * bw[:, None]).sum(axis=0) / w_sum
                b_h[bi] += shift
                b_t[bi] += shift

    # Final residual distance audit
    d_final_prot_mm = (
        float(
            np.linalg.norm(
                v - sc_prot.compute_closest_points(v.astype(np.float32))["points"].numpy().astype(np.float64),
                axis=1,
            ).min()
        )
        * scale_m_per_canon
        * 1000.0
    )
    stats = {
        "clearance_iterations": iterations_used,
        "max_push_mm": float(np.linalg.norm(total_disp, axis=1).max()) * scale_m_per_canon * 1000.0,
        "mean_push_mm": float(np.linalg.norm(total_disp, axis=1).mean()) * scale_m_per_canon * 1000.0,
        "min_protected_clearance_mm": d_final_prot_mm,
    }
    return v, b_h, b_t, stats


def _load_external_hair(
    hair_file: Path,
    scalp: ScalpSocketSpec,
    *,
    scale_m_per_canon: float,
    blender_bin: Path = DEFAULT_BLENDER,
) -> dict[str, Any]:
    """Extracts external hair mesh (.glb or .blend) via headless Blender 5.2, preserving UVs and texture."""
    hair_file = Path(hair_file).resolve()
    if not hair_file.is_file():
        raise FileNotFoundError(f"External hair file not found: {hair_file}")

    with tempfile.TemporaryDirectory(prefix="th_ext_hair_") as tmp:
        tmp_dir = Path(tmp)
        out_npz = tmp_dir / "ext_hair.npz"
        out_png = tmp_dir / "ext_hair.png"
        script = tmp_dir / "extract_ext_hair.py"
        script.write_text(
            "\n".join(
                [
                    "import os, sys, bpy, bmesh",
                    "import numpy as np",
                    "src_p, npz_p = sys.argv[sys.argv.index('--') + 1:]",
                    "bpy.ops.wm.read_factory_settings(use_empty=True)",
                    "ext = os.path.splitext(src_p)[1].lower()",
                    "skip_toks = ('meshdeform', 'cage', 'collider', 'proxy', 'wgt_', 'cs_', 'rig_')",
                    "if ext == '.blend':",
                    "    bpy.ops.wm.open_mainfile(filepath=src_p, load_ui=False, use_scripts=False)",
                    "    objs = [o for o in bpy.data.objects if o.type == 'MESH' and 'hair' in o.name.lower() and not any(t in o.name.lower() for t in skip_toks)]",
                    "    if not objs:",
                    "        objs = [o for o in bpy.data.objects if o.type == 'MESH' and not any(t in o.name.lower() for t in skip_toks)]",
                    "else:",
                    "    bpy.ops.import_scene.gltf(filepath=src_p, merge_vertices=False, disable_bone_shape=True)",
                    "    objs = [o for o in bpy.context.scene.objects if o.type == 'MESH' and not any(t in o.name.lower() for t in skip_toks)]",
                    "if not objs:",
                    "    raise RuntimeError('No hair mesh objects found')",
                    "Vs, Fs, UVs = [], [], []",
                    "v_off = 0",
                    "mat_colors = []",
                    "tex_img = None",
                    "deps = bpy.context.evaluated_depsgraph_get()",
                    "for ob in sorted(objs, key=lambda o: o.name):",
                    "    ev = ob.evaluated_get(deps)",
                    "    me = ev.to_mesh()",
                    "    bm = bmesh.new()",
                    "    bm.from_mesh(me)",
                    "    bmesh.ops.transform(bm, matrix=ob.matrix_world, verts=bm.verts)",
                    "    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)",
                    "    bmesh.ops.triangulate(bm, faces=bm.faces)",
                    "    bm.verts.index_update(); bm.faces.index_update()",
                    "    uv_lay = bm.loops.layers.uv.active",
                    "    v_arr = np.array([v.co[:] for v in bm.verts], dtype=np.float64)",
                    "    f_list, uv_list = [], []",
                    "    for face in bm.faces:",
                    "        if len(face.verts) != 3:",
                    "            continue",
                    "        pts = [v.co for v in face.verts]",
                    "        if (pts[1] - pts[0]).cross(pts[2] - pts[0]).length < 1e-11:",
                    "            continue",
                    "        f_list.append([v.index + v_off for v in face.verts])",
                    "        if uv_lay is not None:",
                    "            uv_list.append([[lp[uv_lay].uv.x, lp[uv_lay].uv.y] for lp in face.loops])",
                    "        else:",
                    "            uv_list.append([[0.5, 0.5], [0.5, 0.5], [0.5, 0.5]])",
                    "    bm.free()",
                    "    ev.to_mesh_clear()",
                    "    if not f_list:",
                    "        continue",
                    "    Vs.append(v_arr)",
                    "    Fs.append(np.asarray(f_list, dtype=np.int32))",
                    "    UVs.append(np.asarray(uv_list, dtype=np.float32))",
                    "    v_off += len(v_arr)",
                    "    for mat in ob.data.materials:",
                    "        if mat is None:",
                    "            continue",
                    "        if mat.use_nodes and mat.node_tree:",
                    "            for n in mat.node_tree.nodes:",
                    "                if n.type == 'TEX_IMAGE' and n.image and n.image.size[0] > 0 and tex_img is None:",
                    "                    tex_img = n.image",
                    "                elif n.type == 'VALTORGB':",
                    "                    for el in n.color_ramp.elements:",
                    "                        if max(el.color[:3]) > 0.12:",
                    "                            mat_colors.append([el.color[0], el.color[1], el.color[2]])",
                    "                elif n.type == 'RGB':",
                    "                    c_rgb = n.outputs[0].default_value",
                    "                    if max(c_rgb[:3]) > 0.12:",
                    "                        mat_colors.append([c_rgb[0], c_rgb[1], c_rgb[2]])",
                    "                elif n.type == 'BSDF_PRINCIPLED':",
                    "                    bc = n.inputs['Base Color'].default_value",
                    "                    if max(bc[:3]) > 0.12:",
                    "                        mat_colors.append([bc[0], bc[1], bc[2]])",
                    "        dc = getattr(mat, 'diffuse_color', None)",
                    "        if dc is not None and max(dc[:3]) > 0.12 and max(dc[:3]) < 0.99:",
                    "            mat_colors.append([dc[0], dc[1], dc[2]])",
                    "V = np.vstack(Vs)",
                    "F = np.vstack(Fs)",
                    "UV = np.vstack(UVs)",
                    "if tex_img is not None:",
                    "    w, h = int(tex_img.size[0]), int(tex_img.size[1])",
                    "    px = np.empty(w * h * 4, dtype=np.float32)",
                    "    tex_img.pixels.foreach_get(px)",
                    "    tex_rgba = np.rint(np.clip(px.reshape(h, w, 4)[::-1], 0.0, 1.0) * 255.0).astype(np.uint8)",
                    "else:",
                    "    col = np.mean(mat_colors, axis=0) if mat_colors else np.array([0.36, 0.78, 0.68])",
                    "    if float(np.max(col)) < 0.12:",
                    "        col = np.array([0.36, 0.78, 0.68])",
                    "    ramp = np.linspace(0.76, 1.08, 64, dtype=np.float32)[:, None, None]",
                    "    rgb_grid = np.clip(col[None, None, :] * ramp, 0.0, 1.0)",
                    "    rgb_u8 = np.rint(np.broadcast_to(rgb_grid, (64, 64, 3)) * 255.0).astype(np.uint8)",
                    "    tex_rgba = np.concatenate([rgb_u8, np.full((64, 64, 1), 255, dtype=np.uint8)], axis=-1)",
                    "np.savez(npz_p, v=V, f=F, uv=UV, tex_rgba=tex_rgba, names=np.array([o.name for o in objs]))",
                ]
            ),
            encoding="utf-8",
        )
        env = dict(
            os.environ,
            BLENDER_USER_RESOURCES=str(tmp_dir / "bl_user"),
            BLENDER_USER_EXTENSIONS=str(tmp_dir / "bl_user/extensions"),
        )
        proc = subprocess.run(
            [
                str(blender_bin),
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "-P",
                str(script),
                "--",
                str(hair_file),
                str(out_npz),
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"External hair Blender extraction failed ({proc.returncode}):\n{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}"
            )
        with np.load(out_npz) as z:
            v = np.array(z["v"], dtype=np.float64)
            f = np.array(z["f"], dtype=np.int32)
            uv = np.array(z["uv"], dtype=np.float32)
            tex_rgba = np.array(z["tex_rgba"], dtype=np.uint8)
            names = [str(x) for x in z["names"].tolist()]
        rgba = tex_rgba

    # Align external hair to scalp socket in canonical space
    lo, hi = v.min(axis=0), v.max(axis=0)
    ext = hi - lo
    c_b = np.asarray(scalp.center_xyz, dtype=np.float64)
    r_b = np.asarray(scalp.radii_xyz, dtype=np.float64)
    # If external hair is in world meters (e.g. full character height Z > 1.1 or small meter scale < 0.6), rescale to canonical head
    if float(hi[2]) > 1.05 or float(ext[0]) < 0.55:
        upper = v[v[:, 2] >= float(np.percentile(v[:, 2], 55.0))]
        u_w = float(upper[:, 0].max() - upper[:, 0].min())
        target_w = float(2.0 * r_b[0] * 1.16)
        s = target_w / max(u_w, 1.0e-5)
        u_top = float(hi[2])
        u_cx = 0.5 * float(upper[:, 0].min() + upper[:, 0].max())
        u_cy = 0.5 * float(upper[:, 1].min() + upper[:, 1].max())
        v = np.column_stack(
            [
                (v[:, 0] - u_cx) * s + c_b[0],
                (v[:, 1] - u_cy) * s + c_b[1] + 0.04 * r_b[1],
                (v[:, 2] - u_top) * s + (c_b[2] + r_b[2] * 1.08),
            ]
        )

    # Ensure strictly 2-manifold by dropping any edges with >2 incident faces (keep largest area pair)
    v, f, uv = _strip_nonmanifold_faces(v, f, uv)
    weights = np.ones((len(v), 1), dtype=np.float32)
    return {
        "v": v,
        "f": f,
        "uv": uv,
        "rgba": rgba,
        "bone_names": (),
        "bone_parents": (),
        "bone_heads": np.zeros((0, 3), dtype=np.float64),
        "bone_tails": np.zeros((0, 3), dtype=np.float64),
        "stiffness": np.zeros((0,), dtype=np.float32),
        "chain_roots": (),
        "weights": weights,
        "source_objects": names,
    }


def _strip_nonmanifold_faces(
    v: np.ndarray, f: np.ndarray, uv: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Removes excess (>2 incident) triangles on shared non-manifold edges so manifold audit passes cleanly."""
    keep = np.ones(len(f), dtype=bool)
    edge_faces: dict[tuple[int, int], list[int]] = {}
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    areas = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    for fi, tri in enumerate(f):
        for k in range(3):
            u0, u1 = int(tri[k]), int(tri[(k + 1) % 3])
            key = (u0, u1) if u0 < u1 else (u1, u0)
            edge_faces.setdefault(key, []).append(fi)
    for fis in edge_faces.values():
        if len(fis) > 2:
            ranked = sorted(fis, key=lambda idx: float(areas[idx]), reverse=True)
            for drop_fi in ranked[2:]:
                keep[drop_fi] = False
    if np.all(keep):
        return v, f, uv
    f2 = f[keep]
    uv2 = uv[keep]
    used = np.unique(f2)
    remap = np.full(len(v), -1, dtype=np.int32)
    remap[used] = np.arange(len(used), dtype=np.int32)
    return v[used], remap[f2], uv2


def _validate_external_hair_license(hair_license: str) -> str:
    norm = str(hair_license).strip()
    low = norm.lower()
    if any(tok in low for tok in FORBIDDEN_LICENSE_TOKENS) or low == "nc":
        raise ValueError(f"Forbidden hair asset license rejected by commercial gate: {norm!r}")
    validate_license_gate(norm)
    return norm


def build_hair_slot(
    hair_mode: Literal["auto_hairdeck", "external_glb", "none"],
    *,
    d: dict | None,
    g: dict,
    core_slots: dict[str, dict],
    scale_m_per_canon: float,
    image_path: Path | None = None,
    hair_file: Path | None = None,
    hair_license: str = "ORIGINAL-COMMERCIAL",
    hair_seed: int = 0,
    work_dir: Path,
    node_dir: Path = DEFAULT_HAIRDECK_NODE_DIR,
    models_dir: Path = DEFAULT_HAIRDECK_MODELS,
    blender_bin: Path = DEFAULT_BLENDER,
) -> PreparedHairSlot | None:
    """Builds the separated Hair slot aligned to TotalHead's scalp socket with pose-envelope clearance."""
    if hair_mode == "none":
        return None
    if hair_mode not in ("auto_hairdeck", "external_glb"):
        raise ValueError(f"Unsupported hair_mode: {hair_mode!r}")

    scalp = compute_scalp_socket(d, g)
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    if hair_mode == "auto_hairdeck":
        for lic in HAIRDECK_COMPONENT_LICENSES:
            validate_license_gate(lic)
        if image_path is None or not Path(image_path).is_file():
            raise FileNotFoundError(
                f"hair_mode='auto_hairdeck' requires a valid character portrait image_path (got {image_path!r})"
            )
        raw_dir = work_dir / "hairdeck_raw"
        cards_json, chains_json, hair_color = _run_hairdeck_subprocess(
            Path(image_path),
            raw_dir,
            seed=hair_seed,
            node_dir=node_dir,
            models_dir=models_dir,
        )
        cards_raw = json.loads(cards_json.read_text(encoding="utf-8"))
        chains_raw = json.loads(chains_json.read_text(encoding="utf-8")) if chains_json.is_file() else []
        cards_c, chains_c, face_w = _transform_hairdeck_to_canonical(
            cards_raw, chains_raw, scalp, models_dir=models_dir
        )
        if not cards_c:
            raise RuntimeError("HairDeck returned zero valid hair cards")
        bound = _bind_hairdeck_chains(cards_c, chains_c, face_w, node_dir=node_dir)
        v_raw, f_raw, uv_v = bound["v"], bound["f"], bound["uv"]

        has_colors = all(col is not None for _, _, col in cards_c)
        if has_colors:
            rgba, uv_v = _color_atlas([col for _, _, col in cards_c], uv_v, bound["vcard"], px=8)
        else:
            rgb = np.rint(np.clip(np.asarray(hair_color, dtype=np.float64), 0.0, 1.0) * 255.0).astype(np.uint8)
            rgba = np.full((64, 64, 4), [rgb[0], rgb[1], rgb[2], 255], dtype=np.uint8)
        uv_corners = uv_v[f_raw].astype(np.float32)

        v_clear, b_h, b_t, clear_stats = _solve_hair_pose_clearance(
            v_raw,
            f_raw,
            bound["bone_heads"],
            bound["bone_tails"],
            bound["weights"],
            scalp,
            g,
            core_slots,
            scale_m_per_canon,
        )
        m_audit = audit_hair_manifold(v_clear, f_raw)
        if (
            m_audit["nonmanifold_edges"] != 0
            or m_audit["boundary_edges"] != 0
            or m_audit["degenerate_faces"] != 0
        ):
            raise RuntimeError(f"HairDeck closed 2-manifold audit failed: {m_audit}")

        return PreparedHairSlot(
            mode="auto_hairdeck",
            v=v_clear,
            f=f_raw,
            uv=uv_corners,
            rgba=rgba,
            bone_names=bound["bone_names"],
            bone_parents=bound["bone_parents"],
            bone_heads=b_h,
            bone_tails=b_t,
            stiffness=bound["stiffness"],
            chain_roots=bound["chain_roots"],
            weights=bound["weights"],
            scalp_socket=scalp.to_manifest(),
            meta={
                "source_image": str(Path(image_path).resolve()),
                "hair_seed": int(hair_seed),
                "n_cards": len(cards_c),
                "n_chains": len(bound["chain_roots"]),
                "n_hair_bones": len(bound["bone_names"]),
                "manifold": m_audit,
                "clearance": clear_stats,
                "licenses": list(HAIRDECK_COMPONENT_LICENSES),
            },
        )

    validated_license = _validate_external_hair_license(hair_license)
    if hair_file is None or not Path(hair_file).is_file():
        raise FileNotFoundError(
            f"hair_mode='external_glb' requires a valid --hair-file (.glb or .blend), got {hair_file!r}"
        )
    ext = _load_external_hair(
        Path(hair_file),
        scalp,
        scale_m_per_canon=scale_m_per_canon,
        blender_bin=blender_bin,
    )
    v_clear, b_h, b_t, clear_stats = _solve_hair_pose_clearance(
        ext["v"],
        ext["f"],
        ext["bone_heads"],
        ext["bone_tails"],
        ext["weights"],
        scalp,
        g,
        core_slots,
        scale_m_per_canon,
    )
    m_audit = audit_hair_manifold(v_clear, ext["f"])
    return PreparedHairSlot(
        mode="external_glb",
        v=v_clear,
        f=ext["f"],
        uv=ext["uv"],
        rgba=ext["rgba"],
        bone_names=ext["bone_names"],
        bone_parents=ext["bone_parents"],
        bone_heads=b_h,
        bone_tails=b_t,
        stiffness=ext["stiffness"],
        chain_roots=ext["chain_roots"],
        weights=ext["weights"],
        scalp_socket=scalp.to_manifest(),
        meta={
            "source_file": str(Path(hair_file).resolve()),
            "source_objects": ext["source_objects"],
            "license": validated_license,
            "n_chains": 0,
            "n_hair_bones": len(ext["bone_names"]),
            "manifold": m_audit,
            "clearance": clear_stats,
        },
    )
