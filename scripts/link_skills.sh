#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 1 ]; then
  echo "Usage: bash scripts/link_skills.sh <TARGET_SKILLS_DIR> [--legacy-aliases] [--force]" >&2
  exit 1
fi

TARGET_DIR="$1"
shift
LEGACY=0
FORCE=0
for arg in "$@"; do
  case "$arg" in
    --legacy-aliases) LEGACY=1 ;;
    --force) FORCE=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 1 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SOURCE_SKILLS="${REPO_ROOT}/skills"

mkdir -p "${TARGET_DIR}"

link_one() {
  local name="$1"
  local src="$2"
  local dst="${TARGET_DIR}/${name}"
  if [ -e "${dst}" ] || [ -L "${dst}" ]; then
    if [ "${FORCE}" -eq 1 ] && [ -L "${dst}" ]; then
      rm -f "${dst}"
    else
      echo "SKIP (already exists): ${dst}"
      return 0
    fi
  fi
  ln -s "${src}" "${dst}"
  echo "LINKED ${dst} -> ${src}"
}

link_one "total-board" "${SOURCE_SKILLS}/total-board"
link_one "total-3d" "${SOURCE_SKILLS}/total-3d"
link_one "total-pixel" "${SOURCE_SKILLS}/total-pixel"
link_one "total-vfx" "${SOURCE_SKILLS}/total-vfx"
link_one "total-comfy" "${SOURCE_SKILLS}/total-comfy"
link_one "total-scout" "${SOURCE_SKILLS}/total-scout"

if [ "${LEGACY}" -eq 1 ]; then
  link_one "comfyui-workflows" "${SOURCE_SKILLS}/total-comfy"
fi
