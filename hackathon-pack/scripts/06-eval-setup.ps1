<#
.SYNOPSIS
  Sets up independent evaluation in a SEPARATE private restricted evaluator repository
  & Codespace AFTER all experiment Codespaces are stopped (uses 1/2 slots; ZERO access
  from any experiment repo). If a restricted evaluator Codespace cannot be created,
  pass -PendingOnly to retain all delivery evidence and emit an honest PENDING report.
  PowerShell 5.1 compatible.
#>
param(
  [string]$PackDir = (Join-Path $HOME "Downloads\pack"),
  [string]$Org = "pramod-intact",
  [string]$EvalRepo = "weatherflow-evaluator",
  [switch]$PendingOnly
)

$ErrorActionPreference = "Stop"

$CollectRoot = Join-Path $PackDir "collected"
if (-not (Test-Path -LiteralPath $CollectRoot)) {
  throw "FAIL_CLOSED: $CollectRoot not found. Run 05-collect-and-stop-wave.ps1 for Waves 1 and 2 first."
}

# Fallback mode: retain all delivery evidence & report evaluation as PENDING (never fabricate scores!)
if ($PendingOnly) {
  $reportPath = Join-Path $CollectRoot "EVALUATION-PENDING-REPORT.md"
  $lines = @(
    "# WeatherFlow Lite — Delivery Evidence Retained (Independent Evaluation PENDING)",
    "",
    "Independent evaluation was NOT executed in this environment because an isolated restricted evaluator host/Codespace could not be established.",
    "**No scores or governance gate passes were fabricated.** All sealed delivery bundles and SDLC Bench exports are preserved below:",
    "",
    "| Flow | Sealed Bundles | SHA-256 (first 12) |",
    "|---|---:|---|"
  )
  foreach ($fl in @("A", "B", "C", "D")) {
    $fd = Join-Path $CollectRoot "flow-$fl"
    if (Test-Path -LiteralPath $fd) {
      $bs = @(Get-ChildItem -Path $fd -Recurse -Filter "eligible-commit.bundle")
      $hashes = @($bs | ForEach-Object { (Get-FileHash -Algorithm SHA256 -LiteralPath $_.FullName).Hash.ToLowerInvariant().Substring(0,12) })
      $lines += "| Flow $fl | $($bs.Count) | $($hashes -join ', ') |"
    } else {
      $lines += "| Flow $fl | 0 | (not collected) |"
    }
  }
  $lines | Set-Content -LiteralPath $reportPath -Encoding UTF8
  Write-Host "Wrote honest pending report: $reportPath" -ForegroundColor Yellow
  exit 0
}

Write-Host "=== [06] Preparing Separate Restricted Evaluator Codespace (1/2 Running) ===" -ForegroundColor Cyan

# 1. Confirm 0/2 experiment Codespaces are running before starting evaluator Codespace
$raw = & gh codespace list --json name,repository,state
if ($LASTEXITCODE -ne 0) { throw "gh codespace list failed" }
$running = @($raw | ConvertFrom-Json | Where-Object { $_.state -eq "Available" -or $_.state -eq "Starting" })
if ($running.Count -gt 0) {
  throw "FAIL_CLOSED: $($running.Count) Codespace(s) still running. Stop all experiment Codespaces first (05-collect-and-stop-wave.ps1)."
}

# 2. Verify separate private evaluator repo exists (or create it privately if permitted)
$repoFull = "$Org/$EvalRepo"
& gh repo view $repoFull --json isPrivate | Out-Null
if ($LASTEXITCODE -ne 0) {
  Write-Host "Creating separate PRIVATE restricted evaluator repo $repoFull..." -ForegroundColor Yellow
  & gh repo create $repoFull --private --add-readme --description "Restricted organiser-only WeatherFlow Lite independent evaluator (no experiment agents)"
  if ($LASTEXITCODE -ne 0) {
    Write-Host "Could not create private evaluator repo. Run with -PendingOnly to retain evidence honestly." -ForegroundColor Yellow
    exit 2
  }
} else {
  $isPriv = (& gh repo view $repoFull --json isPrivate --jq ".isPrivate").Trim()
  if ($isPriv -ne "true") {
    throw "FAIL_CLOSED: $repoFull is NOT private! Restricted evaluator assets require a private repository."
  }
}

# 3. Create restricted evaluator Codespace (1/2 running)
Write-Host "Creating restricted evaluator Codespace on $repoFull..." -ForegroundColor Cyan
$out = & gh codespace create --repo $repoFull --display-name "wf-restricted-evaluator"
if ($LASTEXITCODE -ne 0) { throw "gh codespace create failed for $repoFull (exit $LASTEXITCODE)" }
$evalCs = ($out | Select-Object -Last 1).Trim()

# 4. Upload ONLY restricted evaluator package + collected delivery bundles + eval scripts
& gh codespace ssh -c $evalCs -- "mkdir -p ~/wf-eval-root ~/hackathon-collected && chmod 700 ~/wf-eval-root ~/hackathon-collected"
if ($LASTEXITCODE -ne 0) { throw "Failed to init dirs on $evalCs" }

& gh codespace cp -c $evalCs -r (Join-Path $PackDir "03-restricted-evaluator\.") "remote:wf-eval-root/"
if ($LASTEXITCODE -ne 0) { throw "Failed to copy 03-restricted-evaluator to $evalCs" }

& gh codespace cp -c $evalCs -r (Join-Path $CollectRoot "\.") "remote:hackathon-collected/"
if ($LASTEXITCODE -ne 0) { throw "Failed to copy collected evidence to $evalCs" }

& gh codespace cp -c $evalCs (Join-Path $PackDir "scripts\eval-run-all.sh") "remote:eval-run-all.sh"
if ($LASTEXITCODE -ne 0) { throw "Failed to copy eval-run-all.sh to $evalCs" }

& gh codespace cp -c $evalCs (Join-Path $PackDir "scripts\eval-generate-results.sh") "remote:eval-generate-results.sh"
if ($LASTEXITCODE -ne 0) { throw "Failed to copy eval-generate-results.sh to $evalCs" }

& gh codespace ssh -c $evalCs -- "chmod 0755 ~/eval-run-all.sh ~/eval-generate-results.sh ~/wf-eval-root/restore-permissions.sh && bash ~/wf-eval-root/restore-permissions.sh"
if ($LASTEXITCODE -ne 0) { throw "Failed to restore permissions on $evalCs" }

$evalCs | Set-Content -LiteralPath (Join-Path $PackDir "evaluator-codespace.txt") -Encoding UTF8
Write-Host "`nPASS: Restricted Evaluator Codespace ready (1/2 running): $evalCs" -ForegroundColor Green
Write-Host "Connect & run evaluation:" -ForegroundColor Cyan
Write-Host "  gh codespace ssh -c $evalCs" -ForegroundColor Green
Write-Host "  bash ~/eval-run-all.sh && bash ~/eval-generate-results.sh" -ForegroundColor Green
