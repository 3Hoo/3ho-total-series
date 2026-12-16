#!/usr/bin/env bash
# Linux helper for install_workflows.ps1: copies the workflows into ComfyUI with '/' model paths.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/init.sh"

exec pwsh -NoProfile -File "${SCRIPT_DIR}/../install_workflows.ps1" -ComfyUI "${COMFY_DIR:-${ROOT}/ComfyUI}" "$@"
