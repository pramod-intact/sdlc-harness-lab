#!/usr/bin/env bash
# ============================================================================
# 03-start-wave.sh — Prepare Wave 1 (A+B) or Wave 2 (C+D) Within MAX 2 Slots
# Runs inside weatherflow-orchestrator Codespace (which occupies Slot 1/2!).
# Creates/prepares each wave flow ONE AT A TIME in Slot 2/2 (stopping Flow 1
# before preparing Flow 2), uploads ONLY cs-preflight.sh & cs-run-scenario.sh,
# and NEVER deletes historical calculator Codespaces.
# ============================================================================
set -euo pipefail

WAVE="${1:?Usage: $0 <1|2>}"
[[ "$WAVE" == "1" || "$WAVE" == "2" ]] || { echo "FAIL_CLOSED: Wave must be 1 or 2." >&2; exit 2; }

PACK_DIR="${PACK_DIR:-$(pwd)}"
ORG="${ORG:-pramod-intact}"
BRANCH="${BRANCH:-exp/weatherflow-v1.2}"
MAP_FILE="$PACK_DIR/wave-codespaces.env"
SELF_CS="${CODESPACE_NAME:-}"

[[ "$WAVE" == "1" ]] && FLOWS=("a" "b") || FLOWS=("c" "d")

echo "=== [03] Preparing Wave $WAVE (Flows: ${FLOWS[*]}) — MAX 2 Running Codespaces ==="

# Helper: stop every running Codespace EXCEPT this orchestrator ($SELF_CS) — NEVER delete!
stop_others() {
  local cs_json
  cs_json="$(gh codespace list --json name,repository,state,displayName)"
  python3 - "$SELF_CS" <<< "$cs_json" <<'PY' | while IFS= read -r cname; do
import json, sys
self_cs = sys.argv[1]
for c in json.loads(sys.stdin.read() or "[]"):
    if c.get("state") in ("Available", "Starting") and c.get("name") != self_cs:
        print(c["name"])
PY
    [[ -z "$cname" ]] && continue
    echo "Stopping running Codespace '$cname' [PRESERVED, NOT DELETED]..."
    gh codespace stop --codespace "$cname"
  done
  sleep 3
}

stop_others
touch "$MAP_FILE"

for f in "${FLOWS[@]}"; do
  U="${f^^}"
  DISP="wf-${f}-formal-v12"
  REPO_FULL="$ORG/weatherflow-${f}"

  # Check if wf-{f}-formal-v12 already exists
  EXISTING="$(gh codespace list --json name,repository,displayName | python3 -c "
import json, sys
for c in json.load(sys.stdin):
    if c.get('displayName') == '$DISP' and c.get('repository') == '$REPO_FULL':
        print(c['name']); break
")"

  if [[ -n "$EXISTING" ]]; then
    CS_NAME="$EXISTING"
    echo "Waking existing Flow $U Codespace ($CS_NAME) in Slot 2/2..."
    gh codespace ssh -c "$CS_NAME" -- "echo awake" >/dev/null
  else
    echo "Creating fresh Flow $U Codespace ($DISP) on $REPO_FULL ($BRANCH) in Slot 2/2..."
    CS_NAME="$(gh codespace create --repo "$REPO_FULL" --branch "$BRANCH" --display-name "$DISP" | tail -n 1 | tr -d '\r')"
  fi

  # Upload ONLY the 2 agent-safe scripts (never organiser/evaluator assets!)
  gh codespace cp -c "$CS_NAME" "$PACK_DIR/scripts/cs-preflight.sh" "remote:cs-preflight.sh"
  gh codespace cp -c "$CS_NAME" "$PACK_DIR/scripts/cs-run-scenario.sh" "remote:cs-run-scenario.sh"
  gh codespace ssh -c "$CS_NAME" -- "chmod 0755 ~/cs-preflight.sh ~/cs-run-scenario.sh"

  # Record CS_NAME in wave-codespaces.env
  grep -v "^FLOW_${U}=" "$MAP_FILE" > "${MAP_FILE}.tmp" || true
  printf 'FLOW_%s="%s"\n' "$U" "$CS_NAME" >> "${MAP_FILE}.tmp"
  mv "${MAP_FILE}.tmp" "$MAP_FILE"

  echo "PASS: Flow $U prepared ($CS_NAME). Stopping Flow $U to free Slot 2/2..."
  gh codespace stop --codespace "$CS_NAME"
  sleep 3
done

echo ""
echo "=== [03] Wave $WAVE Prepared (1/2 running: orchestrator only) ==="
echo "Next step: stage WF-S01 before stopping orchestrator:"
echo "  bash scripts/04-stage-scenario.sh $WAVE WF-S01"
