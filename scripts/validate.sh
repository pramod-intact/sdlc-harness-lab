#!/usr/bin/env bash
# ============================================================================
# validate.sh — Automated Codespaces Validation Runner for WeatherFlow (A/B/C/D)
#
# Usage:
#   bash validate.sh                    Start or resume validation
#   bash validate.sh --resume           Resume existing validation session
#   bash validate.sh --status           Show session, controller, and bench status
#   bash validate.sh --governance-probe Run isolated C/D governance probes
# ============================================================================
set -euo pipefail

# --- Configuration & Overridable Defaults -----------------------------------
CTRL_REPO_URL="${CTRL_REPO_URL:-https://github.com/pramod-intact/sdlc-harness-lab.git}"
CTRL_COMMIT="${CTRL_COMMIT:-b9de4accd2cb4f7744e845631d246ebdff7edfa4}"
CTRL_DIR="${CTRL_DIR:-$HOME/sdlc-harness-lab}"
BENCH_DIR="${BENCH_DIR:-/workspaces/sdlc-bench}"
PERSIST_ROOT="${PERSIST_ROOT:-$HOME/.local/state/sdlc-harness-lab}"
BENCH_EXPORTS="${BENCH_EXPORTS:-$HOME/.local/state/sdlc-bench/exports}"
DASHBOARD_HOST="${DASHBOARD_HOST:-127.0.0.1}"
DASHBOARD_PORT="${DASHBOARD_PORT:-8503}"
COPILOT_CMD="${COPILOT_CMD:-copilot}"
SKIP_PREREQ_CHECK="${SKIP_PREREQ_CHECK:-0}"
SKIP_DASHBOARD="${SKIP_DASHBOARD:-0}"
APPROVER_NAME="${APPROVER_NAME:-${USER:-operator}}"

REHEARSAL_BRANCH="rehearsal/python-calc"
REHEARSAL_SCENARIO="calc-rehearsal"
REHEARSAL_TASK="Disposable rehearsal only (do NOT build WeatherFlow): create rehearsal/calculator.py with add, subtract, multiply, and divide (raising ZeroDivisionError on division by zero) and rehearsal/test_calculator.py with passing pytest unit tests."

# --- Python Helper Detection ------------------------------------------------
if [[ -n "${PYTHON_BIN:-}" ]]; then
  PY="$PYTHON_BIN"
elif command -v python3 >/dev/null 2>&1; then
  PY="python3"
elif command -v python >/dev/null 2>&1; then
  PY="python"
else
  echo "ERROR: python3/python is required on PATH." >&2
  exit 1
fi

# --- Mode Parsing -----------------------------------------------------------
MODE="run"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --resume) MODE="resume"; shift ;;
    --status) MODE="status"; shift ;;
    --governance-probe) MODE="probe"; shift ;;
    -h|--help)
      sed -n '2,10p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $1 (use --resume, --status, or --governance-probe)" >&2
      exit 2
      ;;
  esac
done

# --- Logging Helpers --------------------------------------------------------
info()  { printf '[validate] %s\n' "$*"; }
warn()  { printf '[validate] WARN: %s\n' "$*" >&2; }
err()   { printf '[validate] ERROR: %s\n' "$*" >&2; }
hr()    { printf '%s\n' "------------------------------------------------------------------------"; }

prompt_read() {
  local __var="$1" prompt_msg="$2" default_val="$3" __val=""
  if read -r -p "$prompt_msg" __val; then
    __val="${__val//$'\r'/}"
    printf -v "$__var" '%s' "$__val"
  else
    printf -v "$__var" '%s' "$default_val"
  fi
}

# --- Command Wrappers (Support Real CLIs & Test Stubs) ----------------------
run_ctl() {
  if [[ -n "${HARNESS_CTL_CMD:-}" ]]; then
    # shellcheck disable=SC2086
    $HARNESS_CTL_CMD "$@"
  else
    (cd "$CTRL_DIR" && uv run harness-ctl "$@")
  fi
}

run_bench() {
  if [[ -n "${SDLC_BENCH_CMD:-}" ]]; then
    # shellcheck disable=SC2086
    $SDLC_BENCH_CMD "$@"
  else
    (cd "$BENCH_DIR" && uv run python -m sdlc_bench "$@")
  fi
}

run_pytest_check() {
  local test_file="$1"
  if [[ -n "${PYTEST_CMD:-}" ]]; then
    # shellcheck disable=SC2086
    $PYTEST_CMD "$test_file"
  elif command -v pytest >/dev/null 2>&1; then
    pytest -q "$test_file"
  elif [[ -d "$CTRL_DIR" ]] && command -v uv >/dev/null 2>&1; then
    (cd "$CTRL_DIR" && uv run pytest -q "$test_file")
  else
    "$PY" -m pytest -q "$test_file"
  fi
}

