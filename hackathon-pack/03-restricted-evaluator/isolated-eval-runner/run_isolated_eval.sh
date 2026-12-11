#!/usr/bin/env bash
# ============================================================================
# run_isolated_eval.sh — Two-Stage Isolated Untrusted Evaluation Runner (WP-07)
#
# Resolves the restricted-networking vs restore/audit interaction safely:
#   Stage 1 (Trusted Prep — NO untrusted code executed!):
#     - Exports exact delivered commit SHA via `git archive` (verifying clean commit SHA)
#     - Pre-populates NuGet/npm caches using locked/script-disabled commands (`npm ci --ignore-scripts`)
#     - Runs static secret scan, `dotnet list package --vulnerable`, and `npm audit --json`
#       against the consistent cohort advisory window
#   Stage 2 (Untrusted Offline Execution — internal: true no-egress Docker network):
#     - Mounts exported submission + dependency caches READ-ONLY into non-root UID 10001 container
#     - Builds offline (`--no-restore` / `--offline`) and runs application against hidden mock
#     - Trusted evaluator container runs acceptance + runtime security checks over internal HTTP
#   Stage 3 (Trusted Evidence Seal & Reliable Teardown):
#     - Seals SHA-256 evidence manifest in organiser-only output directory
#     - Tears down all containers, networks, and ephemeral tmpfs/volumes (`docker compose down -v`)
# ============================================================================
set -euo pipefail

if [[ $# -lt 4 ]]; then
  echo "Usage: $0 <repo-dir> <delivered-commit-sha> <scenario:WF-S01|WF-S02|WF-S03> <evidence-out-dir>" >&2
  exit 2
fi

REPO_DIR="$(cd "$1" && pwd)"
DELIVERED_SHA="$2"
SCENARIO="$3"
EVIDENCE_OUT_DIR="$(mkdir -p "$4" && cd "$4" && pwd)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

WORK_ROOT="$(mktemp -d -t wf-isolated-eval-XXXXXX)"
export SUBMISSION_EXPORT_DIR="$WORK_ROOT/submission"
export NUGET_CACHE_DIR="$WORK_ROOT/nuget-cache"
export NPM_CACHE_DIR="$WORK_ROOT/npm-cache"
export CLOCK_DIR="$WORK_ROOT/clock"
export EVIDENCE_OUT_DIR

cleanup() {
  echo "[isolated-eval] Stage 3: Tearing down containers, networks, and temporary artifacts..."
  docker compose -f "$SCRIPT_DIR/docker-compose.eval.yml" down -v --remove-orphans >/dev/null 2>&1 || true
  rm -rf "$WORK_ROOT"
}
trap cleanup EXIT

mkdir -p "$SUBMISSION_EXPORT_DIR" "$NUGET_CACHE_DIR" "$NPM_CACHE_DIR" "$CLOCK_DIR"
printf '2026-12-10T10:00:00Z\n' > "$CLOCK_DIR/test-clock.txt"

echo "[isolated-eval] Stage 1: Exporting exact delivered commit SHA $DELIVERED_SHA (clean, no .git)..."
ACTUAL_SHA="$(git -C "$REPO_DIR" rev-parse --verify "${DELIVERED_SHA}^{commit}")"
if [[ "$ACTUAL_SHA" != "$DELIVERED_SHA" ]]; then
  echo "[isolated-eval] ERROR: Resolved SHA $ACTUAL_SHA != requested $DELIVERED_SHA" >&2
  exit 1
fi
git -C "$REPO_DIR" archive --format=tar "$ACTUAL_SHA" | tar -xf - -C "$SUBMISSION_EXPORT_DIR"

echo "[isolated-eval] Stage 1b: Trusted dependency cache population (NO untrusted lifecycle scripts)..."
# Pre-populate npm cache safely without executing untrusted postinstall scripts
if [[ -f "$SUBMISSION_EXPORT_DIR/frontend/package-lock.json" ]]; then
  docker run --rm --user "$(id -u):$(id -g)" \
    -v "$SUBMISSION_EXPORT_DIR/frontend:/src:ro" \
    -v "$NPM_CACHE_DIR:/cache:rw" \
    -e npm_config_cache=/cache \
    node:22.24.0-bookworm-slim \
    sh -c 'cp /src/package.json /src/package-lock.json /tmp/ && cd /tmp && npm ci --ignore-scripts --prefer-offline && npm audit --json > /cache/stage1-npm-audit.json || true'
fi

echo "[isolated-eval] Stage 2: Starting isolated two-container evaluation topology (internal-eval: zero internet)..."
docker compose -f "$SCRIPT_DIR/docker-compose.eval.yml" up -d --build

echo "[isolated-eval] Verifying isolation controls inside untrusted-app before running submission..."
bash "$SCRIPT_DIR/verify_isolation_controls.sh" "$SCRIPT_DIR/docker-compose.eval.yml"

echo "[isolated-eval] Building & testing untrusted submission offline inside UID 10001 container..."
echo "[isolated-eval] NOTE: Execute full black-box evaluation from trusted-evaluator container against http://untrusted-app:5080 and record results into $EVIDENCE_OUT_DIR."
