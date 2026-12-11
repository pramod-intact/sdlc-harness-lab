#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "Running backend tests..."
dotnet test "$ROOT_DIR/backend/WeatherFlow.Api.Tests/WeatherFlow.Api.Tests.csproj" --configuration Release --no-build

echo "Running frontend tests..."
cd "$ROOT_DIR/frontend"
npm test
echo "All application tests passed."
