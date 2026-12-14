"""Contract tensors only; no generated mesh, Blender scene or training data."""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import eval_stage1 as ev
from total_head import contracts as c
from total_head.assembly.masters import load_approved


def zeros(*shape):
    return np.zeros(shape, np.float32)


@pytest.fixture
def packet():
    n = 17
    indices = np.arange(20, dtype=np.int32).reshape(5, 4) % n
    indices[1::2, 3] = -1
    slots = np.arange(5, dtype=np.uint8)
    digest = c.compute_topology_sha256(indices, slots)
    meta = {
        "schema": c.INTENT_SCHEMA_V1,
        "master_id": "tensor",
        "family_id": "unit",
        "archetype": "anime_sheet",
        "topology_sha256": digest,
        "rights_id": "not-an-asset",
        "loop_names": ["neck"],
    }
    a = {
        "V0": zeros(n, 3),
        "faces": indices,
        "face_slot": slots,
        "uv0": zeros(5, 4, 2),
        "delta0": zeros(10, n, 3),
        "bone_id": np.zeros((n, 4), np.int32),
        "weight": np.full((n, 4), 0.25, np.float32),
        "loop_offsets": np.array([0, 4], np.int32),
        "loop_vid": np.arange(4, dtype=np.int32),
    }
    return meta, a


def test_master_io_and_hash(packet, tmp_path):
    meta, a = packet
    c.validate_master_bundle(meta, a)
    path = tmp_path / "master.npz"
    c.atomic_save_npz(path, {**a, "V0": np.asfortranarray(a["V0"].astype(">f4"))})
    c.atomic_write_json(tmp_path / "catalog.json", meta)
    restored = c.load_npz_strict(path)
    assert all(x.flags.c_contiguous and x.dtype.byteorder != ">" for x in restored.values())
    c.validate_master_bundle(meta, restored)
    assert c.compute_triangle_budget_2qt(a["faces"]) == (3, 2, 8)
    with pytest.raises(TypeError):
        c.atomic_save_npz(path, {"obj": np.array([{}], dtype=object)})
    with pytest.raises(PermissionError, match="production_approved"):
        load_approved(tmp_path)
    with pytest.raises(ValueError, match="topology_sha256"):
        c.validate_master_bundle(meta, dict(a, face_slot=a["face_slot"][::-1]))


@pytest.mark.parametrize(
    "key,index,value",
    [
        ("faces", (0, 0), 17),
        ("faces", (1, 3), -2),
        ("uv0", (1, 3, 1), 1e-6),
        ("face_slot", 0, 5),
        ("weight", (0, 1), -1),
        ("loop_offsets", 1, 2),
        ("loop_vid", 0, 17),
        ("delta0", (0, 0, 0), np.inf),
    ],
)
def test_invalid_master_fields(packet, key, index, value):
    meta, a = packet
    a[key][index] = value
    with pytest.raises(ValueError):
        c.validate_master_bundle(meta, a)


def test_named_controls():
    names = list(reversed(c.BASE_9_EXPORT_CHANNELS))
    names[names.index("LookLeft")] = "look_left"
    values = np.arange(1, 28, dtype=np.float32).reshape(9, 1, 3)
    result, valid = c.map_named_channel_deltas(names, values, 1)
    np.testing.assert_array_equal(valid, [1, 1, 1, 1, 1, 0, 1, 1, 1, 1])
    np.testing.assert_array_equal(result[5], 0)
    np.testing.assert_array_equal(result[6], values[names.index("look_left")])
    np.testing.assert_array_equal(result[9], values[0])
    full, valid = c.map_named_channel_deltas([*names, "brow_up"], np.concatenate([values, -values[:1]]), 1)
    assert valid.all()
    np.testing.assert_array_equal(full[5], -values[0])
    with pytest.raises(ValueError, match="Duplicate"):
        c.map_named_channel_deltas(["LookLeft", "look_left"], values[:2], 1)
    with pytest.raises(KeyError):
        c.map_named_channel_deltas(["unknown"], values[:1], 1)


def test_coordinate_convention():
    p = np.array([[1.0, 2.0, 3.0], [7.0, -4.0, 2.0]], np.float32)
    q = c.blender_to_gltf(p)
    np.testing.assert_array_equal(q[0], [1.0, 3.0, -2.0])
    np.testing.assert_array_equal(c.gltf_to_blender(q), p)
    box = c.fit_canonical_box(p)
    np.testing.assert_allclose(box.to_world(box.to_canonical(p)), p, atol=1e-6)


