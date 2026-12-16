"""Stage 0-1 ComfyUI workflow orchestration and VRAM barrier for TotalHead single-CLI execution."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request

import numpy as np
import trimesh

from total_core.geometry import extract_single_exterior_shell
from total_core.paths import resolve_comfy_dir, resolve_total_comfy_dir
from total_head.gpu_lease import acquire_gpu_lease

DEFAULT_WORKFLOW_SKILL = resolve_total_comfy_dir()
DEFAULT_COMFY_INPUT_3D = resolve_comfy_dir() / "input" / "3d"


def free_comfy_vram(comfy_url: str = "http://127.0.0.1:8188") -> bool:
    """Requests ComfyUI to unload models and flush VRAM before handing GPU to HairDeck or UE 5.9."""
    url = comfy_url.rstrip("/") + "/free"
    payload = json.dumps({"unload_models": True, "free_memory": True}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except OSError:
        return False


def build_stage0_ph3_cmds(
    image_path: Path,
    work_dir: Path,
    *,
    comfy_url: str = "http://127.0.0.1:8188",
    skill_dir: Path = DEFAULT_WORKFLOW_SKILL,
) -> list[list[str]]:
    runner = str(Path(skill_dir) / "run_workflow.py")
    p1_dir = work_dir / "pass1_sheet"
    p2_dir = work_dir / "pass2_clay"
    v2_dir = work_dir / "views_v2"
    v3_dir = work_dir / "views_v3"
    return [
        [
            "uv",
            "run",
            "python",
            runner,
            "image-edit-ph3.json",
            "--url",
            comfy_url,
            "--var",
            f"input={Path(image_path).resolve()}",
            "--var",
            "prompt=2x2 orthographic turnaround character sheet (front, left, back, right) of a bald anime head with ears and neck on clean white background, delighted flat anime colors, no hair, no shadows",
            "--out",
            str(p1_dir.resolve()),
        ],
        [
            "uv",
            "run",
            "python",
            runner,
            "image-split-multiview-2x2.json",
            "--url",
            comfy_url,
            "--var",
            f"Image={p1_dir.resolve()}",
            "--out",
            str(v2_dir.resolve()),
        ],
        [
            "uv",
            "run",
            "python",
            runner,
            "image-edit-ph3.json",
            "--url",
            comfy_url,
            "--var",
            f"input={p1_dir.resolve()}",
            "--var",
            "prompt=2x2 orthographic turnaround lineless smooth NPR matte clay bust sheet (front, left, back, right) on dark charcoal background, remove painted eyelashes eyebrows and iris ink, preserve 3D eyelid shelf and ear cartilage",
            "--out",
            str(p2_dir.resolve()),
        ],
        [
            "uv",
            "run",
            "python",
            runner,
            "image-split-multiview-2x2.json",
            "--url",
            comfy_url,
            "--var",
            f"Image={p2_dir.resolve()}",
            "--out",
            str(v3_dir.resolve()),
        ],
    ]


def build_stage1_3d_cmds(
    views_v3: dict[str, Path],
    work_dir: Path,
    *,
    coarse_server_glb: str,
    comfy_url: str = "http://127.0.0.1:8188",
    skill_dir: Path = DEFAULT_WORKFLOW_SKILL,
) -> tuple[list[str], list[str]]:
    runner = str(Path(skill_dir) / "run_workflow.py")
    trellis_cmd = [
        "uv",
        "run",
        "python",
        runner,
        "3d-gen-trellis2-mv.json",
        "--url",
        comfy_url,
        "--var",
        f"front={views_v3['front']}",
        "--var",
        f"left={views_v3['left']}",
        "--var",
        f"back={views_v3['back']}",
        "--var",
        f"right={views_v3['right']}",
        "--out",
        str((work_dir / "trellis2_mv").resolve()),
    ]
    d3d_cmd = [
        "uv",
        "run",
        "python",
        runner,
        "3d-refine-direct3d-v3-mv.json",
        "--url",
        comfy_url,
        "--var",
        f"MeshPath={coarse_server_glb}",
        "--var",
        f"front={views_v3['front']}",
        "--var",
        f"left={views_v3['left']}",
        "--var",
        f"back={views_v3['back']}",
        "--var",
        f"right={views_v3['right']}",
        "--out",
        str((work_dir / "direct3d_v3_mv").resolve()),
    ]
    return trellis_cmd, d3d_cmd


def consolidate_coarse_glb_clean(
    coarse_glb: Path,
    out_glb: Path,
    *,
    allow_meshlib: bool = False,
) -> Path:
    """Removes internal shells/walls from TRELLIS.2 coarse GLB using clean-room blender_voxel by default."""
    tm = trimesh.load(coarse_glb, force="mesh", process=True)
    v = np.asarray(tm.vertices, dtype=np.float64)
    f = np.asarray(tm.faces, dtype=np.int32)
    backend = "meshlib" if allow_meshlib else "blender_voxel"
    v_clean, f_clean = extract_single_exterior_shell(
        v,
        f,
        voxel_size=0.0045,
        backend=backend,
        allow_meshlib=allow_meshlib,
    )
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    trimesh.Trimesh(vertices=v_clean, faces=f_clean, process=False).export(out_glb)
    return out_glb


def run_stage0_1_comfy_to_packet(
    image_path: Path,
    out_packet_dir: Path,
    *,
    sample_id: str,
    allow_meshlib: bool = False,
    comfy_url: str = "http://127.0.0.1:8188",
    skill_dir: Path = DEFAULT_WORKFLOW_SKILL,
    comfy_input_3d: Path = DEFAULT_COMFY_INPUT_3D,
) -> Path:
    """Runs Stage 0-1 ComfyUI cascade (P-H3 -> TRELLIS.2 MV -> blender_voxel -> Direct3D-V3 1.1 -> packet)."""
    from tools.extract_m6_stage1_packet import _find_view_image, extract_stage1_packet

    work_dir = out_packet_dir / f"_stage1_work_{os.getpid()}_{int(time.time() * 1000)}"
    runner = str(Path(skill_dir) / "run_workflow.py")
    clear_cmd = ["uv", "run", "python", runner, "system-clear-memory.json", "--url", comfy_url]

    def _newest(folder: Path, pattern: str) -> Path:
        hits = list(folder.glob(pattern))
        if not hits:
            raise FileNotFoundError(f"Expected {pattern} output in {folder}")
        return max(hits, key=lambda p: p.stat().st_mtime)

    with acquire_gpu_lease("total_head_stage1_comfy", exclusive=True):
        work_dir.mkdir(parents=True, exist_ok=True)
        cmds = build_stage0_ph3_cmds(image_path, work_dir, comfy_url=comfy_url, skill_dir=skill_dir)
        subprocess.run(cmds[0], check=True)
        p1_png = _newest(work_dir / "pass1_sheet", "*.png")
        cmds[1][cmds[1].index(f"Image={(work_dir / 'pass1_sheet').resolve()}")] = f"Image={p1_png}"
        subprocess.run(cmds[1], check=True)
        cmds[2][cmds[2].index(f"input={(work_dir / 'pass1_sheet').resolve()}")] = f"input={p1_png}"
        subprocess.run(cmds[2], check=True)
        p2_png = _newest(work_dir / "pass2_clay", "*.png")
        cmds[3][cmds[3].index(f"Image={(work_dir / 'pass2_clay').resolve()}")] = f"Image={p2_png}"
        subprocess.run(cmds[3], check=True)
        subprocess.run(clear_cmd, check=False)

        v2_dir = work_dir / "views_v2"
        v3_dir = work_dir / "views_v3"
        v3_map = {s: _find_view_image(v3_dir, s, "anime_v3") for s in ("front", "left", "back", "right")}
        staged_name = f"th_clean_{sample_id}.glb"
        trellis_cmd, d3d_cmd = build_stage1_3d_cmds(
            v3_map, work_dir, coarse_server_glb=f"3d/{staged_name}", comfy_url=comfy_url, skill_dir=skill_dir
        )
        subprocess.run(trellis_cmd, check=True)
        subprocess.run(clear_cmd, check=False)

        coarse_glb = _newest(work_dir / "trellis2_mv", "*.glb")
        clean_glb = consolidate_coarse_glb_clean(
            coarse_glb, work_dir / staged_name, allow_meshlib=allow_meshlib
        )
        comfy_input_3d.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(clean_glb, comfy_input_3d / staged_name)

        subprocess.run(d3d_cmd, check=True)
        subprocess.run(clear_cmd, check=False)
        free_comfy_vram(comfy_url)

    refined_glb = _newest(work_dir / "direct3d_v3_mv", "*.glb")
    return extract_stage1_packet(
        refined_glb,
        v2_dir,
        v3_dir,
        mint_dir=None,
        out_dir=out_packet_dir,
        sample_id=sample_id,
        allow_meshlib=allow_meshlib,
    )
