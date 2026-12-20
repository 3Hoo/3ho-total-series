# Remote Linux RTX 6000 Ada (48GB) Training Runbook

## 1. Environment Setup (Remote Linux GPU Session — Max 12h)
```bash
git clone https://github.com/3Hoo/3ho-total-series.git && cd 3ho-total-series
pip install torch numpy scipy trimesh huggingface_hub
huggingface-cli login   # Or export HF_TOKEN=...
export PYTHONPATH="$PWD/packages/total-retopo:$PWD/packages/total-core"
```

## 2. Storage-Safe CC0 / MIT Corpus Curation -> HuggingFace Hub
Filters raw meshes strictly by commercial-safe licenses (`CC0`, `MIT`, `Apache-2.0`, `BSD-2/3-Clause`) and `quad_ratio >= 0.90`, packs compact `.npz` shards, uploads to `3Ho/total-retopo-cc0-v1`, and immediately removes temporary local shards:
```bash
python -c "
from total_retopo.neural.hf_dataset import curate_folder_to_hf_shards
print(curate_folder_to_hf_shards(
    raw_dir='./cc0_raw',
    metadata_jsonl='./cc0_raw/metadata.jsonl',
    repo_id='3Ho/total-retopo-cc0-v1',
    n_points=16384,
    shard_size=64,
))
"
```

## 3. Launch `pro_6000ada` Training on RTX 6000 Ada (48GB VRAM)
Streams shards from HuggingFace Hub, trains with `bf16` + `16,384` points, auto-pushes checkpoints every 10 epochs, and gracefully stops & uploads at `11.0h` before the 12h remote session cutoff:
```bash
python -m total_retopo.neural.train_remote \
  --hf-dataset 3Ho/total-retopo-cc0-v1 \
  --hf-model-repo 3Ho/total-retopo-net-v1 \
  --preset pro_6000ada \
  --epochs 120 \
  --batch-size 16 \
  --num-points 16384 \
  --bf16 \
  --resume-from-hf \
  --upload-every 10 \
  --max-hours 11.0
```

## 4. Pull Trained Weights Back to Windows Local Inference
```powershell
python -c "from huggingface_hub import hf_hub_download; print(hf_hub_download('3Ho/total-retopo-net-v1', 'best.pt', repo_type='model'))"
```
Feed predicted `--cross-field`, `--density`, and `--curves` into the process-isolated `openclare.exe` binary.
