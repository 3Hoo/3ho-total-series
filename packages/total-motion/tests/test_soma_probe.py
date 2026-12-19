import json

import numpy as np
import pytest
import test_kinematics
from probe_soma import inputs
from total_motion import UE5_SOMA30, compile_map, fk
from total_motion._motionbricks import REVISION, WEIGHTS, verified_model

rigs = test_kinematics.inputs


def test_diagnostic_masks(rigs):
    files, catalog = rigs
    source = files[0][1]
    world = fk(source, catalog=catalog)
    mapping = compile_map(source, catalog=catalog, profile=UE5_SOMA30)
    shapes = {
        "global_root_values": [1, 8, 5], "local_root_values": [1, 8, 4], "local_poses": [1, 8, 267],
        "has_global_root_values": [1, 8], "has_local_root_values": [1, 8], "has_local_poses": [1, 8],
        "allowed_pred_num_tokens": [1, 11],
    }
    manifest = {
        "joint_names": mapping["target_order"],
        "tensor_specs": [{"name": k, "shape": s, "mode": "input", "dtype": "float32" if len(s) == 3 else "int32"}
                         for k, s in shapes.items()],
    }
    feed, at = inputs(world, mapping, manifest)
    assert not feed["has_local_poses"].any()
    assert feed["has_local_root_values"].tolist() == [[1, 1, 1, 0, 1, 1, 1, 0]]
    assert feed["allowed_pred_num_tokens"].all()
    np.testing.assert_allclose(np.diff(at.reshape(2, 4)), 1 / 30)
    np.testing.assert_allclose(feed["global_root_values"][0, 4, 2], -0.1, atol=1e-6)
    basis = feed["local_poses"][0, :, 87:].reshape(-1, 2, 3)
    np.testing.assert_allclose(np.linalg.norm(np.cross(basis[:, 0], basis[:, 1]), axis=-1), 1)
    mapping["target_order"] = []
    with pytest.raises(ValueError, match="mapping"):
        inputs(world, mapping, manifest)


def test_wrong_model_origin(tmp_path):
    meta = {"sha256": WEIGHTS, "revision": REVISION, "url": "not-authorized"}
    (tmp_path / "source.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="provenance"):
        verified_model(tmp_path)
