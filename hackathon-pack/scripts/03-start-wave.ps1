<#
.SYNOPSIS
  Enforces MAX 2 simultaneously running Codespaces, STOPS (never deletes!) existing
  Codespaces to free slots, starts Wave 1 (A+B) or Wave 2 (C+D), and uploads ONLY
  the two agent-safe helper scripts (cs-preflight.sh, cs-run-scenario.sh).
  PowerShell 5.1 compatible.
#>
param(
  [Parameter(Mandatory=$true)]
  [ValidateSet(1, 2)]
  [int]$Wave,
  [string]$PackDir = (Join-Path $HOME "Downloads\pack"),
  [string]$Org = "pramod-intact",
  [string]$Branch = "exp/weatherflow-v1.2"
)

$ErrorActionPreference = "Stop"

function Get-Codespaces {
  $raw = & gh codespace list --json name,repository,state,displayName
  if ($LASTEXITCODE -ne 0) { throw "gh codespace list failed (exit $LASTEXITCODE)" }
  if ([string]::IsNullOrWhiteSpace($raw)) { return @() }
  return @($raw | ConvertFrom-Json)
}

function Get-RunningCodespaces {
  $all = Get-Codespaces
  return @($all | Where-Object { $_.state -eq "Available" -or $_.state -eq "Starting" })
}

$WaveFlows = if ($Wave -eq 1) { @("a", "b") } else { @("c", "d") }
$MapFile = Join-Path $PackDir "wave-codespaces.json"
$SavedMap = @{}
if (Test-Path -LiteralPath $MapFile) {
  $obj = Get-Content -Raw -LiteralPath $MapFile | ConvertFrom-Json
  foreach ($p in $obj.PSObject.Properties) { $SavedMap[$p.Name] = $p.Value }
}

Write-Host "=== [03] Starting Wave $Wave (Flows: $($WaveFlows -join ', ')) — MAX 2 Running Codespaces ===" -ForegroundColor Cyan

# 1. Stop (NEVER delete!) any running Codespaces not belonging to this wave
$running = Get-RunningCodespaces
$targetDisplayNames = @($WaveFlows | ForEach-Object { "wf-$_-formal-v12" })
foreach ($cs in $running) {
  if ($targetDisplayNames -notcontains $cs.displayName) {
    Write-Host "Stopping existing Codespace '$($cs.name)' ($($cs.repository)) [PRESERVED, NOT DELETED]..." -ForegroundColor Yellow
    & gh codespace stop --codespace $cs.name
    if ($LASTEXITCODE -ne 0) { throw "Failed to stop Codespace $($cs.name) (exit $LASTEXITCODE)" }
  }
}

# Wait until 0 non-wave Codespaces are running
Start-Sleep -Seconds 3
$stillRunning = @(Get-RunningCodespaces | Where-Object { $targetDisplayNames -notcontains $_.displayName })
if ($stillRunning.Count -gt 0) {
  throw "FAIL_CLOSED: Non-wave Codespace(s) still running: $(($stillRunning | ForEach-Object { $_.name }) -join ', '). Stop them in GitHub Web UI and re-run."
}

# 2. Reuse existing wf-{flow}-formal-v12 Codespace if already created, else create fresh (strictly <= 2 total!)
$allNow = Get-Codespaces
foreach ($f in $WaveFlows) {
  $disp = "wf-$f-formal-v12"
  $repoFull = "$Org/weatherflow-$f"
  $existing = @($allNow | Where-Object { $_.displayName -eq $disp -and $_.repository -eq $repoFull }) | Select-Object -First 1

  if ($existing) {
    $csName = $existing.name
    Write-Host "Waking existing Codespace for Flow $($f.ToUpper()): $csName..." -ForegroundColor Cyan
    & gh codespace ssh -c $csName -- "echo awake" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Failed to wake Codespace $csName (exit $LASTEXITCODE)" }
  } else {
    $curCount = (Get-RunningCodespaces).Count
    if ($curCount -ge 2) {
      throw "FAIL_CLOSED: Already at 2/2 running Codespaces. Cannot create $disp."
    }
    Write-Host "Creating fresh Codespace '$disp' on $repoFull ($Branch)..." -ForegroundColor Cyan
    $out = & gh codespace create --repo $repoFull --branch $Branch --display-name $disp
    if ($LASTEXITCODE -ne 0) { throw "gh codespace create failed for $repoFull (exit $LASTEXITCODE)" }
    $csName = ($out | Select-Object -Last 1).Trim()
  }

  $SavedMap[$f.ToUpper()] = $csName

  # 3. Upload ONLY the 2 agent-safe helper scripts into $HOME (never organiser/evaluator assets!)
  & gh codespace cp -c $csName (Join-Path $PackDir "scripts\cs-preflight.sh") "remote:cs-preflight.sh"
  if ($LASTEXITCODE -ne 0) { throw "Failed to copy cs-preflight.sh to $csName" }
  & gh codespace cp -c $csName (Join-Path $PackDir "scripts\cs-run-scenario.sh") "remote:cs-run-scenario.sh"
  if ($LASTEXITCODE -ne 0) { throw "Failed to copy cs-run-scenario.sh to $csName" }
  & gh codespace ssh -c $csName -- "chmod 0755 ~/cs-preflight.sh ~/cs-run-scenario.sh"
  if ($LASTEXITCODE -ne 0) { throw "Failed to chmod scripts on $csName" }

  Write-Host "PASS: Flow $($f.ToUpper()) ready -> $csName" -ForegroundColor Green
}

# Save Codespace map for scripts 04 & 05
$SavedMap | ConvertTo-Json | Set-Content -LiteralPath $MapFile -Encoding UTF8

$finalRun = Get-RunningCodespaces
Write-Host "`nActive Codespaces: $($finalRun.Count) / 2" -ForegroundColor Cyan
foreach ($f in $WaveFlows) {
  $u = $f.ToUpper()
  Write-Host "  Open Terminal for Flow ${u}: gh codespace ssh -c $($SavedMap[$u])" -ForegroundColor Green
}
Write-Host "Next step inside BOTH terminals: bash ~/cs-preflight.sh" -ForegroundColor Yellow
