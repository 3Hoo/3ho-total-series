import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import torch
from torch.utils.data import TensorDataset

from .data import ENCODER, POSES
from .training import Settings, train


class ProfileData(TensorDataset):
    def __init__(self, mode, batch_size, coordinates):
        seed = 8100 if mode == "train" else 8200
        gen = torch.Generator().manual_seed(seed)
        channels = len(POSES) + 1
        super().__init__(
            torch.randn(batch_size, ENCODER["tokens"], ENCODER["width"], generator=gen),
            torch.randn(batch_size, channels, coordinates, generator=gen),
            torch.ones(batch_size, channels, dtype=torch.bool),
        )
        self.spec = {"feature_dim": ENCODER["width"], "channels": channels, "output_dim": coordinates}
        self.signature = f"numeric-profile-v1:{mode}:{batch_size}:{coordinates}"


def profile(output, device, amp, batch_size, coordinates, steps):
    settings = Settings(batch_size=batch_size, amp=amp, save_every=steps)
    train(ProfileData("train", batch_size, coordinates), ProfileData("val", batch_size, coordinates),
          output, settings, steps, device, kind="numeric-profile")


class NumericalData(TensorDataset):
    def __init__(self, mode, seed):
        gen = torch.Generator().manual_seed(seed)
        x = torch.randn(80, 9, 16, generator=gen)
        map_ = torch.randn(16, 5, 12, generator=gen) * 0.4
        y = torch.einsum("nf,fcd->ncd", x.mean(1), map_)
        mask = torch.rand(80, 5, generator=gen) > 0.25
        mask[:, 0] = True
        split = slice(0, 64) if mode == "train" else slice(64, None)
        super().__init__(x[split], y[split], mask[split])
        self.spec = {"feature_dim": 16, "channels": 5, "output_dim": 12}
        self.signature = hashlib.sha256(f"numeric-v1:{mode}:{seed}".encode()).hexdigest()


def worker(output, device, amp, steps, resume, seed):
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    settings = Settings(batch_size=8, lr=0.003, seed=seed, amp=amp, save_every=16, width=48, queries=4)
    train(NumericalData("train", seed), NumericalData("val", seed), output, settings, steps, device, resume, kind="numeric")


def compare(left, right):
    if isinstance(left, torch.Tensor):
        torch.testing.assert_close(left, right, rtol=0, atol=0)
    elif isinstance(left, dict):
        assert left.keys() == right.keys()
        for key in left:
            compare(left[key], right[key])
    elif isinstance(left, (tuple, list)):
        assert len(left) == len(right)
        for a, b in zip(left, right):
            compare(a, b)
    else:
        assert left == right


def run(output, device, amp):
    output.mkdir(parents=True, exist_ok=False)

    def launch(name, steps, append=False, seed=2026, success=True):
        cmd = [sys.executable, "-m", "face_head", "_numeric", "--out", str(output / name),
               "--device", device, "--amp", amp, "--steps", str(steps), "--seed", str(seed)]
        if append:
            cmd.append("--resume")
        result = subprocess.run(cmd, capture_output=True, text=True)
        with (output / "process.log").open("a", encoding="utf-8") as handle:
            handle.write(result.stdout + result.stderr)
        if not success:
            if result.returncode == 0 or "Checkpoint differs" not in result.stderr:
                raise RuntimeError("Resume with different dataset/settings was not rejected")
            return None
        if result.returncode != 0:
            raise RuntimeError(f"Training subprocess failed: {result.stderr}")
        return json.loads(result.stdout.splitlines()[-1])

    full = launch("straight", 64)
    part = launch("resumed", 23)
    launch("resumed", 64, append=True, seed=2027, success=False)
    resumed = launch("resumed", 64, append=True)
    if part["step"] != 23 or resumed["resumed_step"] != 23 or resumed["step"] != 64:
        raise RuntimeError("Resume did not restart at the expected optimizer step")
    if not full["val_loss"] < full["initial_val"] * 0.65:
        raise RuntimeError(f"Numerical objective did not improve enough: {full}")
    a, b = (torch.load(output / name / "latest.pt", map_location="cpu", weights_only=True)
            for name in ("straight", "resumed"))
    compare(a, b)
    summary = {
        "status": "FACE_HEAD_TRAINING_SMOKE_OK", "scope": "numeric tensors only",
        "amp": amp, "straight": full, "resumed": resumed, "resume_exact": True,
        "mismatched_resume_rejected": True,
    }
    (output / "smoke.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
