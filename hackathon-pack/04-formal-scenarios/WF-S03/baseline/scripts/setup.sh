#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "Restoring backend dependencies..."
dotnet restore "$ROOT_DIR/backend/WeatherFlow.Api/WeatherFlow.Api.csproj"
dotnet restore "$ROOT_DIR/backend/WeatherFlow.Api.Tests/WeatherFlow.Api.Tests.csproj"

echo "Installing frontend dependencies..."
cd "$ROOT_DIR/frontend"
if [ -f package-lock.json ]; then
  npm ci --no-audit --no-fund
else
  npm install --no-audit --no-fund
fi
echo "Setup complete."
