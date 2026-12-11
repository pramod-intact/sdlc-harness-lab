#!/usr/bin/env bash
# ============================================================================
# 02-deploy-repos.sh — Deploy Aligned Configs Across weatherflow-a..d
# Runs inside private weatherflow-orchestrator Codespace.
# Safely resumes partially deployed weatherflow-a exp/weatherflow-v1.2 branch.
# Preserves main, rehearsal/python-calc, and all protected harness files.
# ============================================================================
set -euo pipefail

PACK_DIR="${PACK_DIR:-$(pwd)}"
REPOS_DIR="${REPOS_DIR:-$HOME/weatherflow-repos}"
ORG="${ORG:-pramod-intact}"
BRANCH="${BRANCH:-exp/weatherflow-v1.2}"
ROLLBACK_TAG="${ROLLBACK_TAG:-pre-exp-v1.2-rollback}"

DEV_SRC="$PACK_DIR/01-agent-safe/formal-configs/devcontainer.json"
STACK_SRC="$PACK_DIR/01-agent-safe/formal-configs/stack.yaml"

echo "=== [02] Deploy Aligned Configs Across weatherflow-a..d ==="
[[ -f "$DEV_SRC" ]]   || { echo "FAIL_CLOSED: Missing $DEV_SRC" >&2; exit 2; }
[[ -f "$STACK_SRC" ]] || { echo "FAIL_CLOSED: Missing $STACK_SRC" >&2; exit 2; }

mkdir -p "$REPOS_DIR"
PROTECTED=(".github/" "policies/" "shared/" "harness-config/" "harnesses/" "deployment-manifest.json" "validate.sh" "review-validation.sh")

for f in a b c d; do
  REPO_NAME="weatherflow-${f}"
  RDIR="$REPOS_DIR/$REPO_NAME"
  echo "--- Preparing $REPO_NAME ---"

  if [[ ! -d "$RDIR/.git" ]]; then
    gh repo clone "$ORG/$REPO_NAME" "$RDIR" -- --quiet
  fi

  if [[ -n "$(git -C "$RDIR" status --porcelain)" ]]; then
    echo "FAIL_CLOSED: $RDIR has uncommitted changes." >&2
    exit 2
  fi

  git -C "$RDIR" fetch --prune --quiet origin
  MAIN_SHA="$(git -C "$RDIR" rev-parse origin/main)"
  git -C "$RDIR" tag -f "$ROLLBACK_TAG" "$MAIN_SHA" >/dev/null

  # Safely resume existing remote exp/weatherflow-v1.2 (e.g. weatherflow-a) OR create fresh from origin/main
  if git -C "$RDIR" show-ref --verify --quiet "refs/remotes/origin/$BRANCH"; then
    echo "  Resuming existing remote branch origin/$BRANCH..."
    git -C "$RDIR" checkout -q -B "$BRANCH" "origin/$BRANCH"
  else
    echo "  Creating fresh branch $BRANCH from origin/main (${MAIN_SHA:0:7})..."
    git -C "$RDIR" checkout -q -B "$BRANCH" "$MAIN_SHA"
  fi

  cp -f "$DEV_SRC"   "$RDIR/.devcontainer/devcontainer.json"
  cp -f "$STACK_SRC" "$RDIR/application-pack/specifications/weatherflow/stack.yaml"

  # Fail closed if ANY protected harness file was modified
  while IFS= read -r sl; do
    [[ -z "$sl" ]] && continue
    rel="${sl:3}"
    for prot in "${PROTECTED[@]}"; do
      if [[ "$rel" == "$prot" || "$rel" == "${prot}"* ]]; then
        echo "FAIL_CLOSED: Protected file modified in $REPO_NAME: $rel" >&2
        exit 2
      fi
    done
    echo "  $sl"
  done < <(git -C "$RDIR" status --porcelain -uall)
done

echo ""
read -r -p "Approve committing & pushing ONLY .devcontainer/devcontainer.json + stack.yaml to '$BRANCH' across weatherflow-a..d? [y/N]: " ans
if [[ "${ans,,}" != "y" && "${ans,,}" != "yes" ]]; then
  echo "STOPPED: No commits or pushes were made."
  exit 0
fi

for f in a b c d; do
  REPO_NAME="weatherflow-${f}"
  RDIR="$REPOS_DIR/$REPO_NAME"
  git -C "$RDIR" add -- .devcontainer/devcontainer.json application-pack/specifications/weatherflow/stack.yaml
  if ! git -C "$RDIR" diff --cached --quiet; then
    git -C "$RDIR" commit -q -m "exp(v1.2): align devcontainer (.NET 10.0.405, Node 22.24.0) and stack.yaml v1.2"
  fi
  git -C "$RDIR" push -q -u origin "$BRANCH"
  echo "PASS: Pushed $REPO_NAME -> origin/$BRANCH @ $(git -C "$RDIR" rev-parse --short HEAD)"
done

echo "=== [02] VERDICT: ALL 4 REPOS DEPLOYED TO $BRANCH ==="