def test_intent(packet):
    meta, a = packet
    n, h, w = len(a["V0"]), 9, 13
    camera = {
        "height_px": h,
        "width_px": w,
        "camera_to_canonical": np.eye(4).tolist(),
        "projection_gl": np.eye(4).tolist(),
        "confidence": 0.5,
    }
    intent = dict(
        meta,
        run_id="test",
        sample_id="numeric",
        image_sha256="1" * 64,
        checkpoint_sha256="2" * 64,
        scale_source="uncalibrated",
        center_m=None,
        scale_m=None,
        status="preview",
        camera=camera,
    )
    data = {
        "route_p": np.array([1, 0], np.float32),
        "masks": np.zeros((6, h, w), np.float16),
        "mask_valid": np.ones(6, np.uint8),
        "lm_px": zeros(58, 2),
        "lm_xyz": zeros(58, 3),
        "lm_conf": zeros(58),
        "dv": zeros(n, 3),
        "v_conf": zeros(n),
        "expr_res": zeros(10, n, 3),
        "expr_valid": np.ones(10, np.uint8),
    }
    c.validate_intent_bundle(intent, data, n, meta["topology_sha256"])
    depth = {
        "depth": zeros(h, w),
        "normal": zeros(h, w, 3).astype(np.float16),
        "depth_valid": np.ones((h, w), np.uint8),
    }
    c.validate_intent_bundle(intent, {**data, **depth}, n)
    for patch in (
        {"masks": zeros(5, h, w)},
        {"lm_px": zeros(57, 2)},
        {"depth": zeros(h, w)},
        {"expr_res": zeros(9, n, 3)},
        {"v_conf": zeros(n + 1)},
    ):
        with pytest.raises(ValueError):
            c.validate_intent_bundle(intent, {**data, **patch}, n)
    with pytest.raises(ValueError):
        c.validate_intent_bundle(intent, data, n, "0" * 64)
    with pytest.raises(TypeError):
        c.validate_intent_bundle(intent, dict(data, mask_valid=zeros(6)), n)


def test_assembly(packet):
    meta, a = packet
    cage = {k: a[k] for k in ("faces", "face_slot", "bone_id", "weight")}
    cage.update(V=a["V0"], uv=a["uv0"], delta=a["delta0"])
    sculpt = {
        "V": zeros(13, 3),
        "tri": np.arange(12, dtype=np.int32).reshape(4, 3),
        "slot": np.arange(4, dtype=np.uint8),
        "parent_face": np.arange(13, dtype=np.int32) % 5,
        "parent_uv": zeros(13, 2),
    }
    socket = {
        "owner": "TotalBody",
        "mate": "TotalHead",
        "socket_id": "neck",
        "local_to_owner_m": None,
        "ring_order": a["loop_vid"].tolist(),
        "tolerance_m": None,
    }
    binding = {"schema": c.INTENT_SCHEMA_V1, "target_engine": "unreal", "sockets": [socket]}
    digest = meta["topology_sha256"]
    c.validate_assembly_bundle(sculpt, cage, binding, digest)
    for key in socket:
        with pytest.raises(KeyError):
            c.validate_assembly_bundle(
                sculpt, cage, dict(binding, sockets=[{k: v for k, v in socket.items() if k != key}])
            )
    for key, value in [("tri", 13), ("parent_face", -1), ("slot", 5)]:
        with pytest.raises(ValueError):
            c.validate_assembly_bundle(dict(sculpt, **{key: np.full_like(sculpt[key], value)}), cage, binding)
    with pytest.raises(ValueError):
        c.validate_assembly_bundle(sculpt, cage, dict(binding, target_engine="other"))
    with pytest.raises(ValueError):
        c.validate_assembly_bundle(sculpt, cage, binding, "bad")
    cage["uv"][1, 3] = 1
    with pytest.raises(ValueError, match="pad"):
        c.validate_assembly_bundle(sculpt, cage, binding)


def test_asset_status():
    assert c.PRIMARY_TARGET_ENGINE == "unreal"
    asset = {
        "schema": c.INTENT_SCHEMA_V1,
        "engine_status": "pending",
        "status": "preview",
        "target_engine": "unreal",
        "sockets": [],
        "files": {},
    }
    c.validate_asset_manifest(asset)
    for status in ("pending", "failed"):
        with pytest.raises(ValueError, match="cannot be marked"):
            c.validate_asset_manifest(dict(asset, status="verified", engine_status=status))
    c.validate_asset_manifest(dict(asset, status="verified", engine_status="verified"))


def test_pose_schedule_and_relative_error():
    poses = dict(ev.pose_set())
    assert len(poses) == 62
    assert poses["BilateralBlink"] == {0: 1.0, 1: 1.0}
    assert poses["Smile+BrowUp"] == {3: 1.0, 4: 1.0, 5: 1.0}
    assert poses["Blink_R+LookUp"] == {1: 1.0, 8: 1.0}
    assert poses["JawOpen+Smile_L"] == {2: 1.0, 3: 1.0}
    signal = zeros(100, 3)
    signal[0] = 1
    assert ev.relative_motion(signal, signal) == 0
    assert ev.relative_motion(signal[::-1], signal) == 1
    with pytest.raises(ValueError):
        ev.relative_motion(signal, zeros(100, 3))


def test_connectivity_counts_by_source_id_not_uv_copies():
    ids = np.array([1, 1, 4, 4, 8])
    values = zeros(5, 3)
    seams = {(1, 4), (4, 8)}
    assert ev.seam_gap_count(ids, values, seams, 9) == 0
    values[0, 1] = 1e-3
    assert ev.seam_gap_count(ids, values, seams, 9) == 1
    incidence = np.array([[2, 7, 9], [7, 2, 4], [2, 7, 6]])
    counts = ev.topology(incidence, np.array([0, 0, 1]), zeros(3, 3, 2))
    assert counts["fc_vertices"] == 2 and counts["nonmanifold_edges"] == 1
