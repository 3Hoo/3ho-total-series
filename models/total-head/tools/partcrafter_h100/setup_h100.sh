#!/usr/bin/env bash
set -euo pipefail

# Remote Linux H100 80GB setup script for TotalHead Stage-1 PartCrafter training.
# Tested for Ubuntu 22.04+ with CUDA 12.1/12.4 drivers.

WORKDIR="${1:-$PWD}"
VENV_DIR="${WORKDIR}/venv_partcrafter"
REPO_DIR="${WORKDIR}/repos/PartCrafter"
WEIGHTS_DIR="${WORKDIR}/weights"

echo "[1/5] Checking GPU..."
nvidia-smi

echo "[2/5] Creating Python venv at ${VENV_DIR}..."
python3 -m venv "${VENV_DIR}"
source "${VENV_DIR}/bin/activate"
python -m pip install --upgrade pip wheel setuptools

echo "[3/5] Installing PyTorch + training dependencies..."
pip install --index-url https://download.pytorch.org/whl/cu124 torch torchvision
pip install \
  diffusers>=0.32.0 \
  transformers>=4.46.0 \
  peft>=0.13.0 \
  accelerate>=1.0.0 \
  huggingface_hub \
  safetensors \
  omegaconf \
  einops \
  trimesh \
  scipy \
  scikit-image \
  plyfile \
  jaxtyping \
  typeguard \
  omegaconf \
  jsonschema \
  pillow \
  numpy \
  tqdm \
  kornia

# Install torch_cluster wheel if matching CUDA/PyTorch exists, otherwise slot_patch provides pure CUDA FPS shim
pip install torch-cluster -f https://data.pyg.org/whl/torch-2.5.0+cu124.html || true

echo "[4/5] Cloning wgsxm/PartCrafter into ${REPO_DIR}..."
mkdir -p "${WORKDIR}/repos" "${WEIGHTS_DIR}"
if [ ! -d "${REPO_DIR}" ]; then
  git clone --depth 1 https://github.com/wgsxm/PartCrafter.git "${REPO_DIR}"
fi

echo "[5/5] Downloading pretrained weights (PartCrafter + RMBG-1.4)..."
python - <<PY
from huggingface_hub import snapshot_download
snapshot_download("wgsxm/PartCrafter", local_dir="${WEIGHTS_DIR}/PartCrafter")
snapshot_download("briaai/RMBG-1.4", local_dir="${WEIGHTS_DIR}/RMBG-1.4")
print("Weights ready at ${WEIGHTS_DIR}")
PY

echo "Setup complete. Activate with: source ${VENV_DIR}/bin/activate"
