#!/usr/bin/env bash
# Restores executable permissions on all shell scripts in this handover package.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
chmod 0755 "$SCRIPT_DIR/pilot-preflight.sh"
chmod 0755 "$SCRIPT_DIR/restore-permissions.sh"
chmod 0755 "$SCRIPT_DIR/scripts/verify_copilot_isolation.sh"
chmod 0755 "$SCRIPT_DIR/transition-prototype/scripts/verify_linux_containment.sh"
echo "[restore-permissions] Executable permissions restored on all shell scripts."
