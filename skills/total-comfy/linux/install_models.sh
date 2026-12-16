#!/usr/bin/env bash
# Linux helper for install_models.ps1. Extra args pass through (e.g. -DryRun, -Delete, -Skip moss,qwen).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/init.sh"

exec pwsh -NoProfile -File "${SCRIPT_DIR}/../install_models.ps1" \
  -ComfyUI "${COMFY_DIR:-${ROOT}/ComfyUI}" -ModelsDir "${MODELS_DIR:-${ROOT}/models}" "$@"
