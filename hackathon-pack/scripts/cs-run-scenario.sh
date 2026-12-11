#!/usr/bin/env bash
# ============================================================================
# cs-run-scenario.sh — Independent Baseline Activation + Formal Scenario Runner
# Supports ALL 3 scenarios: WF-S01 (2100s), WF-S02 (600s), WF-S03 (420s)
# under a hard 60-minute (3600s) flow budget.
# Each scenario resets to its OWN designated independent v1.2 baseline!
# ============================================================================
set -euo pipefail
export PATH="$HOME/.dotnet:$HOME/.local/bin:$PATH"

SCEN="${1:?Usage: $0 <WF-S01|WF-S02|WF-S03> <budget-seconds> <session-deadline-epoch>}"
BUDGET_S="${2:?Pass budget seconds: WF-S01=2100, WF-S02=600, WF-S03=420}"
SESSION_DEADLINE="${3:?Pass 60m SESSION_DEADLINE_EPOCH (export SESSION_DEADLINE_EPOCH=\$(( \$(date +%s) + 3600 )))}"

WS="$(git rev-parse --show-toplevel)"
HARNESS="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['harness_id'])" "$WS/deployment-manifest.json")"
CTRL_DIR="$HOME/sdlc-harness-lab"
BENCH_DIR="${BENCH_DIR:-/workspaces/sdlc-bench}"
APPROVER="${APPROVER_NAME:-${USER:-operator}}"
export SDLC_BENCH_DB="$HOME/.local/share/sdlc-bench/formal_weatherflow_v1.2.db"

[[ -d /tmp/active-scen/baseline && -d /tmp/active-scen/spec ]] || {
  echo "FAIL_CLOSED: /tmp/active-scen missing. Run 04-stage-scenario.ps1 -Scenario $SCEN on work laptop first." >&2
  exit 2
}

RUN_TS="$(date -u +%Y%m%dT%H%M%SZ)"
CTRL_RUN_ID="wf-${HARNESS,,}-${SCEN,,}-${RUN_TS}"
ROOT="$HOME/.local/state/wf-formal"
STATE_DIR="$ROOT/runs/$CTRL_RUN_ID"
STATE_FILE="$STATE_DIR/state.json"
EVID_DIR="$ROOT/evidence/$CTRL_RUN_ID"
EXP_DIR="$ROOT/exports"
mkdir -p "$STATE_DIR" "$EVID_DIR" "$EXP_DIR"

run_ctl()   { (cd "$CTRL_DIR"  && uv run harness-ctl "$@"); }
run_bench() { (cd "$BENCH_DIR" && uv run python -m sdlc_bench "$@"); }

# Verify pins before every scenario
[[ "$(git -C "$CTRL_DIR" rev-parse HEAD)" == "d03854a1d2e96def6325d64c5d35ee823cf5f26b" ]] || { echo "FAIL_CLOSED: controller pin mismatch" >&2; exit 2; }
[[ "$(git -C "$BENCH_DIR" rev-parse HEAD)" == "79482ce926fa85db9db55e03f7a8b819e046e66a" ]] || { echo "FAIL_CLOSED: sdlc-bench v0.1.0 pin mismatch" >&2; exit 2; }