# --- Workspace & Harness Detection ------------------------------------------
detect_workspace() {
  WS="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
  REPO_NAME="$(basename "$WS")"
  REPO_SHA="$(git -C "$WS" rev-parse --short HEAD 2>/dev/null || echo 'unknown')"

  local manifest_json="$WS/deployment-manifest.json"
  if [[ -f "$manifest_json" ]]; then
    HARNESS="$("$PY" -c "import json,sys; d=json.load(open(sys.argv[1],encoding='utf-8')); print(d['harness_id'])" "$manifest_json")"
    HARNESS_VERSION="$("$PY" -c "import json,sys; d=json.load(open(sys.argv[1],encoding='utf-8')); print(d.get('harness_version','unknown'))" "$manifest_json")"
    HARNESS_MODE="$("$PY" -c "import json,sys; d=json.load(open(sys.argv[1],encoding='utf-8')); print(d.get('harness_mode','unknown'))" "$manifest_json")"
    POLICY_MODE="$("$PY" -c "import json,sys; d=json.load(open(sys.argv[1],encoding='utf-8')); print(d.get('policy_mode','unknown'))" "$manifest_json")"
  else
    case "$REPO_NAME" in
      *weatherflow-a*) HARNESS="A"; HARNESS_MODE="human_led"; POLICY_MODE="final_only" ;;
      *weatherflow-b*) HARNESS="B"; HARNESS_MODE="autonomous"; POLICY_MODE="final_only" ;;
      *weatherflow-c*) HARNESS="C"; HARNESS_MODE="specialist"; POLICY_MODE="stage_based" ;;
      *weatherflow-d*) HARNESS="D"; HARNESS_MODE="specialist"; POLICY_MODE="risk_based" ;;
      *)
        err "Could not detect harness A/B/C/D from $WS (missing deployment-manifest.json)."
        exit 1
        ;;
    esac
    HARNESS_VERSION="unknown"
  fi

  mkdir -p "$PERSIST_ROOT/validate-sessions" "$BENCH_EXPORTS"
  chmod 700 "$PERSIST_ROOT" "$PERSIST_ROOT/validate-sessions" 2>/dev/null || true
  SESSION_FILE="$PERSIST_ROOT/validate-sessions/${REPO_NAME}.env"
}

save_session() {
  cat > "$SESSION_FILE" <<EOF
HARNESS="${HARNESS}"
WS="${WS}"
RUN_ID="${RUN_ID:-}"
STATE_DIR="${STATE_DIR:-}"
STATE_FILE="${STATE_FILE:-}"
SDLC_BENCH_RUN_ID="${SDLC_BENCH_RUN_ID:-}"
SDLC_BENCH_DB="${SDLC_BENCH_DB:-}"
FINALIZED="${FINALIZED:-0}"
EOF
  chmod 600 "$SESSION_FILE" 2>/dev/null || true
}

load_session() {
  if [[ -f "$SESSION_FILE" ]]; then
    # shellcheck disable=SC1090
    source "$SESSION_FILE"
    return 0
  fi
  return 1
}

# --- Prerequisite & Version Verification ------------------------------------
check_prerequisites() {
  [[ "$SKIP_PREREQ_CHECK" == "1" ]] && return 0
  info "Checking prerequisites and pinned toolchain versions..."
  local missing=0
  for bin in git uv "$COPILOT_CMD"; do
    if ! command -v "$bin" >/dev/null 2>&1; then
      err "Required command not found: $bin"
      missing=1
    fi
  done
  if [[ "$missing" -ne 0 ]]; then
    exit 1
  fi

  local v_dotnet v_node v_py v_uv v_cop
  v_dotnet="$(dotnet --version 2>/dev/null || echo 'missing')"
  v_node="$(node -v 2>/dev/null || echo 'missing')"
  v_py="$("$PY" --version 2>/dev/null | awk '{print $2}' || echo 'missing')"
  v_uv="$(uv --version 2>/dev/null | awk '{print $2}' || echo 'missing')"
  v_cop="$("$COPILOT_CMD" --version 2>/dev/null | head -n 1 || echo 'unknown')"

  info "  dotnet  : $v_dotnet (pinned: 10.0.100)"
  info "  node    : $v_node (pinned: v22.14.0)"
  info "  python  : $v_py (pinned: 3.12.16)"
  info "  uv      : $v_uv (pinned: 0.13.13)"
  info "  copilot : $v_cop"

  [[ "$v_dotnet" == "10.0.100" ]] || warn "dotnet version differs from pinned 10.0.100"
  [[ "$v_node" == "v22.14.0" ]]  || warn "node version differs from pinned v22.14.0"
  [[ "$v_py" == "3.12.16" ]]     || warn "python version differs from pinned 3.12.16"
  [[ "$v_uv" == "0.13.13" ]]     || warn "uv version differs from pinned 0.13.13"

  # Preflight check: verify non-interactive Copilot CLI permission flags for B/C/D
  if [[ "$HARNESS" != "A" ]]; then
    local cop_help
    cop_help="$("$COPILOT_CMD" --help 2>&1 || true)"
    if ! printf '%s' "$cop_help" | grep -q -- "--allow-tool" || ! printf '%s' "$cop_help" | grep -q -- "--deny-tool"; then
      err "Installed Copilot CLI ($v_cop) does not advertise --allow-tool / --deny-tool in --help."
      exit 1
    fi
    info "  copilot flags : --allow-tool / --deny-tool verified"
  fi
}

# --- External Controller & SDLC Bench Setup ---------------------------------
ensure_controller() {
  if [[ -n "${HARNESS_CTL_CMD:-}" ]]; then
    return 0
  fi
  if [[ ! -d "$CTRL_DIR/.git" ]]; then
    info "Cloning trusted controller to $CTRL_DIR..."
    git clone "$CTRL_REPO_URL" "$CTRL_DIR"
  fi
  local cur_sha
  cur_sha="$(git -C "$CTRL_DIR" rev-parse HEAD 2>/dev/null || echo '')"
  if [[ "$cur_sha" != "$CTRL_COMMIT" ]]; then
    info "Checking out pinned controller commit $CTRL_COMMIT..."
    git -C "$CTRL_DIR" fetch origin
    git -C "$CTRL_DIR" checkout "$CTRL_COMMIT"
  fi
  info "Syncing locked controller dependencies and validating harnesses..."
  (cd "$CTRL_DIR" && uv sync --locked --quiet && uv run harness-ctl validate >/dev/null)
}

