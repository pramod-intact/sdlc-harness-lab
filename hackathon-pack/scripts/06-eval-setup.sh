#!/usr/bin/env bash
# ============================================================================
# 06-eval-setup.sh — Prepare Separate Restricted Private Evaluator Codespace
# Runs inside weatherflow-orchestrator Codespace (Slot 1/2) AFTER all
# experiment Codespaces (A, B, C, D) are STOPPED.
# Transfers ONLY collected delivery bundles + eval scripts to the separate
# private evaluator Codespace (Slot 2/2); restricted 03-restricted-evaluator/
# is uploaded directly to weatherflow-evaluator via browser (NEVER stored in
# weatherflow-orchestrator or any agent repo!).
# Pass --pending-only if an isolated evaluator Codespace cannot be created.
# ============================================================================
set -euo pipefail

PENDING_ONLY=0
[[ "${1:-}" == "--pending-only" ]] && PENDING_ONLY=1

PACK_DIR="${PACK_DIR:-$(pwd)}"
ORG="${ORG:-pramod-intact}"
EVAL_REPO="${EVAL_REPO:-weatherflow-evaluator}"
COLLECT_ROOT="$PACK_DIR/collected"
SELF_CS="${CODESPACE_NAME:-}"

[[ -d "$COLLECT_ROOT" ]] || { echo "FAIL_CLOSED: $COLLECT_ROOT missing. Run scripts/05-collect-and-stop-wave.sh first." >&2; exit 2; }

if [[ "$PENDING_ONLY" -eq 1 ]]; then
  REPORT="$COLLECT_ROOT/EVALUATION-PENDING-REPORT.md"
  {
    echo "# WeatherFlow Lite — Delivery Evidence Retained (Independent Evaluation PENDING)"
    echo ""
    echo "Independent evaluation was NOT executed because an isolated restricted evaluator Codespace could not be established."
    echo "**No scores or governance gate passes were fabricated.** Sealed delivery bundles preserved:"
    echo ""
    echo "| Flow | Sealed Bundles | SHA-256 (first 12) |"
    echo "|---|---:|---|"
    for fl in A B C D; do
      FD="$COLLECT_ROOT/flow-${fl}"
      if [[ -d "$FD" ]]; then
        CNT="$(find "$FD" -name "eligible-commit.bundle" -size +0c | wc -l | tr -d ' ')"
        HASHES="$(find "$FD" -name "eligible-commit.bundle" -size +0c -exec sha256sum {} \; | awk '{print substr($1,1,12)}' | paste -sd ', ' -)"
        echo "| Flow $fl | $CNT | ${HASHES:-none} |"
      else
        echo "| Flow $fl | 0 | (not collected) |"
      fi
    done
  } > "$REPORT"
  cat "$REPORT"
  echo "Saved honest pending report: $REPORT"
  exit 0
fi

echo "=== [06] Preparing Separate Private Restricted Evaluator Codespace (Slot 2/2) ==="

# 1. Confirm ZERO experiment Codespaces are running
ACTIVE_OTHER="$(gh codespace list --json name,state | python3 -c "
import json, sys
for c in json.load(sys.stdin):
    if c.get('state') in ('Available', 'Starting') and c.get('name') != '$SELF_CS':
        print(c['name'])
")"
if [[ -n "$ACTIVE_OTHER" ]]; then
  echo "FAIL_CLOSED: Other Codespace(s) still running: $ACTIVE_OTHER. Stop all experiment Codespaces first." >&2
  exit 2
fi

# 2. Verify private evaluator repo exists (or create privately if permitted)
REPO_FULL="$ORG/$EVAL_REPO"
if ! gh repo view "$REPO_FULL" --json isPrivate >/dev/null 2>&1; then
  echo "Creating separate PRIVATE repo $REPO_FULL..."
  gh repo create "$REPO_FULL" --private --add-readme --description "Restricted WeatherFlow Lite independent evaluator (zero experiment agents)" || {
    echo "Could not create private evaluator repo. Run: bash scripts/06-eval-setup.sh --pending-only" >&2
    exit 2
  }
else
  IS_PRIV="$(gh repo view "$REPO_FULL" --json isPrivate --jq '.isPrivate')"
  [[ "$IS_PRIV" == "true" ]] || { echo "FAIL_CLOSED: $REPO_FULL is NOT private!" >&2; exit 2; }
fi

# 3. Create restricted evaluator Codespace in Slot 2/2 and transfer collected bundles + eval scripts
EVAL_CS="$(gh codespace create --repo "$REPO_FULL" --display-name "wf-restricted-evaluator" | tail -n 1 | tr -d '\r')"
gh codespace ssh -c "$EVAL_CS" -- "mkdir -p ~/wf-eval-root ~/hackathon-collected && chmod 700 ~/wf-eval-root ~/hackathon-collected"
gh codespace cp -c "$EVAL_CS" -r "$COLLECT_ROOT/." "remote:hackathon-collected/"
gh codespace cp -c "$EVAL_CS" "$PACK_DIR/scripts/eval-run-all.sh" "remote:eval-run-all.sh"
gh codespace cp -c "$EVAL_CS" "$PACK_DIR/scripts/eval-generate-results.sh" "remote:eval-generate-results.sh"
gh codespace ssh -c "$EVAL_CS" -- "chmod 0755 ~/eval-run-all.sh ~/eval-generate-results.sh"

printf '%s\n' "$EVAL_CS" > "$PACK_DIR/evaluator-codespace.txt"
echo ""
echo "========================================================================"
echo "PASS: Restricted Evaluator Codespace created ($EVAL_CS)."
echo "1. STOP THIS ORCHESTRATOR CODESPACE NOW (keeps slots at 1/2)."
echo "2. Open '$EVAL_CS' in your browser (VS Code Web) and drag-and-drop ONLY"
echo "   '03-restricted-evaluator/' from your work laptop into '~/wf-eval-root/'."
echo "3. Inside '$EVAL_CS' terminal, run:"
echo "     bash ~/wf-eval-root/restore-permissions.sh"
echo "     bash ~/eval-run-all.sh && bash ~/eval-generate-results.sh"
echo "========================================================================"
