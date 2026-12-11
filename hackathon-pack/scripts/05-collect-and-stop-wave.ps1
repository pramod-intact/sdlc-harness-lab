<#
.SYNOPSIS
  Collects & verifies sealed delivery bundles and SDLC Bench exports from the active
  wave's 2 Codespaces, and ONLY THEN stops (never deletes!) both Codespaces so 0/2 run.
  PowerShell 5.1 compatible.
#>
param(
  [Parameter(Mandatory=$true)]
  [ValidateSet(1, 2)]
  [int]$Wave,
  [string]$PackDir = (Join-Path $HOME "Downloads\pack")
)

$ErrorActionPreference = "Stop"

$MapFile = Join-Path $PackDir "wave-codespaces.json"
if (-not (Test-Path -LiteralPath $MapFile)) {
  throw "FAIL_CLOSED: $MapFile not found."
}
$SavedObj = Get-Content -Raw -LiteralPath $MapFile | ConvertFrom-Json
$CollectRoot = Join-Path $PackDir "collected"
New-Item -ItemType Directory -Force -Path $CollectRoot | Out-Null

$WaveFlows = if ($Wave -eq 1) { @("A", "B") } else { @("C", "D") }

Write-Host "=== [05] Collecting & Verifying Wave $Wave Evidence BEFORE Stopping Codespaces ===" -ForegroundColor Cyan

foreach ($fl in $WaveFlows) {
  $csName = $SavedObj.$fl
  if ([string]::IsNullOrWhiteSpace($csName)) { throw "FAIL_CLOSED: Missing Codespace name for Flow $fl." }
  $dst = Join-Path $CollectRoot "flow-$fl"
  New-Item -ItemType Directory -Force -Path $dst | Out-Null

  Write-Host "Copying evidence & exports from Flow $fl ($csName)..." -ForegroundColor Yellow
  & gh codespace cp -c $csName -r "remote:.local/state/wf-formal/evidence" $dst
  if ($LASTEXITCODE -ne 0) { throw "FAIL_CLOSED: Failed to copy evidence from $csName. Codespace NOT stopped!" }

  & gh codespace cp -c $csName -r "remote:.local/state/wf-formal/exports" $dst
  if ($LASTEXITCODE -ne 0) { throw "FAIL_CLOSED: Failed to copy exports from $csName. Codespace NOT stopped!" }

  $bundles = @(Get-ChildItem -Path $dst -Recurse -Filter "eligible-commit.bundle" | Where-Object { $_.Length -gt 0 })
  $exports = @(Get-ChildItem -Path $dst -Recurse -Filter "*.json" -ErrorAction SilentlyContinue)
  if ($bundles.Count -eq 0) {
    throw "FAIL_CLOSED: Zero non-empty eligible-commit.bundle files found for Flow $fl! Codespace $csName NOT stopped."
  }
  Write-Host "PASS: Flow $fl verified ($($bundles.Count) sealed bundle(s), $($exports.Count) JSON artifact(s)) -> $dst" -ForegroundColor Green
}

# Stop (NEVER delete!) both wave Codespaces cleanly
foreach ($fl in $WaveFlows) {
  $csName = $SavedObj.$fl
  Write-Host "Stopping Wave $Wave Codespace Flow $fl ($csName) [PRESERVED, NOT DELETED]..." -ForegroundColor Yellow
  & gh codespace stop --codespace $csName
  if ($LASTEXITCODE -ne 0) { throw "Failed to stop Codespace $csName (exit $LASTEXITCODE)" }
}

Start-Sleep -Seconds 3
$raw = & gh codespace list --json name,state
if ($LASTEXITCODE -ne 0) { throw "gh codespace list failed" }
$still = @($raw | ConvertFrom-Json | Where-Object { $_.state -eq "Available" -or $_.state -eq "Starting" })
Write-Host "`nActive Codespaces remaining: $($still.Count) / 2" -ForegroundColor Cyan
if ($still.Count -gt 0) {
  throw "WARN: Some Codespaces are still stopping: $(($still | ForEach-Object { $_.name }) -join ', ')"
}
Write-Host "=== [05] VERDICT: Wave $Wave evidence sealed locally & 0/2 Codespaces running ===" -ForegroundColor Green