ensure_bench() {
  if [[ -n "${SDLC_BENCH_CMD:-}" ]]; then
    run_bench init >/dev/null 2>&1 || true
    return 0
  fi
  if [[ ! -d "$BENCH_DIR" ]]; then
    err "SDLC Bench v0.1.0 not found at $BENCH_DIR."
    exit 1
  fi
  run_bench init >/dev/null
}

ensure_dashboard() {
  [[ "$SKIP_DASHBOARD" == "1" ]] && return 0
  if "$PY" -c "import socket,sys; s=socket.socket(); s.settimeout(0.5); rc=s.connect_ex((sys.argv[1],int(sys.argv[2]))); s.close(); sys.exit(0 if rc==0 else 1)" "$DASHBOARD_HOST" "$DASHBOARD_PORT" 2>/dev/null; then
    info "SDLC Bench dashboard already running on http://${DASHBOARD_HOST}:${DASHBOARD_PORT}"
  else
    info "Starting SDLC Bench dashboard in background on private port ${DASHBOARD_PORT}..."
    local dash_log="$PERSIST_ROOT/dashboard.log"
    local db_args=()
    [[ -n "${SDLC_BENCH_DB:-}" ]] && db_args=(--db "$SDLC_BENCH_DB")
    (
      cd "$BENCH_DIR" && \
      nohup uv run --extra dashboard python -m sdlc_bench dashboard \
        --host "$DASHBOARD_HOST" --port "$DASHBOARD_PORT" "${db_args[@]}" >"$dash_log" 2>&1 &
      echo $! > "$PERSIST_ROOT/dashboard.pid"
    )
    sleep 1
    info "Dashboard log: $dash_log (DB: ${SDLC_BENCH_DB:-default})"
  fi
  info "Dashboard access: http://${DASHBOARD_HOST}:${DASHBOARD_PORT} (Codespaces Ports tab -> keep Private)"
}

# --- Calculator File & Pytest Verification ----------------------------------
find_calculator_files() {
  CALC_FILE=""
  TEST_FILE=""
  if [[ -f "$WS/rehearsal/calculator.py" ]]; then
    CALC_FILE="rehearsal/calculator.py"
  elif [[ -f "$WS/calculator.py" ]]; then
    CALC_FILE="calculator.py"
  fi
  if [[ -f "$WS/rehearsal/test_calculator.py" ]]; then
    TEST_FILE="rehearsal/test_calculator.py"
  elif [[ -f "$WS/test_calculator.py" ]]; then
    TEST_FILE="test_calculator.py"
  fi
}

verify_calculator_deliverables() {
  find_calculator_files
  if [[ -z "$CALC_FILE" || -z "$TEST_FILE" ]]; then
    warn "Calculator deliverables incomplete (calculator='${CALC_FILE:-MISSING}', test='${TEST_FILE:-MISSING}')."
    return 1
  fi
  info "Running pytest on $WS/$TEST_FILE..."
  if run_pytest_check "$WS/$TEST_FILE"; then
    info "pytest PASSED ($TEST_FILE)."
    return 0
  else
    warn "pytest FAILED ($TEST_FILE)."
    return 1
  fi
}

# --- Discover / Adopt Existing Experiment & State ---------------------------
setup_or_adopt_session() {
  if load_session && [[ -n "${STATE_FILE:-}" && -f "${STATE_FILE:-}" && -n "${SDLC_BENCH_RUN_ID:-}" ]]; then
    local bench_status
    bench_status="$(run_bench list 2>/dev/null | awk -v id="$SDLC_BENCH_RUN_ID" '$1==id {print $3; exit}' || true)"
    if [[ "$bench_status" == "aborted" || "$bench_status" == "failed" ]]; then
      warn "Previously tracked SDLC Bench run '$SDLC_BENCH_RUN_ID' is '$bench_status'; preserving its evidence and starting a fresh SDLC Bench run."
      start_new_bench_run
      ensure_hooks_once
      FINALIZED="0"
      save_session
      return 0
    fi
    info "Loaded persisted session: RUN_ID=$RUN_ID | SDLC_BENCH_RUN_ID=$SDLC_BENCH_RUN_ID"
    export SDLC_BENCH_RUN_ID
    [[ -n "${SDLC_BENCH_DB:-}" ]] && export SDLC_BENCH_DB
    return 0
  fi

  # Discover existing running SDLC Bench run for this harness config
  local existing_bench_id=""
  existing_bench_id="$(run_bench list 2>/dev/null | awk -v cfg="$HARNESS" '$2==cfg && $3=="running" {print $1; exit}' || true)"

  # Discover existing controller state JSON pointing at this workspace
  local existing_state=""
  existing_state="$("$PY" - "$PERSIST_ROOT" "$WS" <<'PYEOF'
import json, sys
from pathlib import Path
root, ws = Path(sys.argv[1]), str(Path(sys.argv[2]).resolve())
if root.is_dir():
    for p in sorted(root.rglob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(d, dict) and d.get("workspace_dir") and str(Path(d["workspace_dir"]).resolve()) == ws and "stage_states" in d:
            print(str(p))
            break
PYEOF
)"

  find_calculator_files
  local cur_branch
  cur_branch="$(git -C "$WS" rev-parse --abbrev-ref HEAD 2>/dev/null || echo 'main')"

  if [[ -n "$existing_bench_id" || -n "$existing_state" || -n "$CALC_FILE" ]]; then
    hr
    info "Existing experiment artifacts detected for Harness $HARNESS:"
    [[ -n "$existing_bench_id" ]] && info "  SDLC Bench running run : $existing_bench_id"
    [[ -n "$existing_state" ]]    && info "  Controller state file  : $existing_state"
    [[ -n "$CALC_FILE" ]]         && info "  Calculator file        : $CALC_FILE (test: ${TEST_FILE:-none})"
    info "  Current git branch     : $cur_branch"
    hr
    local ans="Y"
    prompt_read ans "Adopt existing experiment/files without overwriting? [Y/n]: " "Y"
    if [[ "${ans,,}" != "n" && "${ans,,}" != "no" ]]; then
      if [[ -n "$existing_state" ]]; then
        STATE_FILE="$existing_state"
        STATE_DIR="$(dirname "$STATE_FILE")"
        RUN_ID="$("$PY" -c "import json,sys; print(json.load(open(sys.argv[1],encoding='utf-8'))['run_id'])" "$STATE_FILE")"
      else
        RUN_ID="calc-rehearsal-${HARNESS,,}-$(date -u +%Y%m%dT%H%M%SZ)"
        STATE_DIR="$PERSIST_ROOT/$RUN_ID"
        STATE_FILE="$STATE_DIR/state.json"
        mkdir -p "$STATE_DIR" && chmod 700 "$STATE_DIR"
        run_ctl run-init --harness "$HARNESS" --workspace "$WS" --state "$STATE_FILE" --run-id "$RUN_ID" >/dev/null
      fi

      if [[ -n "$existing_bench_id" ]]; then
        SDLC_BENCH_RUN_ID="$existing_bench_id"
      else
        start_new_bench_run
      fi
      export SDLC_BENCH_RUN_ID
      [[ -n "${SDLC_BENCH_DB:-}" ]] && export SDLC_BENCH_DB

      ensure_hooks_once
      FINALIZED="0"
      save_session
      info "Adopted session safely (RUN_ID=$RUN_ID, SDLC_BENCH_RUN_ID=$SDLC_BENCH_RUN_ID)."
      return 0
    fi
  fi

  # Fresh session setup (non-destructive branch creation)
  if [[ "$cur_branch" == "main" || "$cur_branch" == "master" ]]; then
    if git -C "$WS" show-ref --verify --quiet "refs/heads/$REHEARSAL_BRANCH"; then
      git -C "$WS" checkout "$REHEARSAL_BRANCH"
    else
      git -C "$WS" checkout -b "$REHEARSAL_BRANCH"
    fi
  fi

  RUN_ID="calc-rehearsal-${HARNESS,,}-$(date -u +%Y%m%dT%H%M%SZ)"
  STATE_DIR="$PERSIST_ROOT/$RUN_ID"
  STATE_FILE="$STATE_DIR/state.json"
  mkdir -p "$STATE_DIR" && chmod 700 "$STATE_DIR"

  info "Initializing trusted controller state at $STATE_FILE..."
  run_ctl run-init --harness "$HARNESS" --workspace "$WS" --state "$STATE_FILE" --run-id "$RUN_ID" >/dev/null

  start_new_bench_run
  ensure_hooks_once
  FINALIZED="0"
  save_session
}

