<#
.SYNOPSIS
  Stages ONLY the single designated independent scenario baseline + agent-safe spec
  (WF-S01, WF-S02, or WF-S03) onto the active wave's 2 Codespaces (/tmp/active-scen).
  Never exposes future scenarios, reference solutions, or hidden evaluator fixtures.
  PowerShell 5.1 compatible.
#>
param(
  [Parameter(Mandatory=$true)]
  [ValidateSet(1, 2)]
  [int]$Wave,
  [Parameter(Mandatory=$true)]
  [ValidateSet("WF-S01", "WF-S02", "WF-S03")]
  [string]$Scenario,
  [string]$PackDir = (Join-Path $HOME "Downloads\pack")
)

$ErrorActionPreference = "Stop"

$MapFile = Join-Path $PackDir "wave-codespaces.json"
if (-not (Test-Path -LiteralPath $MapFile)) {
  throw "FAIL_CLOSED: $MapFile not found. Run 03-start-wave.ps1 -Wave $Wave first."
}
$SavedObj = Get-Content -Raw -LiteralPath $MapFile | ConvertFrom-Json
$ScenDir = Join-Path $PackDir "04-formal-scenarios\$Scenario"
if (-not (Test-Path -LiteralPath (Join-Path $ScenDir "baseline"))) { throw "FAIL_CLOSED: Missing $ScenDir\baseline" }
if (-not (Test-Path -LiteralPath (Join-Path $ScenDir "spec")))     { throw "FAIL_CLOSED: Missing $ScenDir\spec" }

$WaveFlows = if ($Wave -eq 1) { @("A", "B") } else { @("C", "D") }

Write-Host "=== [04] Staging ONLY $Scenario onto Wave $Wave ($($WaveFlows -join ' + ')) ===" -ForegroundColor Cyan

foreach ($fl in $WaveFlows) {
  $csName = $SavedObj.$fl
  if ([string]::IsNullOrWhiteSpace($csName)) {
    throw "FAIL_CLOSED: No Codespace recorded for Flow $fl in $MapFile."
  }
  Write-Host "Staging $Scenario -> Flow $fl ($csName)..." -ForegroundColor Yellow

  # Wipe any prior staged scenario cleanly so zero inactive scenario files remain
  & gh codespace ssh -c $csName -- "rm -rf /tmp/active-scen && mkdir -p /tmp/active-scen"
  if ($LASTEXITCODE -ne 0) { throw "Failed to prepare /tmp/active-scen on $csName" }

  & gh codespace cp -c $csName -r (Join-Path $ScenDir "baseline") "remote:/tmp/active-scen/baseline"
  if ($LASTEXITCODE -ne 0) { throw "Failed to copy baseline for $Scenario to $csName" }

  & gh codespace cp -c $csName -r (Join-Path $ScenDir "spec") "remote:/tmp/active-scen/spec"
  if ($LASTEXITCODE -ne 0) { throw "Failed to copy spec for $Scenario to $csName" }

  Write-Host "PASS: $Scenario staged cleanly on Flow $fl ($csName)" -ForegroundColor Green
}

$BudgetSec = switch ($Scenario) {
  "WF-S01" { 2100 }
  "WF-S02" { 600 }
  "WF-S03" { 420 }
}
Write-Host "`nRun in BOTH active wave terminals:" -ForegroundColor Cyan
Write-Host "  bash ~/cs-run-scenario.sh $Scenario $BudgetSec `"`$SESSION_DEADLINE_EPOCH`"" -ForegroundColor Green
