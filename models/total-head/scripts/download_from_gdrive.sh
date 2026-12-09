#!/usr/bin/env bash
set -euo pipefail

DEST="./total-head-work"
FOLDER_ID=""
MANIFEST=""
RCLONE_REMOTE=""

usage() {
    cat <<'EOF'
Usage: download_from_gdrive.sh [OPTIONS]
  --folder-id <GDRIVE_FOLDER_ID>   Download entire uploaded transfer folder via gdown --folder
  --manifest <gdrive_manifest.json> Download each archive by gdrive_id via gdown and verify sha256
  --rclone-remote <remote:path>     Download bundles via rclone copy
  --dest <dir>                      Target workspace directory (default: ./total-head-work)
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --folder-id) FOLDER_ID="$2"; shift 2 ;;
        --manifest) MANIFEST="$2"; shift 2 ;;
        --rclone-remote) RCLONE_REMOTE="$2"; shift 2 ;;
        --dest) DEST="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage; exit 2 ;;
    esac
done

mkdir -p "$DEST"
DL_DIR="$DEST/_downloads"
mkdir -p "$DL_DIR"

ensure_gdown() {
    if ! command -v gdown >/dev/null 2>&1; then
        python3 -m pip install -q --user gdown
        export PATH="$HOME/.local/bin:$PATH"
    fi
}

if [[ -n "$RCLONE_REMOTE" ]]; then
    echo "Syncing from rclone remote: $RCLONE_REMOTE -> $DL_DIR"
    rclone copy "$RCLONE_REMOTE" "$DL_DIR" --progress
elif [[ -n "$FOLDER_ID" ]]; then
    ensure_gdown
    echo "Downloading Google Drive folder ID=$FOLDER_ID -> $DL_DIR"
    gdown --folder "https://drive.google.com/drive/folders/${FOLDER_ID}" -O "$DL_DIR" --remaining-ok
elif [[ -n "$MANIFEST" ]]; then
    ensure_gdown
    echo "Downloading files listed in $MANIFEST -> $DL_DIR"
    python3 - "$MANIFEST" "$DL_DIR" <<'PY'
import hashlib, json, subprocess, sys
from pathlib import Path

manifest = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
dl_dir = Path(sys.argv[2])
for item in manifest["files"]:
    fid = item["gdrive_id"]
    if not fid or "PASTE_" in fid:
        raise SystemExit(f"Missing gdrive_id for {item['filename']} in {sys.argv[1]}")
    out = dl_dir / item["filename"]
    subprocess.run(["gdown", "--id", fid, "-O", str(out)], check=True)
    got = hashlib.sha256(out.read_bytes()).hexdigest()
    if got != item["sha256"]:
        raise SystemExit(f"SHA256 mismatch for {out.name}: expected {item['sha256']}, got {got}")
    print(f"Verified {out.name} ({got})")
PY
else
    echo "Specify one of --folder-id, --manifest, or --rclone-remote" >&2
    usage
    exit 2
fi

SHA_FILE="$(find "$DL_DIR" -maxdepth 2 -name 'manifest-*.sha256' | head -n 1 || true)"
if [[ -n "$SHA_FILE" ]]; then
    echo "Verifying checksums with $(basename "$SHA_FILE")..."
    (cd "$(dirname "$SHA_FILE")" && sha256sum -c "$(basename "$SHA_FILE")")
fi

echo "Unpacking archives into $DEST..."
for arc in "$DL_DIR"/totalhead-code-*.tar.gz "$DL_DIR"/totalhead-data-*.tar.gz "$DL_DIR"/totalhead-ckpt-*.tar.gz; do
    if [[ -f "$arc" ]]; then
        echo "  -> $(basename "$arc")"
        tar -xzf "$arc" -C "$DEST"
    fi
done

echo "Ready at $DEST. Next: cd $DEST && bash scripts/linux_bootstrap.sh"
