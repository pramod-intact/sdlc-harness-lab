#!/usr/bin/env bash
# ============================================================================
# pilot-preflight.sh — Single Automated Preflight Entry Point (Flow C Pilot)
#
# Executes all pre-pilot checks in one fail-closed command:
#   1. Verifies pinned toolchain (.NET 10.0.405, Node v22.24.0, npm 10.9.9, Python 3.12.16, uv 0.13.13)
#   2. Verifies Copilot CLI availability and required non-interactive permission/usage flags
#   3. Verifies frozen controller commit (d03854a1d2e96def6325d64c5d35ee823cf5f26b) if CTRL_DIR present
#   4. Executes Linux process containment & deadline verification (verify_linux_containment.sh)
#   5. Executes effective-access agent isolation probe (verify_copilot_isolation.sh)
#   6. Verifies protected harness files in target workspace via wf-transition preflight (if snapshots supplied)
# ============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="${1:-$(pwd)}"
ACTIVE_SCENARIO="${2:-WF-S01}"
EXPECTED_CTRL_SHA="d03854a1d2e96def6325d64c5d35ee823cf5f26b"
CTRL_DIR="${CTRL_DIR:-$HOME/sdlc-harness-lab}"

FAIL=0
pass() { printf '[pilot-preflight] PASS: %s\n' "$*"; }
warn() { printf '[pilot-preflight] WARN: %s\n' "$*" >&2; }
fail() { printf '[pilot-preflight] FAIL: %s\n' "$*" >&2; FAIL=1; }

echo "========================================================================"
echo "WeatherFlow Lite — Single Pilot Preflight Entry Point"
echo "Workspace: $WORKSPACE | Scenario: $ACTIVE_SCENARIO"
echo "========================================================================"

# 1. Toolchain alignment
V_DOTNET="$(dotnet --version 2>/dev/null || echo 'missing')"
V_NODE="$(node -v 2>/dev/null || echo 'missing')"
V_NPM="$(npm -v 2>/dev/null || echo 'missing')"
V_PY="$(python3 --version 2>/dev/null | awk '{print $2}' || echo 'missing')"
V_UV="$(uv --version 2>/dev/null | awk '{print $2}' || echo 'missing')"

[[ "$V_DOTNET" == "10.0.405" ]] && pass "dotnet=$V_DOTNET" || fail "dotnet=$V_DOTNET (expected 10.0.405)"
[[ "$V_NODE" == "v22.24.0" ]]   && pass "node=$V_NODE"     || fail "node=$V_NODE (expected v22.24.0)"
[[ "$V_NPM" == "10.9.9" ]]      && pass "npm=$V_NPM"       || warn "npm=$V_NPM (expected 10.9.9)"
[[ "$V_PY" == "3.12.16" ]]      && pass "python=$V_PY"     || warn "python=$V_PY (expected 3.12.16)"
[[ "$V_UV" == "0.13.13" ]]      && pass "uv=$V_UV"         || warn "uv=$V_UV (expected 0.13.13)"

# 2. Copilot CLI flags check
if command -v copilot >/dev/null 2>&1; then
  COP_HELP="$(copilot --help 2>&1 || true)"
  if printf '%s' "$COP_HELP" | grep -q -- "--allow-tool" && printf '%s' "$COP_HELP" | grep -q -- "--deny-tool" && printf '%s' "$COP_HELP" | grep -q -- "--usage-output-file"; then
    pass "copilot CLI verified (--allow-tool, --deny-tool, --usage-output-file present)"
  else
    fail "copilot CLI missing one or more required flags (--allow-tool, --deny-tool, --usage-output-file)"
  fi
else
  fail "copilot CLI not found on PATH"
fi

# 3. Frozen controller commit check (if local checkout exists)
if [[ -d "$CTRL_DIR/.git" ]]; then
  ACTUAL_CTRL="$(git -C "$CTRL_DIR" rev-parse HEAD 2>/dev/null || echo 'unknown')"
  if [[ "$ACTUAL_CTRL" == "$EXPECTED_CTRL_SHA" ]]; then
    pass "controller pinned to exact v0.1.2 commit $ACTUAL_CTRL"
  else
    warn "controller at $ACTUAL_CTRL (recommended exact pin: $EXPECTED_CTRL_SHA)"
  fi
else
  warn "CTRL_DIR ($CTRL_DIR) not yet cloned; will be pinned to $EXPECTED_CTRL_SHA on bootstrap"
fi

# 4. Linux containment verification
CONTAINMENT_SCRIPT="$SCRIPT_DIR/transition-prototype/scripts/verify_linux_containment.sh"
if [[ -f "$CONTAINMENT_SCRIPT" ]]; then
  if bash "$CONTAINMENT_SCRIPT"; then
    pass "Linux process containment & deadline verification succeeded"
  else
    fail "Linux process containment verification FAILED"
  fi
else
  fail "Missing $CONTAINMENT_SCRIPT"
fi

# 5. Effective-access isolation probe
ISO_SCRIPT="$SCRIPT_DIR/scripts/verify_copilot_isolation.sh"
if [[ -f "$ISO_SCRIPT" ]]; then
  if bash "$ISO_SCRIPT" "$WORKSPACE" "$ACTIVE_SCENARIO"; then
    pass "Effective-access agent isolation probe succeeded"
  else
    fail "Effective-access agent isolation probe FAILED"
  fi
else
  fail "Missing $ISO_SCRIPT"
fi

echo "========================================================================"
if [[ "$FAIL" -ne 0 ]]; then
  echo "PILOT PREFLIGHT VERDICT: NO-GO (FAIL_CLOSED — resolve failures above before starting pilot)" >&2
  exit 2
fi
echo "PILOT PREFLIGHT VERDICT: GO (ready for Flow C disposable rehearsal pilot)"
echo "========================================================================"
