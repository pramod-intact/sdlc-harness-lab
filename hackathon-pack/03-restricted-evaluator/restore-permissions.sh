#!/usr/bin/env bash
# Restores executable permissions on all shell scripts in this handover package.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
chmod 0755 "$SCRIPT_DIR/isolated-eval-runner/run_isolated_eval.sh"
chmod 0755 "$SCRIPT_DIR/isolated-eval-runner/verify_isolation_controls.sh"
chmod 0755 "$SCRIPT_DIR/restore-permissions.sh"
echo "[restore-permissions] Executable permissions restored on all shell scripts."
