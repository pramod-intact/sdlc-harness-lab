param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("A", "B", "C", "D")]
    [string]$Harness,

    [Parameter(Mandatory = $true)]
    [string]$Pack,

    [Parameter(Mandatory = $true)]
    [string]$Target,

    [string]$Scenario = "",

    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

uv run harness-ctl validate
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$argsList = @(
    "run", "harness-ctl", "deploy",
    "--harness", $Harness,
    "--pack", $Pack,
    "--target", $Target
)
if ($Scenario -ne "") {
    $argsList += @("--scenario", $Scenario)
}
if ($DryRun) {
    $argsList += "--dry-run"
}

& uv @argsList
exit $LASTEXITCODE