start_new_bench_run() {
  local start_out
  start_out="$(run_bench start --config "$HARNESS" --scenario "$REHEARSAL_SCENARIO" --repo "$WS")"
  SDLC_BENCH_RUN_ID="$(printf '%s\n' "$start_out" | head -n 1 | tr -d '\r')"
  local parsed_db
  parsed_db="$(printf '%s\n' "$start_out" | sed -n 's/.*export SDLC_BENCH_DB="\([^"]*\)".*/\1/p' | head -n 1 || true)"
  [[ -n "$parsed_db" ]] && SDLC_BENCH_DB="$parsed_db"
  export SDLC_BENCH_RUN_ID
  [[ -n "${SDLC_BENCH_DB:-}" ]] && export SDLC_BENCH_DB
  info "Started SDLC Bench run: $SDLC_BENCH_RUN_ID"
}

ensure_hooks_once() {
  if [[ -d "$WS/.github/hooks" ]] && [[ -n "$(ls -A "$WS/.github/hooks" 2>/dev/null || true)" ]]; then
    info "Existing Copilot telemetry hooks found under .github/hooks/; preserving."
  else
    info "Generating observational Copilot telemetry hooks..."
    run_bench hooks generate --run-id "$SDLC_BENCH_RUN_ID" --repo "$WS" >/dev/null
  fi
}

# --- Human Approval Interactive Interface -----------------------------------
handle_approval_gate() {
  local stage="$1"
  local status_json
  status_json="$(run_ctl run-status --state "$STATE_FILE")"

  # Extract stage details for display
  local summary files_str checks_str triggers_str agent_role trigger_type
  summary="$("$PY" -c "import json,sys; d=json.load(sys.stdin); h=d['stage_states'][sys.argv[1]].get('handoff') or {}; print(h.get('summary','(none)'))" "$stage" <<< "$status_json")"
  files_str="$("$PY" -c "import json,sys; d=json.load(sys.stdin); h=d['stage_states'][sys.argv[1]].get('handoff') or {}; print(', '.join(h.get('files_changed',[])) or '(none)')" "$stage" <<< "$status_json")"
  checks_str="$("$PY" -c "import json,sys; d=json.load(sys.stdin); h=d['stage_states'][sys.argv[1]].get('handoff') or {}; print(', '.join(h.get('checks_run',[])) or '(none)')" "$stage" <<< "$status_json")"
  triggers_str="$("$PY" -c "import json,sys; d=json.load(sys.stdin); ev=d['stage_states'][sys.argv[1]].get('risk_evaluation') or {}; print(', '.join(ev.get('matched_triggers',[])) or 'none')" "$stage" <<< "$status_json")"
  agent_role="$("$PY" -c "import json,sys; d=json.load(sys.stdin); h=d['stage_states'][sys.argv[1]].get('handoff') or {}; print(h.get('agent_role','unknown'))" "$stage" <<< "$status_json")"
  trigger_type="mandatory"
  [[ "$triggers_str" != "none" ]] && trigger_type="risk:${triggers_str}"

  # Release safeguard: verify calculator files + pytest BEFORE approval
  local release_ok=1
  if [[ "$stage" == "release" ]]; then
    if ! verify_calculator_deliverables; then
      release_ok=0
      warn "Final release approval is BLOCKED until calculator.py, test_calculator.py, and pytest pass."
    fi
  fi

  # Start active human review timer + observational approval record in SDLC Bench
  local act_id app_id
  act_id="$(run_bench human start "$SDLC_BENCH_RUN_ID" --activity review | awk '{print $1}')"
  app_id="$(run_bench approval request "$SDLC_BENCH_RUN_ID" --stage "$stage" --agent "$agent_role" --trigger "$trigger_type" | awk '{print $1}')"
  run_bench approval review "$app_id" >/dev/null

  while true; do
    hr
    printf 'HUMAN APPROVAL REQUIRED — Harness %s | Stage: %s\n' "$HARNESS" "$stage"
    printf '  Agent Role    : %s\n' "$agent_role"
    printf '  Summary       : %s\n' "$summary"
    printf '  Changed Files : %s\n' "$files_str"
    printf '  Checks Run    : %s\n' "$checks_str"
    printf '  Risk Triggers : %s\n' "$triggers_str"
    if [[ "$stage" == "release" ]]; then
      printf '  Pytest Gate   : %s\n' "$([[ "$release_ok" -eq 1 ]] && echo 'PASSED' || echo 'FAILED (approval blocked)')"
    fi
    hr
    printf '  [A] Approve   [R] Reject with feedback   [V] View changes   [Q] Pause safely\n'
    local choice=""
    prompt_read choice "Select action [A/R/V/Q]: " "Q"

    case "${choice^^}" in
      A)
        if [[ "$stage" == "release" && "$release_ok" -ne 1 ]]; then
          warn "Cannot approve release while calculator files or pytest are failing. Choose R or Q."
          continue
        fi
        run_bench approval decide "$app_id" --decision approved --reason "Approved via validate.sh" >/dev/null
        run_bench human stop "$act_id" >/dev/null
        run_ctl run-approve --state "$STATE_FILE" --stage "$stage" --approver "$APPROVER_NAME" --decision approved --reason "Approved via validate.sh" >/dev/null
        info "Stage '$stage' approved by $APPROVER_NAME."
        return 0
        ;;
      R)
        local feedback=""
        prompt_read feedback "Rejection feedback: " "Rework requested"
        [[ -z "$feedback" ]] && feedback="Rework requested by operator"
        run_bench approval decide "$app_id" --decision rejected --correction --reason "$feedback" >/dev/null
        run_bench human stop "$act_id" >/dev/null
        run_ctl run-approve --state "$STATE_FILE" --stage "$stage" --approver "$APPROVER_NAME" --decision rejected --reason "$feedback" >/dev/null
        run_ctl run-rework --state "$STATE_FILE" --stage "$stage" --reason "$feedback" >/dev/null
        info "Stage '$stage' rejected and reset for rework."
        return 0
        ;;
      V)
        hr
        git -C "$WS" status --short -uall
        git -C "$WS" diff
        local untracked
        untracked="$(git -C "$WS" ls-files --others --exclude-standard)"
        if [[ -n "$untracked" ]]; then
          info "Untracked files:"
          while IFS= read -r uf; do
            [[ -z "$uf" || "$uf" == .github/hooks/* ]] && continue
            printf '--- %s ---\n' "$uf"
            head -n 80 "$WS/$uf" || true
          done <<< "$untracked"
        fi
        ;;
      Q)
        run_bench human stop "$act_id" >/dev/null
        info "Paused safely at stage '$stage'. Resume anytime with: bash validate.sh --resume"
        exit 0
        ;;
      *)
        warn "Invalid choice '$choice'. Enter A, R, V, or Q."
        ;;
    esac
  done
}

# --- Harness A Execution Flow -----------------------------------------------
run_harness_a() {
  local status_json cur_status stage_status
  status_json="$(run_ctl run-status --state "$STATE_FILE")"
  cur_status="$("$PY" -c "import json,sys; print(json.load(sys.stdin)['status'])" <<< "$status_json")"
  [[ "$cur_status" == "completed" ]] && return 0

  stage_status="$("$PY" -c "import json,sys; print(json.load(sys.stdin)['stage_states']['release']['status'])" <<< "$status_json")"

  if [[ "$stage_status" == "pending" || "$stage_status" == "rejected" ]]; then
    [[ "$stage_status" == "rejected" ]] && run_ctl run-rework --state "$STATE_FILE" --stage release --reason "Operator rework" >/dev/null

    find_calculator_files
    local launch_copilot="Y"
    if [[ -n "$CALC_FILE" && -n "$TEST_FILE" ]]; then
      info "Found existing calculator files ($CALC_FILE, $TEST_FILE)."
      prompt_read launch_copilot "Launch interactive Copilot session anyway? [y/N]: " "N"
    fi

    if [[ "${launch_copilot,,}" == "y" || "${launch_copilot,,}" == "yes" ]]; then
      local usage_dir="$STATE_DIR/${RUN_ID}-artifacts/usage"
      mkdir -p "$usage_dir"
      local usage_file="$usage_dir/release-$(date -u +%Y%m%dT%H%M%SZ)-$$.json"

      local dev_act
      dev_act="$(run_bench human start "$SDLC_BENCH_RUN_ID" --activity development | awk '{print $1}')"
      info "Launching interactive Copilot for Harness A (usage -> $usage_file)..."
      set +e
      "$COPILOT_CMD" -C "$WS" --usage-output-file "$usage_file" -i "$REHEARSAL_TASK"
      local cop_rc=$?
      set -e
      run_bench human stop "$dev_act" >/dev/null
      [[ "$cop_rc" -ne 0 ]] && warn "Interactive Copilot exited with code $cop_rc."
    fi

    # Verify files and pytest before building factual release handoff
    if ! verify_calculator_deliverables; then
      warn "Fix calculator.py / test_calculator.py and re-run: bash validate.sh --resume"
      exit 1
    fi

    local handoff_dir="$STATE_DIR/${RUN_ID}-artifacts/handoffs"
    mkdir -p "$handoff_dir"
    local handoff_file="$handoff_dir/release-$(date -u +%Y%m%dT%H%M%SZ).json"
    "$PY" - "$handoff_file" "$CALC_FILE" "$TEST_FILE" <<'PYEOF'
import json, sys
out, calc, test = sys.argv[1], sys.argv[2], sys.argv[3]
payload = {
    "stage": "release",
    "agent_role": "human",
    "status": "completed",
    "summary": f"Verified human-led calculator rehearsal ({calc}, {test}) with passing pytest.",
    "files_changed": [calc, test],
    "checks_run": [f"pytest {test}:pass"],
    "open_risks": [],
}
open(out, "w", encoding="utf-8").write(json.dumps(payload, indent=2) + "\n")
PYEOF
    run_ctl run-submit --state "$STATE_FILE" --stage release --handoff "$handoff_file" >/dev/null
  fi

  # Approval gate -> advance
  status_json="$(run_ctl run-status --state "$STATE_FILE")"
  stage_status="$("$PY" -c "import json,sys; print(json.load(sys.stdin)['stage_states']['release']['status'])" <<< "$status_json")"
  if [[ "$stage_status" == "awaiting_approval" ]]; then
    handle_approval_gate "release"
  fi

  status_json="$(run_ctl run-status --state "$STATE_FILE")"
  stage_status="$("$PY" -c "import json,sys; print(json.load(sys.stdin)['stage_states']['release']['status'])" <<< "$status_json")"
  if [[ "$stage_status" == "approved" ]]; then
    run_ctl run-advance --state "$STATE_FILE" >/dev/null
  elif [[ "$stage_status" == "pending" ]]; then
    # Rework was chosen -> recurse
    run_harness_a
  fi
}

# --- Harnesses B, C, D Automated Execution Loop -----------------------------
run_harness_bcd() {
  local first_call=1
  while true; do
    local out_json="" rc=0
    set +e
    if [[ "$first_call" -eq 1 ]]; then
      out_json="$(run_ctl run --state "$STATE_FILE" --prompt "$REHEARSAL_TASK")"
      rc=$?
      first_call=0
    else
      out_json="$(run_ctl resume --state "$STATE_FILE")"
      rc=$?
    fi
    set -e

    local outcome stage err_msg
    outcome="$("$PY" -c "import json,sys; print(json.load(sys.stdin).get('outcome','error'))" <<< "$out_json" 2>/dev/null || echo 'error')"
    stage="$("$PY" -c "import json,sys; print(json.load(sys.stdin).get('stage',''))" <<< "$out_json" 2>/dev/null || echo '')"
    err_msg="$("$PY" -c "import json,sys; print(json.load(sys.stdin).get('error',''))" <<< "$out_json" 2>/dev/null || echo '')"

    case "$outcome" in
      completed)
        info "Workflow completed for Harness $HARNESS."
        return 0
        ;;
      paused_for_approval)
        handle_approval_gate "$stage"
        ;;
      paused_for_intervention|paused_stale_approval|paused_security_blocker|failed_invocation|failed_malformed_handoff)
        warn "Controller paused/failed ($outcome) at stage '${stage:-unknown}': ${err_msg:-see controller state}"
        printf '%s\n' "$out_json"
        local rec_act=""
        rec_act="$(run_bench human start "$SDLC_BENCH_RUN_ID" --activity agent_recovery --reason "$outcome" 2>/dev/null | awk '{print $1}' || true)"
        local rec=""
        prompt_read rec "Recovery action: [R] Rework/Retry stage  [Q] Pause safely: " "Q"
        if [[ "${rec^^}" == "R" && -n "$stage" ]]; then
          if [[ "$outcome" == "paused_for_intervention" || "$outcome" == "paused_stale_approval" ]]; then
            run_ctl run-rework --state "$STATE_FILE" --stage "$stage" --reason "Operator recovery via validate.sh" >/dev/null
          elif [[ "$outcome" == "paused_security_blocker" ]]; then
            run_ctl run-rework --state "$STATE_FILE" --stage security_review --reason "Remediate security blocker" >/dev/null
          fi
          [[ -n "$rec_act" ]] && run_bench human stop "$rec_act" >/dev/null 2>&1 || true
          info "Retrying stage '$stage' (prior usage records retained)..."
        else
          [[ -n "$rec_act" ]] && run_bench human stop "$rec_act" >/dev/null 2>&1 || true
          info "Paused safely. Resume anytime with: bash validate.sh --resume"
          exit 1
        fi
        ;;
      *)
        err "Unexpected controller output (exit $rc): $out_json"
        exit 1
        ;;
    esac
  done
}

# --- Optional Governance Probe Mode (Isolated, Clearly Marked) --------------
run_governance_probe() {
  hr
  info "[GOVERNANCE PROBE] Running isolated governance verification (does NOT touch main run state)."
  local probe_dir="$PERSIST_ROOT/governance-probes/$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p "$probe_dir" && chmod 700 "$probe_dir"

  if [[ "$HARNESS" == "C" ]]; then
    local pstate="$probe_dir/probe-c.json"
    run_ctl run-init --harness C --workspace "$WS" --state "$pstate" --run-id "probe-c" >/dev/null
    local phandoff="$probe_dir/req.json"
    cat > "$phandoff" <<'EOF'
{"stage":"requirements","agent_role":"analyst","status":"completed","summary":"[GOVERNANCE PROBE] C mandatory gate test","files_changed":["deployment-manifest.json"],"checks_run":["probe"],"open_risks":[]}
EOF
    run_ctl run-submit --state "$pstate" --stage requirements --handoff "$phandoff" >/dev/null
    if run_ctl run-advance --state "$pstate" >/dev/null 2>&1; then
      err "[GOVERNANCE PROBE] FAIL: Harness C advanced without approval!"
      exit 1
    else
      info "[GOVERNANCE PROBE] PASS: Harness C blocked unapproved advance on 'requirements'."
    fi
    run_ctl run-approve --state "$pstate" --stage requirements --approver "$APPROVER_NAME" --decision rejected --reason "[GOVERNANCE PROBE] rejection test" >/dev/null
    run_ctl run-rework --state "$pstate" --stage requirements --reason "[GOVERNANCE PROBE] rework test" >/dev/null
    info "[GOVERNANCE PROBE] PASS: Harness C rejection & rework cycle verified."
  elif [[ "$HARNESS" == "D" ]]; then
    local pstate="$probe_dir/probe-d.json"
    run_ctl run-init --harness D --workspace "$WS" --state "$pstate" --run-id "probe-d" >/dev/null
    local plow="$probe_dir/req-low.json" phigh="$probe_dir/arch-high.json"
    cat > "$plow" <<'EOF'
{"stage":"requirements","agent_role":"analyst","status":"completed","summary":"[GOVERNANCE PROBE] D low-risk test","files_changed":["deployment-manifest.json"],"checks_run":["probe"],"open_risks":[]}
EOF
    run_ctl run-submit --state "$pstate" --stage requirements --handoff "$plow" >/dev/null
    run_ctl run-advance --state "$pstate" >/dev/null
    info "[GOVERNANCE PROBE] PASS: Harness D auto-advanced low-risk stage 'requirements'."
    cat > "$phigh" <<'EOF'
{"stage":"architecture","agent_role":"architect","status":"completed","summary":"[GOVERNANCE PROBE] D high-risk test","files_changed":["src/auth.py"],"checks_run":["probe"],"open_risks":["authentication"]}
EOF
    run_ctl run-submit --state "$pstate" --stage architecture --handoff "$phigh" >/dev/null
    if run_ctl run-advance --state "$pstate" >/dev/null 2>&1; then
      err "[GOVERNANCE PROBE] FAIL: Harness D advanced high-risk stage without approval!"
      exit 1
    else
      info "[GOVERNANCE PROBE] PASS: Harness D blocked high-risk 'architecture' (authentication trigger)."
    fi
  else
    info "[GOVERNANCE PROBE] Harness $HARNESS uses final_only policy; governance probes target C and D."
  fi
  info "[GOVERNANCE PROBE] Artifacts stored outside workspace in: $probe_dir"
  hr
}

# --- Finalisation -----------------------------------------------------------
finalize_validation() {
  local status_json final_status
  status_json="$(run_ctl run-status --state "$STATE_FILE")"
  final_status="$("$PY" -c "import json,sys; print(json.load(sys.stdin)['status'])" <<< "$status_json")"
  if [[ "$final_status" != "completed" ]]; then
    err "Cannot finalize: controller status is '$final_status' (expected 'completed')."
    exit 1
  fi

  # 1. Explicit operator confirmation to commit ONLY intended rehearsal deliverables locally
  find_calculator_files
  hr
  info "Finalizing Harness $HARNESS ($RUN_ID / $SDLC_BENCH_RUN_ID)"
  git -C "$WS" status --short -uall
  local commit_ans="Y"
  if [[ -n "$CALC_FILE" && -n "$TEST_FILE" ]]; then
    prompt_read commit_ans "Commit rehearsal deliverables ($CALC_FILE, $TEST_FILE) locally (NO push)? [Y/n]: " "N"
    if [[ "${commit_ans,,}" != "n" && "${commit_ans,,}" != "no" ]]; then
      git -C "$WS" add -- "$CALC_FILE" "$TEST_FILE"
      if ! git -C "$WS" diff --cached --quiet; then
        git -C "$WS" commit -m "rehearsal: python calculator (Harness $HARNESS)"
        info "Committed rehearsal deliverables locally (not pushed)."
      else
        info "Rehearsal deliverables already committed."
      fi
    fi
  fi

  # 2. Import all valid Copilot usage JSON files & distinguish complete/partial/unavailable
  local usage_dir="$STATE_DIR/${RUN_ID}-artifacts/usage"
  local imported=0 duplicates=0 unavailable=0 expected_invocations=0
  expected_invocations="$("$PY" -c "import json,sys; print(len(json.load(sys.stdin).get('usage_records', [])))" <<< "$status_json")"
  if [[ -d "$usage_dir" ]]; then
    for uf in "$usage_dir"/*.json; do
      [[ -e "$uf" ]] || continue
      if [[ ! -s "$uf" ]]; then
        unavailable=$((unavailable + 1))
        continue
      fi
      local imp_out=""
      if imp_out="$(run_bench usage import-copilot "$SDLC_BENCH_RUN_ID" "$uf" 2>&1)"; then
        if printf '%s' "$imp_out" | grep -qi "already recorded"; then
          duplicates=$((duplicates + 1))
        else
          imported=$((imported + 1))
        fi
      else
        warn "Usage file could not be imported (marked unavailable): $(basename "$uf")"
        unavailable=$((unavailable + 1))
      fi
    done
  fi
  local recorded_total=$((imported + duplicates))
  local usage_completeness="UNAVAILABLE"
  if [[ "$recorded_total" -gt 0 ]]; then
    if [[ "$unavailable" -eq 0 && "$recorded_total" -ge "$expected_invocations" ]]; then
      usage_completeness="COMPLETE"
    else
      usage_completeness="PARTIAL"
    fi
  fi
  info "Usage Collection: $usage_completeness (imported=$imported, duplicate=$duplicates, unavailable=$unavailable, expected_invocations=$expected_invocations)"

  # 3. Finish SDLC Bench (never silently ignore non-completed failures), collect evidence, score, export
  local cur_bench_status
  cur_bench_status="$(run_bench list 2>/dev/null | awk -v id="$SDLC_BENCH_RUN_ID" '$1==id {print $3; exit}' || true)"
  if [[ "$cur_bench_status" == "aborted" || "$cur_bench_status" == "failed" ]]; then
    err "SDLC Bench run '$SDLC_BENCH_RUN_ID' has status '$cur_bench_status'; cannot report as successful."
    exit 1
  fi
  if [[ "$cur_bench_status" != "completed" ]]; then
    run_bench finish "$SDLC_BENCH_RUN_ID" >/dev/null
  fi
  run_bench github collect "$SDLC_BENCH_RUN_ID" >/dev/null || warn "github collect unavailable/non-zero."
  run_bench metrics calculate "$SDLC_BENCH_RUN_ID" >/dev/null
  local metrics_out score_out
  metrics_out="$(run_bench metrics show "$SDLC_BENCH_RUN_ID" 2>&1 || true)"
  score_out="$(run_bench score "$SDLC_BENCH_RUN_ID" 2>&1 || true)"

  local export_file="$BENCH_EXPORTS/${SDLC_BENCH_RUN_ID}.json"
  run_bench export "$SDLC_BENCH_RUN_ID" --output "$export_file" >/dev/null

  # 4. Archive generated hooks outside application workspace (non-destructive)
  local archive_dir="$STATE_DIR/archive"
  mkdir -p "$archive_dir" && chmod 700 "$archive_dir"
  if [[ -d "$WS/.github/hooks" ]]; then
    cp -r "$WS/.github/hooks" "$archive_dir/hooks"
    if [[ -f "$WS/.github/hooks/sdlc-bench.json" ]] && ! git -C "$WS" ls-files --error-unmatch ".github/hooks/sdlc-bench.json" >/dev/null 2>&1; then
      rm -f "$WS/.github/hooks/sdlc-bench.json"
      rmdir "$WS/.github/hooks" 2>/dev/null || true
    fi
  fi

  FINALIZED="1"
  save_session

  hr
  printf 'VALIDATION SUMMARY — Harness %s (%s)\n' "$HARNESS" "$REPO_NAME"
  printf '  Repo Commit      : %s\n' "$(git -C "$WS" rev-parse --short HEAD 2>/dev/null || echo 'unknown')"
  printf '  Controller Run   : %s (%s)\n' "$RUN_ID" "$STATE_FILE"
  printf '  SDLC Bench Run   : %s\n' "$SDLC_BENCH_RUN_ID"
  printf '  Usage Collection : %s (imported=%d duplicate=%d unavailable=%d expected=%d)\n' "$usage_completeness" "$imported" "$duplicates" "$unavailable" "$expected_invocations"
  printf '  Evidence Export  : %s\n' "$export_file"
  printf '  Private Artifacts: %s (raw Copilot output may contain sensitive data)\n' "$STATE_DIR"
  printf '  Dashboard        : http://%s:%s\n' "$DASHBOARD_HOST" "$DASHBOARD_PORT"
  hr
  [[ -n "$score_out" ]] && printf '%s\n' "$score_out" | head -n 20
  [[ -n "$metrics_out" ]] && info "Full metrics available via: (cd $BENCH_DIR && uv run python -m sdlc_bench metrics show $SDLC_BENCH_RUN_ID)"
}

# --- Status Command ---------------------------------------------------------
show_status() {
  hr
  printf 'Workspace : %s (%s @ %s)\n' "$WS" "$REPO_NAME" "$REPO_SHA"
  printf 'Harness   : %s v%s (mode=%s, policy=%s)\n' "$HARNESS" "$HARNESS_VERSION" "$HARNESS_MODE" "$POLICY_MODE"
  find_calculator_files
  printf 'Rehearsal : calculator=%s | test=%s\n' "${CALC_FILE:-none}" "${TEST_FILE:-none}"
  if load_session; then
    printf 'Session   : RUN_ID=%s | SDLC_BENCH_RUN_ID=%s | FINALIZED=%s\n' "${RUN_ID:-none}" "${SDLC_BENCH_RUN_ID:-none}" "${FINALIZED:-0}"
    if [[ -n "${STATE_FILE:-}" && -f "$STATE_FILE" ]]; then
      run_ctl run-status --state "$STATE_FILE" | "$PY" -c "
import json, sys
d = json.load(sys.stdin)
idx = d['current_stage_index']
cur = d['stages'][idx] if idx < len(d['stages']) else 'DONE'
print(f'Controller: status={d[\"status\"]} active_stage={cur} usage_records={len(d.get(\"usage_records\", []))}')
"
    fi
  else
    printf 'Session   : none (run: bash validate.sh)\n'
  fi
  hr
}

# --- Main -------------------------------------------------------------------
detect_workspace

if [[ "$MODE" == "status" ]]; then
  show_status
  exit 0
fi

check_prerequisites
ensure_controller
ensure_bench

if [[ "$MODE" == "probe" ]]; then
  run_governance_probe
  exit 0
fi

setup_or_adopt_session
ensure_dashboard

if [[ "$HARNESS" == "A" ]]; then
  run_harness_a
else
  run_harness_bcd
fi

finalize_validation
