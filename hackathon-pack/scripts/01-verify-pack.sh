#!/usr/bin/env bash
# ============================================================================
# 01-verify-pack.sh — File Integrity (sha256sum), Git TLS & gh Auth Check
# Runs inside the private weatherflow-orchestrator Codespace (Linux/Bash).
# Supports orchestrator subset (excluding 03-restricted-evaluator/, which stays
# separate from the orchestration repository).
# ============================================================================
set -euo pipefail

PACK_DIR="${1:-$(pwd)}"
CHECKSUM_FILE="$PACK_DIR/CHECKSUMS.sha256"

echo "=== [01] Pack Integrity (sha256sum) & Prerequisite Verification ==="
echo "PackDir: $PACK_DIR"

[[ -f "$CHECKSUM_FILE" ]] || { echo "FAIL_CLOSED: Missing $CHECKSUM_FILE" >&2; exit 2; }

# 1. Verify SHA-256 checksums via sha256sum (skipping 03-restricted-evaluator/ if kept separate)
TMP_LIST="$(mktemp)"
trap 'rm -f "$TMP_LIST"' EXIT

if [[ -d "$PACK_DIR/03-restricted-evaluator" ]]; then
  echo "WARN: 03-restricted-evaluator/ is present in $PACK_DIR. Keep restricted evaluator assets separate from orchestration & agent repos!" >&2
  cp "$CHECKSUM_FILE" "$TMP_LIST"
else
  grep -v '  03-restricted-evaluator/' "$CHECKSUM_FILE" > "$TMP_LIST"
  echo "PASS separation: 03-restricted-evaluator/ is properly excluded from orchestrator repo."
fi

# Ignore CHECKSUMS.sha256 itself or new scripts not in original manifest if needed; fail closed on ANY mismatch
(cd "$PACK_DIR" && sha256sum -c --quiet "$TMP_LIST") || {
  echo "FAIL_CLOSED: One or more files failed sha256sum verification! Re-upload corrupted files." >&2
  (cd "$PACK_DIR" && sha256sum -c "$TMP_LIST" 2>&1 | grep -v ': OK$' || true) >&2
  exit 2
}
VERIFIED_COUNT="$(wc -l < "$TMP_LIST" | tr -d ' ')"
echo "PASS: All $VERIFIED_COUNT present pack files verified intact via sha256sum."

# 2. Check Git TLS verification is NOT disabled
command -v git >/dev/null 2>&1 || { echo "FAIL_CLOSED: git not found." >&2; exit 2; }
SSL_VAL="$(git config --show-origin --get-all http.sslVerify 2>/dev/null || true)"
if printf '%s' "$SSL_VAL" | grep -qi 'false'; then
  echo "FAIL_CLOSED: Git has http.sslVerify=false configured:" >&2
  printf '%s\n' "$SSL_VAL" >&2
  echo "Fix with: git config --global --unset-all http.sslVerify" >&2
  exit 2
fi
echo "PASS: Git TLS verification enabled."

# 3. Check gh CLI authentication
command -v gh >/dev/null 2>&1 || { echo "FAIL_CLOSED: gh CLI not found." >&2; exit 2; }
gh auth status >/dev/null || { echo "FAIL_CLOSED: gh CLI not authenticated. Run: gh auth login" >&2; exit 2; }
echo "PASS: GitHub CLI authenticated."
echo "=== [01] VERDICT: GO ==="
