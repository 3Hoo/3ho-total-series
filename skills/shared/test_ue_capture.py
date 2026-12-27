import asyncio
import io
import sys
from types import SimpleNamespace

from PIL import Image
import pytest

from ue_capture import _png_length, capture_png


def _png():
    stream = io.BytesIO()
    Image.new('RGB', (12, 9)).save(stream, format='PNG')
    return stream.getvalue()


def test_png_end_requires_complete_chunks():
    data = _png()
    assert _png_length(data + b'trailing', 12, 9) == len(data)
    for invalid in [b'', data[:-1], data[:33] + data[-12:], data[:-1] + bytes([data[-1] ^ 1])]:
        with pytest.raises(ValueError):
            _png_length(invalid, 12, 9)
    with pytest.raises(ValueError, match='render size'):
        _png_length(data, 9, 12)


@pytest.mark.parametrize('fail', [False, True])
def test_capture_releases_target_and_restores_component(monkeypatch, tmp_path, fail):
    calls = []
    target = object()
    settings = dict(texture_target=None, capture_every_frame=True, capture_on_movement=True,
                    always_persist_rendering_state=False, capture_source='previous')
    original = settings.copy()
    component = SimpleNamespace(get_owner=lambda: 'actor', get_editor_property=settings.__getitem__,
                                set_editor_property=settings.__setitem__, capture_scene=lambda: calls.append('frame'))
    data = _png()

    def export(owner, rt, folder, name):
        assert owner == 'actor' and rt is settings['texture_target'] is target
        assert folder == str(tmp_path)
        (tmp_path / name).write_bytes(data[:-1] if fail else data + b'extra')

    lib = SimpleNamespace(create_render_target2d=lambda *args: target,
                          export_render_target=export, release_render_target2d=calls.append)
    unreal = SimpleNamespace(RenderingLibrary=lib, TextureRenderTargetFormat=SimpleNamespace(RTF_RGBA8=1),
                             SceneCaptureSource=SimpleNamespace(SCS_FINAL_COLOR_LDR=1))
    monkeypatch.setitem(sys.modules, 'unreal', unreal)
    dest = tmp_path / 'view.png'

    async def capture():
        with capture_png(component, 12, 9) as save:
            await save(dest, samples=2)
            with pytest.raises(FileExistsError):
                await save(dest)

    if fail:
        with pytest.raises(ValueError):
            asyncio.run(capture())
        assert not list(tmp_path.iterdir())
    else:
        asyncio.run(capture())
        assert dest.read_bytes() == data
    assert settings == original
    assert calls == ['frame', 'frame', target]
    settings['texture_target'] = target
    with pytest.raises(ValueError, match='dedicated'):
        with capture_png(component, 12, 9):
            pytest.fail('a component already in use must not be modified')
