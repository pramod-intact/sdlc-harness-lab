#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_PORT="${BACKEND_PORT:-5080}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"
export ASPNETCORE_URLS="http://127.0.0.1:${BACKEND_PORT}"
export VITE_API_PROXY_TARGET="http://127.0.0.1:${BACKEND_PORT}"
export FRONTEND_PORT

cleanup() {
  if [ -n "${BACKEND_PID:-}" ]; then kill "$BACKEND_PID" 2>/dev/null || true; fi
  if [ -n "${FRONTEND_PID:-}" ]; then kill "$FRONTEND_PID" 2>/dev/null || true; fi
}
trap cleanup EXIT INT TERM

echo "Starting backend on http://127.0.0.1:${BACKEND_PORT}..."
dotnet run --project "$ROOT_DIR/backend/WeatherFlow.Api/WeatherFlow.Api.csproj" --no-build --configuration Release &
BACKEND_PID=$!

echo "Starting frontend on http://127.0.0.1:${FRONTEND_PORT}..."
(cd "$ROOT_DIR/frontend" && npm run preview -- --host 127.0.0.1 --port "$FRONTEND_PORT") &
FRONTEND_PID=$!

wait -n "$BACKEND_PID" "$FRONTEND_PID"
