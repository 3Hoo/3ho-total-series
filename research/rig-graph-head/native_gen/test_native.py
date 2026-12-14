import unittest
import os
from pathlib import Path
import sys

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codec import read_case, BLOCK
from model import NativeHead, digits


class NativeContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta, cls.data, _ = read_case(
            Path(
                os.environ.get(
                    "NATIVE_VIT_CASE",
                    Path(__file__).resolve().parents[1] / "data/paired/vitruvian",
                )
            )
        )

    def test_real_winding_replay_and_unknown_motion(self):
        d = self.data
        self.assertEqual(np.diff(d["start"]).sum(), len(d["role"]))
        self.assertFalse(d["m"][:, :2].any())
        self.assertTrue(d["m"][:, 2:6].any(axis=0).all())
        self.assertEqual(d["d"].shape[1:], (10, 3))
        self.assertTrue((d["rel"][:, 0:2] > 0).all())

    def test_radix(self):
        x = torch.from_numpy(self.data["rel"].astype("int64"))
        x = x[x > 0] - 1
        u = digits(x)
        self.assertTrue(torch.equal(x, u[:, 0] * 4096 + u[:, 1] * 64 + u[:, 2]))

    def test_adapters_are_identity_then_only_trainable_factors(self):
        torch.manual_seed(71)
        net = NativeHead().eval()
        z = torch.zeros(1, 64, 1024)
        start = torch.tensor([0])
        n = torch.tensor([BLOCK])
        base = net.block(z, start, n, sample=False)
        net.adapters(8)
        adapt = net.block(z, start, n, sample=False)
        self.assertTrue(torch.equal(base["v"], adapt["v"]))
        select = [k for k, p in net.named_parameters() if p.requires_grad]
        self.assertTrue(select)
        self.assertTrue(all(k.endswith(("up.weight", "down.weight")) for k in select))
        adapt["v"].sum().backward()
        self.assertTrue(
            any(
                p.grad is not None and p.grad.abs().max() > 0
                for p in net.parameters()
                if p.requires_grad
            )
        )


if __name__ == "__main__":
    unittest.main()
