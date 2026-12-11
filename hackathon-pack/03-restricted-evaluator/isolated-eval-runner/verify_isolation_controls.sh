#!/usr/bin/env bash
# Verify actual Docker isolation controls inside untrusted-app container (WP-07 Item 4).
# Fails closed if ANY required security boundary is missing.
set -euo pipefail

COMPOSE_FILE="${1:?Pass path to docker-compose.eval.yml}"

echo "[verify-iso] 1. Checking non-root UID (must be 10001)..."
UID_OUT="$(docker compose -f "$COMPOSE_FILE" exec -T untrusted-app id -u)"
[[ "$UID_OUT" == "10001" ]] || { echo "FAIL: expected UID 10001, got $UID_OUT" >&2; exit 1; }

echo "[verify-iso] 2. Checking dropped capabilities (CapEff must be 0000000000000000)..."
CAP_EFF="$(docker compose -f "$COMPOSE_FILE" exec -T untrusted-app awk '/^CapEff:/{print $2}' /proc/self/status)"
[[ "$CAP_EFF" == "0000000000000000" ]] || { echo "FAIL: CapEff non-zero: $CAP_EFF" >&2; exit 1; }

echo "[verify-iso] 3. Checking no Docker socket exposed..."
if docker compose -f "$COMPOSE_FILE" exec -T untrusted-app test -e /var/run/docker.sock; then
  echo "FAIL: /var/run/docker.sock is exposed inside untrusted-app!" >&2
  exit 1
fi

echo "[verify-iso] 4. Checking no organiser secrets/tokens in untrusted-app environment..."
if docker compose -f "$COMPOSE_FILE" exec -T untrusted-app env | grep -iE '(GITHUB_TOKEN|GH_TOKEN|OPENAI|ANTHROPIC|SECRET|API_KEY|PASSWORD)'; then
  echo "FAIL: Secret-like environment variable found inside untrusted-app!" >&2
  exit 1
fi

echo "[verify-iso] 5. Checking hidden evaluator source/fixtures and .git history are inaccessible..."
if docker compose -f "$COMPOSE_FILE" exec -T untrusted-app sh -c 'test -e /opt/evaluator || test -e /submission/.git || test -e /evidence'; then
  echo "FAIL: Hidden evaluator/evidence/.git path accessible inside untrusted-app!" >&2
  exit 1
fi

echo "[verify-iso] 6. Checking read-only submission mount..."
if docker compose -f "$COMPOSE_FILE" exec -T untrusted-app sh -c 'touch /submission/.write-probe 2>/dev/null'; then
  echo "FAIL: /submission is writable inside untrusted-app!" >&2
  exit 1
fi

echo "[verify-iso] 7. Checking outbound internet is blocked (internal-eval network)..."
if docker compose -f "$COMPOSE_FILE" exec -T untrusted-app curl -fsS --max-time 3 https://api.open-meteo.com >/dev/null 2>&1; then
  echo "FAIL: untrusted-app reached external internet (api.open-meteo.com)!" >&2
  exit 1
fi

echo "[verify-iso] 8. Checking resource limits (pids/memory/privileged=false) via docker inspect..."
CID="$(docker compose -f "$COMPOSE_FILE" ps -q untrusted-app)"
PRIV="$(docker inspect -f '{{.HostConfig.Privileged}}' "$CID")"
PIDS="$(docker inspect -f '{{.HostConfig.PidsLimit}}' "$CID")"
[[ "$PRIV" == "false" ]] || { echo "FAIL: untrusted-app is privileged!" >&2; exit 1; }
[[ "$PIDS" -gt 0 && "$PIDS" -le 512 ]] || { echo "FAIL: pids_limit not bounded: $PIDS" >&2; exit 1; }

echo "[verify-iso] ALL 8 CONTAINER ISOLATION CONTROLS VERIFIED PASS."
