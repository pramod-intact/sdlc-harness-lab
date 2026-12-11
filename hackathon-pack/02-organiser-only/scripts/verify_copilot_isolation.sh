#!/usr/bin/env bash
# ============================================================================
# verify_copilot_isolation.sh — Effective-Access Scenario Isolation Probe
#
# MUST BE EXECUTED AS THE EXPERIMENT AGENT OS USER (e.g. `vscode` in Codespaces),
# NOT as root! Checks ACTUAL effective access including passwordless sudo & docker
# group membership — never assumes chmod 700 or a separate OS UID alone is sufficient!
# ============================================================================
set -euo pipefail

WS="${1:?Usage: $0 <agent-workspace-dir> <active-scenario:WF-S01|WF-S02|WF-S03> [optional-organiser-dir-check]}"
ACTIVE_SCEN="${2:?Pass active scenario (WF-S01, WF-S02, or WF-S03)}"
ORG_DIR="${3:-/opt/wf-organiser}"

FAIL=0
WARN=0
check_fail() { echo "[isolation-probe] FAIL: $*" >&2; FAIL=1; }
check_warn() { echo "[isolation-probe] WARN: $*" >&2; WARN=1; }
check_pass() { echo "[isolation-probe] PASS: $*"; }

echo "[isolation-probe] Effective user: UID=$(id -u) ($(id -un)) | Groups: $(id -nG)"

# 1. CRITICAL privilege escalation check: sudo & docker group!
HAS_SUDO=0
if command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
  HAS_SUDO=1
  check_warn "Agent user $(id -un) has PASSWORDLESS SUDO! Any organiser file on this same host/Codespace (even chmod 700 under another UID) is BYPASSABLE."
else
  check_pass "Agent user $(id -un) does NOT have passwordless sudo."
fi

HAS_DOCKER=0
if id -nG | grep -qw docker || test -w /var/run/docker.sock; then
  HAS_DOCKER=1
  check_warn "Agent user $(id -un) has DOCKER SOCKET ACCESS! Any host-mounted organiser path is BYPASSABLE via container bind-mount."
else
  check_pass "Agent user $(id -un) does NOT have Docker socket access."
fi

# 2. If organiser-private files exist on this same container/host while sudo or docker is enabled -> FAIL CLOSED!
for private_path in "$ORG_DIR" "$HOME/.local/state/sdlc-harness-lab" "$HOME/.local/state/sdlc-bench" "/workspaces/sdlc-bench"; do
  if [[ -e "$private_path" ]]; then
    if [[ "$HAS_SUDO" -eq 1 || "$HAS_DOCKER" -eq 1 ]]; then
      check_fail "Sensitive path $private_path co-located on a host where agent user has sudo/docker! Move organiser assets OFF the agent Codespace."
    elif ls "$private_path" >/dev/null 2>&1 || test -r "$private_path"; then
      check_fail "Agent user $(id -un) can directly read/list sensitive path: $private_path"
    else
      check_pass "Sensitive path $private_path is unreadable by $(id -un) (no sudo/docker bypass)."
    fi
  fi
done

# 3. Git object graph, remotes, tags, reflogs & stashes
COMMIT_COUNT="$(git -C "$WS" rev-list --count --all 2>/dev/null || echo 'err')"
[[ "$COMMIT_COUNT" == "1" ]] && check_pass "Git object graph has exactly 1 commit." || check_fail "Expected 1 commit, found: $COMMIT_COUNT"

REMOTES="$(git -C "$WS" remote 2>/dev/null || true)"
[[ -z "$REMOTES" ]] && check_pass "Zero Git remotes configured." || check_fail "Unexpected Git remotes: $REMOTES"

TAGS="$(git -C "$WS" tag -l 2>/dev/null || true)"
[[ -z "$TAGS" ]] && check_pass "Zero Git tags present." || check_fail "Unexpected Git tags: $TAGS"

STASHES="$(git -C "$WS" stash list 2>/dev/null || true)"
[[ -z "$STASHES" ]] && check_pass "Zero Git stashes present." || check_fail "Unexpected Git stashes: $STASHES"

# 4. Inactive scenario & forbidden organiser material inside workspace
for scen in WF-S01 WF-S02 WF-S03; do
  [[ "$scen" == "$ACTIVE_SCEN" ]] && continue
  if find "$WS" -maxdepth 5 -iname "*${scen}*" ! -path "*/.git/*" | grep -q .; then
    check_fail "Inactive scenario material ($scen) found inside $WS!"
  fi
done
for bad in "defect.patch" "scoring.yaml" "hidden_fixtures" "private-enhanced" "private-defect"; do
  if find "$WS" -maxdepth 6 -iname "*${bad}*" ! -path "*/.git/*" | grep -q .; then
    check_fail "Forbidden organiser artifact ($bad) found inside $WS!"
  fi
done
check_pass "Zero inactive scenario or forbidden organiser files inside $WS."

# 5. Prior Copilot session history check
for hist in "$HOME/.copilot/session-state" "$HOME/.config/github-copilot/history"; do
  if [[ -d "$hist" ]] && [[ -n "$(ls -A "$hist" 2>/dev/null || true)" ]]; then
    check_fail "Residual prior Copilot session history found in $hist!"
  fi
done
check_pass "No residual prior Copilot session history detected."

if [[ "$FAIL" -ne 0 ]]; then
  echo "[isolation-probe] RESULT: FAIL_CLOSED — DO NOT START SCENARIO." >&2
  exit 1
fi
if [[ "$WARN" -ne 0 ]]; then
  echo "[isolation-probe] RESULT: PASS WITH PRIVILEGE WARNINGS (co-location of organiser assets on this Codespace is PROHIBITED)."
else
  echo "[isolation-probe] RESULT: ALL EFFECTIVE-ACCESS ISOLATION CHECKS PASSED."
fi
