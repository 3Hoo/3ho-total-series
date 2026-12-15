"""Tests for 18-channel procedural facial expressions, separated 3-mode Hair slot, and clean-room Stage-1 defaults."""

from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_uv_rig_tensors():
    spec = importlib.util.spec_from_file_location("_th_test_uv_rig_m7", Path(__file__).with_name("test_uv_rig_m7.py"))
    mod = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(mod)
    return mod.tensors


_tensors = _load_uv_rig_tensors()
from total_core.sockets import CANONICAL_NECK_SOCKET_16V, ScalpSocketSpec
from total_head import contracts as c
from total_head.hair.hair_slot import (
    _transform_hairdeck_to_canonical,
    audit_hair_manifold,
    compute_scalp_socket,
    mesh_hairdeck_card_manifold,
)
from total_head.retopo_m7.rig_and_organs_m7 import (
    CHANNELS,
    CHANNELS_18,
    build_organs_and_rig_m7,
    pose_part_m7,
)


def test_10ch_default_backward_compatibility():
    g = _tensors(2)
    rig10 = build_organs_and_rig_m7({}, g)
    assert tuple(rig10["channels"]) == CHANNELS
    assert len(rig10["channels"]) == 10
    assert set(rig10["slots"].keys()) == set(c.EXPORT_PART_SLOTS)
    assert rig10["slots"]["Skin"]["keys"].shape[0] == 10


def test_18ch_visemes_emotions_and_triclops_kinematics():
    g2 = _tensors(2)
    rig18 = build_organs_and_rig_m7({}, g2, extended=True)
    assert tuple(rig18["channels"]) == CHANNELS_18 == tuple(c.EXPORT_CONTROL_CHANNELS_M7_18)
    assert len(rig18["channels"]) == 18

    skin = rig18["slots"]["Skin"]
    m0 = g2["mouths"][0]
    u_mid = int(m0["upper_lip"][len(m0["upper_lip"]) // 2])
    l_mid = int(m0["lower_lip"][len(m0["lower_lip"]) // 2])
    c_l = int(m0["upper_lip"][0])
    c_r = int(m0["upper_lip"][-1])

    def aperture(ch: str) -> float:
        vp = pose_part_m7(skin, {ch: 1.0})
        return float(vp[u_mid, 2] - vp[l_mid, 2])

    def width(ch: str) -> float:
        vp = pose_part_m7(skin, {ch: 1.0})
        return float(abs(vp[c_r, 0] - vp[c_l, 0]))

    def fwd_pucker(ch: str) -> float:
        v0 = skin["v"]
        vp = pose_part_m7(skin, {ch: 1.0})
        return float(0.5 * ((vp[u_mid, 1] - v0[u_mid, 1]) + (vp[l_mid, 1] - v0[l_mid, 1])))

    assert aperture("Viseme_A") > aperture("Viseme_E") > aperture("Viseme_I")
    assert width("Viseme_I") > width("Viseme_A") > width("Viseme_U")
    assert fwd_pucker("Viseme_U") < -0.005
    assert fwd_pucker("Viseme_O") < 0.0
    assert float(pose_part_m7(skin, {"Viseme_O": 1.0})[u_mid, 1] - skin["v"][u_mid, 1]) < -0.005

    brow = rig18["slots"]["Eyebrow_Eyelash"]
    v_brow0 = brow["v"]
    dz_angry = float((pose_part_m7(brow, {"Angry": 1.0}) - v_brow0)[:, 2].mean())
    dz_surp = float((pose_part_m7(brow, {"Surprised": 1.0}) - v_brow0)[:, 2].mean())
    assert dz_surp > dz_angry

    g3 = _tensors(3)
    rig3 = build_organs_and_rig_m7({}, g3, extended=True)
    assert len(rig3["channels"]) == 18
    assert rig3["slots"]["Skin"]["keys"].shape[0] == 18


def test_scalp_socket_excludes_elf_ears_and_neck():
    g = _tensors(2)
    scalp_base = compute_scalp_socket({}, g)
    assert isinstance(scalp_base, ScalpSocketSpec)
    assert scalp_base.hairline_ring_xyz.shape == (24, 3)

    g_elf = dict(g)
    v_elf = g["v"].copy()
    spikes = np.array([[1.45, 0.05, 0.10], [-1.45, 0.05, 0.10]], dtype=np.float64)
    g_elf["v"] = np.vstack([v_elf, spikes])
    scalp_elf = compute_scalp_socket({}, g_elf)
    assert abs(float(scalp_elf.radii_xyz[0] - scalp_base.radii_xyz[0])) < 0.05


def test_hairdeck_manifold_mesher_and_skull_alignment():
    seq = np.array(
        [
            [0.00, 0.50, 0.02, 0.022, 0.008, 1.0, 0.0, 0.0],
            [0.01, 0.48, -0.03, 0.020, 0.007, 1.0, 0.0, 0.0],
            [0.02, 0.44, -0.08, 0.014, 0.005, 1.0, 0.0, 0.0],
            [0.02, 0.40, -0.12, 0.0001, 0.0001, 1.0, 0.0, 0.0],
        ],
        dtype=np.float64,
    )
    v, f, uv = mesh_hairdeck_card_manifold(seq, shape_id=0)
    stats = audit_hair_manifold(v, f)
    assert stats["nonmanifold_edges"] == 0
    assert stats["boundary_edges"] == 0
    assert stats["degenerate_faces"] == 0
    assert uv.shape == (len(v), 2)
    assert float(uv.min()) >= 0.0 and float(uv.max()) <= 1.0

    scalp = ScalpSocketSpec(
        center_xyz=np.array([0.0, 0.0, 0.10]),
        radii_xyz=np.array([0.52, 0.78, 0.85]),
        hairline_ring_xyz=np.zeros((24, 3), dtype=np.float64),
    )
    cards_raw = [{"seq": seq.tolist(), "shape": 0, "colors": [[0.8, 0.4, 0.6]] * 16}]
    mapped_cards, mapped_chains, face_w = _transform_hairdeck_to_canonical(cards_raw, [], scalp)
    assert len(mapped_cards) == 1
    assert mapped_chains == []
    assert face_w > 0.5
    seq_c, sid_c, _ = mapped_cards[0]
    v_canon, f_canon, _ = mesh_hairdeck_card_manifold(seq_c, sid_c)
    assert audit_hair_manifold(v_canon, f_canon) == {
        "nonmanifold_edges": 0,
        "boundary_edges": 0,
        "degenerate_faces": 0,
    }


def test_clean_room_stage1_extractor_defaults():
    from tools.extract_m6_stage1_packet import extract_stage1_packet

    sig = inspect.signature(extract_stage1_packet)
    assert sig.parameters["allow_meshlib"].default is False
    assert sig.parameters["mint_dir"].default is None
    assert CANONICAL_NECK_SOCKET_16V.shape == (16, 3)
