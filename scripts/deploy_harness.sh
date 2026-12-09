#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 3 ]; then
  echo "Usage: $0 <HARNESS_ID: A|B|C|D> <PACK_ID> <TARGET_DIR> [SCENARIO_ID] [--dry-run]" >&2
  exit 2
fi

HARNESS_ID="$1"
PACK_ID="$2"
TARGET_DIR="$3"
shift 3

EXTRA_ARGS=()
for arg in "$@"; do
  if [ "$arg" = "--dry-run" ]; then
    EXTRA_ARGS+=(--dry-run)
  else
    EXTRA_ARGS+=(--scenario "$arg")
  fi
done

uv run harness-ctl validate
uv run harness-ctl deploy \
  --harness "${HARNESS_ID}" \
  --pack "${PACK_ID}" \
  --target "${TARGET_DIR}" \
  "${EXTRA_ARGS[@]}"
