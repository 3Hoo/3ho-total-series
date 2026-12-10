#!/usr/bin/env bash
set -euo pipefail

REPO="3Ho/totalhead-ar-v2"
TAG="ar-v2"
DEST="./total-head-ar-v2"

usage() {
    cat <<'EOF'
Usage: download_from_hf.sh [OPTIONS]
  --repo <owner/name>   Hugging Face dataset repo ID (default: 3Ho/totalhead-ar-v2)
  --tag <tag>           Bundle tag (default: ar-v2)
  --dest <dir>          Target workspace directory (default: ./total-head-ar-v2)

Requires HF_TOKEN environment variable for private repositories.
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --repo) REPO="$2"; shift 2 ;;
        --tag) TAG="$2"; shift 2 ;;
        --dest) DEST="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage; exit 2 ;;
    esac
done

if [[ -z "${HF_TOKEN:-}" ]]; then
    echo "Error: HF_TOKEN environment variable is required to access private repo ${REPO}." >&2
    exit 1
fi

mkdir -p "$DEST"
DL_DIR="$DEST/_downloads"
mkdir -p "$DL_DIR"

BASE_URL="https://huggingface.co/datasets/${REPO}/resolve/main"
FILES=(
    "manifest-${TAG}.sha256"
    "totalhead-code-${TAG}.tar.gz"
    "totalhead-data-${TAG}.tar.gz"
)

echo "Downloading TotalHead (${TAG}) from Hugging Face dataset ${REPO} -> ${DL_DIR}"
for fname in "${FILES[@]}"; do
    echo "  <- ${fname}"
    curl -fL --retry 3 --progress-bar \
        -H "Authorization: Bearer ${HF_TOKEN}" \
        -o "${DL_DIR}/${fname}" \
        "${BASE_URL}/${fname}"
done

echo "Verifying SHA-256 checksums..."
(cd "$DL_DIR" && sha256sum -c "manifest-${TAG}.sha256")

echo "Unpacking archives into ${DEST}..."
for arc in "$DL_DIR"/totalhead-code-${TAG}.tar.gz "$DL_DIR"/totalhead-data-${TAG}.tar.gz; do
    echo "  -> $(basename "$arc")"
    tar -xzf "$arc" -C "$DEST"
done

echo "Ready at ${DEST}. Next: cd ${DEST} && bash scripts/linux_bootstrap.sh"