# 1. Reset application files cleanly to THIS scenario's independent v1.2 baseline
#    (NEVER inherits previous scenario's delivered implementation; preserves protected harness files!)
T_TR0=$(date +%s)
rm -rf "$WS/backend" "$WS/frontend" "$WS/scripts" "$WS/DEFECT_RESOLUTION.md" "$WS/README.md" "$WS/active-spec" "$WS/.github/hooks/sdlc-bench.json"
rm -rf "$HOME/.copilot/session-state"/* "$HOME/.config/github-copilot/history"/* 2>/dev/null || true

cp -r /tmp/active-scen/baseline/. "$WS/"
mkdir -p "$WS/active-spec"
cp -r /tmp/active-scen/spec/. "$WS/active-spec/"
rm -rf /tmp/active-scen

# Pre-restore packages if baseline contains backend/frontend (timed as transition)
[[ -d "$WS/backend"  ]] && (cd "$WS/backend"  && dotnet restore --nologo -v q 2>/dev/null || true)
[[ -d "$WS/frontend" ]] && (cd "$WS/frontend" && npm ci --silent --no-audit --no-fund 2>/dev/null || true)

git -C "$WS" add -A -- backend frontend scripts README.md .gitignore active-spec 2>/dev/null || true
git -C "$WS" diff --cached --quiet || git -C "$WS" commit -m "baseline(${SCEN}): activate independent v1.2 snapshot" >/dev/null
T_TRANSITION=$(( $(date +%s) - T_TR0 ))

# 2. Enforce hard 60-minute overall flow cap
NOW_S=$(date +%s)
REM_SESS=$(( SESSION_DEADLINE - NOW_S ))
[[ "$REM_SESS" -gt 0 ]] || { echo "HARD_CEILING_REACHED: 60-minute flow budget expired." >&2; exit 124; }
EFF_BUDGET=$(( BUDGET_S < REM_SESS ? BUDGET_S : REM_SESS ))
SCEN_DEADLINE=$(( NOW_S + EFF_BUDGET ))

# 3. Start SDLC Bench v0.1.0 run + Copilot hooks + harness-ctl v0.1.2
run_bench init >/dev/null
export SDLC_BENCH_RUN_ID="$(run_bench start --config "$HARNESS" --scenario "$SCEN" --repo "$WS" --notes "Formal WeatherFlow Lite v1.2" | head -n 1 | tr -d '\r')"
run_bench hooks generate --run-id "$SDLC_BENCH_RUN_ID" --repo "$WS" --force >/dev/null
run_ctl run-init --harness "$HARNESS" --workspace "$WS" --state "$STATE_FILE" --run-id "$CTRL_RUN_ID" >/dev/null

PROMPT_TEXT="Formal WeatherFlow Lite ${SCEN} task. Read active-spec/scenario.md and active-spec/common/*.md strictly. Do NOT modify protected harness files (.github/, policies/, shared/, harness-config/, harnesses/, deployment-manifest.json, validate.sh, review-validation.sh). Implement cleanly in backend/, frontend/, and required docs/tests."

echo "========================================================================"
echo "STARTED Flow $HARNESS | $SCEN | BENCH=$SDLC_BENCH_RUN_ID"
echo "Transition=${T_TRANSITION}s | Effective Budget=${EFF_BUDGET}s | Session Remaining=${REM_SESS}s"
echo "========================================================================"

seal_and_finish() {
  local status_mode="$1" reason="$2"
  rm -f "$WS/.github/hooks/sdlc-bench.json" && rmdir "$WS/.github/hooks" 2>/dev/null || true
  if [[ "$status_mode" == "completed" ]]; then
    git -C "$WS" add -A -- backend frontend scripts README.md DEFECT_RESOLUTION.md 2>/dev/null || true
    git -C "$WS" diff --cached --quiet || git -C "$WS" commit -m "delivery(${HARNESS}/${SCEN}): formal WeatherFlow Lite v1.2" >/dev/null
  fi
  local head_sha; head_sha="$(git -C "$WS" rev-parse HEAD)"
  git -C "$WS" bundle create "$EVID_DIR/eligible-commit.bundle" HEAD >/dev/null
  git -C "$WS" diff > "$EVID_DIR/partial-uncommitted.patch" 2>/dev/null || true
  cp -f "$STATE_FILE" "$EVID_DIR/controller-state.json" 2>/dev/null || true

  local imp=0 unavail=0
  for uf in "$STATE_DIR/${CTRL_RUN_ID}-artifacts/usage"/*.json; do
    [[ -e "$uf" ]] || continue
    if [[ -s "$uf" ]] && run_bench usage import-copilot "$SDLC_BENCH_RUN_ID" "$uf" >/dev/null 2>&1; then imp=$((imp+1)); else unavail=$((unavail+1)); fi
  done

  if [[ "$status_mode" == "completed" ]]; then
    run_bench finish "$SDLC_BENCH_RUN_ID" >/dev/null
  else
    run_bench abort "$SDLC_BENCH_RUN_ID" --reason "$reason" >/dev/null
  fi
  run_bench metrics calculate "$SDLC_BENCH_RUN_ID" >/dev/null || true
  run_bench export "$SDLC_BENCH_RUN_ID" --output "$EXP_DIR/${HARNESS}-${SCEN}-${SDLC_BENCH_RUN_ID}.json" >/dev/null
  printf '%s  eligible-commit.bundle\n' "$(sha256sum "$EVID_DIR/eligible-commit.bundle" | awk '{print $1}')" > "$EVID_DIR/delivery-evidence.sha256"
  echo "========================================================================"
  echo "DONE Flow $HARNESS | $SCEN | status=$status_mode | SHA=${head_sha:0:12} | usage_imp=$imp unavail=$unavail"
  echo "Sealed: $EVID_DIR/eligible-commit.bundle"
  echo "========================================================================"
}

handle_approval() {
  local stage="$1"
  local sj summary files_str role trig
  sj="$(run_ctl run-status --state "$STATE_FILE")"
  summary="$(python3 -c "import json,sys; h=json.load(sys.stdin)['stage_states'][sys.argv[1]].get('handoff') or {}; print(h.get('summary','(none)'))" "$stage" <<< "$sj")"
  files_str="$(python3 -c "import json,sys; h=json.load(sys.stdin)['stage_states'][sys.argv[1]].get('handoff') or {}; print(', '.join(h.get('files_changed',[])) or '(none)')" "$stage" <<< "$sj")"
  role="$(python3 -c "import json,sys; h=json.load(sys.stdin)['stage_states'][sys.argv[1]].get('handoff') or {}; print(h.get('agent_role','unknown'))" "$stage" <<< "$sj")"
  trig="$(python3 -c "import json,sys; ev=json.load(sys.stdin)['stage_states'][sys.argv[1]].get('risk_evaluation') or {}; print(', '.join(ev.get('matched_triggers',[])) or 'mandatory')" "$stage" <<< "$sj")"

  local act_id app_id
  act_id="$(run_bench human start "$SDLC_BENCH_RUN_ID" --activity review --planned | awk '{print $1}')"
  app_id="$(run_bench approval request "$SDLC_BENCH_RUN_ID" --stage "$stage" --agent "$role" --trigger "$trig" | awk '{print $1}')"
  run_bench approval review "$app_id" >/dev/null

  while true; do
    echo "------------------------------------------------------------------------"
    echo "HUMAN APPROVAL [Flow $HARNESS | $SCEN | stage=$stage | trigger=$trig | left=$((SCEN_DEADLINE - $(date +%s)))s]"
    echo "  Summary : $summary"
    echo "  Files   : $files_str"
    read -r -p "  Action: [A] Approve  [R] Reject+Rework  [V] View DiffStat  [Q] Abort: " ch
    case "${ch^^}" in
      A)
        run_bench approval decide "$app_id" --decision approved --reason "Human approval ($HARNESS/$SCEN/$stage)" >/dev/null
        run_bench human stop "$act_id" >/dev/null
        run_ctl run-approve --state "$STATE_FILE" --stage "$stage" --approver "$APPROVER" --decision approved --reason "Human approval" >/dev/null
        return 0 ;;
      R)
        read -r -p "  Rejection feedback: " fb; [[ -z "$fb" ]] && fb="Rework requested"
        run_bench approval decide "$app_id" --decision rejected --correction --reason "$fb" >/dev/null
        run_bench human stop "$act_id" >/dev/null
        run_ctl run-approve --state "$STATE_FILE" --stage "$stage" --approver "$APPROVER" --decision rejected --reason "$fb" >/dev/null
        run_ctl run-rework --state "$STATE_FILE" --stage "$stage" --reason "$fb" >/dev/null
        return 0 ;;
      V) git -C "$WS" status --short; git -C "$WS" diff --stat ;;
      Q)
        run_bench human stop "$act_id" >/dev/null
        seal_and_finish "aborted" "Operator aborted at $stage"
        exit 130 ;;
      *) echo "Enter A, R, V, or Q." ;;
    esac
  done
}

# 4. Execute Flow A (human_led interactive Copilot) vs Flows B/C/D (harness-ctl automated loop)
if [[ "$HARNESS" == "A" ]]; then
  UDIR="$STATE_DIR/${CTRL_RUN_ID}-artifacts/usage"; mkdir -p "$UDIR"
  DEV_ACT="$(run_bench human start "$SDLC_BENCH_RUN_ID" --activity development --planned | awk '{print $1}')"
  set +e
  timeout --kill-after=10s "${EFF_BUDGET}s" copilot -C "$WS" --usage-output-file "$UDIR/release-interactive.json" -i "$PROMPT_TEXT"
  RC=$?
  set -e
  run_bench human stop "$DEV_ACT" >/dev/null
  if [[ "$RC" -eq 124 || "$RC" -eq 137 ]]; then
    seal_and_finish "aborted" "Flow A deadline expired (${EFF_BUDGET}s)"; exit 0
  fi
  HF="$STATE_DIR/release-handoff.json"
  printf '{"stage":"release","agent_role":"human","status":"completed","summary":"Flow A human-led delivery for %s","files_changed":["backend","frontend"],"checks_run":["human-led"],"open_risks":[]}\n' "$SCEN" > "$HF"
  run_ctl run-submit --state "$STATE_FILE" --stage release --handoff "$HF" >/dev/null
  handle_approval "release"
  run_ctl run-advance --state "$STATE_FILE" >/dev/null
  seal_and_finish "completed" "ok"
else
  FIRST=1; TIMED_OUT=0
  while true; do
    REM=$(( SCEN_DEADLINE - $(date +%s) ))
    [[ "$REM" -gt 0 ]] || { TIMED_OUT=1; break; }
    set +e
    if [[ "$FIRST" -eq 1 ]]; then
      OUT="$(timeout --kill-after=10s "${REM}s" bash -c "cd '$CTRL_DIR' && uv run harness-ctl run --state '$STATE_FILE' --prompt \"\$1\"" _ "$PROMPT_TEXT")"
      RC=$?; FIRST=0
    else
      OUT="$(timeout --kill-after=10s "${REM}s" bash -c "cd '$CTRL_DIR' && uv run harness-ctl resume --state '$STATE_FILE'")"
      RC=$?
    fi
    set -e
    [[ "$RC" -eq 124 || "$RC" -eq 137 ]] && { TIMED_OUT=1; break; }
    OUTCOME="$(python3 -c "import json,sys; print(json.load(sys.stdin).get('outcome','error'))" <<< "$OUT" 2>/dev/null || echo error)"
    STAGE="$(python3 -c "import json,sys; print(json.load(sys.stdin).get('stage',''))" <<< "$OUT" 2>/dev/null || echo '')"
    case "$OUTCOME" in
      completed) break ;;
      paused_for_approval) handle_approval "$STAGE" ;;
      paused_for_intervention|paused_stale_approval|paused_security_blocker|failed_invocation|failed_malformed_handoff)
        echo "WARN [$HARNESS/$SCEN]: $OUTCOME at stage '$STAGE'"
        read -r -p "  Recovery: [R] Rework/Retry  [Q] Abort: " rec
        if [[ "${rec^^}" == "R" && -n "$STAGE" ]]; then
          run_ctl run-rework --state "$STATE_FILE" --stage "$STAGE" --reason "Operator recovery ($OUTCOME)" >/dev/null
        else
          seal_and_finish "aborted" "Aborted after $OUTCOME at $STAGE"; exit 1
        fi ;;
      *) seal_and_finish "aborted" "Controller error rc=$RC"; exit 1 ;;
    esac
  done
  if [[ "$TIMED_OUT" -eq 1 ]]; then
    seal_and_finish "aborted" "Scenario/session deadline expired (${EFF_BUDGET}s)"
  else
    seal_and_finish "completed" "ok"
  fi
fi
