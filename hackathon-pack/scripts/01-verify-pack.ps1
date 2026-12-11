<#
.SYNOPSIS
  Verifies SHA-256 integrity of every file in hackathon-pack and checks Git TLS / gh CLI prerequisites.
  PowerShell 5.1 compatible. Stops immediately on any failure.
#>
param(
  [string]$PackDir = (Join-Path $HOME "Downloads\pack")
)

$ErrorActionPreference = "Stop"

function Invoke-Native {
  param([string]$Exe, [string[]]$Args)
  & $Exe @Args
  if ($LASTEXITCODE -ne 0) {
    throw "Command failed (exit $LASTEXITCODE): $Exe $($Args -join ' ')"
  }
}

Write-Host "=== [01] Pack Integrity & Prerequisite Verification ===" -ForegroundColor Cyan
Write-Host "PackDir: $PackDir"

$ChecksumFile = Join-Path $PackDir "CHECKSUMS.sha256"
if (-not (Test-Path -LiteralPath $ChecksumFile)) {
  throw "FAIL_CLOSED: Missing $ChecksumFile. Copy the full hackathon-pack folder to $PackDir."
}

# 1. Verify EVERY file checksum in CHECKSUMS.sha256
$lines = Get-Content -LiteralPath $ChecksumFile
$checked = 0
$failed = 0
foreach ($line in $lines) {
  if ([string]::IsNullOrWhiteSpace($line)) { continue }
  if ($line -match '^([0-9a-fA-F]{64})\s+(.+)$') {
    $expected = $Matches[1].ToLowerInvariant()
    $rel = $Matches[2].Trim()
    $full = Join-Path $PackDir ($rel -replace '/', '\')
    if (-not (Test-Path -LiteralPath $full)) {
      Write-Host "  MISSING : $rel" -ForegroundColor Red
      $failed++
      continue
    }
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $full).Hash.ToLowerInvariant()
    if ($actual -ne $expected) {
      Write-Host "  MISMATCH: $rel" -ForegroundColor Red
      $failed++
    } else {
      $checked++
    }
  }
}
if ($failed -gt 0) {
  throw "FAIL_CLOSED: $failed file(s) failed SHA-256 verification ($checked passed). Re-copy failed files before proceeding."
}
Write-Host "PASS: All $checked pack files verified intact (SHA-256)." -ForegroundColor Green

# 2. Check Git installation & TLS certificate configuration (NEVER allow disabled TLS silently!)
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  throw "FAIL_CLOSED: git is not installed or not on PATH."
}
$sslVerify = (& git config --show-origin --get-all http.sslVerify 2>$null)
if ($sslVerify -and ($sslVerify -match 'false')) {
  Write-Host "FAIL_CLOSED: Git has http.sslVerify=false configured:" -ForegroundColor Red
  $sslVerify | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
  Write-Host ""
  Write-Host "Fix using organisation-approved certificates (choose one, then re-run this script):" -ForegroundColor Yellow
  Write-Host "  Option A (Windows Enterprise Certificate Store - recommended on corporate Windows):"
  Write-Host "    git config --global --unset-all http.sslVerify"
  Write-Host "    git config --global http.sslBackend schannel"
  Write-Host "  Option B (Explicit corporate root CA PEM file):"
  Write-Host "    git config --global --unset-all http.sslVerify"
  Write-Host "    git config --global http.sslCAInfo `"C:\path\to\org-root-ca.pem`""
  exit 2
}
Write-Host "PASS: Git TLS verification is enabled (http.sslVerify not disabled)." -ForegroundColor Green

# 3. Check GitHub CLI authentication
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
  throw "FAIL_CLOSED: GitHub CLI (gh) is not installed or not on PATH."
}
Invoke-Native -Exe "gh" -Args @("auth", "status")
Write-Host "PASS: GitHub CLI authenticated." -ForegroundColor Green
Write-Host "=== [01] VERDICT: GO ===" -ForegroundColor Green
