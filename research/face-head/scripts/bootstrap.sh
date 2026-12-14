#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
export PATH="$HOME/.local/bin:$PATH"

if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
    printf '%s\n' 'This bootstrap targets x86_64 Linux.' >&2
    exit 2
fi

if ! command -v uv >/dev/null; then
    installer="$(mktemp)"
    trap 'rm -f -- "$installer"' EXIT
    curl -fsSL https://astral.sh/uv/0.13.5/install.sh -o "$installer"
    UV_NO_MODIFY_PATH=1 sh "$installer"
fi

nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
uv sync --locked --python 3.12
uv run --no-sync python -m face_head doctor --device cuda "$@"
