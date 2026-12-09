#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

RUN_NAME="${1:?Usage: pack_results.sh <RUN_NAME>}"
RUN_DIR="runs/${RUN_NAME}"
if [[ ! -d "$RUN_DIR" ]]; then
    echo "Run directory not found: $RUN_DIR" >&2
    exit 1
fi

mkdir -p transfer
TS="$(date -u +%Y%m%d-%H%M%S)"
OUT_TAR="transfer/totalhead-results-${RUN_NAME}-${TS}.tar.gz"
OUT_SHA="transfer/totalhead-results-${RUN_NAME}-${TS}.sha256"

FILES=()
for f in best.pt latest.pt history.jsonl train.log lora.pt eval_comparison.json; do
    if [[ -f "${RUN_DIR}/${f}" ]]; then
        FILES+=("${RUN_DIR}/${f}")
    fi
done
if [[ -d "${RUN_DIR}/previews" ]]; then
    FILES+=("${RUN_DIR}/previews")
fi

if [[ ${#FILES[@]} -eq 0 ]]; then
    echo "No result files found in ${RUN_DIR}" >&2
    exit 1
fi

tar -czf "$OUT_TAR" "${FILES[@]}"
sha256sum "$OUT_TAR" > "$OUT_SHA"
echo "Packed results: $OUT_TAR ($(du -h "$OUT_TAR" | cut -f1))"
cat "$OUT_SHA"
