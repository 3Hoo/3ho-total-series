import json
import tempfile
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import Dataset

from .contracts import ENCODER, POSES, STYLES, UNIT_SCALE, approve, digest, pinned, target, text

def intake(path):
    root = path.resolve().parent
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload["schema"] != 1 or not isinstance(payload["cases"], list) or not payload["cases"]:
        raise ValueError("No approved FaceHead cases in manifest schema 1")
    template = payload["template"]
    approve(template["approval"], "train")
    pinned(root, template["source"])
    template_path = pinned(root, template)
    if not text(template.get("family")):
        raise ValueError("Template needs its source family for split isolation")
    reference, base, mask = target(template_path)
    if not mask.all():
        raise ValueError("Template must supply all four authored poses")
    groups = {
        ("family", template["family"]): "train",
        ("digest", template["source"]["sha256"]): "train",
        ("digest", template["sha256"]): "train",
    }
    seen, splits, cases = set(), set(), []
    rig_channels = {split: np.zeros(len(POSES) + 1, dtype=bool) for split in ("train", "val")}
    for case in payload["cases"]:
        cid, family, split, style = (case[k] for k in ("id", "family", "split", "style"))
        if not text(cid) or not text(family) or cid in seen or split not in ("train", "val") or style not in STYLES:
            raise ValueError(f"Invalid or duplicate case: {cid!r}")
        seen.add(cid)
        splits.add(split)
        approve(case["approval"], "train" if split == "train" else "model-selection")
        if not case["renders"]:
            raise ValueError(f"{cid}: no paired renders")
        refs = [case["source"], case["target"], *case["renders"]]
        for key in [("family", family), *(("digest", ref["sha256"]) for ref in refs)]:
            if groups.setdefault(key, split) != split:
                raise ValueError(f"{cid}: family or file crosses train/val")
        pinned(root, case["source"])
        mesh = pinned(root, case["target"])
        renders = [pinned(root, item) for item in case["renders"]]
        _, rows, mask = target(mesh, reference)
        rig_channels[split] |= mask
        cases.append((case, (rows - base) * UNIT_SCALE, mask, renders))
    if splits != {"train", "val"}:
        raise ValueError("Need both training and model-selection families")
    for split, channels in rig_channels.items():
        if not channels.all():
            missing = [pose for pose, found in zip(POSES, channels[1:]) if not found]
            raise ValueError(f"No approved {split} labels for pose channels: {missing}")
    return template_path, cases


def build_intake(output, fragments):
    if output.exists() or not output.parent.is_dir():
        raise ValueError("Intake output must be a new file in the dataset root")
    root = output.resolve().parent
    template, cases = None, []
    for path in fragments:
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"Fragment escapes the dataset root: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        if set(data) == {"template"} and template is None:
            template = data["template"]
        elif set(data) == {"case"}:
            cases.append(data["case"])
        else:
            raise ValueError(f"Expected one template and one case per case fragment: {path}")
    if template is None or not cases:
        raise ValueError("Fragments must include a template and at least one case")
    with tempfile.NamedTemporaryFile(dir=root, prefix=".intake-", delete=False, mode="w", encoding="utf-8") as handle:
        temp = Path(handle.name)
        handle.write(json.dumps({"schema": 1, "template": template, "cases": cases}, indent=2) + "\n")
    try:
        _, rows = intake(temp)
        with output.open("xb") as handle:
            handle.write(temp.read_bytes())
        return len(rows)
    finally:
        temp.unlink(missing_ok=True)


class PackedDataset(Dataset):
    def __init__(self, root, split):
        self.root = root
        manifest = root / "pack.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if data["schema"] != 1 or data["kind"] != "face-head-approved" or data["encoder"] != ENCODER:
            raise ValueError("Expected an approved FaceHead feature pack")
        self.signature = digest(manifest)
        self.template = pinned(root, data["template"])
        _, base, _ = target(self.template)
        self.spec = {"feature_dim": ENCODER["width"], "channels": len(POSES) + 1, "output_dim": base.shape[1]}
        rows = data["rows"]
        if {row["split"] for row in rows} != {"train", "val"}:
            raise ValueError("Pack must have train and val splits")
        groups = {}
        for row in rows:
            for key in (("family", row["family"]), ("case", row["case"]), ("image", row["image_sha256"])):
                if groups.setdefault(key, row["split"]) != row["split"]:
                    raise ValueError("Pack leaks across train/val")
        self.rows = [row for row in rows if row["split"] == split]
        self.files = [pinned(root, row) for row in self.rows]

    def __len__(self):
        return len(self.files)

    def __getitem__(self, index):
        with np.load(self.files[index], allow_pickle=False) as item:
            features = item["features"].astype(np.float32)
            values, mask = item["values"].astype(np.float32), item["mask"]
        expected = (self.spec["channels"], self.spec["output_dim"])
        if (
            features.shape != (ENCODER["tokens"], ENCODER["width"])
            or values.shape != expected
            or mask.shape != (expected[0],)
            or mask.dtype != np.bool_
            or not mask[0]
            or not np.isfinite(features).all()
            or not np.isfinite(values).all()
        ):
            raise ValueError(f"Invalid feature or target tensor: {self.files[index]}")
        return tuple(torch.from_numpy(x) for x in (features, values, mask))
