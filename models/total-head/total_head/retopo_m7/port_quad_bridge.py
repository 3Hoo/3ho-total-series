"""Python bridge to the compiled Safe-Rust `port-quadloom` (`quadloom.exe`) cross-field solver."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
VENDOR_QUADLOOM_DIR = ROOT / "vendor/port_quadloom"
DEFAULT_CLI = VENDOR_QUADLOOM_DIR / "target/release/quadloom.exe"
LEGACY_CLI = ROOT / "runs/m7_port_locked_quadloom/vendor_quadloom/target/release/quadloom.exe"


def _resolve_quadloom_cli(cli_path: Path) -> Path:
    p = Path(cli_path)
    if p.is_file():
        return p
    if p == DEFAULT_CLI:
        if LEGACY_CLI.is_file():
            return LEGACY_CLI
        if (VENDOR_QUADLOOM_DIR / "Cargo.toml").is_file():
            subprocess.run(
                ["cargo", "build", "--release", "-p", "quadloom-cli"],
                cwd=str(VENDOR_QUADLOOM_DIR),
                check=True,
            )
            if DEFAULT_CLI.is_file():
                return DEFAULT_CLI
    raise FileNotFoundError(f"Compiled port-quadloom binary not found at {p}")


@dataclass(frozen=True)
class PortQuadResult:
    vertices: np.ndarray  # float64[V, 3]
    quads: np.ndarray  # int32[F, 4]
    loop_port_vids: list[np.ndarray]  # int32[P_k] per input locked loop (including mirrored loops)
    max_port_drift: float
    report: dict


def _write_tri_obj(path: Path, vertices: np.ndarray, triangles: np.ndarray) -> None:
    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(triangles, dtype=np.int32) + 1
    v_lines = [f"v {p[0]:.9f} {p[1]:.9f} {p[2]:.9f}\n" for p in v]
    f_lines = [f"f {t[0]} {t[1]} {t[2]}\n" for t in f]
    path.write_text("".join(v_lines) + "".join(f_lines), encoding="ascii")


def _read_quad_obj(path: Path) -> tuple[np.ndarray, np.ndarray]:
    verts: list[list[float]] = []
    quads: list[list[int]] = []
    for raw in path.read_text(encoding="ascii").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if parts[0] == "v":
            verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
        elif parts[0] == "f":
            ids = [int(tok.split("/")[0]) - 1 for tok in parts[1:]]
            if len(ids) != 4:
                raise ValueError(f"Expected 100% all-quad output from port-quadloom, got {len(ids)}-gon")
            quads.append(ids)
    return np.asarray(verts, dtype=np.float64), np.asarray(quads, dtype=np.int32)


def solve_port_locked_quads(
    vertices: np.ndarray,
    triangles: np.ndarray,
    *,
    locked_loops: list[dict] | tuple[dict, ...] = (),
    seam_edges: np.ndarray | list[list[int]] = (),
    sharp_edges: np.ndarray | list[list[int]] = (),
    sizing_spheres: list[dict] | tuple[dict, ...] = (),
    target_quads: int = 2100,
    mirror_x: bool = True,
    use_angle: bool = False,
    angle_deg: float = 35.0,
    adaptivity: float = 0.65,
    smoothing: int = 24,
    attempts: int = 4,
    cli_path: Path = DEFAULT_CLI,
) -> PortQuadResult:
    cli_path = _resolve_quadloom_cli(cli_path)

    v_in = np.asarray(vertices, dtype=np.float64)
    t_in = np.asarray(triangles, dtype=np.int32)
    if v_in.ndim != 2 or v_in.shape[1] != 3 or t_in.ndim != 2 or t_in.shape[1] != 3:
        raise ValueError("Invalid triangle mesh dimensions for solve_port_locked_quads")

    spec = {
        "seam_edges": [[int(a), int(b)] for a, b in seam_edges],
        "sharp_edges": [[int(a), int(b)] for a, b in sharp_edges],
        "locked_loops": [
            {
                "ports": [[float(c) for c in pt] for pt in np.asarray(lp["ports"], dtype=np.float64)],
                "closed": bool(lp.get("closed", True)),
            }
            for lp in locked_loops
        ],
        "sizing_spheres": [
            {
                "center": [float(c) for c in sp["center"]],
                "radius": float(sp["radius"]),
                "scale": float(sp["scale"]),
            }
            for sp in sizing_spheres
        ],
    }

    quad_cfg = {
        "enabled": True,
        "target_quads": int(target_quads),
        "adaptivity": float(adaptivity),
        "smoothing": int(smoothing),
        "attempts": int(attempts),
    }
    feat_cfg = {
        "use_angle": bool(use_angle),
        "angle_deg": float(angle_deg),
    }
    sym_cfg = {
        "x": bool(mirror_x),
        "y": False,
        "z": False,
        "auto_detect": False,
        "keep_negative": False,
    }
    remesh_cfg = {
        "enabled": True,
        "adaptive": True,
        "min_mult": 0.25,
        "max_mult": 1.0,
    }

    with tempfile.TemporaryDirectory(prefix="port_quadloom_") as tmp:
        tdir = Path(tmp)
        in_obj = tdir / "input.obj"
        out_obj = tdir / "output.obj"
        spec_json = tdir / "port_spec.json"
        _write_tri_obj(in_obj, v_in, t_in)
        spec_json.write_text(json.dumps(spec), encoding="utf-8")

        cmd = [
            str(cli_path),
            "run",
            str(in_obj),
            str(out_obj),
            "--port-spec",
            str(spec_json),
            "--quad",
            json.dumps(quad_cfg),
            "--features",
            json.dumps(feat_cfg),
            "--symmetry",
            json.dumps(sym_cfg),
            "--remesh",
            json.dumps(remesh_cfg),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(
                f"port-quadloom failed (exit {proc.returncode}):\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
            )
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        if report.get("quad_error"):
            raise RuntimeError(f"port-quadloom quad stage failed: {report['quad_error']}")
        q_verts, q_faces = _read_quad_obj(out_obj)

    tree = cKDTree(q_verts)
    loop_vids: list[np.ndarray] = []
    max_drift = 0.0
    for lp in locked_loops:
        pts = np.asarray(lp["ports"], dtype=np.float64)
        dists, vids = tree.query(pts, k=1)
        max_drift = max(max_drift, float(np.max(dists)) if len(dists) else 0.0)
        if len(np.unique(vids)) != len(pts):
            raise RuntimeError(
                f"Port bijection lost on locked loop ({len(np.unique(vids))} unique vs {len(pts)} ports, max_drift={max_drift:.6f})"
            )
        if len(dists) and float(np.max(dists)) < 1.0e-7:
            q_verts[vids] = pts
        loop_vids.append(vids.astype(np.int32))

    return PortQuadResult(
        vertices=q_verts,
        quads=q_faces,
        loop_port_vids=loop_vids,
        max_port_drift=max_drift,
        report=report,
    )
