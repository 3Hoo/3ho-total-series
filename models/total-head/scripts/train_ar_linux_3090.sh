#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
if [[ -f ".venv/bin/activate" ]]; then
    # shellcheck disable=SC1091
    source .venv/bin/activate
fi

RUN_NAME="${1:-totalhead-ar-v2-3090}"
EPOCHS="${EPOCHS:-120}"
LR="${LR:-3e-4}"
MAX_HOURS="${MAX_HOURS:-11.2}"
PREVIEW_EVERY="${PREVIEW_EVERY:-20}"
INIT_CKPT="${INIT_CKPT:-}"
RUN_DIR="runs/${RUN_NAME}"
mkdir -p "$RUN_DIR"

export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

RESUME_ARGS=()
if [[ -f "${RUN_DIR}/latest.pt" ]]; then
    echo "Resuming existing AR run from ${RUN_DIR}/latest.pt"
    RESUME_ARGS=(--resume "${RUN_DIR}/latest.pt")
elif [[ -n "$INIT_CKPT" && -f "$INIT_CKPT" ]]; then
    echo "Starting with initial AR checkpoint ${INIT_CKPT}"
    RESUME_ARGS=(--resume "$INIT_CKPT")
fi

nvidia-smi --query-gpu=name,memory.used,memory.free,memory.total --format=csv,noheader

# Full 55M-param TotalHead-AR v2 config tailored for RTX 3090 24GB
python total_head/ar/train_ar.py \
    --data-root data/ar_corpus_v2 \
    --out "$RUN_DIR" \
    --d-model 512 \
    --n-layers 12 \
    --n-heads 8 \
    --ffn-dim 1365 \
    --max-seq-len 8192 \
    --pc-latents 256 \
    --pc-self-layers 4 \
    --n-points 4096 \
    --batch-size 2 \
    --grad-accum 8 \
    --epochs "$EPOCHS" \
    --lr "$LR" \
    --grad-ckpt \
    --max-hours "$MAX_HOURS" \
    --preview-every "$PREVIEW_EVERY" \
    "${RESUME_ARGS[@]}" \
    2>&1 | tee -a "${RUN_DIR}/train.log"

bash scripts/pack_results.sh "$RUN_NAME"

if [[ -n "${RCLONE_DEST:-}" ]]; then
    echo "Uploading packaged AR results to ${RCLONE_DEST}..."
    rclone copy transfer/ "${RCLONE_DEST}" --include "totalhead-results-${RUN_NAME}-*" --progress
fi
