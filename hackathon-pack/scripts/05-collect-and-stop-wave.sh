#!/usr/bin/env bash
# ============================================================================
# 05-collect-and-stop-wave.sh — Collect & Verify Evidence One Flow at a Time
# Runs inside weatherflow-orchestrator Codespace (Slot 1/2) AFTER stopping
# both experiment Codespaces from the finished scenario/wave (so 0 experiment
# Codespaces are running when orchestrator wakes).
# Wakes Flow 1 (Slot 2/2) -> copies & verifies sealed bundles -> STOPS Flow 1
# -> Wakes Flow 2 (Slot 2/2) -> copies & verifies sealed bundles -> STOPS Flow 2.
# NEVER deletes any Codespace!
# ============================================================================
set -euo pipefail

WAVE="${1:?Usage: $0 <1|2>}"
[[ "$WAVE" == "1" || "$WAVE" == "2" ]] || { echo "FAIL_CLOSED: Wave must be 1 or 2." >&2; exit 2; }

PACK_DIR="${PACK_DIR:-$(pwd)}"
MAP_FILE="$PACK_DIR/wave-codespaces.env"
COLLECT_ROOT="$PACK_DIR/collected"
[[ -f "$MAP_FILE" ]] || { echo "FAIL_CLOSED: $MAP_FILE missing." >&2; exit 2; }

# shellcheck disable=SC1090
source "$MAP_FILE"
[[ "$WAVE" == "1" ]] && FLOWS=("A" "B") || FLOWS=("C" "D")
mkdir -p "$COLLECT_ROOT"

echo "=== [05] Collecting & Verifying Wave $WAVE Evidence (Strictly <= 2 Running) ==="

for fl in "${FLOWS[@]}"; do
  var="FLOW_${fl}"
  CS_NAME="${!var:-}"
  [[ -n "$CS_NAME" ]] || { echo "FAIL_CLOSED: Missing $var in $MAP_FILE" >&2; exit 2; }

  DST="$COLLECT_ROOT/flow-${fl}"
  mkdir -p "$DST"
  echo "Waking Flow $fl ($CS_NAME) in Slot 2/2 to collect sealed evidence..."
  gh codespace cp -c "$CS_NAME" -r "remote:.local/state/wf-formal/evidence" "$DST/"
  gh codespace cp -c "$CS_NAME" -r "remote:.local/state/wf-formal/exports"  "$DST/"

  BUNDLES="$(find "$DST" -name "eligible-commit.bundle" -size +0c | wc -l | tr -d ' ')"
  EXPORTS="$(find "$DST" -name "*.json" | wc -l | tr -d ' ')"
  if [[ "$BUNDLES" -eq 0 ]]; then
    echo "FAIL_CLOSED: Zero non-empty eligible-commit.bundle found for Flow $fl! Leaving $CS_NAME inspected." >&2
    exit 2
  fi
  echo "PASS: Flow $fl verified ($BUNDLES sealed bundle(s), $EXPORTS JSON artifact(s)) -> $DST"

  echo "Stopping Flow $fl ($CS_NAME) [PRESERVED, NOT DELETED]..."
  gh codespace stop --codespace "$CS_NAME"
  sleep 3
done

echo "=== [05] VERDICT: Wave $WAVE evidence collected & verified; all experiment Codespaces STOPPED ==="
