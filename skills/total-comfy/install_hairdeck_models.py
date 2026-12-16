"""Sync HairDeck checkpoints, BiRefNet-matting, and pinned third-party repos into <ModelsDir>/hairdeck."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

UNGATED_ITEMS = ("hairdeck", "birefnet", "sam3_src", "dinov3_src")
GATED_ITEMS = ("sam3", "dinov3")


def has_hf_token() -> bool:
    if os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN"):
        return True
    try:
        from huggingface_hub import get_token  # type: ignore[import-not-found]

        return bool(get_token())
    except Exception:
        return False


def _hairdeck_manifest_complete(root: Path) -> bool:
    cfg_path = root / "config.json"
    man_path = root / "MANIFEST.json"
    if not cfg_path.is_file() or not man_path.is_file():
        return False
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        files = json.loads(man_path.read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    test_entries = cfg.get("data", {}).get("test_data", {}).get("files", [])
    for rel in files:
        if any(rel == entry or (entry.endswith("/") and rel.startswith(entry)) for entry in test_entries):
            continue
        if not (root / rel).is_file():
            return False
    return True


def missing_items(root: Path, items: tuple[str, ...]) -> list[str]:
    missing: list[str] = []
    for item in items:
        if item == "hairdeck":
            if not _hairdeck_manifest_complete(root):
                missing.append(item)
        elif item == "birefnet":
            req = ("model.safetensors", "birefnet.py", "BiRefNet_config.py", "config.json")
            if not all((root / "third_party/weights/birefnet_matting" / name).is_file() for name in req):
                missing.append(item)
        elif item == "sam3_src":
            if not (root / "third_party/sam3_src/sam3/__init__.py").is_file():
                missing.append(item)
        elif item == "dinov3_src":
            if not (root / "third_party/dinov3_src/hubconf.py").is_file():
                missing.append(item)
        elif item == "sam3":
            if not (root / "third_party/weights/sam3/sam3.pt").is_file():
                missing.append(item)
        elif item == "dinov3":
            if not (root / "third_party/weights/dinov3/model.safetensors").is_file():
                missing.append(item)
    return missing


def sync_hairdeck_models(models_dir: Path, comfy_dir: Path, force: bool = False) -> None:
    downloader = comfy_dir / "custom_nodes" / "ComfyUI-HairDeck" / "HairDeck" / "scripts" / "setup" / "download_weights.py"
    if not downloader.is_file():
        raise FileNotFoundError(
            f"ComfyUI-HairDeck not found at {downloader.parents[3]}. Run install_nodes.ps1 first."
        )

    hairdeck_root = models_dir / "hairdeck"
    token_ok = has_hf_token()
    items = UNGATED_ITEMS + (GATED_ITEMS if token_ok else ())

    if not token_ok:
        gated_missing = missing_items(hairdeck_root, GATED_ITEMS)
        if gated_missing:
            print(
                f"WARNING: Skipping gated HairDeck items ({', '.join(gated_missing)}) without HF_TOKEN. "
                "Accept licenses on huggingface.co/facebook/sam3 and "
                "huggingface.co/facebook/dinov3-vitl16-pretrain-lvd1689m, set HF_TOKEN (or hf auth login), and rerun.",
                flush=True,
            )

    todo = list(items) if force else missing_items(hairdeck_root, items)
    if not todo:
        print(f"HairDeck models already present at {hairdeck_root}", flush=True)
        return

    env = dict(os.environ, PYTHONUTF8="1", HAIRDECK_ROOT=str(hairdeck_root))
    subprocess.run(
        [sys.executable, "-I", str(downloader), "--root", str(hairdeck_root), "--only", *todo],
        env=env,
        cwd=str(downloader.parents[2]),
        check=True,
    )


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit("Usage: install_hairdeck_models.py <models_dir> <comfy_dir>")
    sync_hairdeck_models(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        force=os.environ.get("MODELS_FORCE") == "1",
    )
