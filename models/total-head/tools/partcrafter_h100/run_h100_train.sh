#!/usr/bin/env bash
set -euo pipefail

# Launch TotalHead Stage-1 PartCrafter training on H100 80GB.
# Usage:
#   bash tools/partcrafter_h100/run_h100_train.sh lora [output_dir]
#   bash tools/partcrafter_h100/run_h100_train.sh full [output_dir]

MODE="${1:-lora}"
OUT_DIR="${2:-runs/totalhead_h100_${MODE}}"
WORKDIR="${PWD}"

if [ -d "${WORKDIR}/venv_partcrafter" ]; then
  source "${WORKDIR}/venv_partcrafter/bin/activate"
fi

CFG="tools/partcrafter_h100/configs/totalhead_h100_${MODE}.yaml"
if [ ! -f "${CFG}" ]; then
  echo "Config not found: ${CFG}" >&2
  exit 1
fi

RESUME_FLAG=""
if ls "${OUT_DIR}"/ckpt_* >/dev/null 2>&1; then
  RESUME_FLAG="--resume"
  echo "[Auto-Resume] Found existing checkpoints in ${OUT_DIR}"
fi

python tools/partcrafter_h100/train_partcrafter_head.py \
  --config "${CFG}" \
  --pretrained_dir "${WORKDIR}/weights/PartCrafter" \
  --partcrafter_repo "${WORKDIR}/repos/PartCrafter" \
  --data_root "${WORKDIR}/partcrafter_dataset_v1" \
  --output_dir "${OUT_DIR}" \
  --mode "${MODE}" \
  ${RESUME_FLAG}

echo "Training finished. Packaging checkpoints..."
tar -czf "${OUT_DIR}_checkpoints.tar.gz" "${OUT_DIR}"/ckpt_* "${OUT_DIR}"/val_eval_* "${OUT_DIR}/metrics.jsonl" "${OUT_DIR}/resolved_config.yaml" || true
echo "Done: ${OUT_DIR}"
