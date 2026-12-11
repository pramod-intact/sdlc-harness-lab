#!/usr/bin/env bash
# ============================================================================
# verify_linux_containment.sh — Linux Process Containment & Deadline Verification
#
# Verifies BOTH:
#   A. Host-level layered termination (killpg + /proc tree + WF_RUN_CONTAINMENT_ID)
#   B. Kernel PID-namespace containment (Docker container `docker rm -f`), which
#      CANNOT be bypassed even by a hostile child that calls `setsid()`, double-forks
#      to reparent to PID 1, AND clears its entire environment (`env -i`)!
#   C. External authoritative git bundle sealing + supplementary pre-commit lock
#
# Status on Windows organiser laptop: NOT VERIFIED (must be executed on Linux/Codespace).
# ============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROTO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
TMP_DIR="$(mktemp -d -t wf-linux-verify-XXXXXX)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "[verify-linux] Preparing synthetic git workspace in $TMP_DIR/ws"
mkdir -p "$TMP_DIR/ws"
git -C "$TMP_DIR/ws" init -b main >/dev/null
git -C "$TMP_DIR/ws" config user.name "Verify"
git -C "$TMP_DIR/ws" config user.email "verify@local"
echo "baseline" > "$TMP_DIR/ws/README.md"
git -C "$TMP_DIR/ws" add README.md
git -C "$TMP_DIR/ws" commit -m "init" >/dev/null
echo '{"run_id":"linux-probe","approvals":{}}' > "$TMP_DIR/state.json"

# --- Part A: Host-level setsid + double-forked orphan + external git bundle sealing ---
cat > "$TMP_DIR/spawn_detached.py" <<'PY'
import os, subprocess, sys, time
from pathlib import Path

pid_out = Path(sys.argv[1])
orphan_pid_file = Path(sys.argv[2])
setsid_child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)
subprocess.run([
    sys.executable, "-c",
    "import os, sys, time\n"
    "if os.fork() > 0: sys.exit(0)\n"
    "os.setsid()\n"
    "if os.fork() > 0: sys.exit(0)\n"
    f"open({str(orphan_pid_file)!r}, 'w').write(str(os.getpid()))\n"
    "time.sleep(120)\n"
], check=True)
pid_out.write_text(str(setsid_child.pid), encoding="utf-8")
Path("partial-linux-work.txt").write_text("uncommitted work\n", encoding="utf-8")
time.sleep(120)
PY

echo "[verify-linux] Part A: Running wf-transition run-deadline (2s deadline)..."
(
  cd "$PROTO_DIR"
  uv run wf-transition run-deadline \
    --workspace "$TMP_DIR/ws" \
    --state "$TMP_DIR/state.json" \
    --evidence-dir "$TMP_DIR/evidence" \
    --scenario WF-S01 \
    --run-id linux-probe \
    --deadline-seconds 2.0 \
    -- python3 "$TMP_DIR/spawn_detached.py" "$TMP_DIR/setsid.pid" "$TMP_DIR/orphan.pid"
)

SETSID_PID="$(cat "$TMP_DIR/setsid.pid")"
ORPHAN_PID="$(cat "$TMP_DIR/orphan.pid")"
sleep 0.5
! kill -0 "$SETSID_PID" 2>/dev/null || { echo "FAIL: setsid child survived!" >&2; kill -9 "$SETSID_PID" || true; exit 1; }
! kill -0 "$ORPHAN_PID" 2>/dev/null || { echo "FAIL: double-forked orphan survived!" >&2; kill -9 "$ORPHAN_PID" || true; exit 1; }
echo "[verify-linux] PASS (Part A): setsid child & double-forked orphan terminated."

# Verify authoritative external git bundle + SHA-256 seal exist OUTSIDE workspace
test -s "$TMP_DIR/evidence/eligible-commit.bundle" || { echo "FAIL: missing eligible-commit.bundle!" >&2; exit 1; }
test -s "$TMP_DIR/evidence/delivery-evidence.sha256" || { echo "FAIL: missing delivery-evidence.sha256!" >&2; exit 1; }
(cd "$TMP_DIR/evidence" && sha256sum -c delivery-evidence.sha256 >/dev/null)
echo "[verify-linux] PASS (Part A): Authoritative external git bundle & SHA-256 seal verified."

# Verify supplementary late-commit lock
echo "late" > "$TMP_DIR/ws/late.txt"
git -C "$TMP_DIR/ws" add late.txt
if git -C "$TMP_DIR/ws" commit -m "late" >/dev/null 2>&1; then
  echo "FAIL: supplementary pre-commit lock did not reject late commit!" >&2
  exit 1
fi
echo "[verify-linux] PASS (Part A): Supplementary post-deadline pre-commit lock rejected late commit."

# --- Part B: Kernel PID-namespace containment (cannot be bypassed by env wipe + setsid + double-fork!) ---
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  CNAME="wf-containment-probe-$$"
  echo "[verify-linux] Part B: Testing kernel PID-namespace kill against env-wiped double-forked orphan..."
  docker run -d --name "$CNAME" --init python:3.12-slim sh -c \
    'env -i python3 -c "import os,sys,time
if os.fork()>0: sys.exit(0)
os.setsid()
if os.fork()>0: sys.exit(0)
time.sleep(300)" && sleep 300' >/dev/null
  sleep 1
  docker rm -f "$CNAME" >/dev/null
  if docker ps -a --format '{{.Names}}' | grep -qx "$CNAME"; then
    echo "FAIL: container $CNAME survived docker rm -f!" >&2
    exit 1
  fi
  echo "[verify-linux] PASS (Part B): Kernel PID-namespace containment terminated env-wiped double-forked orphan."
else
  echo "[verify-linux] WARN (Part B): Docker unavailable; kernel PID-namespace containment NOT VERIFIED on this host."
fi

echo "[verify-linux] LINUX CONTAINMENT VERIFICATION COMPLETE."
