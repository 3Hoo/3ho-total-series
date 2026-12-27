"""Capture PNGs in Unreal Editor Python using a dedicated SceneCaptureComponent2D."""

import asyncio
import binascii
from contextlib import contextmanager
from pathlib import Path
import struct
from uuid import uuid4


def _png_length(data: bytes, width: int, height: int) -> int:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("capture is not a PNG")
    offset = 8
    has_pixels = False
    while offset + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 8 + size
        if end + 4 > len(data):
            break
        if binascii.crc32(data[offset + 4:end]) != struct.unpack_from(">I", data, end)[0]:
            raise ValueError("invalid PNG chunk checksum")
        if offset == 8:
            if kind != b"IHDR" or size != 13 or struct.unpack_from(">II", data, offset + 8) != (width, height):
                raise ValueError("unexpected PNG header or render size")
        if kind == b"IDAT" and size:
            has_pixels = True
        if kind == b"IEND":
            if size or not has_pixels:
                raise ValueError("invalid PNG image or end chunk")
            return end + 4
        offset = end + 4
    raise ValueError("incomplete PNG export")


@contextmanager
def capture_png(component, width: int, height: int):
    """Yield an async save(path, samples=1) for a caller-owned, idle capture component."""
    import unreal as u

    if width < 1 or height < 1:
        raise ValueError("capture dimensions must be positive")
    if component.get_editor_property("texture_target") is not None:
        raise ValueError("provide a dedicated capture component without a render target")
    owner = component.get_owner()
    lib = u.RenderingLibrary
    settings = {
        "capture_every_frame": False,
        "capture_on_movement": False,
        "always_persist_rendering_state": True,
        "capture_source": u.SceneCaptureSource.SCS_FINAL_COLOR_LDR,
    }
    previous = {key: component.get_editor_property(key) for key in settings}
    target = lib.create_render_target2d(owner, width, height, u.TextureRenderTargetFormat.RTF_RGBA8)
    if not target:
        raise RuntimeError("cannot create capture target")

    async def save(path, samples: int = 1):
        path = Path(path)
        if samples < 1 or not path.is_absolute() or path.suffix.lower() != ".png":
            raise ValueError("expected an absolute PNG path and at least one capture")
        if path.exists():
            raise FileExistsError(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(samples):
            component.capture_scene()
            await asyncio.sleep(0)
        temp = path.with_name(f"{uuid4().hex}.png")
        try:
            lib.export_render_target(owner, target, str(temp.parent), temp.name)
            await asyncio.sleep(0)
            data = temp.read_bytes()
            # UE exports can include trailing bytes after the PNG end chunk.
            end = _png_length(data, width, height)
            with path.open("xb") as stream:
                stream.write(data[:end])
        finally:
            temp.unlink(missing_ok=True)

    try:
        for key, value in settings.items():
            component.set_editor_property(key, value)
        component.set_editor_property("texture_target", target)
        yield save
    finally:
        try:
            component.set_editor_property("texture_target", None)
            for key, value in previous.items():
                component.set_editor_property(key, value)
        finally:
            lib.release_render_target2d(target)
