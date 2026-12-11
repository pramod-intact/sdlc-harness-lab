<#
.SYNOPSIS
  Safely deploys updated .devcontainer/devcontainer.json (.NET 10.0.405, Node 22.24.0)
  and stack.yaml v1.2 to branch exp/weatherflow-v1.2 across weatherflow-a..d.
  Safely resumes partially completed weatherflow-a deployment.
  Preserves main, rehearsal/python-calc, and all protected harness files.
  PowerShell 5.1 compatible.
#>
param(
  [string]$PackDir = (Join-Path $HOME "Downloads\pack"),
  [string]$ReposDir = (Join-Path $HOME "Downloads\weatherflow-repos"),
  [string]$Org = "pramod-intact",
  [string]$Branch = "exp/weatherflow-v1.2",
  [string]$RollbackTag = "pre-exp-v1.2-rollback"
)

$ErrorActionPreference = "Stop"

function Invoke-Git {
  param([string]$RepoPath, [string[]]$GitArgs)
  & git -C $RepoPath @GitArgs
  if ($LASTEXITCODE -ne 0) {
    throw "git failed (exit $LASTEXITCODE) in ${RepoPath}: git $($GitArgs -join ' ')"
  }
}

Write-Host "=== [02] Deploy Aligned Configs Across weatherflow-a..d ===" -ForegroundColor Cyan

$DevSrc   = Join-Path $PackDir "01-agent-safe\formal-configs\devcontainer.json"
$StackSrc = Join-Path $PackDir "01-agent-safe\formal-configs\stack.yaml"
if (-not (Test-Path -LiteralPath $DevSrc))   { throw "FAIL_CLOSED: Missing $DevSrc" }
if (-not (Test-Path -LiteralPath $StackSrc)) { throw "FAIL_CLOSED: Missing $StackSrc" }

New-Item -ItemType Directory -Force -Path $ReposDir | Out-Null

$Flows = @("a", "b", "c", "d")
$Protected = @(".github/", "policies/", "shared/", "harness-config/", "harnesses/", "deployment-manifest.json", "validate.sh", "review-validation.sh")

foreach ($f in $Flows) {
  $repoName = "weatherflow-$f"
  $rdir = Join-Path $ReposDir $repoName
  Write-Host "`n--- Preparing $repoName ---" -ForegroundColor Yellow

  if (-not (Test-Path -LiteralPath (Join-Path $rdir ".git"))) {
    & git clone "https://github.com/$Org/$repoName.git" $rdir
    if ($LASTEXITCODE -ne 0) { throw "git clone failed for $repoName (exit $LASTEXITCODE)" }
  }

  $dirty = & git -C $rdir status --porcelain
  if ($LASTEXITCODE -ne 0) { throw "git status failed in $rdir" }
  if ($dirty) {
    throw "FAIL_CLOSED: $rdir has uncommitted changes. Clean or move aside before continuing."
  }

  Invoke-Git -RepoPath $rdir -GitArgs @("fetch", "--prune", "origin")
  $mainSha = (& git -C $rdir rev-parse "origin/main").Trim()
  if ($LASTEXITCODE -ne 0) { throw "Failed to resolve origin/main in $rdir" }

  # Preserve rollback anchor on origin/main
  Invoke-Git -RepoPath $rdir -GitArgs @("tag", "-f", $RollbackTag, $mainSha)

  # Safely resume existing remote/local exp/weatherflow-v1.2 (e.g. weatherflow-a) OR create fresh from origin/main
  & git -C $rdir show-ref --verify --quiet "refs/remotes/origin/$Branch"
  $hasRemote = ($LASTEXITCODE -eq 0)
  if ($hasRemote) {
    Write-Host "  Resuming existing remote branch origin/$Branch..."
    Invoke-Git -RepoPath $rdir -GitArgs @("checkout", "-B", $Branch, "origin/$Branch")
  } else {
    Write-Host "  Creating new branch $Branch from origin/main ($($mainSha.Substring(0,7)))..."
    Invoke-Git -RepoPath $rdir -GitArgs @("checkout", "-B", $Branch, $mainSha)
  }

  # Copy ONLY approved extracted formal configs (no ZIP extraction needed!)
  Copy-Item -LiteralPath $DevSrc   -Destination (Join-Path $rdir ".devcontainer\devcontainer.json") -Force
  Copy-Item -LiteralPath $StackSrc -Destination (Join-Path $rdir "application-pack\specifications\weatherflow\stack.yaml") -Force

  # Verify ZERO protected harness files were touched
  $statusLines = & git -C $rdir status --porcelain -uall
  if ($LASTEXITCODE -ne 0) { throw "git status failed in $rdir" }
  foreach ($sl in $statusLines) {
    if ([string]::IsNullOrWhiteSpace($sl)) { continue }
    $relPath = $sl.Substring(3).Trim()
    foreach ($prot in $Protected) {
      if ($relPath.StartsWith($prot) -or ($relPath -eq $prot)) {
        throw "FAIL_CLOSED: Protected file modified in ${repoName}: $relPath"
      }
    }
  }
  if ($statusLines) {
    Write-Host "  Staged changes in ${repoName}:"
    $statusLines | ForEach-Object { Write-Host "    $_" }
  } else {
    Write-Host "  Already aligned with updated devcontainer.json & stack.yaml."
  }
}

Write-Host ""
$ans = Read-Host "Approve committing & pushing ONLY .devcontainer/devcontainer.json + stack.yaml to '$Branch' across weatherflow-a..d? [y/N]"
if ($ans -ne "y" -and $ans -ne "Y" -and $ans -ne "yes" -and $ans -ne "YES") {
  Write-Host "STOPPED: No commits or pushes were made." -ForegroundColor Yellow
  exit 0
}

foreach ($f in $Flows) {
  $repoName = "weatherflow-$f"
  $rdir = Join-Path $ReposDir $repoName
  Invoke-Git -RepoPath $rdir -GitArgs @("add", "--", ".devcontainer/devcontainer.json", "application-pack/specifications/weatherflow/stack.yaml")
  & git -C $rdir diff --cached --quiet
  if ($LASTEXITCODE -eq 1) {
    Invoke-Git -RepoPath $rdir -GitArgs @("commit", "-m", "exp(v1.2): align devcontainer (.NET 10.0.405, Node 22.24.0) and stack.yaml v1.2")
  } elseif ($LASTEXITCODE -ne 0) {
    throw "git diff --cached failed in $rdir"
  }
  Invoke-Git -RepoPath $rdir -GitArgs @("push", "-u", "origin", $Branch)
  $headShort = (& git -C $rdir rev-parse --short HEAD).Trim()
  Write-Host "PASS: Pushed $repoName -> origin/$Branch @ $headShort" -ForegroundColor Green
}

Write-Host "=== [02] VERDICT: ALL 4 REPOS DEPLOYED TO $Branch ===" -ForegroundColor Green
