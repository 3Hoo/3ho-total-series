#!/usr/bin/env bash
# Linux container setup, once per persistent volume. Idempotent. Step 0 lives on the non-persistent root;
# init.sh redoes it automatically in a new pod.
# Everything else goes to the persistent volume $ROOT. Stays bash because it installs pwsh.
set -euo pipefail

export ROOT="${ROOT:-/data1}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMFY_DIR="${COMFY_DIR:-${ROOT}/ComfyUI}"
BLENDER_VER="${BLENDER_VER:-5.2.2}"
BLENDER_SERIES="${BLENDER_VER%.*}"

mkdir -p "${ROOT}/opt" "${ROOT}/opt/uv-python" \
  "${ROOT}/cache/"{hf,pip,uv,torch,tmp} "${ROOT}/logs"

# 0. apt packages on the container root (init.sh reinstalls them once per new pod)
bash "${SCRIPT_DIR}/apt_packages.sh"

# 1. uv in $ROOT/opt/uv
if [ ! -f "${ROOT}/opt/uv/uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="${ROOT}/opt/uv" sh
fi

# 2. Micromamba in $ROOT/opt/mamba (persistent nvcc, icu, git, ffmpeg without apt).
#    nvcc must match torch's CUDA. setup_uv.py picks it: the existing ComfyUI's build, otherwise by NVIDIA driver.
export UV_PYTHON_INSTALL_DIR="${ROOT}/opt/uv-python" UV_CACHE_DIR="${ROOT}/cache/uv"
SETUP_UV=("${ROOT}/opt/uv/uv" run --no-project --python 3.13 "${SCRIPT_DIR}/../setup_uv.py" "${COMFY_DIR}")
BACKEND="$("${SETUP_UV[@]}" --print-backend)"
case "${BACKEND}" in
  cu130) CUDA_CHANNEL="nvidia/label/cuda-13.0.0" ;;
  cu128) CUDA_CHANNEL="nvidia/label/cuda-12.8.0" ;;
  *) echo "Unsupported torch CUDA build in ${COMFY_DIR}: ${BACKEND}" >&2; exit 1 ;;
esac
echo "CUDA build: ${BACKEND}"
if [ ! -f "${ROOT}/opt/mamba/bin/micromamba" ]; then
  mkdir -p "${ROOT}/opt/mamba/bin"
  curl -Ls https://micro.mamba.pm/api/micromamba/linux-64/latest \
    | tar -xvj -C "${ROOT}/opt/mamba/bin" --strip-components=1 bin/micromamba
fi

export MAMBA_ROOT_PREFIX="${ROOT}/opt/mamba"
# One env per CUDA build. Shells that sourced init.sh keep its libraries open, so an env in use is never rebuilt
# (NFS cannot delete open files); switching builds only moves the $ROOT/opt/cuda link.
TOOLCHAIN="${MAMBA_ROOT_PREFIX}/envs/${BACKEND}"
if [ ! -f "${TOOLCHAIN}/.total-comfy-ready" ]; then
  "${ROOT}/opt/mamba/bin/micromamba" create -y -n "${BACKEND}" -c "${CUDA_CHANNEL}" -c conda-forge \
    cuda-nvcc cuda-cudart-dev cuda-libraries-dev icu git ffmpeg curl unzip xz
  touch "${TOOLCHAIN}/.total-comfy-ready"
fi
ln -sfn "${TOOLCHAIN}" "${ROOT}/opt/cuda"

# 3. Portable PowerShell 7 (pwsh) in $ROOT/opt/pwsh
if [ ! -f "${ROOT}/opt/pwsh/pwsh" ]; then
  mkdir -p "${ROOT}/opt/pwsh"
  curl -fL -o /tmp/pwsh.tar.gz \
    https://github.com/PowerShell/PowerShell/releases/download/v7.4.6/powershell-7.4.6-linux-x64.tar.gz
  tar -xzf /tmp/pwsh.tar.gz -C "${ROOT}/opt/pwsh"
  chmod +x "${ROOT}/opt/pwsh/pwsh"
  rm -f /tmp/pwsh.tar.gz
fi

# 4. Portable Blender 5.2.2 in $ROOT/opt/blender
if [ ! -f "${ROOT}/opt/blender/blender" ]; then
  mkdir -p "${ROOT}/opt/blender"
  curl -fL -o /tmp/blender.tar.xz \
    "https://download.blender.org/release/Blender${BLENDER_SERIES}/blender-${BLENDER_VER}-linux-x64.tar.xz"
  PATH="${ROOT}/opt/cuda/bin:$PATH" tar -xJf /tmp/blender.tar.xz -C "${ROOT}/opt/blender" --strip-components=1
  rm -f /tmp/blender.tar.xz
fi

source "${SCRIPT_DIR}/init.sh"

# 5. ComfyUI with its own venv, created by setup_uv.py (same pins as install.md). An existing runtime is kept as is.
VENV_PYTHON="${COMFY_DIR}/.venv/bin/python"
if [ ! -x "${VENV_PYTHON}" ] || [ "$(cat "${COMFY_DIR}/.total-comfy-uv" 2>/dev/null)" = "installing" ]; then
  "${SETUP_UV[@]}"
fi
uv pip install --python "${VENV_PYTHON}" -r "${COMFY_DIR}/manager_requirements.txt" setuptools wheel ninja
if [ "${BACKEND}" = cu128 ]; then
  # Without this, INT8 models run on comfy-kitchen's slow fallback.
  "${VENV_PYTHON}" -I "${SCRIPT_DIR}/../install_comfy_kitchen.py"
fi

echo "✅ Toolchain under ${ROOT}/opt, ComfyUI at ${COMFY_DIR} ($("${VENV_PYTHON}" -c 'import sys, torch; print("Python %d.%d, torch %s" % (*sys.version_info[:2], torch.__version__))'))"
