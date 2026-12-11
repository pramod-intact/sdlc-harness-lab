#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "Building backend..."
dotnet build "$ROOT_DIR/backend/WeatherFlow.Api/WeatherFlow.Api.csproj" --configuration Release --no-restore
dotnet build "$ROOT_DIR/backend/WeatherFlow.Api.Tests/WeatherFlow.Api.Tests.csproj" --configuration Release --no-restore

echo "Building frontend..."
cd "$ROOT_DIR/frontend"
npm run build
echo "Build complete."
