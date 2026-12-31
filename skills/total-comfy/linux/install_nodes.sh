#!/usr/bin/env bash
# Linux helper for install_nodes.ps1. Extra args pass through (e.g. -Update, -Force).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/init.sh"
COMFY_DIR="${COMFY_DIR:-${ROOT}/ComfyUI}"

# CUDA source builds in the node recipes compile for this GPU only.
export TORCH_CUDA_ARCH_LIST="${TORCH_CUDA_ARCH_LIST:-$("${COMFY_DIR}/.venv/bin/python" -c 'import torch; print("%d.%d" % torch.cuda.get_device_capability())')}"
# Archived ComfyUI-Mesh-Quad-Reconstruct only (workflows/deprecated/nodes.txt): CuMesh vendors Eigen at its repo root, but its setup.py looks in third_party/cubvh/third_party/eigen.
export CPATH="${COMFY_DIR}/custom_nodes/ComfyUI-Mesh-Quad-Reconstruct/_build/visualbruno-CuMesh${CPATH:+:${CPATH}}"
# The conda CUDA packages keep cuda.h under targets/, not include/; nvcc knows that path but the host c++ (src/ext.cpp) does not.
export CPATH="${CUDA_HOME}/targets/x86_64-linux/include:${CPATH}"

exec pwsh -NoProfile -File "${SCRIPT_DIR}/../install_nodes.ps1" -ComfyUI "${COMFY_DIR}" "$@"
