#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
USE_SYSTEM_TORCH=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --use-system-torch) USE_SYSTEM_TORCH=1; shift ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done

if [[ "$(uname -s)" != "Linux" || "$(uname -m)" != "x86_64" ]]; then
    echo "This bootstrap targets x86_64 Linux." >&2
    exit 2
fi

echo "=== GPU Check ==="
nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version --format=csv,noheader

if [[ ! -d ".venv" ]]; then
    if [[ "$USE_SYSTEM_TORCH" -eq 1 ]]; then
        python3 -m venv --system-site-packages .venv
    else
        python3 -m venv .venv
    fi
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip

if [[ "$USE_SYSTEM_TORCH" -eq 0 ]]; then
    if ! python -c "import torch; assert torch.cuda.is_available()" >/dev/null 2>&1; then
        echo "Installing PyTorch CUDA (cu124) into .venv..."
        python -m pip install torch --index-url https://download.pytorch.org/whl/cu124
    fi
fi

python -m pip install -r requirements-linux.txt

echo "=== PyTorch & CUDA BF16 Self-Check ==="
python - <<'PY'
import torch
print("torch:", torch.__version__, "cuda_available:", torch.cuda.is_available())
assert torch.cuda.is_available(), "CUDA not available!"
print("device:", torch.cuda.get_device_name(0), "bf16_supported:", torch.cuda.is_bf16_supported())
PY

echo "=== Running TotalHead Unit Tests ==="
python -m unittest discover -s tests -v
echo "Bootstrap OK."
