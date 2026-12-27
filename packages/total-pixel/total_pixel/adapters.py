"""Optional MIT open-source adapters: Material Maker (.ptex), pixelfx/spritefx, and Pixel Composer."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

import numpy as np
from PIL import Image

from total_pixel.frames import Frame, FrameSet
from total_pixel.paths import resolve_material_maker_bin


class MaterialMakerAdapter:
    """MIT Material Maker headless CLI adapter for authoring & exporting .ptex noise graphs."""

    @staticmethod
    def write_ptex_noise_graph(
        out_path: Path | str,
        seed: int = 1,
        scale: int = 6,
        resolution_pow2: int = 8,
    ) -> Path:
        """Write a minimal valid Material Maker .ptex JSON graph (fbm -> Material export)."""
        size_px = 1 << max(4, min(11, resolution_pow2))
        graph = {
            "name": "total_pixel_noise",
            "nodes": [
                {
                    "name": "fbm",
                    "type": "fbm",
                    "node_position": {"x": -240, "y": 0},
                    "parameters": {
                        "folds": 0,
                        "iterations": 4,
                        "noise": 2,
                        "offset": 0,
                        "persistence": 0.5,
                        "scale_x": scale,
                        "scale_y": scale,
                    },
                    "seed_int": int(seed),
                },
                {
                    "name": "Material",
                    "type": "material_export",
                    "node_position": {"x": 120, "y": 0},
                    "parameters": {"size": resolution_pow2},
                    "export_paths": {},
                },
            ],
            "connections": [
                {"from": "fbm", "from_port": 0, "to": "Material", "to_port": 0},
            ],
            "label": f"TotalPixelNoise_{size_px}",
        }
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(graph, indent=2), encoding="utf-8")
        return dest

    @staticmethod
    def export_ptex(
        ptex_path: Path | str,
        out_dir: Path | str,
        target: str = "Unreal",
    ) -> Path:
        """Run Material Maker headless CLI (`material_maker --export-material`)."""
        exe = resolve_material_maker_bin()
        resolved = exe if exe.is_file() else (Path(shutil.which(str(exe))) if shutil.which(str(exe)) else None)
        if resolved is None:
            raise FileNotFoundError(
                "Material Maker CLI not found. Install Material Maker (MIT) and set MATERIAL_MAKER_BIN "
                "or add 'material_maker' to PATH."
            )
        dest = Path(out_dir)
        dest.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [str(resolved), "--export-material", "--target", target, "-o", str(dest), str(ptex_path)],
            check=True,
        )
        return dest

    @staticmethod
    def ingest_material_maker_maps(
        out_dir: Path | str,
        tile_size: int | None = None,
    ) -> FrameSet:
        """Ingest Material Maker exported albedo/normal/height maps into a canonical FrameSet."""
        root = Path(out_dir)
        alb_candidates = sorted(root.glob("*albedo*.png")) + sorted(root.glob("*color*.png")) + sorted(root.glob("*.png"))
        if not alb_candidates:
            raise FileNotFoundError(f"no PNG maps found in {root}")
        with Image.open(alb_candidates[0]) as im:
            base = np.asarray(im.convert("RGBA"), dtype=np.uint8)
        if tile_size is not None and base.shape[:2] != (tile_size, tile_size):
            base = np.asarray(Image.fromarray(base, mode="RGBA").resize((tile_size, tile_size), Image.Resampling.NEAREST), dtype=np.uint8)
        h, w = base.shape[:2]

        height_arr = None
        h_files = sorted(root.glob("*height*.png")) + sorted(root.glob("*depth*.png"))
        if h_files:
            with Image.open(h_files[0]) as im:
                him = im.convert("L")
                if him.size != (w, h):
                    him = him.resize((w, h), Image.Resampling.NEAREST)
                height_arr = np.asarray(him, dtype=np.uint8)

        normal_arr = None
        n_files = sorted(root.glob("*normal*.png"))
        if n_files:
            with Image.open(n_files[0]) as im:
                nim = im.convert("RGB")
                if nim.size != (w, h):
                    nim = nim.resize((w, h), Image.Resampling.NEAREST)
                normal_arr = np.asarray(nim, dtype=np.uint8)

        return FrameSet(
            frames=[Frame(base=base, height=height_arr, normal_3d=normal_arr, ms=100)],
            width=w,
            height=h,
            pivot=(w // 2, h // 2),
        )


class PixelFXAdapter:
    """MIT patch-gg/pixelfx and HoangLong256/spritefx output ingester."""

    @staticmethod
    def ingest_pixelfx_sheet(
        sheet_png: Path | str,
        meta_json: Path | str | None = None,
        frame_w: int | None = None,
        frame_h: int | None = None,
        emit_sheet_png: Path | str | None = None,
        pivot: tuple[int, int] | None = None,
    ) -> FrameSet:
        """Ingest a pixelfx/spritefx sprite sheet + optional Aseprite-style JSON & light buffer."""
        ms_list: list[int] | int = 60
        tags: dict[str, tuple[int, int]] = {}
        cols: int | None = None
        frame_count: int | None = None

        if meta_json is not None and Path(meta_json).is_file():
            data: dict[str, Any] = json.loads(Path(meta_json).read_text(encoding="utf-8"))
            raw_frames = data.get("frames", [])
            frame_list = list(raw_frames.values()) if isinstance(raw_frames, dict) else list(raw_frames)
            if frame_list:
                first = frame_list[0].get("frame", frame_list[0])
                if frame_w is None:
                    frame_w = int(first["w"])
                if frame_h is None:
                    frame_h = int(first["h"])
                ms_list = [max(1, int(round(float(f.get("duration", 60))))) for f in frame_list]
                frame_count = len(frame_list)
            for t in data.get("meta", {}).get("frameTags", []):
                tags[str(t["name"])] = (int(t["from"]), int(t["to"]))

        if frame_w is None or frame_h is None:
            raise ValueError("frame_w and frame_h are required when meta_json is absent or lacks frame sizes")

        emit_arr = None
        if emit_sheet_png is not None and Path(emit_sheet_png).is_file():
            with Image.open(emit_sheet_png) as im:
                emit_arr = np.asarray(im.convert("L"), dtype=np.uint8)

        return FrameSet.ingest_grid(
            sheet_png,
            frame_w,
            frame_h,
            emit_sheet=emit_arr,
            ms=ms_list,
            pivot=pivot,
            tags=tags or None,
            cols=cols,
            frame_count=frame_count,
        )


class PixelComposerAdapter:
    """Optional MIT Pixel Composer interchange adapter via canonical FrameSet snapshots."""

    @staticmethod
    def export_for_pixel_composer(frameset: FrameSet, work_dir: Path | str) -> Path:
        return frameset.save_snapshot(work_dir)

    @staticmethod
    def ingest_from_pixel_composer(work_dir: Path | str) -> FrameSet:
        return FrameSet.load_snapshot(work_dir)
