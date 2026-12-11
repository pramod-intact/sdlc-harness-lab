#!/usr/bin/env bash
# ============================================================================
# 04-stage-scenario.sh — Stage ONLY Active Scenario (WF-S01|WF-S02|WF-S03)
# Runs inside weatherflow-orchestrator Codespace (Slot 1/2).
# Stages Flow 1 in Slot 2/2 -> STOPS Flow 1 -> Stages Flow 2 in Slot 2/2 ->
# STOPS Flow 2. NEVER exceeds 2 running Codespaces and NEVER exposes future
# scenarios! Prints exact next step: STOP orchestrator, then open A+B (or C+D).
# ============================================================================
set -euo pipefail

WAVE="${1:?Usage: $0 <1|2> <WF-S01|WF-S02|WF-S03>}"
SCEN="${2:?Usage: $0 <1|2> <WF-S01|WF-S02|WF-S03>}"
[[ "$WAVE" == "1" || "$WAVE" == "2" ]] || { echo "FAIL_CLOSED: Wave must be 1 or 2." >&2; exit 2; }
[[ "$SCEN" == "WF-S01" || "$SCEN" == "WF-S02" || "$SCEN" == "WF-S03" ]] || { echo "FAIL_CLOSED: Scenario must be WF-S01, WF-S02, or WF-S03." >&2; exit 2; }

PACK_DIR="${PACK_DIR:-$(pwd)}"
MAP_FILE="$PACK_DIR/wave-codespaces.env"
SCEN_DIR="$PACK_DIR/04-formal-scenarios/$SCEN"
SELF_CS="${CODESPACE_NAME:-}"

[[ -f "$MAP_FILE" ]] || { echo "FAIL_CLOSED: $MAP_FILE missing. Run scripts/03-start-wave.sh $WAVE first." >&2; exit 2; }
[[ -d "$SCEN_DIR/baseline" && -d "$SCEN_DIR/spec" ]] || { echo "FAIL_CLOSED: Missing $SCEN_DIR/{baseline,spec}" >&2; exit 2; }

# shellcheck disable=SC1090
source "$MAP_FILE"
[[ "$WAVE" == "1" ]] && FLOWS=("A" "B") || FLOWS=("C" "D")

echo "=== [04] Staging ONLY $SCEN onto Wave $WAVE (${FLOWS[*]}) — Strictly <= 2 Running ==="

for fl in "${FLOWS[@]}"; do
  var="FLOW_${fl}"
  CS_NAME="${!var:-}"
  [[ -n "$CS_NAME" ]] || { echo "FAIL_CLOSED: Missing $var in $MAP_FILE" >&2; exit 2; }

  echo "Waking Flow $fl ($CS_NAME) in Slot 2/2 to stage $SCEN..."
  gh codespace ssh -c "$CS_NAME" -- "rm -rf /tmp/active-scen && mkdir -p /tmp/active-scen"
  gh codespace cp -c "$CS_NAME" -r "$SCEN_DIR/baseline" "remote:/tmp/active-scen/baseline"
  gh codespace cp -c "$CS_NAME" -r "$SCEN_DIR/spec"     "remote:/tmp/active-scen/spec"

  echo "PASS: $SCEN staged on Flow $fl ($CS_NAME). Stopping Flow $fl to keep <= 2 slots..."
  gh codespace stop --codespace "$CS_NAME"
  sleep 3
done

case "$SCEN" in
  WF-S01) BUDGET=2100 ;;
  WF-S02) BUDGET=600  ;;
  WF-S03) BUDGET=420  ;;
esac

echo ""
echo "========================================================================"
echo "READY TO RUN $SCEN ON WAVE $WAVE (${FLOWS[*]})"
echo "1. STOP THIS ORCHESTRATOR CODESPACE NOW (GitHub Web UI -> Codespaces -> ... -> Stop codespace,"
echo "   or run: gh codespace stop --codespace \"\$CODESPACE_NAME\") so 0/2 are running!"
echo "2. Open Flow ${FLOWS[0]} & Flow ${FLOWS[1]} Codespaces in GitHub Web UI (2/2 running)."
echo "3. In BOTH terminals run:"
if [[ "$SCEN" == "WF-S01" ]]; then
  echo "     bash ~/cs-preflight.sh"
  echo "     export SESSION_DEADLINE_EPOCH=\$(( \$(date +%s) + 3600 ))"
fi
echo "     bash ~/cs-run-scenario.sh $SCEN $BUDGET \"\$SESSION_DEADLINE_EPOCH\""
echo "========================================================================"
