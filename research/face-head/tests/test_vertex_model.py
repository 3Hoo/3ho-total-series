import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import torch

from face_head.smoke import NumericalData, compare
from face_head.training import Settings, train
from face_head.vertex_model import build_model, perimeter_edges


class VertexDecoderTest(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(1701)
        self.arch = dict(decoder="vertex", feature_dim=16, channels=5, output_dim=12, width=16)
        self.data = torch.randn(4, 15)
        self.links = torch.tensor([[1, 2, 3, 0, 0, 1], [0, 0, 0, 1, 2, 3]])

    def test_perimeters_wrap_individually_without_diagonals(self):
        edges = perimeter_edges(np.array([0, 4, 7]), np.array([5, 6, 3, 1, 1, 3, 8]))
        forward = {(5, 6), (6, 3), (3, 1), (1, 5), (1, 3), (3, 8), (8, 1)}
        expected = forward | {(v, u) for u, v in forward}
        self.assertEqual(sorted(map(tuple, edges.T)), sorted(expected))

    def test_equivariance_and_neighbor_contribution(self):
        first = build_model(self.arch, context=(self.data, self.links))
        order = torch.tensor([3, 1, 0, 2])
        second = build_model(self.arch, context=(self.data[order], order.argsort()[self.links]))
        second.load_state_dict(first.state_dict())
        features = torch.randn(2, 9, 16)
        actual = first(features).reshape(2, 5, 4, 3)
        torch.testing.assert_close(second(features).reshape_as(actual), actual[:, :, order])
        other = build_model(self.arch, context=(self.data, self.links[:, :0]))
        other.load_state_dict(first.state_dict())
        self.assertFalse(torch.allclose(other(features), actual.flatten(2)))

    def test_trainer_roundtrip_on_non_geometric_arrays(self):
        train_data, val = (NumericalData(s, 20) for s in ("train", "val"))
        settings = Settings(width=16, amp="fp32", save_every=2)
        def numeric_model(arch, **_):
            return build_model(arch, context=(self.data, self.links))
        with tempfile.TemporaryDirectory() as tmp, patch("face_head.training.build_model", numeric_model):
            root = Path(tmp)
            for name, steps, resume in [("full", 4, False), ("split", 2, False), ("split", 4, True)]:
                result = train(train_data, val, root / name, settings, steps, "cpu", resume, kind="numeric", decoder="vertex")
                self.assertEqual(result["step"], steps)
            full, resumed = (torch.load(root / name / "latest.pt", weights_only=True) for name in ("full", "split"))
            compare(full, resumed)
            self.assertEqual(full["identity"]["arch"]["decoder"], "vertex")
            self.assertTrue(any(state["exp_avg"].abs().sum() > 0 for state in full["optimizer"]["state"].values()))
            self.assertNotIn("descriptors", full["model"])
            with self.assertRaisesRegex(ValueError, "Checkpoint differs"):
                with patch("face_head.training.build_model", build_model):
                    train(train_data, val, root / "split", settings, 5, "cpu", True, kind="numeric")
