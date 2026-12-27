"""Portable live Pixel Composer bridge (MIT) feeding Pixel Composer VFX into Total Pixel FrameSets.

Never hardcodes personal install paths. Resolves `pixel_composer_mcp` via:
  1) already importable package
  2) explicit `pxc_mcp_dir` argument
  3) environment variables `PXC_MCP_SRC` / `PXC_MCP_DIR`
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
import os
from pathlib import Path
import sys
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from total_pixel.frames import Frame, FrameSet, PROJECTION_PRESETS
from total_pixel.hd2d import HD2DSpec, bake_hd2d_bundle, derive_volume_height
from total_pixel.qa import check_hd2d, check_sheet
from total_pixel.style import PixelStyleSpec, STYLE_PRESETS


@dataclass(frozen=True)
class PXCVFXPreset:
    """Metadata for a 60f@24fps -> 30f@12fps live Pixel Composer VFX preset."""

    id: str
    label: str
    width: int
    height: int
    frames: int
    fps: int
    ground_y: int
    cx: int
    style_name: str
    alpha_threshold: int = 56
    emit_luma_threshold: int = 215
    normal_strength: float = 2.6
    beats: tuple[int, int, int, int, int, int] = (3, 6, 8, 12, 18, 24)


PXC_VFX_PRESETS: dict[str, PXCVFXPreset] = {
    "dnf_hellfire_burst": PXCVFXPreset(
        id="dnf_hellfire_burst",
        label="DNF Action\nHellfire Burst (PXC)",
        width=128, height=160, frames=60, fps=24, ground_y=144, cx=64,
        style_name="dnf_action", alpha_threshold=56, emit_luma_threshold=205, normal_strength=2.6,
        beats=(3, 6, 8, 12, 18, 24),
    ),
    "maplestory_starlight_pillar": PXCVFXPreset(
        id="maplestory_starlight_pillar",
        label="MapleStory SD\nStarlight Pillar (PXC)",
        width=128, height=160, frames=60, fps=24, ground_y=144, cx=64,
        style_name="maplestory_sd", alpha_threshold=56, emit_luma_threshold=215, normal_strength=2.2,
        beats=(3, 6, 8, 12, 18, 24),
    ),
    "crosscode_frost_spikes": PXCVFXPreset(
        id="crosscode_frost_spikes",
        label="CrossCode 16-bit\nFrost Spikes (PXC)",
        width=128, height=160, frames=60, fps=24, ground_y=144, cx=64,
        style_name="crosscode_16bit", alpha_threshold=112, emit_luma_threshold=228, normal_strength=2.8,
        beats=(3, 6, 8, 12, 19, 24),
    ),
    "metalslug_volumetric_blast": PXCVFXPreset(
        id="metalslug_volumetric_blast",
        label="Metal Slug Shaded\nVolumetric Blast (PXC)",
        width=128, height=160, frames=60, fps=24, ground_y=144, cx=64,
        style_name="metal_slug_shaded", alpha_threshold=56, emit_luma_threshold=210, normal_strength=2.8,
        beats=(3, 6, 8, 13, 19, 25),
    ),
}


def resolve_pxc_mcp_src(pxc_mcp_dir: str | Path | None = None) -> Path | None:
    """Locate `pixel_composer_mcp` source directory portably (zero personal paths)."""
    candidates: list[Path] = []
    if pxc_mcp_dir is not None:
        p = Path(pxc_mcp_dir)
        candidates.extend([p / "src", p])
    for env_key in ("PXC_MCP_SRC", "PXC_MCP_DIR"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            p = Path(raw)
            candidates.extend([p / "src", p])
    for cand in candidates:
        if (cand / "pixel_composer_mcp" / "__init__.py").is_file():
            return cand.resolve()
    return None


def import_pxc_modules(pxc_mcp_dir: str | Path | None = None) -> tuple[Any, Any]:
    """Import `(pixel_composer_mcp.app, pixel_composer_mcp.graph)` without requiring the MCP server deps."""
    import importlib
    import types

    try:
        pxc_app = importlib.import_module("pixel_composer_mcp.app")
        pxc_graph = importlib.import_module("pixel_composer_mcp.graph")
        return pxc_app, pxc_graph
    except ImportError:
        src = resolve_pxc_mcp_src(pxc_mcp_dir)
        if src is not None:
            pkg_dir = src / "pixel_composer_mcp"
            # Avoid triggering pixel_composer_mcp/__init__.py -> server.py (which pulls in `mcp`).
            if "pixel_composer_mcp" not in sys.modules:
                pkg = types.ModuleType("pixel_composer_mcp")
                pkg.__path__ = [str(pkg_dir)]  # type: ignore[attr-defined]
                pkg.__package__ = "pixel_composer_mcp"
                sys.modules["pixel_composer_mcp"] = pkg
            pxc_app = importlib.import_module("pixel_composer_mcp.app")
            pxc_graph = importlib.import_module("pixel_composer_mcp.graph")
            return pxc_app, pxc_graph
    raise ImportError(
        "pixel_composer_mcp not found. Set PXC_MCP_DIR (or pass --pxc-mcp-dir) to a local MIT "
        "pixel-composer-mcp checkout to run live Pixel Composer VFX builds."
    )


def derive_vfx_channels(
    raw_sheet_rgba: np.ndarray | Image.Image | Path | str,
    frame_w: int,
    frame_h: int,
    frame_count: int,
    *,
    alpha_threshold: int = 56,
    emit_luma_threshold: int = 215,
    ms: int = 83,
    pivot: tuple[int, int] | None = None,
    cols: int | None = None,
    tags: dict[str, tuple[int, int]] | None = None,
) -> FrameSet:
    """Ingest a raw Pixel Composer RGBA sheet and derive volumetric height, emit, and part_id channels."""
    if isinstance(raw_sheet_rgba, (str, Path)):
        with Image.open(raw_sheet_rgba) as im:
            sheet = np.asarray(im.convert("RGBA"), dtype=np.uint8)
    elif isinstance(raw_sheet_rgba, Image.Image):
        sheet = np.asarray(raw_sheet_rgba.convert("RGBA"), dtype=np.uint8)
    else:
        sheet = np.asarray(raw_sheet_rgba, dtype=np.uint8)

    sh, sw = sheet.shape[:2]
    grid_cols = cols if cols is not None else max(1, sw // frame_w)
    pv = pivot if pivot is not None else (frame_w // 2, frame_h - 16)
    frames: list[Frame] = []

    for idx in range(frame_count):
        r, c = divmod(idx, grid_cols)
        y0, y1 = r * frame_h, (r + 1) * frame_h
        x0, x1 = c * frame_w, (c + 1) * frame_w
        cell = sheet[y0:y1, x0:x1].copy()
        opaque = cell[:, :, 3] >= alpha_threshold

        luma = (
            0.299 * cell[:, :, 0].astype(np.float32)
            + 0.587 * cell[:, :, 1].astype(np.float32)
            + 0.114 * cell[:, :, 2].astype(np.float32)
        )
        # Emit ramps smoothly above emit_luma_threshold so dark smoke stays lit by dynamic HD-2D lights
        denom = max(1.0, 255.0 - float(emit_luma_threshold))
        emit_f = np.where(opaque, np.clip((luma - float(emit_luma_threshold)) / denom, 0.0, 1.0), 0.0)
        emit_u8 = np.clip(np.round(emit_f * 255.0), 0, 255).astype(np.uint8)

        # Rounded dome volume height blended with luminance, Gaussian-smoothed inside silhouette
        if opaque.any():
            dome = derive_volume_height(opaque).astype(np.float32) / 255.0
            blended = np.where(opaque, np.clip(0.78 * dome + 0.22 * (luma / 255.0), 0.0, 1.0) * 255.0, 0.0)
            sm = np.asarray(
                Image.fromarray(np.round(blended).astype(np.uint8), mode="L").filter(ImageFilter.GaussianBlur(radius=1.8)),
                dtype=np.uint8,
            )
            height_u8 = np.where(opaque, sm, 0).astype(np.uint8)
        else:
            height_u8 = np.zeros((frame_h, frame_w), dtype=np.uint8)

        pid_u8 = np.where(opaque, np.where(emit_u8 >= 120, 2, 1), 0).astype(np.uint8)
        frames.append(
            Frame(
                base=cell,
                height=height_u8,
                part_id=pid_u8,
                emit=emit_u8,
                ms=ms,
                pivot=pv,
                meta={"backend": "pixel_composer"},
            )
        )

    return FrameSet(
        frames=frames,
        width=frame_w,
        height=frame_h,
        pivot=pv,
        tags=dict(tags) if tags else {"vfx": (0, frame_count - 1)},
        projection=PROJECTION_PRESETS["side_scroll"],
    )


EXPORT_TAIL_NODES: dict[str, tuple[str, int, int]] = {
    "sheet_raw": ("Node_Render_Sprite_Sheet", 1440, 0),
    "png_raw": ("Node_Export", 1640, 0),
    "gif_raw": ("Node_Export", 1640, 120),
}


def _wire_raw_export_tail(g: Any, front: str, raw_sheet_path: Path, raw_gif_path: Path, fps: int, frame_step: int, cols: int) -> None:
    """Wire raw un-posterized RGBA sheet + GIF (2-pass timeline render invariant)."""
    g.link(front, "sheet_raw", 0).set("sheet_raw", 3, 2).set("sheet_raw", 4, cols).set("sheet_raw", 2, frame_step)
    g.link("sheet_raw", "png_raw", 0).set("png_raw", 1, str(raw_sheet_path))
    g.link(front, "gif_raw", 0).set("gif_raw", 1, str(raw_gif_path)).set("gif_raw", 3, 2) \
        .set("gif_raw", 8, max(1, fps // frame_step)).set("gif_raw", 14, frame_step)


def _populate_dnf_hellfire(g: Any, p: PXCVFXPreset, pxc_graph: Any) -> str:
    color, emitter, switch = pxc_graph.color, pxc_graph.emitter, pxc_graph.switch
    GROUND, CX = p.ground_y, p.cx
    g.add({
        "blob": ("Node_Shape", 0, 0), "soft": ("Node_Blur", 160, 0), "dot": ("Node_Shape", 0, 160),
        "tongue": ("Node_Shape", 0, 480), "tongsoft": ("Node_Blur", 160, 480),
        "glow": ("Node_Shape", 0, 320), "glowsoft": ("Node_Blur", 160, 320),
        "smoke": ("Node_Particle", 320, 0), "hold": ("Node_Particle", 480, 0), "core": ("Node_Particle", 640, 0),
        "sparks": ("Node_Particle", 800, 0), "inL": ("Node_Particle", 960, 0), "inR": ("Node_Particle", 960, 160),
        "blast": ("Node_Particle", 480, 160), "flash": ("Node_Particle", 960, 320),
        **EXPORT_TAIL_NODES,
    })
    g.dim("blob", 0, [32, 32]).set("blob", 17, [0.3, 0.3]).set("blob", 2, "Ellipse").set("blob", 1, 0).set("blob", 6, True)
    g.link("blob", "soft", 0).set("soft", 1, 4)
    g.dim("tongue", 0, [24, 40]).set("tongue", 17, [0.28, 0.4]).set("tongue", 2, "Ellipse").set("tongue", 1, 0).set("tongue", 6, True)
    g.link("tongue", "tongsoft", 0).set("tongsoft", 1, 4)
    g.dim("dot", 0, [6, 6]).set("dot", 17, [0.35, 0.35]).set("dot", 2, "Ellipse").set("dot", 1, 0).set("dot", 6, True)

    g.set("glow", 2, "Ellipse").set("glow", 1, 0).set("glow", 6, True).set("glow", 15, 1)
    g.set("glow", 16, [CX, GROUND], absolute=True).set("glow", 10, color(255, 145, 55))
    g.anim("glow", 17, [(0, [32, 4]), (11, [6, 2]), (12, [40, 5]), (16, [42, 6]), (26, [12, 2]), (30, [0, 0])], absolute=True)
    g.link("glow", "glowsoft", 0).anim("glowsoft", 1, [(0, 6), (11, 2), (12, 6)])

    FIRE = [(0, (255, 252, 232)), (0.2, (255, 210, 80)), (0.45, (255, 118, 32)), (0.72, (217, 50, 38)), (1, (118, 22, 28))]
    emitter(g, "smoke", "soft", "glowsoft", spawn=switch(18, 52), amount=[2, 3], area=[CX, 122, 18, 14],
            life=[16, 24], direction=[80, 100], speed=[0.5, 1.1], speed_curve=[(0, 1), (1, 0.45)],
            size=[1.0, 1.45], size_curve=[(0, 0.6), (1, 1.3)],
            colors=[(0, (124, 90, 92)), (1, (54, 44, 52))], alpha_curve=[(0, 0), (0.25, 0.7), (1, 0)])
    emitter(g, "hold", "tongsoft", "smoke", spawn=switch(16, 36), amount=[3, 4], area=[CX, 141, 18, 2],
            life=[10, 16], direction=[82, 98], speed=[4.5, 8], speed_curve=[(0, 1), (1, 0.3)],
            size=[0.65, 1.0], size_curve=[(0, 0.5), (0.3, 1.05), (1, 0.3)],
            colors=FIRE, alpha_curve=[(0, 1), (0.75, 0.9), (1, 0)])
    emitter(g, "blast", "soft", "hold", spawn=switch(12, 14), amount=[10, 12], area=[CX, 140, 4, 2],
            life=[10, 14], direction=[15, 165], speed=[10, 13], speed_curve=[(0, 1), (0.3, 0.25), (1, 0.05)],
            size=[0.75, 1.1], size_curve=[(0, 0.6), (0.3, 1.15), (1, 0.3)],
            colors=FIRE, alpha_curve=[(0, 1), (0.6, 0.9), (1, 0)])
    emitter(g, "core", "tongsoft", "blast", spawn=switch(12, 14), amount=[24, 28], area=[CX, 143, 12, 2],
            life=[8, 13], direction=[80, 100], speed=[11, 24], speed_curve=[(0, 1), (0.5, 0.35), (1, 0.15)],
            size=[0.95, 1.35], size_curve=[(0, 0.5), (0.25, 1.2), (1, 0.35)],
            colors=FIRE, alpha_curve=[(0, 1), (0.6, 0.9), (1, 0)])
    emitter(g, "sparks", "dot", "core", spawn=switch(12, 18), amount=[4, 6], area=[CX, 139, 12, 4],
            life=[28, 44], direction=[70, 110], speed=[3.5, 6], speed_curve=[(0, 1), (1, 0.4)],
            size=[0.7, 1.0], size_curve=[(0, 1), (1, 0.6)],
            colors=[(0, (255, 252, 224)), (0.5, (255, 168, 48)), (1, (217, 50, 38))],
            alpha_curve=[(0, 1), (0.8, 1), (1, 0)], gravity=[0.32, 0.44])
    conv = dict(spawn=switch(0, 9), amount=[1, 2], life=[9, 11], speed=[3.5, 4.0],
                speed_curve=[(0, 0.4), (1, 1)], size=[0.6, 0.9], size_curve=[(0, 0.6), (1, 1)],
                colors=[(0, (255, 130, 48)), (1, (255, 244, 180))], alpha_curve=[(0, 0), (0.2, 1), (0.85, 1), (1, 0)])
    emitter(g, "inL", "dot", "sparks", area=[CX - 32, 141, 6, 3], direction=[0, 0], **conv)
    emitter(g, "inR", "dot", "inL", area=[CX + 32, 141, 6, 3], direction=[180, 180], **conv)
    emitter(g, "flash", "soft", "inR", spawn=switch(12, 14), amount=[1, 1], area=[CX, 134, 0, 0],
            life=[4, 4], direction=[90, 90], speed=[0, 0], speed_curve=[(0, 1), (1, 1)],
            size=[2.2, 2.2], size_curve=[(0, 0.7), (0.4, 1), (1, 1)],
            colors=[(0, (255, 255, 245)), (1, (255, 224, 128))], alpha_curve=[(0, 1), (1, 0)])
    return "flash"


def _populate_maplestory_starlight(g: Any, p: PXCVFXPreset, pxc_graph: Any) -> str:
    color, emitter, switch = pxc_graph.color, pxc_graph.emitter, pxc_graph.switch
    GROUND, CX = p.ground_y, p.cx
    g.add({
        "blob": ("Node_Shape", 0, 0), "soft": ("Node_Blur", 160, 0), "dot": ("Node_Shape", 0, 160),
        "beam": ("Node_Shape", 0, 480), "beamsoft": ("Node_Blur", 160, 480),
        "glow": ("Node_Shape", 0, 320), "glowsoft": ("Node_Blur", 160, 320),
        "mist": ("Node_Particle", 320, 0), "pillar": ("Node_Particle", 480, 0),
        "wave": ("Node_Particle", 640, 0), "stars": ("Node_Particle", 800, 0),
        "inL": ("Node_Particle", 960, 0), "inR": ("Node_Particle", 960, 160),
        "flash": ("Node_Particle", 960, 320),
        **EXPORT_TAIL_NODES,
    })
    g.dim("blob", 0, [30, 30]).set("blob", 17, [0.32, 0.32]).set("blob", 2, "Ellipse").set("blob", 1, 0).set("blob", 6, True)
    g.link("blob", "soft", 0).set("soft", 1, 4)
    g.dim("beam", 0, [22, 46]).set("beam", 17, [0.30, 0.42]).set("beam", 2, "Ellipse").set("beam", 1, 0).set("beam", 6, True)
    g.link("beam", "beamsoft", 0).set("beamsoft", 1, 4)
    g.dim("dot", 0, [6, 6]).set("dot", 17, [0.35, 0.35]).set("dot", 2, "Ellipse").set("dot", 1, 0).set("dot", 6, True)

    g.set("glow", 2, "Ellipse").set("glow", 1, 0).set("glow", 6, True).set("glow", 15, 1)
    g.set("glow", 16, [CX, GROUND], absolute=True).set("glow", 10, color(112, 232, 255))
    g.anim("glow", 17, [(0, [34, 4]), (11, [6, 2]), (12, [44, 6]), (24, [38, 5]), (42, [18, 3]), (54, [0, 0])], absolute=True)
    g.link("glow", "glowsoft", 0).anim("glowsoft", 1, [(0, 6), (11, 2), (12, 5)])

    STAR = [(0, (255, 252, 245)), (0.25, (118, 242, 255)), (0.55, (240, 108, 175)), (0.85, (112, 118, 232)), (1, (64, 52, 138))]
    emitter(g, "mist", "soft", "glowsoft", spawn=switch(16, 48), amount=[2, 3], area=[CX, 128, 22, 12],
            life=[16, 22], direction=[75, 105], speed=[0.8, 1.8], speed_curve=[(0, 1), (1, 0.4)],
            size=[0.9, 1.3], size_curve=[(0, 0.5), (1, 1.2)],
            colors=[(0, (148, 212, 255)), (1, (198, 132, 238))], alpha_curve=[(0, 0), (0.25, 0.65), (1, 0)])
    emitter(g, "pillar", "beamsoft", "mist", spawn=switch(12, 22), amount=[12, 16], area=[CX, 142, 10, 2],
            life=[10, 15], direction=[86, 94], speed=[11, 20], speed_curve=[(0, 1), (0.5, 0.35), (1, 0.1)],
            size=[0.85, 1.25], size_curve=[(0, 0.6), (0.3, 1.15), (1, 0.35)],
            colors=STAR, alpha_curve=[(0, 1), (0.7, 0.9), (1, 0)])
    emitter(g, "wave", "soft", "pillar", spawn=switch(12, 14), amount=[8, 10], area=[CX, 140, 6, 2],
            life=[12, 16], direction=[10, 170], speed=[8, 12], speed_curve=[(0, 1), (0.4, 0.2), (1, 0.05)],
            size=[0.6, 0.9], size_curve=[(0, 0.5), (0.3, 1.0), (1, 0.25)],
            colors=[(0, (255, 212, 92)), (0.5, (118, 242, 255)), (1, (240, 108, 175))],
            alpha_curve=[(0, 1), (0.7, 0.9), (1, 0)])
    emitter(g, "stars", "dot", "wave", spawn=switch(12, 42), amount=[3, 4], area=[CX, 118, 26, 24],
            life=[14, 24], direction=[65, 115], speed=[2.5, 5.2], speed_curve=[(0, 1), (1, 0.35)],
            size=[0.65, 1.05], size_curve=[(0, 0.4), (0.45, 1.15), (1, 0.2)],
            colors=[(0, (255, 252, 240)), (0.4, (255, 212, 92)), (0.7, (118, 242, 255)), (1, (240, 108, 175))],
            alpha_curve=[(0, 1), (0.8, 1), (1, 0)], gravity=[-0.08, -0.02])
    conv = dict(spawn=switch(0, 9), amount=[2, 2], life=[9, 11], speed=[3.6, 4.2],
                speed_curve=[(0, 0.4), (1, 1)], size=[0.65, 0.95], size_curve=[(0, 0.6), (1, 1)],
                colors=[(0, (118, 242, 255)), (1, (255, 246, 200))], alpha_curve=[(0, 0), (0.2, 1), (0.85, 1), (1, 0)])
    emitter(g, "inL", "dot", "stars", area=[CX - 34, 141, 6, 4], direction=[0, 0], **conv)
    emitter(g, "inR", "dot", "inL", area=[CX + 34, 141, 6, 4], direction=[180, 180], **conv)
    emitter(g, "flash", "soft", "inR", spawn=switch(12, 14), amount=[1, 1], area=[CX, 132, 0, 0],
            life=[4, 4], direction=[90, 90], speed=[0, 0], speed_curve=[(0, 1), (1, 1)],
            size=[2.4, 2.4], size_curve=[(0, 0.7), (0.4, 1.05), (1, 1)],
            colors=[(0, (255, 255, 255)), (1, (220, 200, 255))], alpha_curve=[(0, 1), (1, 0)])
    return "flash"


def _populate_crosscode_frost_spikes(g: Any, p: PXCVFXPreset, pxc_graph: Any) -> str:
    color, emitter, switch = pxc_graph.color, pxc_graph.emitter, pxc_graph.switch
    GROUND, CX = p.ground_y, p.cx
    BASE = GROUND + 2
    LEAD = [(0, None), (11, None), (12, 0.5), (13, 0.88), (14, 1)]
    TRAIL = [(0, None), (11, None), (12, 0.25), (13, 0.7), (14, 0.95), (15, 1)]
    SPIKES = [(64, 11, 118, 0, LEAD), (46, 8, 84, -10, TRAIL), (83, 8, 92, 12, TRAIL),
              (32, 6, 52, -14, TRAIL), (98, 6, 58, 14, TRAIL)]
    CRUMBLE = [(35, 1), (37, 0.55), (38, 0.25), (39, None)]
    OFF = ([0, 220], [4, 230], [-4, 230])
    LIGHT, DARK = (218, 246, 255), (84, 168, 224)

    faces = {f"s{i}{side}": ("Node_Shape", 320 + 160 * i, 480 + 160 * j)
             for i in range(len(SPIKES)) for j, side in enumerate("ab")}
    g.add({
        "blob": ("Node_Shape", 0, 0), "soft": ("Node_Blur", 160, 0), "dot": ("Node_Shape", 0, 160),
        "shard": ("Node_Shape", 0, 480), "glow": ("Node_Shape", 0, 320), "glowsoft": ("Node_Blur", 160, 320),
        **faces,
        "chips": ("Node_Particle", 320, 0), "glints": ("Node_Particle", 480, 0), "shards": ("Node_Particle", 640, 0),
        "mist": ("Node_Particle", 800, 0), "inL": ("Node_Particle", 960, 0), "inR": ("Node_Particle", 960, 160),
        "flash": ("Node_Particle", 960, 320),
        **EXPORT_TAIL_NODES,
    })
    g.dim("blob", 0, [32, 32]).set("blob", 17, [0.3, 0.3]).set("blob", 2, "Ellipse").set("blob", 1, 0).set("blob", 6, True)
    g.link("blob", "soft", 0).set("soft", 1, 4)
    g.dim("dot", 0, [6, 6]).set("dot", 17, [0.35, 0.35]).set("dot", 2, "Ellipse").set("dot", 1, 0).set("dot", 6, True)
    g.dim("shard", 0, [8, 12]).set("shard", 2, "Triangle").set("shard", 1, 0).set("shard", 6, True).set("shard", 15, 2)
    g.set("shard", 32, [4, 0], absolute=True).set("shard", 33, [0, 12], absolute=True).set("shard", 35, [8, 9], absolute=True)

    g.set("glow", 2, "Ellipse").set("glow", 1, 0).set("glow", 6, True).set("glow", 15, 1)
    g.set("glow", 16, [CX, GROUND], absolute=True).set("glow", 10, color(168, 232, 245))
    g.anim("glow", 17, [(0, [30, 4]), (11, [5, 2]), (12, [44, 5]), (36, [44, 5]), (48, [30, 4]), (59, [8, 2])], absolute=True)
    g.link("glow", "glowsoft", 0).anim("glowsoft", 1, [(0, 6), (11, 2), (12, 4)])

    prev = "glowsoft"
    for i, (bx, hw, h, lean, rise) in enumerate(SPIKES):
        mid = round(bx + lean * 0.3)
        keys = [*rise, *CRUMBLE]
        for side, (foot, col) in {"a": (bx - hw, LIGHT), "b": (bx + hw, DARK)}.items():
            key = f"s{i}{side}"
            g.set(key, 2, "Triangle").set(key, 15, 2).set(key, 6, True).set(key, 10, color(*col))
            g.set(key, 1, 2).link(prev, key, 46)
            g.anim(key, 32, [(f, OFF[0] if k is None else [foot, BASE]) for f, k in keys], absolute=True)
            g.anim(key, 33, [(f, OFF[1] if k is None else [round(mid + (bx + lean - mid) * k), round(BASE - (BASE - GROUND + h) * k)]) for f, k in keys], absolute=True)
            g.anim(key, 35, [(f, OFF[2] if k is None else [mid, BASE]) for f, k in keys], absolute=True)
            prev = key

    ICE = [(0, (255, 255, 255)), (0.4, (176, 238, 245)), (0.75, (92, 168, 212)), (1, (48, 102, 152))]
    emitter(g, "chips", "shard", prev, spawn=switch(12, 14), amount=[3, 4], area=[CX, 138, 22, 3],
            life=[16, 24], direction=[70, 110], speed=[4, 6.5], speed_curve=[(0, 1), (1, 0.6)],
            size=[0.7, 1.0], size_curve=[(0, 1), (1, 0.8)], colors=ICE, alpha_curve=[(0, 1), (0.8, 1), (1, 0)],
            gravity=[0.35, 0.45], rotation=[0, 360], spin=[-15, 15])
    emitter(g, "glints", "dot", "chips", spawn=switch(16, 35), amount=[1, 2], area=[CX, 100, 26, 30],
            life=[3, 5], direction=[90, 90], speed=[0, 0], speed_curve=[(0, 1), (1, 1)],
            size=[0.6, 0.9], size_curve=[(0, 0.3), (0.5, 1.2), (1, 0.3)],
            colors=[(0, (255, 255, 255)), (1, (210, 248, 255))], alpha_curve=[(0, 1), (1, 1)])
    emitter(g, "shards", "shard", "glints", spawn=switch(36, 39), amount=[6, 8], area=[CX, 104, 24, 28],
            life=[18, 24], direction=[20, 160], speed=[3.5, 6.5], speed_curve=[(0, 1), (1, 0.5)],
            size=[0.7, 1.1], size_curve=[(0, 1), (1, 0.45)], colors=ICE, alpha_curve=[(0, 1), (0.8, 1), (1, 0)],
            gravity=[0.4, 0.55], rotation=[0, 360], spin=[-18, 18])
    emitter(g, "mist", "soft", "shards", spawn=switch(36, 48), amount=[2, 3], area=[CX, 130, 22, 10],
            life=[12, 18], direction=[75, 105], speed=[0.5, 1.2], speed_curve=[(0, 1), (1, 0.4)],
            size=[0.9, 1.3], size_curve=[(0, 0.6), (1, 1.25)],
            colors=[(0, (210, 248, 255)), (1, (112, 186, 212))], alpha_curve=[(0, 0), (0.25, 0.6), (1, 0)])
    conv = dict(spawn=switch(0, 9), amount=[1, 2], life=[9, 11], speed=[3.4, 3.8],
                speed_curve=[(0, 0.4), (1, 1)], size=[0.6, 0.9], size_curve=[(0, 0.6), (1, 1)],
                colors=[(0, (112, 232, 214)), (1, (242, 250, 255))], alpha_curve=[(0, 0), (0.2, 1), (0.85, 1), (1, 0)])
    emitter(g, "inL", "dot", "mist", area=[CX - 30, 141, 6, 3], direction=[0, 0], **conv)
    emitter(g, "inR", "dot", "inL", area=[CX + 30, 141, 6, 3], direction=[180, 180], **conv)
    emitter(g, "flash", "soft", "inR", spawn=switch(12, 14), amount=[1, 1], area=[CX, 132, 0, 0],
            life=[3, 3], direction=[90, 90], speed=[0, 0], speed_curve=[(0, 1), (1, 1)],
            size=[2.0, 2.0], size_curve=[(0, 0.7), (0.4, 1), (1, 1)],
            colors=[(0, (255, 255, 255)), (1, (176, 238, 245))], alpha_curve=[(0, 1), (1, 0)])
    return "flash"


def _populate_metalslug_blast(g: Any, p: PXCVFXPreset, pxc_graph: Any) -> str:
    color, emitter, switch = pxc_graph.color, pxc_graph.emitter, pxc_graph.switch
    GROUND, CX = p.ground_y, p.cx
    g.add({
        "blob": ("Node_Shape", 0, 0), "soft": ("Node_Blur", 160, 0), "dot": ("Node_Shape", 0, 160),
        "glow": ("Node_Shape", 0, 320), "glowsoft": ("Node_Blur", 160, 320),
        "smoke": ("Node_Particle", 320, 0), "billow": ("Node_Particle", 480, 0),
        "core": ("Node_Particle", 640, 0), "ground": ("Node_Particle", 800, 0),
        "debris": ("Node_Particle", 960, 0), "flash": ("Node_Particle", 960, 160),
        **EXPORT_TAIL_NODES,
    })
    g.dim("blob", 0, [36, 36]).set("blob", 17, [0.34, 0.34]).set("blob", 2, "Ellipse").set("blob", 1, 0).set("blob", 6, True)
    g.link("blob", "soft", 0).set("soft", 1, 4)
    g.dim("dot", 0, [6, 6]).set("dot", 17, [0.35, 0.35]).set("dot", 2, "Ellipse").set("dot", 1, 0).set("dot", 6, True)

    g.set("glow", 2, "Ellipse").set("glow", 1, 0).set("glow", 6, True).set("glow", 15, 1)
    g.set("glow", 16, [CX, GROUND], absolute=True).set("glow", 10, color(217, 168, 72))
    g.anim("glow", 17, [(0, [14, 3]), (8, [6, 2]), (9, [42, 6]), (20, [36, 5]), (36, [14, 3]), (44, [0, 0])], absolute=True)
    g.link("glow", "glowsoft", 0).anim("glowsoft", 1, [(0, 4), (9, 6)])

    SMOKE = [(0, (148, 128, 98)), (0.35, (108, 102, 88)), (0.7, (74, 72, 64)), (1, (42, 42, 38))]
    BLAST = [(0, (255, 250, 212)), (0.2, (255, 200, 72)), (0.5, (212, 104, 42)), (0.78, (132, 56, 34)), (1, (68, 56, 48))]
    emitter(g, "smoke", "soft", "glowsoft", spawn=switch(12, 46), amount=[3, 4], area=[CX, 118, 24, 18],
            life=[22, 32], direction=[70, 110], speed=[1.0, 2.2], speed_curve=[(0, 1), (1, 0.35)],
            size=[1.2, 1.75], size_curve=[(0, 0.65), (0.4, 1.25), (1, 1.4)],
            colors=SMOKE, alpha_curve=[(0, 0), (0.2, 0.85), (1, 0)])
    emitter(g, "ground", "soft", "smoke", spawn=switch(9, 13), amount=[12, 14], area=[CX, 140, 8, 2],
            life=[12, 18], direction=[5, 175], speed=[7, 13], speed_curve=[(0, 1), (0.35, 0.25), (1, 0.05)],
            size=[0.8, 1.2], size_curve=[(0, 0.6), (0.35, 1.2), (1, 0.4)],
            colors=BLAST, alpha_curve=[(0, 1), (0.65, 0.9), (1, 0)])
    emitter(g, "billow", "soft", "ground", spawn=switch(9, 18), amount=[8, 10], area=[CX, 132, 14, 10],
            life=[16, 24], direction=[65, 115], speed=[4, 11], speed_curve=[(0, 1), (0.45, 0.35), (1, 0.1)],
            size=[1.0, 1.55], size_curve=[(0, 0.55), (0.35, 1.2), (1, 0.7)],
            colors=BLAST, alpha_curve=[(0, 1), (0.7, 0.9), (1, 0)])
    emitter(g, "core", "soft", "billow", spawn=switch(9, 13), amount=[14, 18], area=[CX, 130, 8, 6],
            life=[9, 14], direction=[75, 105], speed=[6, 15], speed_curve=[(0, 1), (0.4, 0.3), (1, 0.1)],
            size=[1.0, 1.4], size_curve=[(0, 0.6), (0.3, 1.15), (1, 0.4)],
            colors=[(0, (255, 252, 224)), (0.35, (255, 206, 78)), (0.75, (212, 104, 42)), (1, (118, 48, 32))],
            alpha_curve=[(0, 1), (0.7, 0.9), (1, 0)])
    emitter(g, "debris", "dot", "core", spawn=switch(9, 15), amount=[5, 7], area=[CX, 134, 14, 4],
            life=[26, 44], direction=[45, 135], speed=[5, 9], speed_curve=[(0, 1), (1, 0.55)],
            size=[0.8, 1.25], size_curve=[(0, 1), (1, 0.65)],
            colors=[(0, (255, 240, 168)), (0.45, (199, 98, 44)), (1, (64, 58, 50))],
            alpha_curve=[(0, 1), (0.85, 1), (1, 0)], gravity=[0.42, 0.56])
    emitter(g, "flash", "soft", "debris", spawn=switch(9, 11), amount=[1, 1], area=[CX, 128, 0, 0],
            life=[4, 4], direction=[90, 90], speed=[0, 0], speed_curve=[(0, 1), (1, 1)],
            size=[2.8, 2.8], size_curve=[(0, 0.75), (0.4, 1.05), (1, 1)],
            colors=[(0, (255, 255, 240)), (1, (255, 212, 100))], alpha_curve=[(0, 1), (1, 0)])
    return "flash"


_BUILDERS = {
    "dnf_hellfire_burst": _populate_dnf_hellfire,
    "maplestory_starlight_pillar": _populate_maplestory_starlight,
    "crosscode_frost_spikes": _populate_crosscode_frost_spikes,
    "metalslug_volumetric_blast": _populate_metalslug_blast,
}


def build_pxc_vfx(
    inst: Any,
    preset_name: str,
    out_dir: Path | str,
    *,
    frame_step: int = 2,
    pxc_mcp_dir: str | Path | None = None,
    timeout: int = 240,
) -> dict[str, Any]:
    """Build a live Pixel Composer VFX project, bake HD-2D + .aseprite, and run QA checks."""
    if preset_name not in PXC_VFX_PRESETS:
        raise KeyError(f"unknown PXC VFX preset {preset_name!r}; expected one of {sorted(PXC_VFX_PRESETS)}")
    _, pxc_graph = import_pxc_modules(pxc_mcp_dir)
    p = PXC_VFX_PRESETS[preset_name]
    dest = Path(out_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    if " " in str(dest):
        raise ValueError(f"Pixel Composer export path must not contain spaces: {dest}")

    work = dest / f"{p.id}_pxc"
    work.mkdir(parents=True, exist_ok=True)
    pxc_path = work / f"{p.id}.pxc"
    raw_sheet = work / f"{p.id}_raw_sheet.png"
    raw_gif = work / f"{p.id}_raw.gif"

    path = pxc_graph.new_project(pxc_path, p.width, p.height, p.frames, p.fps)
    g = pxc_graph.Graph(inst, path)
    front_node = _BUILDERS[preset_name](g, p, pxc_graph)
    out_count = math.ceil(p.frames / frame_step)
    cols = 10
    _wire_raw_export_tail(g, front_node, raw_sheet, raw_gif, p.fps, frame_step, cols)
    g.apply()
    exp_res = g.export(timeout=timeout)
    if not raw_sheet.is_file():
        raise RuntimeError(f"Pixel Composer did not produce {raw_sheet}; export result={exp_res}")

    ms_per_frame = int(round((1000.0 * frame_step) / p.fps))
    fs = derive_vfx_channels(
        raw_sheet,
        p.width,
        p.height,
        out_count,
        alpha_threshold=p.alpha_threshold,
        emit_luma_threshold=p.emit_luma_threshold,
        ms=ms_per_frame,
        pivot=(p.cx, p.ground_y),
        cols=cols,
        tags={p.id: (0, out_count - 1)},
    )
    style = replace(
        STYLE_PRESETS[p.style_name],
        alpha_threshold=p.alpha_threshold,
        outline=replace(STYLE_PRESETS[p.style_name].outline, inner_part_edges=False),
    )
    hd2d_spec = HD2DSpec(target_engine="ue5.9_ue6", guard_px=2, normal_strength=p.normal_strength, cols=cols)
    bake_res = bake_hd2d_bundle(
        fs,
        dest / p.id,
        style=style,
        spec=hd2d_spec,
        render_preview=True,
        preview_steps=20,
        preview_scale=2,
        export_raw_aseprite=True,
    )
    mp = Path(bake_res["manifest_path"])
    qa_hd2d = check_hd2d(mp)
    m = bake_res["manifest"]
    qa_sheet = check_sheet(dest / m["files"]["albedo"], m["cell_size"][0], m["cell_size"][1], out_count, max_colors=128)
    return {
        "preset": p.id,
        "manifest_path": str(mp),
        "raw_aseprite": str(dest / m["raw_aseprite"]) if m.get("raw_aseprite") else None,
        "raw_gif": str(raw_gif),
        "raw_sheet": str(raw_sheet),
        "check_hd2d": qa_hd2d,
        "check_sheet": qa_sheet,
        "manifest": m,
    }
