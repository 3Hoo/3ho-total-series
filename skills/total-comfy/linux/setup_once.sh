#!/usr/bin/env bash
# Linux container setup, once per persistent volume. Idempotent. Step 0 lives on the non-persistent root;
# init.sh redoes it automatically in a new pod.
# Everything else goes to the persistent volume $ROOT. Stays bash because it installs pwsh.
set -euo pipefail

export ROOT="${ROOT:-/data1}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CUDA_CHANNEL="${CUDA_CHANNEL:-nvidia/label/cuda-12.8.0}"
BLENDER_VER="${BLENDER_VER:-5.2.2}"
BLENDER_SERIES="${BLENDER_VER%.*}"

mkdir -p "${ROOT}/opt" "${ROOT}/opt/uv-python" \
  "${ROOT}/cache/"{hf,pip,uv,torch,tmp} "${ROOT}/logs"

# 0. apt packages on the container root (init.sh reinstalls them once per new pod)
bash "${SCRIPT_DIR}/apt_packages.sh"

# 1. Micromamba in $ROOT/opt/mamba (persistent nvcc, icu, git, ffmpeg without apt)
if [ ! -f "${ROOT}/opt/mamba/bin/micromamba" ]; then
  mkdir -p "${ROOT}/opt/mamba/bin"
  curl -Ls https://micro.mamba.pm/api/micromamba/linux-64/latest \
    | tar -xvj -C "${ROOT}/opt/mamba/bin" --strip-components=1 bin/micromamba
fi

export MAMBA_ROOT_PREFIX="${ROOT}/opt/mamba"
"${ROOT}/opt/mamba/bin/micromamba" create -y -n sys -c "${CUDA_CHANNEL}" -c conda-forge \
  cuda-nvcc cuda-cudart-dev cuda-libraries-dev icu git ffmpeg curl unzip xz

# 2. Portable PowerShell 7 (pwsh) in $ROOT/opt/pwsh
if [ ! -f "${ROOT}/opt/pwsh/pwsh" ]; then
  mkdir -p "${ROOT}/opt/pwsh"
  curl -fL -o /tmp/pwsh.tar.gz \
    https://github.com/PowerShell/PowerShell/releases/download/v7.4.6/powershell-7.4.6-linux-x64.tar.gz
  tar -xzf /tmp/pwsh.tar.gz -C "${ROOT}/opt/pwsh"
  chmod +x "${ROOT}/opt/pwsh/pwsh"
  rm -f /tmp/pwsh.tar.gz
fi

# 3. uv in $ROOT/opt/uv
if [ ! -f "${ROOT}/opt/uv/uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="${ROOT}/opt/uv" sh
fi

# 4. Portable Blender 5.2.2 in $ROOT/opt/blender
if [ ! -f "${ROOT}/opt/blender/blender" ]; then
  mkdir -p "${ROOT}/opt/blender"
  curl -fL -o /tmp/blender.tar.xz \
    "https://download.blender.org/release/Blender${BLENDER_SERIES}/blender-${BLENDER_VER}-linux-x64.tar.xz"
  PATH="${ROOT}/opt/mamba/envs/sys/bin:$PATH" tar -xJf /tmp/blender.tar.xz -C "${ROOT}/opt/blender" --strip-components=1
  rm -f /tmp/blender.tar.xz
fi

source "${SCRIPT_DIR}/init.sh"

# 5. ComfyUI (latest) in $ROOT/ComfyUI with its own venv. torch cu128 matches the nvcc above (CuMesh build)
#    and the Trellis2/Pixal3D stack; comfy_launch.py guards ComfyUI's cu130 expectation at runtime.
COMFY_DIR="${COMFY_DIR:-${ROOT}/ComfyUI}"
if [ ! -d "${COMFY_DIR}/.git" ]; then
  git clone https://github.com/Comfy-Org/ComfyUI "${COMFY_DIR}"
fi
if [ ! -x "${COMFY_DIR}/.venv/bin/python" ]; then
  # --seed adds pip, which node install scripts need
  (cd "${COMFY_DIR}" && uv venv --seed --python 3.12 .venv)
  VIRTUAL_ENV="${COMFY_DIR}/.venv" uv pip install torch==2.8.0 torchvision==0.23.0 torchaudio==2.8.0 \
    --index-url https://download.pytorch.org/whl/cu128
  VIRTUAL_ENV="${COMFY_DIR}/.venv" uv pip install -r "${COMFY_DIR}/requirements.txt" -r "${COMFY_DIR}/manager_requirements.txt" setuptools wheel ninja
fi

echo "✅ Toolchain under ${ROOT}/opt, ComfyUI at ${COMFY_DIR}"
