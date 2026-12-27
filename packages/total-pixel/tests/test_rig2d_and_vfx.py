"""Tests for Track B modular 2D socket rig (RotSprite) and Track A deterministic multi-style VFX."""

from __future__ import annotations

import numpy as np

from total_pixel.hd2d import HD2DSpec, bake_hd2d_bundle
from total_pixel.qa import check_hd2d
from total_pixel.rig2d import ModularRig2D, PartSpec, RigNode, RigPose, rotsprite_rotate
from total_pixel.style import STYLE_PRESETS
from total_pixel.vfx import (
    HitFlashLayer,
    LightningBoltLayer,
    MagicCircleLayer,
    NoisePlumeLayer,
    ParticleEmitterLayer,
    ShockwaveRingLayer,
    SlashArcLayer,
    VFXSpec,
    compose_vfx_frameset,
)


def _rect_part(w: int, h: int, color: tuple[int, int, int]) -> np.ndarray:
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[1 : h - 1, 1 : w - 1] = (*color, 255)
    arr[1 : h - 1, 1 : w // 2] = (min(255, color[0] + 30), min(255, color[1] + 25), min(255, color[2] + 20), 255)
    return arr


def test_rotsprite_preserves_palette_alpha_and_syncs_aux():
    src = _rect_part(16, 16, (90, 140, 200))
    pid = np.where(src[:, :, 3] > 0, 7, 0).astype(np.uint8)
    hmap = np.where(src[:, :, 3] > 0, 180, 0).astype(np.uint8)

    rot, aux = rotsprite_rotate(src, 27.0, pivot=(8.0, 8.0), aux_maps={"part_id": pid, "height": hmap})
    # Exact hard alpha only
    assert np.all((rot[:, :, 3] == 0) | (rot[:, :, 3] == 255))
    # Exact palette colors preserved (no interpolation blur colors!)
    src_colors = set(map(tuple, src[src[:, :, 3] > 0, :3]))
    rot_colors = set(map(tuple, rot[rot[:, :, 3] > 0, :3]))
    assert rot_colors.issubset(src_colors)
    assert aux["part_id"].shape == pid.shape
    assert set(np.unique(aux["part_id"])).issubset({0, 7})
    assert set(np.unique(aux["height"])).issubset({0, 180})


def test_modular_rig_socket_attachment_and_part_swap():
    torso = PartSpec("torso_v1", _rect_part(12, 14, (70, 120, 170)), pivot=(6, 12), sockets={"neck": (6, 2), "hand": (10, 6)}, part_id_value=1, z_order=10)
    head = PartSpec("head_v1", _rect_part(10, 10, (235, 195, 160)), pivot=(5, 8), sockets={"neck": (5, 8)}, part_id_value=2, z_order=20)
    sword_a = PartSpec("sword_iron", _rect_part(4, 14, (170, 180, 195)), pivot=(2, 12), sockets={"grip": (2, 12)}, part_id_value=3, z_order=30)
    sword_b = PartSpec("sword_flame", _rect_part(5, 16, (255, 110, 48)), pivot=(2, 14), sockets={"grip": (2, 14)}, part_id_value=4, z_order=30)

    rig = ModularRig2D(
        parts={"torso_v1": torso, "head_v1": head, "sword_iron": sword_a},
        nodes=[
            RigNode("torso", "torso_v1"),
            RigNode("head", "head_v1", parent_slot="torso", parent_socket="neck", child_socket="neck"),
            RigNode("weapon", "sword_iron", parent_slot="torso", parent_socket="hand", child_socket="grip"),
        ],
    )
    poses = [
        RigPose(angles_deg={"torso": 0, "head": -4, "weapon": -20}, ms=100),
        RigPose(angles_deg={"torso": 6, "head": 4, "weapon": 25}, ms=100),
    ]
    fs_a = rig.render_frameset(poses, 48, 48, pivot=(24, 40), tags={"swing": (0, 1)})
    assert len(fs_a.frames) == 2
    assert 3 in np.unique(fs_a.frames[0].part_id)

    rig.swap_part("weapon", sword_b)
    fs_b = rig.render_frameset(poses, 48, 48, pivot=(24, 40), tags={"swing": (0, 1)})
    assert 4 in np.unique(fs_b.frames[0].part_id)
    assert fs_b.source_sha256 != fs_a.source_sha256


def test_vfx_all_7_layers_deterministic_and_multistyle(tmp_path):
    spec = VFXSpec(
        width=64,
        height=64,
        frames=8,
        ms=50,
        pivot=(32, 36),
        seed=42,
        hit_frames=(2, 3),
        anticipation_end=1,
        peak_frame=3,
        dissolve_start=6,
    )
    layers = [
        MagicCircleLayer(radius=22.0, sides=6, t_start=0.0, t_end=0.85),
        NoisePlumeLayer(shape="pillar", radius=16.0, plume_height=34.0, t_start=0.1, t_end=0.95),
        SlashArcLayer(radius=24.0, thickness=8.0, t_start=0.1, t_end=0.8),
        ShockwaveRingLayer(r_start=5.0, r_end=28.0, spikes=6, t_start=0.15, t_end=0.95),
        LightningBoltLayer(segments=8, jitter=6.0, forks=2, t_start=0.1, t_end=0.75),
        ParticleEmitterLayer(mode="burst", count=18, streak=4.0, ground_y=58, t_start=0.15, t_end=1.0),
        HitFlashLayer(flash_frames=(2, 3), radius=18.0),
    ]

    fs1 = compose_vfx_frameset(spec, layers)
    fs2 = compose_vfx_frameset(spec, layers)
    # Bit-exact determinism across runs
    assert fs1.source_sha256 == fs2.source_sha256
    for f1, f2 in zip(fs1.frames, fs2.frames):
        assert np.array_equal(f1.base, f2.base)
        assert np.array_equal(f1.emit, f2.emit)

    assert fs1.frames[2].meta["is_hit_frame"] is True
    assert fs1.frames[0].meta["phase"] == "anticipation"
    assert fs1.frames[3].meta["phase"] == "peak"

    # Style the same VFX FrameSet across 4 distinct game style presets
    for style_name in ("crosscode_16bit", "maplestory_sd", "dnf_action", "octopath_hd2d"):
        res = bake_hd2d_bundle(
            fs1,
            tmp_path / f"vfx_{style_name}",
            style=STYLE_PRESETS[style_name],
            spec=HD2DSpec(target_engine="ue5.9_ue6", guard_px=2),
            render_preview=False,
        )
        rep = check_hd2d(res["manifest_path"])
        assert rep["ok"], (style_name, rep)
