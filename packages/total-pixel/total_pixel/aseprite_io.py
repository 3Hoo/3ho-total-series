"""Native MIT binary .aseprite raw-asset IO (via aseprite-py) + optional Aseprite CLI fallback.

.aseprite is the official raw editable source format for Total Pixel (parallel to .blend in 3D):
visible layers hold artist-editable pixel art, while hidden `_`-prefixed layers preserve
auxiliary FrameSet channels (`_Height`, `_PartID`, `_Emit`, `_Normal3D`), tags, durations,
pivots, and 9-patch slices across round-trips without requiring the Aseprite desktop binary.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any

import numpy as np
from PIL import Image

from total_pixel.frames import Frame, FrameSet, SliceSpec
from total_pixel.paths import resolve_aseprite_bin

_AUX_LAYER_MAP: dict[str, tuple[str, str]] = {
    "_Height": ("height", "L"),
    "_PartID": ("part_id", "L"),
    "_Emit": ("emit", "L"),
    "_Normal3D": ("normal_3d", "RGB"),
}


def _require_aseprite_cli() -> Path:
    exe = resolve_aseprite_bin()
    if exe.is_file():
        return exe
    found = shutil.which(str(exe))
    if found:
        return Path(found)
    raise FileNotFoundError(
        "Aseprite CLI binary not found. Install Aseprite and set ASEPRITE_BIN (or add 'aseprite' to PATH) "
        "to use optional CLI mode (use_cli=True)."
    )


def _encode_gray_rgba(arr_l: np.ndarray) -> np.ndarray:
    g = np.asarray(arr_l, dtype=np.uint8)
    alpha = np.where(g > 0, 255, 0).astype(np.uint8)
    return np.stack([g, g, g, alpha], axis=-1)


def _encode_normal_rgba(arr_rgb: np.ndarray, base_alpha: np.ndarray) -> np.ndarray:
    rgb = np.asarray(arr_rgb, dtype=np.uint8)
    a = np.where(base_alpha > 0, 255, 0).astype(np.uint8)
    out = np.zeros((rgb.shape[0], rgb.shape[1], 4), dtype=np.uint8)
    mask = a > 0
    out[mask, :3] = rgb[mask]
    out[mask, 3] = 255
    return out


def _cel_to_rgba(cel: Any, sprite: Any, frame_idx: int) -> np.ndarray | None:
    visited = 0
    cur = cel
    while cur is not None and cur.link is not None and visited < len(sprite.frames):
        link_idx = int(cur.link)
        cur = sprite.frames[link_idx].cel(cur.layer_index)
        visited += 1
    if cur is None or cur.pixels is None:
        return None
    px = cur.pixels
    w, h = int(px.width), int(px.height)
    if w <= 0 or h <= 0:
        return None
    raw = bytes(px.data)
    mode_name = px.color_mode.name
    if mode_name == "RGBA":
        return np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 4)).copy()
    if mode_name == "GRAYSCALE":
        ga = np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 2))
        return np.stack([ga[:, :, 0], ga[:, :, 0], ga[:, :, 0], ga[:, :, 1]], axis=-1).copy()
    if mode_name == "INDEXED":
        pal = sprite.palette_at(frame_idx)
        idx = np.frombuffer(raw, dtype=np.uint8).reshape((h, w))
        lut = np.zeros((256, 4), dtype=np.uint8)
        if pal is not None:
            for i in range(min(256, len(pal))):
                c = pal[i]
                lut[i] = (c.r, c.g, c.b, c.a)
        return lut[idx].copy()
    return None


def _place_cel(canvas: np.ndarray, cel_rgba: np.ndarray, x0: int, y0: int, opacity: float, overwrite: bool = False) -> None:
    dh, dw = canvas.shape[:2]
    sh, sw = cel_rgba.shape[:2]
    dx0 = max(0, x0)
    dy0 = max(0, y0)
    dx1 = min(dw, x0 + sw)
    dy1 = min(dh, y0 + sh)
    if dx1 <= dx0 or dy1 <= dy0:
        return
    sx0 = dx0 - x0
    sy0 = dy0 - y0
    src = cel_rgba[sy0 : sy0 + (dy1 - dy0), sx0 : sx0 + (dx1 - dx0)]
    if overwrite:
        canvas[dy0:dy1, dx0:dx1] = src
        return

    sa = (src[:, :, 3].astype(np.float32) / 255.0) * opacity
    if not np.any(sa > 0.0):
        return
    dst = canvas[dy0:dy1, dx0:dx1]
    da = dst[:, :, 3].astype(np.float32) / 255.0
    out_a = sa + da * (1.0 - sa)
    safe_a = np.maximum(1e-6, out_a)
    src_rgb = src[:, :, :3].astype(np.float32)
    dst_rgb = dst[:, :, :3].astype(np.float32)
    out_rgb = (src_rgb * sa[:, :, None] + dst_rgb * da[:, :, None] * (1.0 - sa[:, :, None])) / safe_a[:, :, None]
    dst[:, :, :3] = np.clip(np.round(out_rgb), 0, 255).astype(np.uint8)
    dst[:, :, 3] = np.clip(np.round(out_a * 255.0), 0, 255).astype(np.uint8)


def _export_aseprite_native(
    frameset: FrameSet,
    dest: Path,
    layers_by_frame: dict[str, list[np.ndarray]] | None,
    slice_spec: SliceSpec | None,
    include_aux_layers: bool,
) -> Path:
    from aseprite import ColorMode, NinePatch, Pixels, SliceKey, Sprite

    w, h = frameset.width, frameset.height
    sprite = Sprite(w, h, ColorMode.RGBA, empty=True)

    art_data = layers_by_frame if layers_by_frame else {"Base": [f.base for f in frameset.frames]}
    art_layers = []
    for layer_name in art_data:
        art_layers.append((layer_name, sprite.add_layer(layer_name)))

    aux_layers = []
    if include_aux_layers:
        for l_name, (ch_name, ch_mode) in _AUX_LAYER_MAP.items():
            if frameset.has_channel(ch_name):
                lyr = sprite.add_layer(l_name)
                lyr.visible = False
                aux_layers.append((ch_name, ch_mode, lyr))

    for fi, f in enumerate(frameset.frames):
        af = sprite.add_frame(duration_ms=int(f.ms))
        for layer_name, imgs in art_data.items():
            lyr = next(ly for n, ly in art_layers if n == layer_name)
            arr = np.ascontiguousarray(np.asarray(imgs[fi], dtype=np.uint8))
            if arr.shape != (h, w, 4):
                raise ValueError(f"layer {layer_name!r} frame {fi} shape {arr.shape} != {(h, w, 4)}")
            af.set_cel(lyr, Pixels(w, h, bytearray(arr.tobytes()), ColorMode.RGBA), x=0, y=0)
        for ch_name, ch_mode, lyr in aux_layers:
            ch_arr = getattr(f, ch_name)
            if ch_arr is None:
                continue
            enc = _encode_gray_rgba(ch_arr) if ch_mode == "L" else _encode_normal_rgba(ch_arr, f.base[:, :, 3])
            af.set_cel(lyr, Pixels(w, h, bytearray(np.ascontiguousarray(enc).tobytes()), ColorMode.RGBA), x=0, y=0)

    for tag_name, (a, b) in frameset.tags.items():
        sprite.add_tag(tag_name, int(a), int(b))

    pv = (int(frameset.pivot[0]), int(frameset.pivot[1]))
    sprite.add_slice("pivot", [SliceKey(0, 0, 0, w, h, pivot=pv)])

    if slice_spec is not None:
        bx, by, bw, bh = slice_spec.bounds
        bl, bt, br, bb = slice_spec.border
        npatch = NinePatch(bl, bt, bw - bl - br, bh - bt - bb)
        spv = (int(slice_spec.pivot[0]), int(slice_spec.pivot[1]))
        sprite.add_slice("nine_slice", [SliceKey(0, bx, by, bw, bh, nine_patch=npatch, pivot=spv)])

    dest.parent.mkdir(parents=True, exist_ok=True)
    sprite.save(dest)
    return dest


def _export_aseprite_cli(
    frameset: FrameSet,
    dest: Path,
    layers_by_frame: dict[str, list[np.ndarray]] | None,
    slice_spec: SliceSpec | None,
) -> Path:
    ase_bin = _require_aseprite_cli()
    dest.parent.mkdir(parents=True, exist_ok=True)
    layer_data = layers_by_frame if layers_by_frame else {"Base": [f.base for f in frameset.frames]}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        lua = [
            f"local s = Sprite({frameset.width}, {frameset.height}, ColorMode.RGB)",
            "local first_layer = s.layers[1]",
        ]
        for _ in range(1, len(frameset.frames)):
            lua.append("s:newEmptyFrame()")
        for l_idx, (layer_name, imgs) in enumerate(layer_data.items()):
            safe_name = layer_name.replace('"', '\\"')
            if l_idx == 0:
                lua.append(f'local l = first_layer; l.name = "{safe_name}"')
            else:
                lua.append(f'local l = s:newLayer(); l.name = "{safe_name}"')
            for f_idx, arr in enumerate(imgs):
                png = tmp / f"l{l_idx}_f{f_idx}.png"
                Image.fromarray(np.asarray(arr, dtype=np.uint8), mode="RGBA").save(png)
                lua.append(f"s:newCel(l, {f_idx + 1}, Image{{fromFile=[[{png.as_posix()}]]}}, Point(0, 0))")
        for f_idx, frame in enumerate(frameset.frames):
            lua.append(f"s.frames[{f_idx + 1}].duration = {frame.ms / 1000.0:.6f}")
        for tag_name, (a, b) in frameset.tags.items():
            safe_tag = tag_name.replace('"', '\\"')
            lua.append(f's:newTag({a + 1}, {b + 1}).name = "{safe_tag}"')
        if slice_spec is not None:
            bx, by, bw, bh = slice_spec.bounds
            bl, bt, br, bb = slice_spec.border
            cw, ch = bw - bl - br, bh - bt - bb
            px, py = slice_spec.pivot
            lua.extend(
                [
                    "local sl = s:newSlice()",
                    'sl.name = "nine_slice"',
                    f"sl.bounds = Rectangle({bx}, {by}, {bw}, {bh})",
                    f"sl.center = Rectangle({bl}, {bt}, {cw}, {ch})",
                    f"sl.pivot = Point({px}, {py})",
                ]
            )
        lua.append(f"s:saveAs([[{dest.as_posix()}]])")
        script = tmp / "export.lua"
        script.write_text("\n".join(lua), encoding="utf-8")
        subprocess.run([str(ase_bin), "-b", "--script", str(script)], check=True)
    return dest


def export_frameset_to_aseprite(
    frameset: FrameSet,
    out_path: Path | str,
    layers_by_frame: dict[str, list[np.ndarray]] | None = None,
    slice_spec: SliceSpec | None = None,
    include_aux_layers: bool = True,
    use_cli: bool = False,
) -> Path:
    """Export a FrameSet into an editable binary .aseprite raw asset.

    Defaults to native MIT `aseprite` (no desktop Aseprite install required).
    """
    dest = Path(out_path).resolve()
    if use_cli:
        return _export_aseprite_cli(frameset, dest, layers_by_frame, slice_spec)
    return _export_aseprite_native(frameset, dest, layers_by_frame, slice_spec, include_aux_layers)


def _import_aseprite_native(src: Path, pivot: tuple[int, int] | None) -> FrameSet:
    from aseprite import LayerType, Sprite

    sprite = Sprite.open(src)
    w, h = sprite.size
    if not sprite.frames:
        raise ValueError(f".aseprite file has no frames: {src}")

    resolved_pivot = pivot
    if resolved_pivot is None:
        for sl in sprite.slices:
            if sl.name == "pivot" and sl.keys and sl.keys[0].pivot is not None:
                resolved_pivot = (int(sl.keys[0].pivot[0]), int(sl.keys[0].pivot[1]))
                break
    if resolved_pivot is None:
        resolved_pivot = (w // 2, h - 1)

    art_layers = [
        ly for ly in sprite.layers
        if ly.kind == LayerType.IMAGE and ly.visible and not ly.name.startswith("_")
    ]
    aux_layers = [
        (ly, _AUX_LAYER_MAP[ly.name])
        for ly in sprite.layers
        if ly.kind == LayerType.IMAGE and ly.name in _AUX_LAYER_MAP
    ]

    frames: list[Frame] = []
    for fi, af in enumerate(sprite.frames):
        base = np.zeros((h, w, 4), dtype=np.uint8)
        for ly in art_layers:
            cel = af.cel(ly)
            if cel is None:
                continue
            cel_rgba = _cel_to_rgba(cel, sprite, fi)
            if cel_rgba is None:
                continue
            eff_op = (float(ly.opacity) / 255.0) * (float(cel.opacity) / 255.0)
            _place_cel(base, cel_rgba, int(cel.x), int(cel.y), eff_op, overwrite=False)

        aux_vals: dict[str, np.ndarray | None] = {
            "height": None,
            "part_id": None,
            "emit": None,
            "normal_3d": None,
        }
        for ly, (ch_name, ch_mode) in aux_layers:
            cel = af.cel(ly)
            if cel is None:
                continue
            cel_rgba = _cel_to_rgba(cel, sprite, fi)
            if cel_rgba is None:
                continue
            full = np.zeros((h, w, 4), dtype=np.uint8)
            _place_cel(full, cel_rgba, int(cel.x), int(cel.y), 1.0, overwrite=True)
            if ch_mode == "L":
                aux_vals[ch_name] = np.where(full[:, :, 3] > 0, full[:, :, 0], 0).astype(np.uint8)
            else:
                n = np.full((h, w, 3), (128, 128, 255), dtype=np.uint8)
                op = full[:, :, 3] > 0
                n[op] = full[op, :3]
                aux_vals[ch_name] = n

        frames.append(
            Frame(
                base=base,
                height=aux_vals["height"],
                part_id=aux_vals["part_id"],
                emit=aux_vals["emit"],
                normal_3d=aux_vals["normal_3d"],
                ms=max(1, int(af.duration_ms)),
                pivot=resolved_pivot,
            )
        )

    tags: dict[str, tuple[int, int]] = {
        str(t.name): (int(t.from_frame), int(t.to_frame))
        for t in sprite.tags
        if 0 <= t.from_frame <= t.to_frame < len(frames)
    }
    return FrameSet(frames=frames, width=w, height=h, pivot=resolved_pivot, tags=tags)


def _import_aseprite_cli(src: Path, pivot: tuple[int, int] | None) -> FrameSet:
    ase_bin = _require_aseprite_cli()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        sheet_png = tmp / "sheet.png"
        meta_json = tmp / "meta.json"
        subprocess.run(
            [str(ase_bin), "-b", str(src), "--sheet", str(sheet_png), "--sheet-type", "rows", "--data", str(meta_json), "--list-tags"],
            check=True,
        )
        data: dict[str, Any] = json.loads(meta_json.read_text(encoding="utf-8"))
        frames_meta = data["frames"]
        frame_list = list(frames_meta.values()) if isinstance(frames_meta, dict) else list(frames_meta)
        first_src = frame_list[0]["frame"]
        fw, fh = int(first_src["w"]), int(first_src["h"])
        ms_list = [max(1, int(round(float(f.get("duration", 100))))) for f in frame_list]
        tags = {str(t["name"]): (int(t["from"]), int(t["to"])) for t in data.get("meta", {}).get("frameTags", [])}
        return FrameSet.ingest_grid(sheet_png, fw, fh, ms=ms_list, pivot=pivot, tags=tags, frame_count=len(frame_list))


def import_aseprite_to_frameset(
    ase_path: Path | str,
    pivot: tuple[int, int] | None = None,
    use_cli: bool = False,
) -> FrameSet:
    """Import an .aseprite raw asset back into a canonical FrameSet with aux layers, tags, and durations."""
    src = Path(ase_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f".aseprite file not found: {src}")
    if use_cli:
        return _import_aseprite_cli(src, pivot)
    return _import_aseprite_native(src, pivot)


def read_aseprite_slice(ase_path: Path | str, slice_name: str = "nine_slice", mode: str = "scale") -> SliceSpec | None:
    """Read a named 9-patch slice chunk from an .aseprite raw asset."""
    from aseprite import Sprite

    sprite = Sprite.open(Path(ase_path).resolve())
    for sl in sprite.slices:
        if sl.name == slice_name and sl.keys:
            k = sl.keys[0]
            if k.nine_patch is None:
                return None
            np_rect = k.nine_patch
            bl = int(np_rect.x)
            bt = int(np_rect.y)
            br = int(k.width) - bl - int(np_rect.width)
            bb = int(k.height) - bt - int(np_rect.height)
            pv = (int(k.pivot[0]), int(k.pivot[1])) if k.pivot is not None else (0, 0)
            return SliceSpec(
                bounds=(int(k.x), int(k.y), int(k.width), int(k.height)),
                border=(bl, bt, br, bb),
                content=(bl, bt, br, bb),
                pivot=pv,
                mode="repeat" if mode == "repeat" else "scale",
            )
    return None
