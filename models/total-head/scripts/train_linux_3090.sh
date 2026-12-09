#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
if [[ -f ".venv/bin/activate" ]]; then
    # shellcheck disable=SC1091
    source .venv/bin/activate
fi

RUN_NAME="${1:-totalhead-base-v3-3090}"
EPOCHS="${EPOCHS:-80}"
LR="${LR:-3e-4}"
MAX_HOURS="${MAX_HOURS:-11.2}"
INIT_CKPT="${INIT_CKPT:-}"
RUN_DIR="runs/${RUN_NAME}"
mkdir -p "$RUN_DIR"

export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"

RESUME_ARGS=()
if [[ -f "${RUN_DIR}/latest.pt" ]]; then
    echo "Resuming existing run from ${RUN_DIR}/latest.pt"
    RESUME_ARGS=(--resume "${RUN_DIR}/latest.pt")
elif [[ -n "$INIT_CKPT" && -f "$INIT_CKPT" ]]; then
    echo "Starting with initial checkpoint ${INIT_CKPT}"
    RESUME_ARGS=(--resume "$INIT_CKPT")
else
    # Check if packaged baseline checkpoint exists in checkpoints/
    FIRST_CKPT="$(find checkpoints -maxdepth 1 -name '*best.pt' 2>/dev/null | head -n 1 || true)"
    if [[ -n "$FIRST_CKPT" ]]; then
        echo "Starting from packaged checkpoint ${FIRST_CKPT}"
        RESUME_ARGS=(--resume "$FIRST_CKPT")
    fi
fi

nvidia-smi --query-gpu=name,memory.used,memory.free,memory.total --format=csv,noheader

python total_head/train.py \
    --data-root data \
    --out "$RUN_DIR" \
    --epochs "$EPOCHS" \
    --batch-ict 6 \
    --batch-vipe 8 \
    --batch-warped 8 \
    --lr "$LR" \
    --max-hours "$MAX_HOURS" \
    "${RESUME_ARGS[@]}" \
    2>&1 | tee -a "${RUN_DIR}/train.log"

bash scripts/pack_results.sh "$RUN_NAME"

if [[ -n "${RCLONE_DEST:-}" ]]; then
    echo "Uploading packaged results to ${RCLONE_DEST}..."
    rclone copy transfer/ "${RCLONE_DEST}" --include "totalhead-results-${RUN_NAME}-*" --progress
fi
