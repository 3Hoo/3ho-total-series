import json
import os
from hashlib import sha256
from pathlib import Path

import pytest
from total_lowpoly import audit
from total_lowpoly.cli import main


def baseline(asset, file, digest):
    root = os.environ.get("TOTAL_REFS_DIR")
    if not root:
        pytest.skip("requires authorized local production references")
    path = Path(root) / asset / "assets" / file
    if not path.is_file():
        pytest.skip("production reference unavailable")
    assert sha256(path.read_bytes()).hexdigest() == digest
    return path


def test_reject_invalid_cutoff_before_reading():
    with pytest.raises(ValueError, match="cutoff"):
        audit("unused.glb", mask_cutoff=float("nan"))


def test_pixel_atlas_and_density():
    path = baseline(
        "Goblin",
        "Goblin.glb",
        "2650b373d867199d492bfdb3930fc863f8fd81cb69309205bb68b958c13b6ae8",
    )
    solid, masked = audit(path, nearest=True)["surfaces"]
    assert not solid["errors"] and not masked["errors"]
    assert solid["triangles"] + masked["triangles"] == 846
    assert solid["base_color"]["texels_per_m_p05_p50_p95"] == pytest.approx(
        [46.64, 75.21, 213.87], abs=0.01
    )
    assert masked["base_color"]["atlas"]["transparent"] == 328
    assert masked["double_sided"] and masked["alpha_cutoff"] == 0.5
    assert not audit(path, slots=[1], mask_cutoff=0.5)["surfaces"][0]["errors"]
    assert audit(path, slots=[1], mask_cutoff=0.45)["surfaces"][0]["errors"]
    assert audit(path, slots=[0], mask_cutoff=0.5)["surfaces"][0]["errors"]
    with pytest.raises(ValueError, match="unknown"):
        audit(path, slots=["not-a-slot"])


def test_ink_blend_is_not_a_cutout(capsys):
    path = baseline(
        "Ink",
        "ink_character.glb",
        "cd8dbd645dbd7b87eaae265cc8e8f71f8d123158eb715325e33429e7dce283f1",
    )
    assert main([str(path), "--slot", "Mat_Hair", "--mask-cutoff", "0.45"]) == 1
    rows = json.loads(capsys.readouterr().out)["surfaces"]
    assert len(rows) == 5 and all(
        r["alpha_mode"] == "BLEND" and r["errors"] for r in rows
    )
    assert main([str(path), "--slot", "Mat_Hair", "--nearest"]) == 1
    assert main([str(path)]) == 0
