#!/usr/bin/env bash
# Linux helper for start_comfy.ps1.
#   start_comfy.sh            foreground on 127.0.0.1:8188 (LISTEN / PORT env)
#   start_comfy.sh --bg       background daemon, log: $ROOT/logs/comfyui.log
#   start_comfy.sh --stop     stop the daemon
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/init.sh"

exec pwsh -NoProfile -File "${SCRIPT_DIR}/../start_comfy.ps1" -ComfyDir "${COMFY_DIR:-${ROOT}/ComfyUI}" "$@"
