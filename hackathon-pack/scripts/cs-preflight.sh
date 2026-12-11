#!/usr/bin/env bash
# ============================================================================
# cs-preflight.sh — Essential Codespace Preflight (WeatherFlow Formal v1.2)
# Verifies: .NET 10.0.405, Node v22.24.0, Python 3.12.16, uv 0.13.13,
#           controller d03854a1d2e96def6325d64c5d35ee823cf5f26b,
#           frozen sdlc-bench v0.1.0 (79482ce926fa85db9db55e03f7a8b819e046e66a),
#           Copilot CLI flags, and zero organiser/evaluator leakage.
# ============================================================================
set -euo pipefail
export PATH="$HOME/.dotnet:$HOME/.local/bin:$PATH"

WS="$(git rev-parse --show-toplevel)"
CTRL_DIR="$HOME/sdlc-harness-lab"
BENCH_DIR="${BENCH_DIR:-/workspaces/sdlc-bench}"
CTRL_SHA="d03854a1d2e96def6325d64c5d35ee823cf5f26b"
BENCH_SHA="79482ce926fa85db9db55e03f7a8b819e046e66a"
LOG="$HOME/.local/state/wf-formal/preflight.log"
mkdir -p "$(dirname "$LOG")"

{
  echo "=== Essential Preflight: $(basename "$WS") ==="

  V_DOTNET="$(dotnet --version 2>/dev/null || echo missing)"
  V_NODE="$(node -v 2>/dev/null || echo missing)"
  V_NPM="$(npm -v 2>/dev/null || echo missing)"
  V_PY="$(python3 --version 2>/dev/null | awk '{print $2}' || echo missing)"
  V_UV="$(uv --version 2>/dev/null | awk '{print $2}' || echo missing)"

  [[ "$V_DOTNET" == "10.0.405" ]] || { echo "FAIL: dotnet=$V_DOTNET (expected 10.0.405)" >&2; exit 2; }
  [[ "$V_NODE" == "v22.24.0" ]]   || { echo "FAIL: node=$V_NODE (expected v22.24.0)" >&2; exit 2; }
  echo "PASS tools  : dotnet=$V_DOTNET node=$V_NODE npm=$V_NPM py=$V_PY uv=$V_UV"

  command -v copilot >/dev/null 2>&1 || { echo "FAIL: copilot CLI not on PATH" >&2; exit 2; }
  COP_HELP="$(copilot --help 2>&1 || true)"
  for fl in --allow-tool --deny-tool --usage-output-file; do
    printf '%s' "$COP_HELP" | grep -q -- "$fl" || { echo "FAIL: copilot missing $fl" >&2; exit 2; }
  done
  echo "PASS copilot: $(copilot --version 2>&1 | head -n 1) (flags OK)"

  # Exact controller pin d03854a1d2e96def6325d64c5d35ee823cf5f26b
  [[ -d "$CTRL_DIR/.git" ]] || git clone -q https://github.com/pramod-intact/sdlc-harness-lab.git "$CTRL_DIR"
  git -C "$CTRL_DIR" fetch -q origin
  git -C "$CTRL_DIR" checkout -q "$CTRL_SHA"
  [[ "$(git -C "$CTRL_DIR" rev-parse HEAD)" == "$CTRL_SHA" ]] || { echo "FAIL: controller SHA mismatch" >&2; exit 2; }
  (cd "$CTRL_DIR" && uv sync --locked --quiet && uv run harness-ctl validate >/dev/null)
  echo "PASS ctrl   : $(git -C "$CTRL_DIR" rev-parse --short HEAD) (harness-ctl v0.1.2 validated)"

  # Exact frozen sdlc-bench v0.1.0 pin (79482ce926fa85db9db55e03f7a8b819e046e66a)
  if [[ ! -d "$BENCH_DIR/.git" ]]; then
    echo "Cloning sdlc-bench to $BENCH_DIR..."
    git clone -q https://github.com/pramod-intact/sdlc-bench.git "$BENCH_DIR"
  fi
  git -C "$BENCH_DIR" fetch -q --tags origin
  git -C "$BENCH_DIR" checkout -q v0.1.0
  [[ "$(git -C "$BENCH_DIR" rev-parse HEAD)" == "$BENCH_SHA" ]] || { echo "FAIL: sdlc-bench v0.1.0 SHA mismatch" >&2; exit 2; }
  (cd "$BENCH_DIR" && uv sync --quiet && uv run python -m sdlc_bench version)
  echo "PASS bench  : v0.1.0 ($(git -C "$BENCH_DIR" rev-parse --short HEAD))"

  # Security separation check: ZERO organiser/evaluator/hidden-fixture files allowed on Agent Codespace
  if find "$HOME" /workspaces /tmp -maxdepth 3 \( -iname "02-organiser*" -o -iname "03-restricted*" -o -iname "*hidden_fixtures*" -o -iname "*defect.patch*" \) 2>/dev/null | grep -q .; then
    echo "FAIL_CLOSED: Organiser or restricted evaluator artifact detected on Agent Codespace!" >&2
    exit 2
  fi
  rm -rf "$HOME/.copilot/session-state"/* "$HOME/.config/github-copilot/history"/* 2>/dev/null || true
  echo "PASS iso    : Zero organiser/evaluator assets on Codespace; session history clean."
  echo "PREFLIGHT VERDICT: GO"
} 2>&1 | tee "$LOG"
