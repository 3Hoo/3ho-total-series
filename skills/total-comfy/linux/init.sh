#!/usr/bin/env bash

export ROOT="${ROOT:-/data1}"
export MAMBA_ROOT_PREFIX="${ROOT}/opt/mamba"
export CUDA_HOME="${ROOT}/opt/cuda"  # link to the env setup_once.sh selected
export PATH="${ROOT}/opt/blender:${ROOT}/opt/pwsh:${ROOT}/opt/uv:${CUDA_HOME}/bin:${PATH}"
export LD_LIBRARY_PATH="${CUDA_HOME}/lib:${CUDA_HOME}/lib64:${LD_LIBRARY_PATH:-}"

# Keep uv Python installs and model/package caches on the persistent volume ($ROOT)
export UV_PYTHON_INSTALL_DIR="${ROOT}/opt/uv-python"
export HF_HOME="${ROOT}/cache/hf"
export PIP_CACHE_DIR="${ROOT}/cache/pip"
export UV_CACHE_DIR="${ROOT}/cache/uv"
export TORCH_HOME="${ROOT}/cache/torch"
export TMPDIR="${ROOT}/cache/tmp"

ln -sf "${ROOT}/opt/blender/blender" /usr/local/bin/blender 2>/dev/null || true
ln -sf "${ROOT}/opt/pwsh/pwsh" /usr/local/bin/pwsh 2>/dev/null || true
ln -sf "${ROOT}/opt/uv/uv" /usr/local/bin/uv 2>/dev/null || true
if [ ! -e /usr/local/cuda ] || [[ "$(readlink /usr/local/cuda)" == "${ROOT}/opt/"* ]]; then
  ln -sfn "${CUDA_HOME}" /usr/local/cuda 2>/dev/null || true
fi

# A new pod resets the container root and its apt packages: reinstall them once per container.
# sudo -n never prompts, so sourcing stays non-interactive; failures only warn.
INIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -f /var/tmp/3ho-apt-packages.done ] && command -v apt-get >/dev/null 2>&1; then
  mkdir -p "${ROOT}/logs"
  echo "📦 New container: installing apt packages (log: ${ROOT}/logs/apt_packages.log)"
  SUDO="sudo -n" bash "${INIT_DIR}/apt_packages.sh" >"${ROOT}/logs/apt_packages.log" 2>&1 \
    || echo "⚠️ apt packages failed; see ${ROOT}/logs/apt_packages.log or run ${INIT_DIR}/setup_once.sh" >&2
fi

# Re-source this file in new shells (~/.bashrc may be reset with the container root, so this re-adds itself)
INIT_SH="${INIT_DIR}/init.sh"
if ! grep -qF "${INIT_SH}" ~/.bashrc 2>/dev/null; then
  echo "[ -f ${INIT_SH} ] && source ${INIT_SH}" >> ~/.bashrc
fi

echo "🚀 Restored environment from ${ROOT}: $(pwsh --version 2>/dev/null || echo 'pwsh N/A'), $(nvcc --version 2>/dev/null | grep release || echo 'nvcc N/A'), $(blender --version 2>/dev/null | head -n 1 || echo 'blender N/A')"
