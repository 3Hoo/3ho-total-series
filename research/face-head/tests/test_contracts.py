import json
import tempfile
import unittest
from pathlib import Path

import torch

from face_head.contracts import approve, digest, pinned
from face_head.data import build_intake, intake
from face_head.model import masked_loss


class Provenance(unittest.TestCase):
    def test_empty_intake_stops_before_asset_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "intake.json"
            path.write_text(json.dumps({"schema": 1, "cases": []}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "No approved"):
                intake(path)

    def test_fragment_collection_requires_a_template_and_case_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            fragment = path / "fragment.json"
            fragment.write_text(json.dumps({"case": {"id": "metadata-only"}}), encoding="utf-8")
            output = path / "intake.json"
            with self.assertRaisesRegex(ValueError, "include a template"):
                build_intake(output, [fragment])
            self.assertFalse(output.exists())

    def test_rights_are_specific_to_use(self):
        row = {"quality": "accepted", "purpose": "private-eval", "rights": "confirmed",
               "quality_evidence": "test note", "rights_evidence": "test note"}
        approve(row, "private-eval")
        for purpose in ("train", "model-selection"):
            with self.subTest(purpose=purpose), self.assertRaisesRegex(ValueError, purpose):
                approve(row, purpose)

    def test_pin_uses_bytes_and_stays_in_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "bytes.txt"
            path.write_bytes(b"numeric unit test, not an asset")
            row = {"path": path.name, "sha256": digest(path)}
            self.assertEqual(pinned(root, row), path.resolve())
            with self.assertRaisesRegex(ValueError, "inside"):
                pinned(root, row | {"path": "../bytes.txt"})
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                pinned(root, row)


class Objective(unittest.TestCase):
    def test_unsupervised_pose_has_no_gradient(self):
        prediction = torch.tensor([[[0.5, 0.9], [3.0, 8.0]]], requires_grad=True)
        target = torch.zeros_like(prediction)
        mask = torch.tensor([[True, False]])
        loss = masked_loss(prediction, target, mask)
        loss.backward()
        self.assertGreater(prediction.grad[0, 0].abs().sum().item(), 0.0)
        self.assertEqual(prediction.grad[0, 1].abs().sum().item(), 0.0)


if __name__ == "__main__":
    unittest.main()
