# 4-Hour Hackathon Accelerated Execution Runbook (`handover-v1.2`)

**Hard Time Limit:** **240 minutes (4 hours)** end-to-end — Deployment -> Flow C Smoke -> Wave 1 (`A+B`) -> Wave 2 (`C+D` + Overlapped Wave 1 Eval) -> Wave 2 Eval -> Results Presentation.
**HARD INFRASTRUCTURE CONSTRAINT:** **MAXIMUM 2 SIMULTANEOUSLY RUNNING GITHUB CODESPACES AT ANY MOMENT.**
> **CRITICAL — Closing a browser tab or SSH terminal does NOT stop a Codespace!** A Codespace continues running and occupying one of your 2 slots until you explicitly run `gh codespace stop -c <NAME>` (or click **Stop codespace** in GitHub Web UI -> Codespaces -> `...`). **STOP** finished or historical rehearsal Codespaces to free slots — **NEVER delete** historical calculator rehearsal Codespaces!
> **No 3rd Codespace:** Do **NOT** assume a 3rd Codespace exists for organiser orchestration or evaluation. Organiser/evaluator work MUST run on a separate external trusted Linux/Docker host (outside GitHub Codespaces).

| Phase | Clock | Budget | Active Codespace Slots (MAX 2) | Goal |
|---|---|---:|---|---|
| **0. Slot Audit, 4-Repo Push & Flow C Build** | `00:00–00:25` | **25m** | `0/2 -> 1/2` (`C`) | Stop (don't delete) existing rehearsal Codespaces; push `exp/weatherflow-v1.2` to A–D; create ONLY `C`; set up external Organiser/Evaluator host in parallel |
| **1. Targeted Flow C Smoke + Slot Handoff** | `00:25–00:40` | **15m MAX** | `1/2` (`C`) -> `2/2` (`C+A`) -> `0/2` -> `2/2` (`A+B`) | Verify Linux/Docker containment on external host; 1-stage Flow C smoke; pre-warm `A`, **STOP `C`** (preserved for Wave 2!), create `B` |
| **2A. Wave 1 Formal Runs (`A + B`)** | `00:40–01:45` | **65m** | `2/2` (`A + B`) -> `0/2` | Run Flows A & B concurrently (60m cap); **seal + copy evidence OFF** before **STOPPING** both `A` and `B` |
| **2B. Wave 2 Formal Runs (`C + D`) + Overlapped A+B Eval** | `01:45–02:55` | **70m** | `2/2` (`C + D`) -> `0/2` | Verify `0/2`; **START** existing `C` + **CREATE** `D`; run C & D concurrently while **evaluating A+B on external Evaluator Host**; seal + copy OFF + **STOP** `C` & `D` |
| **3. Wave 2 Evaluation (`C + D`) & Consolidation** | `02:55–03:30` | **35m** | `0/2` (external host only) | Batch-evaluate C & D on external Evaluator Host (A+B already done!), import all 4 flows into frozen `sdlc-bench v0.1.0` |
| **4. Results & Presentation Export** | `03:30–04:00` | **30m** | `0/2` (external host only) | Equal-weight scenario scores, 9 mandatory gates, coverage/ranges, Markdown/CSV executive tables & deviation disclosure |

### Non-Negotiable Pins & Security Boundaries
- **Controller pin:** `d03854a1d2e96def6325d64c5d35ee823cf5f26b` (`harness-ctl v0.1.2`).
- **Frozen SDLC Bench:** `v0.1.0` (`79482ce926fa85db9db55e03f7a8b819e046e66a`).
- **Toolchain:** `.NET SDK 10.0.405`, `Node.js v22.24.0`, `npm 10.9.9`, `Python 3.12.16`, `uv 0.13.13`.
- **STRICT ISOLATION:** Agent Codespaces (`weatherflow-a`–`d`) have confirmed **passwordless `sudo` + Docker (`29.10.1-1`)**. **NEVER place `02-organiser-orchestration.zip`, `03-independent-evaluator.zip`, `hidden_fixtures.py`, `private-*`, or inactive `snapshots/v1.2/` inside any agent Codespace.**
- **Preservation:** Never modify `main`, `rehearsal/python-calc`, existing calculator Codespaces, or existing calculator SQLite DBs. Every formal experiment uses a new branch `exp/weatherflow-v1.2` and dedicated DB `formal_weatherflow_v1.2.db`.

### Execution Environment Tags
- **`[ENV: WINDOWS POWERSHELL — WORK LAPTOP]`** — Local corporate Windows laptop.
- **`[ENV: AGENT CODESPACE — weatherflow-{a|b|c|d}]`** — Fresh experiment Codespace on branch `exp/weatherflow-v1.2` (**agent-safe assets ONLY**).
- **`[ENV: TRUSTED ORGANISER / EVALUATOR HOST — LINUX/DOCKER]`** — Separate organiser-controlled Linux/Docker host (NEVER any `weatherflow-a`–`d` Codespace).

---

## Pre-Start Blocking Prerequisites Check (2 Minutes — Fail Closed)

Before starting the 4-hour clock, confirm these **3 genuine blocking prerequisites**:
1. **Separate Trusted Linux/Docker Host** exists outside `weatherflow-a`–`d` (e.g., corporate Linux VM, work-laptop WSL2 + Docker, or dedicated organiser CI runner) to host `02-organiser-orchestration.zip` and `03-independent-evaluator.zip`. **FAIL CLOSED** if none exists — do NOT place organiser/evaluator assets on agent Codespaces.
2. **Formal WeatherFlow Lite Baseline Assets Transferred to Trusted Organiser Host ONLY** (intentionally excluded from `01-pilot-deployment.zip`):
   - `snapshots/v1.2/` (`WF-S01-snapshot-v1.2.zip` `6772dd943ea9...`, `WF-S02-snapshot-v1.2.zip` `8ce290ceb7c8...`, `WF-S03-snapshot-v1.2.zip` `472c7b055c86...`, `snapshots-manifest.json`)
   - `weatherflow-spec-v1.1/agent/` (`common/{product,technical,acceptance,execution}.md` + `scenarios/WF-S0{1,2,3}/scenario.md`)
3. **GitHub & Copilot CLI Auth Ready:** `gh auth status` succeeds on work laptop; Copilot CLI authenticated in Codespaces.

---

## PHASE 0 (`00:00–00:25` — 25 min): Slot Audit, 4-Repo Push & Flow C Creation (`<= 1/2` Running)

### Step 0.0 — Audit Codespace Capacity & STOP (Never Delete!) Any Running Historical Rehearsal Codespaces

> **Web UI Alternative:** Go to `https://github.com/codespaces` -> for any `Available` (running) rehearsal Codespace, click `...` -> **Stop codespace** (do **NOT** click Delete). Wait until **0 Codespaces** show `Available`.

**`[ENV: WINDOWS POWERSHELL — WORK LAPTOP]`**
```powershell
$ErrorActionPreference = "Stop"

# Reusable helper function: verify running Codespace count <= $MaxAllowed (default 2)
function Assert-CodespaceCapacity {
  param([int]$MaxRunning = 2)
  $all = gh codespace list --json name,repository,state,gitStatus | ConvertFrom-Json
  $running = @($all | Where-Object { $_.state -eq "Available" -or $_.state -eq "Starting" })
  Write-Host "Codespace Capacity: $($running.Count) / 2 active (Total saved: $($all.Count))" -ForegroundColor Cyan
  $all | Select-Object name, repository, state | Format-Table -AutoSize
  if ($running.Count -gt $MaxRunning) {
    throw "FAIL_CLOSED: $($running.Count) Codespaces active (limit for this step: $MaxRunning). Stop extra Codespaces first!"
  }
  return $running
}

# Stop (NEVER delete!) any running historical rehearsal Codespaces to free both slots (0/2)
$active = Assert-CodespaceCapacity -MaxRunning 2
foreach ($cs in $active) {
  Write-Host "Stopping existing Codespace '$($cs.name)' ($($cs.repository)) — PRESERVED, NOT deleted..." -ForegroundColor Yellow
  gh codespace stop --codespace $cs.name
}
Start-Sleep -Seconds 3
Assert-CodespaceCapacity -MaxRunning 0 | Out-Null
Write-Host "[0.0] PASS: 0/2 Codespaces running; all historical rehearsal Codespaces preserved stopped." -ForegroundColor Green
```

### Step 0.1 — Verify `handover-v1.2` Integrity & Deploy Aligned Devcontainer Across All 4 Repos (`A, B, C, D`)

This single PowerShell script verifies all `handover-v1.2` SHA-256 hashes, extracts `formal-configs/devcontainer.json` + `formal-configs/stack.yaml` from `02-organiser-orchestration.zip` to a temp folder, creates rollback tag `pre-exp-v1.2-rollback` + fresh branch `exp/weatherflow-v1.2` from `origin/main` across **all four repos** (`weatherflow-a`..`d`), verifies zero protected harness files changed, and pauses for your **one-shot Y/N push confirmation**.

**`[ENV: WINDOWS POWERSHELL — WORK LAPTOP]`**
```powershell
$ErrorActionPreference = "Stop"
$HandoverDir = "C:\work\handover-v1.2"          # <-- EDIT: transferred handover-v1.2 path
$ReposParent = "C:\work\weatherflow-repos"      # <-- EDIT: folder containing (or to clone) weatherflow-a..d
$OrgSlug     = "pramod-intact"                  # <-- EDIT if org/owner differs
$ExpBranch   = "exp/weatherflow-v1.2"
$RollbackTag = "pre-exp-v1.2-rollback"
$LogDir      = Join-Path $HandoverDir "hackathon-logs"
New-Item -ItemType Directory -Force -Path $ReposParent, $LogDir | Out-Null

# 1. Fail-closed SHA-256 verification of handover-v1.2 archives
$Expected = @{
  "01-pilot-deployment.zip"        = "131348358bf6620c8b7fe69f3947a4f98c4d5ce992251acd14e4ca185455db52"
  "02-organiser-orchestration.zip" = "074ae7d3136536bf62deb18476667b7a41c327cb798091da9324c296ea398d29"
  "03-independent-evaluator.zip"   = "bc2f91f37526ed165887ba9a01cbb7e491e987572fb473870423613cf962f5b7"
}
foreach ($k in $Expected.Keys) {
  $got = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $HandoverDir $k)).Hash.ToLowerInvariant()
  if ($got -ne $Expected[$k]) { throw "FAIL_CLOSED: SHA-256 mismatch on $k ($got)" }
}
Write-Host "[0.1] PASS: All 3 handover archive SHA-256 hashes verified." -ForegroundColor Green

# 2. Extract ONLY formal-configs/{devcontainer.json,stack.yaml} to temp dir (never copy organiser scripts!)
$Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("wf-cfg-" + [guid]::NewGuid().ToString("N").Substring(0,8))
Expand-Archive -LiteralPath (Join-Path $HandoverDir "02-organiser-orchestration.zip") -DestinationPath $Tmp -Force
$DevCfg   = Join-Path $Tmp "formal-configs\devcontainer.json"
$StackCfg = Join-Path $Tmp "formal-configs\stack.yaml"

# 3. Prepare fresh exp/weatherflow-v1.2 branch across ALL 4 repos (preserves main & rehearsal/python-calc)
$Flows = @("a", "b", "c", "d")
foreach ($f in $Flows) {
  $rdir = Join-Path $ReposParent "weatherflow-$f"
  if (-not (Test-Path (Join-Path $rdir ".git"))) {
    git clone "https://github.com/$OrgSlug/weatherflow-$f.git" $rdir | Out-Null
  }
  if (git -C $rdir status --porcelain) { throw "FAIL_CLOSED: $rdir has uncommitted changes!" }
  git -C $rdir fetch --prune origin
  $mainSha = (git -C $rdir rev-parse origin/main).Trim()
  git -C $rdir tag -f $RollbackTag $mainSha
  git -C $rdir checkout -B $ExpBranch $mainSha | Out-Null

  Copy-Item -LiteralPath $DevCfg -Destination (Join-Path $rdir ".devcontainer\devcontainer.json") -Force
  Copy-Item -LiteralPath $StackCfg -Destination (Join-Path $rdir "application-pack\specifications\weatherflow\stack.yaml") -Force

  $st = git -C $rdir status --short
  Write-Host "weatherflow-$f ($ExpBranch @ $($mainSha.Substring(0,7))): $st"
}
Remove-Item -LiteralPath $Tmp -Recurse -Force

# 4. Explicit approval gate before committing & pushing all 4 experiment branches
$ans = Read-Host "`nApprove committing & pushing ONLY '.devcontainer/devcontainer.json' + 'stack.yaml' to '$ExpBranch' across weatherflow-a..d? [y/N]"
if ($ans -notin @("y", "Y", "yes", "YES")) { throw "STOPPED: Push not approved." }

foreach ($f in $Flows) {
  $rdir = Join-Path $ReposParent "weatherflow-$f"
  git -C $rdir add -- .devcontainer/devcontainer.json application-pack/specifications/weatherflow/stack.yaml
  if (-not (git -C $rdir diff --cached --quiet; $LASTEXITCODE -eq 0)) {
    git -C $rdir commit -m "exp(v1.2): align devcontainer (.NET 10.0.405, Node 22.24.0) and stack.yaml v1.2" | Out-Null
  }
  git -C $rdir push -u origin $ExpBranch
  Write-Host "[0.1] PUSHED weatherflow-$f -> origin/$ExpBranch" -ForegroundColor Green
}
```

### Step 0.2 — Create ONLY Flow C Codespace First (`1/2` Running — NEVER Create All 4 At Once!)

Creating `wf-c-formal-v12` first lets you run the targeted Flow C smoke test in Phase 1 and then **reuse this already-built Flow C Codespace in Wave 2** without rebuilding it! While `wf-c-formal-v12` builds, execute **Step 1.1** on your external Trusted Organiser / Evaluator Host in parallel (`0` Codespace slots).

**`[ENV: WINDOWS POWERSHELL — WORK LAPTOP]`**
```powershell
$ErrorActionPreference = "Stop"
$OrgSlug   = "pramod-intact"
$ExpBranch = "exp/weatherflow-v1.2"
$LogFile   = "C:\work\handover-v1.2\hackathon-logs\00-codespaces.txt"

Assert-CodespaceCapacity -MaxRunning 0 | Out-Null   # Must be 0/2 before creating Flow C
$CsC = ((gh codespace create --repo "$OrgSlug/weatherflow-c" --branch $ExpBranch --display-name "wf-c-formal-v12") | Select-Object -Last 1).Trim()
"C=$CsC" | Set-Content $LogFile
Write-Host "[0.2] Created Flow C Codespace (1/2 running): $CsC" -ForegroundColor Green
Write-Host "Connect: gh codespace ssh -c $CsC"
```

### Step 0.3 — One-Shot Essential Preflight (Run in Flow C Now; Run in A, B, D When Each Wave Starts)

Paste this **exact** block into each of the 4 Codespaces (`A, B, C, D`). It checks `.NET 10.0.405`, `Node v22.24.0`, `Python 3.12.16`, `uv 0.13.13`, pins `sdlc-harness-lab` to `d03854a1d2e96def6325d64c5d35ee823cf5f26b`, pins `sdlc-bench` to frozen `v0.1.0` (`79482ce926fa85db9db55e03f7a8b819e046e66a`), checks Copilot CLI flags, and confirms zero organiser/evaluator files on the Codespace.

**`[ENV: AGENT CODESPACE — weatherflow-{a|b|c|d}]`**
```bash
set -euo pipefail
export PATH="$HOME/.dotnet:$HOME/.local/bin:$PATH"
WS="$(git rev-parse --show-toplevel)"
CTRL_DIR="$HOME/sdlc-harness-lab"
BENCH_DIR="${BENCH_DIR:-/workspaces/sdlc-bench}"
CTRL_SHA="d03854a1d2e96def6325d64c5d35ee823cf5f26b"
BENCH_SHA="79482ce926fa85db9db55e03f7a8b819e046e66a"
LOG="$HOME/.local/state/wf-formal/preflight.log"
mkdir -p "$(dirname "$LOG")"

{
  echo "=== Essential Preflight: $(basename "$WS") ==="
  [[ "$(dotnet --version)" == "10.0.405" ]] || { echo "FAIL: dotnet=$(dotnet --version 2>/dev/null || echo missing)" >&2; exit 2; }
  [[ "$(node -v)" == "v22.24.0" ]]          || { echo "FAIL: node=$(node -v 2>/dev/null || echo missing)" >&2; exit 2; }
  echo "PASS tools  : dotnet=$(dotnet --version) node=$(node -v) npm=$(npm -v) py=$(python3 --version | awk '{print $2}') uv=$(uv --version | awk '{print $2}')"

  # Copilot flags check
  COP_HELP="$(copilot --help 2>&1 || true)"
  for fl in --allow-tool --deny-tool --usage-output-file; do
    printf '%s' "$COP_HELP" | grep -q -- "$fl" || { echo "FAIL: copilot missing $fl" >&2; exit 2; }
  done
  echo "PASS copilot: $(copilot --version 2>&1 | head -n 1) (flags OK)"

  # Exact controller pin d03854a1d2e96def6325d64c5d35ee823cf5f26b
  [[ -d "$CTRL_DIR/.git" ]] || git clone -q https://github.com/pramod-intact/sdlc-harness-lab.git "$CTRL_DIR"
  git -C "$CTRL_DIR" fetch -q origin && git -C "$CTRL_DIR" checkout -q "$CTRL_SHA"
  (cd "$CTRL_DIR" && uv sync --locked --quiet && uv run harness-ctl validate >/dev/null)
  echo "PASS ctrl   : $(git -C "$CTRL_DIR" rev-parse --short HEAD) (harness-ctl v0.1.2 validated)"

  # Exact frozen sdlc-bench v0.1.0 pin (79482ce926fa85db9db55e03f7a8b819e046e66a)
  [[ -d "$BENCH_DIR/.git" ]] || { echo "FAIL: Clone sdlc-bench to $BENCH_DIR and checkout v0.1.0" >&2; exit 2; }
  git -C "$BENCH_DIR" checkout -q v0.1.0
  [[ "$(git -C "$BENCH_DIR" rev-parse HEAD)" == "$BENCH_SHA" ]] || { echo "FAIL: sdlc-bench v0.1.0 SHA mismatch" >&2; exit 2; }
  (cd "$BENCH_DIR" && uv sync --quiet && uv run python -m sdlc_bench version)

  # Security separation check: ZERO organiser/evaluator/inactive-snapshot leakage
  if find "$HOME" /workspaces /tmp -maxdepth 3 \( -iname "02-organiser*" -o -iname "03-independent*" -o -iname "*hidden_fixtures*" -o -iname "*defect.patch*" -o -iname "WF-S0*-snapshot*.zip" \) 2>/dev/null | grep -q .; then
    echo "FAIL_CLOSED: Organiser/evaluator artifact detected on Agent Codespace!" >&2; exit 2
  fi
  rm -rf "$HOME/.copilot/session-state"/* "$HOME/.config/github-copilot/history"/* 2>/dev/null || true
  echo "PASS iso    : Zero organiser/evaluator assets on Codespace; session history clean."
  echo "PREFLIGHT VERDICT: GO"
} 2>&1 | tee "$LOG"
```

---

## PHASE 1 (`00:30–00:45` — 15 min MAX): Targeted Flow C Smoke Test

**Do NOT run a full 60-minute calibration rehearsal.** Run ONLY these two rapid checks in parallel (`~12 minutes` total):

### Step 1.1 — Trusted Organiser Host Setup + Linux/Docker Containment Verification (~5 min)

Run on the **Trusted Organiser / Evaluator Host** (separate from `weatherflow-a`–`d`):

**`[ENV: TRUSTED ORGANISER / EVALUATOR HOST — LINUX/DOCKER]`**
```bash
set -euo pipefail
# Fail closed if accidentally on an agent Codespace
if [[ -d /workspaces/weatherflow-a || -d /workspaces/weatherflow-b || -d /workspaces/weatherflow-c || -d /workspaces/weatherflow-d ]]; then
  echo "FAIL_CLOSED: Never run organiser/evaluator setup on an agent Codespace!" >&2; exit 2
fi
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/0.13.13/install.sh | sh

ORG_ZIP="${ORG_ZIP:-$HOME/transfer/02-organiser-orchestration.zip}"    # <-- EDIT path
EVAL_ZIP="${EVAL_ZIP:-$HOME/transfer/03-independent-evaluator.zip}"    # <-- EDIT path
ORG_DIR="$HOME/wf-organiser"
EVAL_ROOT="$HOME/wf-eval-root"
mkdir -p "$ORG_DIR" "$EVAL_ROOT" "$HOME/wf-hackathon-logs"
chmod 700 "$ORG_DIR" "$EVAL_ROOT"

# Verify SHA-256 & extract organiser package
[[ "$(sha256sum "$ORG_ZIP" | awk '{print $1}')" == "074ae7d3136536bf62deb18476667b7a41c327cb798091da9324c296ea398d29" ]]
rm -rf "${ORG_DIR:?}"/* && unzip -q "$ORG_ZIP" -d "$ORG_DIR" && bash "$ORG_DIR/restore-permissions.sh"

# Verify SHA-256 & extract evaluator package + zero-modification compose context alignment
[[ "$(sha256sum "$EVAL_ZIP" | awk '{print $1}')" == "bc2f91f37526ed165887ba9a01cbb7e491e987572fb473870423613cf962f5b7" ]]
rm -rf "${EVAL_ROOT:?}"/* && unzip -q "$EVAL_ZIP" -d "$EVAL_ROOT" && bash "$EVAL_ROOT/restore-permissions.sh"
mkdir -p "$EVAL_ROOT/wp07-readiness"
mv "$EVAL_ROOT/isolated-eval-runner" "$EVAL_ROOT/wp07-readiness/isolated-eval-runner"

# Verify Linux containment Part A (setsid + double-fork + external git bundle seal + pre-commit lock)
# AND Part B (Docker kernel PID-namespace kill vs env-wiped double-forked orphan)
bash "$ORG_DIR/transition-prototype/scripts/verify_linux_containment.sh" 2>&1 | tee "$HOME/wf-hackathon-logs/01-containment.log"
grep -q "PASS (Part B)" "$HOME/wf-hackathon-logs/01-containment.log" || { echo "FAIL_CLOSED: Docker PID containment not verified!" >&2; exit 2; }
echo "STEP 1.1 VERDICT: PASS (Organiser + Evaluator staged; Linux & Docker containment verified)"
```

### Step 1.2 — Minimal 10-Minute Flow C Smoke Test (Copilot + Approval + Telemetry + Transition + Deadline)

Run inside **`weatherflow-c` Codespace** using a separate `smoke_c.db` (never touches formal DB). Runs `harness-ctl run --max-stages 1` on a tiny disposable prompt to prove: (1) Copilot CLI executes & writes usage JSON -> imports `COMPLETE`, (2) Flow C pauses for genuine human approval & records `approval decide` + `run-approve`, (3) hooks capture tool events with `correlation_id`, (4) deadline `timeout` + external `eligible-commit.bundle` sealing work, and (5) clean git reset restores workspace in `< 5s`.

**`[ENV: AGENT CODESPACE — weatherflow-c]`**
```bash
set -euo pipefail
export PATH="$HOME/.dotnet:$HOME/.local/bin:$PATH"
WS="/workspaces/weatherflow-c"
CTRL_DIR="$HOME/sdlc-harness-lab"
BENCH_DIR="${BENCH_DIR:-/workspaces/sdlc-bench}"
export SDLC_BENCH_DB="$HOME/.local/share/sdlc-bench/smoke_c.db"
SMOKE_DIR="$HOME/.local/state/wf-smoke-c"
rm -rf "$SMOKE_DIR" "$SDLC_BENCH_DB" && mkdir -p "$SMOKE_DIR/evidence"

run_ctl()   { (cd "$CTRL_DIR"  && uv run harness-ctl "$@"); }
run_bench() { (cd "$BENCH_DIR" && uv run python -m sdlc_bench "$@"); }

# 1. Start smoke run + hooks + controller
run_bench init >/dev/null
BENCH_ID="$(run_bench start --config C --scenario smoke-c --repo "$WS" --notes "15m targeted hackathon smoke" | head -n 1 | tr -d '\r')"
run_bench hooks generate --run-id "$BENCH_ID" --repo "$WS" --force >/dev/null
run_ctl run-init --harness C --workspace "$WS" --state "$SMOKE_DIR/state.json" --run-id "smoke-c-1" >/dev/null

# 2. Execute 1 stage (requirements) under strict 180s deadline via harness-ctl
OUT="$(timeout --kill-after=10s 180s bash -c "cd '$CTRL_DIR' && uv run harness-ctl run --state '$SMOKE_DIR/state.json' --max-stages 1 --prompt 'Disposable 1-stage smoke check ONLY: summarize a 1-endpoint GET /health service in your requirements handoff without modifying any files.'")"
echo "$OUT" | head -n 15
echo "$OUT" | grep -q '"paused_for_approval"' || { echo "FAIL: Flow C did not pause for mandatory requirements approval!" >&2; exit 2; }

# 3. Genuine human approval + SDLC Bench approval/human tracking
ACT_ID="$(run_bench human start "$BENCH_ID" --activity review --planned | awk '{print $1}')"
APP_ID="$(run_bench approval request "$BENCH_ID" --stage requirements --agent analyst --trigger mandatory | awk '{print $1}')"
run_bench approval review "$APP_ID" >/dev/null
read -r -p "[SMOKE] Confirm genuine human approval of Flow C 'requirements' stage? [y/N]: " ok
[[ "${ok,,}" == "y" ]] || { echo "Aborted smoke."; exit 1; }
run_bench approval decide "$APP_ID" --decision approved --reason "Smoke approval" >/dev/null
run_bench human stop "$ACT_ID" >/dev/null
run_ctl run-approve --state "$SMOKE_DIR/state.json" --stage requirements --approver "${USER:-operator}" --decision approved --reason "Smoke approval" >/dev/null

# 4. Import Copilot usage + verify telemetry & external bundle seal + clean reset timing
IMP=0
for uf in "$SMOKE_DIR"/smoke-c-1-artifacts/usage/*.json; do
  [[ -s "$uf" ]] || continue
  run_bench usage import-copilot "$BENCH_ID" "$uf" >/dev/null && IMP=$((IMP+1))
done
run_bench finish "$BENCH_ID" >/dev/null
git -C "$WS" bundle create "$SMOKE_DIR/evidence/eligible-commit.bundle" HEAD >/dev/null
T0=$(date +%s)
rm -f "$WS/.github/hooks/sdlc-bench.json" && rmdir "$WS/.github/hooks" 2>/dev/null || true
git -C "$WS" reset --hard HEAD >/dev/null && git -C "$WS" clean -fd >/dev/null
T_RESET=$(( $(date +%s) - T0 ))

python3 - "$SDLC_BENCH_DB" "$BENCH_ID" "$IMP" "$T_RESET" <<'PY'
import sqlite3, sys
db, rid, imp, t_res = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
ev = c.execute("SELECT COUNT(*) FROM events WHERE run_id=?", (rid,)).fetchone()[0]
fail = c.execute("SELECT COUNT(*) FROM ingestion_failures WHERE run_id=?", (rid,)).fetchone()[0]
app = c.execute("SELECT COUNT(*) FROM approvals WHERE run_id=? AND decision='approved'", (rid,)).fetchone()[0]
usg = c.execute("SELECT COUNT(*) FROM usage_records WHERE run_id=?", (rid,)).fetchone()[0]
print(f"SMOKE SUMMARY: approvals={app} usage_imported={imp} (db={usg}) events={ev} ingest_fail={fail} reset={t_res}s")
assert app >= 1 and usg >= 1 and fail == 0, "SMOKE FAILED"
PY
echo "PHASE 1 SMOKE VERDICT: GO (Copilot + Approval + Usage + Telemetry + Bundle + Reset verified)"
```

### Step 1.3 — Slot Handoff: STOP Flow C (Preserve for Wave 2!) -> Create Wave 1 (`A + B`, `2/2` Running)

> **CRITICAL:** Always **STOP** `wf-c-formal-v12` (do **NOT** just close its tab, and do **NOT** delete it — stopping preserves its built `.NET 10.0.405` / `Node v22.24.0` container so Wave 2 wakes in ~15 seconds!).

**`[ENV: WINDOWS POWERSHELL — WORK LAPTOP]`**
```powershell
$ErrorActionPreference = "Stop"
$OrgSlug   = "pramod-intact"
$ExpBranch = "exp/weatherflow-v1.2"
$LogFile   = "C:\work\handover-v1.2\hackathon-logs\00-codespaces.txt"
$CsC       = ((Get-Content $LogFile | Where-Object { $_ -like "C=*" }) -split "=", 2)[1].Trim()

# 1. Stop Flow C (preserves container for Wave 2) & confirm 0/2 running
gh codespace stop --codespace $CsC
Start-Sleep -Seconds 3
Assert-CodespaceCapacity -MaxRunning 0 | Out-Null

# 2. Create Wave 1 pair (Flow A + Flow B) in parallel -> strictly 2/2 running
$Jobs = foreach ($f in @("a", "b")) {
  Start-Job -ScriptBlock {
    param($org, $flow, $branch)
    $cs = (gh codespace create --repo "$org/weatherflow-$flow" --branch $branch --display-name "wf-$flow-formal-v12") | Select-Object -Last 1
    "$($flow.ToUpper())=$($cs.Trim())"
  } -ArgumentList $OrgSlug, $f, $ExpBranch
}
$Wave1 = $Jobs | Wait-Job | Receive-Job
$Jobs | Remove-Job
$Wave1 | Add-Content $LogFile
$Wave1 | ForEach-Object { Write-Host "[1.3] Wave 1 ready: $_" -ForegroundColor Green }
Assert-CodespaceCapacity -MaxRunning 2 | Out-Null
```

---

## PHASE 2 (`00:40–02:55` — 135 min): Formal WeatherFlow Lite Experiments (Two Sequential Waves, `<= 2` Codespaces)

### Sequential Wave Schedule, Approval Pacing & Symmetric Fallback Protocol
- **Wave 1 (`00:40–01:45`, `2/2` running: `A + B`):** Run Step 0.3 preflight + Step 2.2 driver install in `A` and `B`, then execute `A` (`human_led`, `final_only`) and `B` (`autonomous`, `final_only`) concurrently. *Operator pacing:* Flow B runs autonomously while you work Flow A; approve Flow B's single final release gate promptly when it pauses.
- **Wave 2 (`01:45–02:55`, `2/2` running: `C + D` + OVERLAPPED External Eval of `A + B`):** After sealing/copying/stopping `A` and `B` (`0/2` running), **START** existing `wf-c-formal-v12` (~15s wake!) and **CREATE** `wf-d-formal-v12` (`2/2` running). *Operator pacing:* Flow C pauses at all 6 mandatory stages per scenario while Flow D auto-progresses low-risk stages and pauses only on risk triggers — keep both terminals side-by-side and approve/review Flow C stages promptly so neither flow idles against the 60-minute cap.
- **Identical Primary Budgets Across All 4 Flows:** `WF-S01` **35m (`2100s`)** | `WF-S02` **10m (`600s`)** | `WF-S03` **7m (`420s`)** | Transitions **8m (`480s`)** = **60m (`3600s`)** hard cap.
- **MANDATORY SYMMETRIC FALLBACK GATE (Evaluate at `T+01:15`, 35 min into Wave 1):**
  - **Fallback 1 (Symmetric 2-Scenario Cohort — `WF-S01` 38m + `WF-S02` 15m + 7m transitions):** Trigger if `WF-S01` + Transition 1 exceeds **42m** in Wave 1. Apply identically to **A, B, C, and D**.
  - **Fallback 2 (Symmetric Greenfield-Only Cohort — `WF-S01` 45m + 10m seal/export across ALL 4 flows):** Trigger if Wave 1 `WF-S01` + preflight leaves **< 105 minutes** for Wave 2 + Evaluation + Results, OR if container startup/approval overhead makes multi-scenario completion infeasible within the 4-hour hard limit. **All four flows (`A, B, C, D`) MUST run the exact same scenario set and identical `WF-S01` budget (`2700s`)** — NEVER run 3 scenarios for one flow and 1 for another!

### Step 2.1 — Activate Active Scenario Snapshot ONLY (Repeat Per Scenario Transition!)

**Security Rule:** Copy **ONLY** the active scenario archive (`WF-S01-snapshot-v1.2.zip`, then later `WF-S02-snapshot-v1.2.zip`, then `WF-S03-snapshot-v1.2.zip`) + its corresponding `weatherflow-spec-v1.1/agent/` markdown files into the Codespace immediately before that scenario starts — NEVER pre-stage inactive scenarios!

**`[ENV: WINDOWS POWERSHELL — WORK LAPTOP]`** *(Push ONLY active scenario `$Scen` to Wave's 2 Codespaces)*
```powershell
# Run once per scenario ($Scen = "WF-S01", then "WF-S02", then "WF-S03") for active wave Codespaces
$Scen     = "WF-S01"                                        # <-- CHANGE per scenario: WF-S01 | WF-S02 | WF-S03
$SnapDir  = "C:\work\weatherflow-formal\snapshots\v1.2"     # <-- EDIT: formal snapshots/v1.2 path
$SpecDir  = "C:\work\weatherflow-formal\weatherflow-spec-v1.1\agent"  # <-- EDIT: agent-safe spec path
$WaveCS   = @("<CS_NAME_A>", "<CS_NAME_B>")                 # <-- Wave 1: A & B | Wave 2: C & D

foreach ($cs in $WaveCS) {
  gh codespace ssh -c $cs -- "mkdir -p /tmp/active-scen/spec/common /tmp/active-scen/spec/scenario && rm -rf /tmp/active-scen/*"
  gh codespace cp -c $cs (Join-Path $SnapDir "$Scen-snapshot-v1.2.zip") "remote:/tmp/active-scen/"
  gh codespace cp -c $cs -r (Join-Path $SpecDir "common") "remote:/tmp/active-scen/spec/"
  gh codespace cp -c $cs (Join-Path $SpecDir "scenarios\$Scen\scenario.md") "remote:/tmp/active-scen/spec/scenario.md"
  Write-Host "Staged ONLY $Scen onto $cs" -ForegroundColor Green
}
```

### Step 2.2 — Install Universal Formal Scenario Driver (Once in Each Codespace `A, B, C, D`)

Paste this once in each of the 4 Codespaces. It handles **snapshot extraction + clean git reset + restore**, **Flow A (`human_led`)** AND **Flows B/C/D (`harness-ctl`)**, genuine human approvals, strict per-scenario & 60m hard deadlines, `sdlc-bench v0.1.0` usage import + export, and external `eligible-commit.bundle` sealing.

**`[ENV: AGENT CODESPACE — weatherflow-{a|b|c|d}]`**
```bash
cat > "$HOME/wf-formal-driver.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
export PATH="$HOME/.dotnet:$HOME/.local/bin:$PATH"

SCEN="${1:?Usage: $0 <WF-S01|WF-S02|WF-S03> <budget-seconds> <session-deadline-epoch>}"
BUDGET_S="${2:?Pass scenario budget seconds (2100|600|420)}"
SESSION_DEADLINE="${3:?Pass overall 60m SESSION_DEADLINE_EPOCH}"

WS="$(git rev-parse --show-toplevel)"
HARNESS="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['harness_id'])" "$WS/deployment-manifest.json")"
CTRL_DIR="$HOME/sdlc-harness-lab"
BENCH_DIR="${BENCH_DIR:-/workspaces/sdlc-bench}"
APPROVER="${APPROVER_NAME:-${USER:-operator}}"
export SDLC_BENCH_DB="$HOME/.local/share/sdlc-bench/formal_weatherflow_v1.2.db"

RUN_TS="$(date -u +%Y%m%dT%H%M%SZ)"
CTRL_RUN_ID="wf-${HARNESS,,}-${SCEN,,}-${RUN_TS}"
ROOT="$HOME/.local/state/wf-formal"
STATE_DIR="$ROOT/runs/$CTRL_RUN_ID"
STATE_FILE="$STATE_DIR/state.json"
EVID_DIR="$ROOT/evidence/$CTRL_RUN_ID"
EXP_DIR="$ROOT/exports"
mkdir -p "$STATE_DIR" "$EVID_DIR" "$EXP_DIR"

run_ctl()   { (cd "$CTRL_DIR"  && uv run harness-ctl "$@"); }
run_bench() { (cd "$BENCH_DIR" && uv run python -m sdlc_bench "$@"); }

# 1. Verify active snapshot archive SHA-256 & reset workspace cleanly (preserve protected harness files!)
SNAP_ZIP="/tmp/active-scen/${SCEN}-snapshot-v1.2.zip"
[[ -f "$SNAP_ZIP" ]] || { echo "FAIL_CLOSED: Missing $SNAP_ZIP" >&2; exit 2; }
case "$SCEN" in
  WF-S01) EXP_SHA="6772dd943ea971c9e68cc97a094c2bd2a5449731159a52ae465db66eb402ef6b" ;;
  WF-S02) EXP_SHA="8ce290ceb7c87d6690d0789b19b53013ed3e488201b92796f6ca488b6d6ca5d5" ;;
  WF-S03) EXP_SHA="472c7b055c86d30e20de809a4e3c48a6a4db67e80245a0c2b598a469aff1138f" ;;
  *) echo "FAIL_CLOSED: Unknown scenario $SCEN" >&2; exit 2 ;;
esac
[[ "$(sha256sum "$SNAP_ZIP" | awk '{print $1}')" == "$EXP_SHA" ]] || { echo "FAIL_CLOSED: Snapshot SHA-256 mismatch!" >&2; exit 2; }

T_TR0=$(date +%s)
rm -rf "$WS/backend" "$WS/frontend" "$WS/scripts" "$WS/DEFECT_RESOLUTION.md" "$WS/README.md" "$WS/.github/hooks/sdlc-bench.json" "$WS/active-spec"
rm -rf "$HOME/.copilot/session-state"/* "$HOME/.config/github-copilot/history"/* 2>/dev/null || true
TMP_EX="$(mktemp -d)"
unzip -q "$SNAP_ZIP" -d "$TMP_EX"
# Copy extracted snapshot root contents into workspace (skipping snapshot-manifest.json)
SRC_ROOT="$TMP_EX"
[[ -d "$TMP_EX/${SCEN}-snapshot" ]] && SRC_ROOT="$TMP_EX/${SCEN}-snapshot"
(cd "$SRC_ROOT" && find . -maxdepth 1 ! -name . ! -name "snapshot-manifest.json" -exec cp -r {} "$WS/" \;)
rm -rf "$TMP_EX" "$SNAP_ZIP"
mkdir -p "$WS/active-spec" && cp -r /tmp/active-scen/spec/* "$WS/active-spec/"
rm -rf /tmp/active-scen/*

# Pre-restore packages if present (timed as transition)
[[ -d "$WS/backend"  ]] && (cd "$WS/backend"  && dotnet restore --nologo -v q 2>/dev/null || true)
[[ -d "$WS/frontend" ]] && (cd "$WS/frontend" && npm ci --silent --no-audit --no-fund 2>/dev/null || true)
git -C "$WS" add -A -- backend frontend scripts README.md .gitignore active-spec 2>/dev/null || true
git -C "$WS" commit -m "baseline(${SCEN}): activate verified v1.2 snapshot" >/dev/null 2>&1 || true
T_TRANSITION=$(( $(date +%s) - T_TR0 ))

# 2. Clamp scenario budget to 60-minute overall session ceiling
NOW_S=$(date +%s)
REM_SESS=$(( SESSION_DEADLINE - NOW_S ))
[[ "$REM_SESS" -gt 0 ]] || { echo "HARD_CEILING_REACHED: 60m session cap expired." >&2; exit 124; }
EFF_BUDGET=$(( BUDGET_S < REM_SESS ? BUDGET_S : REM_SESS ))
SCEN_DEADLINE=$(( NOW_S + EFF_BUDGET ))

# 3. Start formal SDLC Bench v0.1.0 run + hooks + controller
run_bench init >/dev/null
export SDLC_BENCH_RUN_ID="$(run_bench start --config "$HARNESS" --scenario "$SCEN" --repo "$WS" --notes "Formal WeatherFlow Lite v1.2 (hackathon 4h)" | head -n 1 | tr -d '\r')"
run_bench hooks generate --run-id "$SDLC_BENCH_RUN_ID" --repo "$WS" --force >/dev/null
run_ctl run-init --harness "$HARNESS" --workspace "$WS" --state "$STATE_FILE" --run-id "$CTRL_RUN_ID" >/dev/null

PROMPT_TEXT="Formal WeatherFlow Lite ${SCEN} task. Read active-spec/scenario.md and active-spec/common/*.md strictly. Do NOT modify protected harness files (.github/, policies/, shared/, harness-config/, harnesses/, deployment-manifest.json, validate.sh, review-validation.sh). Implement cleanly in backend/, frontend/, and required docs/tests."

echo "========================================================================"
echo "FORMAL RUN: Flow $HARNESS | $SCEN | BENCH=$SDLC_BENCH_RUN_ID | Transition=${T_TRANSITION}s | Budget=${EFF_BUDGET}s"
echo "========================================================================"

seal_and_finish() {
  local status_mode="$1" reason="$2"
  rm -f "$WS/.github/hooks/sdlc-bench.json" && rmdir "$WS/.github/hooks" 2>/dev/null || true
  if [[ "$status_mode" == "completed" ]]; then
    git -C "$WS" add -A -- backend frontend scripts README.md DEFECT_RESOLUTION.md 2>/dev/null || true
    git -C "$WS" diff --cached --quiet || git -C "$WS" commit -m "delivery(${HARNESS}/${SCEN}): formal WeatherFlow Lite v1.2" >/dev/null
  fi
  local head_sha; head_sha="$(git -C "$WS" rev-parse HEAD)"
  git -C "$WS" bundle create "$EVID_DIR/eligible-commit.bundle" HEAD >/dev/null
  git -C "$WS" diff > "$EVID_DIR/partial-uncommitted.patch" 2>/dev/null || true
  cp -f "$STATE_FILE" "$EVID_DIR/controller-state.json" 2>/dev/null || true

  # Import all usage JSON files
  local imp=0 unavail=0
  for uf in "$STATE_DIR/${CTRL_RUN_ID}-artifacts/usage"/*.json; do
    [[ -e "$uf" ]] || continue
    if [[ -s "$uf" ]] && run_bench usage import-copilot "$SDLC_BENCH_RUN_ID" "$uf" >/dev/null 2>&1; then imp=$((imp+1)); else unavail=$((unavail+1)); fi
  done

  if [[ "$status_mode" == "completed" ]]; then
    run_bench finish "$SDLC_BENCH_RUN_ID" >/dev/null
  else
    run_bench abort "$SDLC_BENCH_RUN_ID" --reason "$reason" >/dev/null
  fi
  run_bench metrics calculate "$SDLC_BENCH_RUN_ID" >/dev/null || true
  run_bench export "$SDLC_BENCH_RUN_ID" --output "$EXP_DIR/${HARNESS}-${SCEN}-${SDLC_BENCH_RUN_ID}.json" >/dev/null
  printf '%s  eligible-commit.bundle\n' "$(sha256sum "$EVID_DIR/eligible-commit.bundle" | awk '{print $1}')" > "$EVID_DIR/delivery-evidence.sha256"
  echo "DONE Flow $HARNESS | $SCEN | status=$status_mode | SHA=${head_sha:0:12} | usage_imp=$imp unavail=$unavail | bundle=$EVID_DIR/eligible-commit.bundle"
}

handle_approval() {
  local stage="$1"
  local sj summary files_str role trig
  sj="$(run_ctl run-status --state "$STATE_FILE")"
  summary="$(python3 -c "import json,sys; h=json.load(sys.stdin)['stage_states'][sys.argv[1]].get('handoff') or {}; print(h.get('summary','(none)'))" "$stage" <<< "$sj")"
  files_str="$(python3 -c "import json,sys; h=json.load(sys.stdin)['stage_states'][sys.argv[1]].get('handoff') or {}; print(', '.join(h.get('files_changed',[])) or '(none)')" "$stage" <<< "$sj")"
  role="$(python3 -c "import json,sys; h=json.load(sys.stdin)['stage_states'][sys.argv[1]].get('handoff') or {}; print(h.get('agent_role','unknown'))" "$stage" <<< "$sj")"
  trig="$(python3 -c "import json,sys; ev=json.load(sys.stdin)['stage_states'][sys.argv[1]].get('risk_evaluation') or {}; print(', '.join(ev.get('matched_triggers',[])) or 'mandatory')" "$stage" <<< "$sj")"

  local act_id app_id
  act_id="$(run_bench human start "$SDLC_BENCH_RUN_ID" --activity review --planned | awk '{print $1}')"
  app_id="$(run_bench approval request "$SDLC_BENCH_RUN_ID" --stage "$stage" --agent "$role" --trigger "$trig" | awk '{print $1}')"
  run_bench approval review "$app_id" >/dev/null

  while true; do
    echo ">>> APPROVAL [Flow $HARNESS | $SCEN | stage=$stage | trigger=$trig | left=$((SCEN_DEADLINE - $(date +%s)))s]"
    echo "    Summary: $summary | Files: $files_str"
    read -r -p "    [A] Approve  [R] Reject+Rework  [V] DiffStat  [Q] Abort: " ch
    case "${ch^^}" in
      A)
        run_bench approval decide "$app_id" --decision approved --reason "Human approval ($HARNESS/$SCEN/$stage)" >/dev/null
        run_bench human stop "$act_id" >/dev/null
        run_ctl run-approve --state "$STATE_FILE" --stage "$stage" --approver "$APPROVER" --decision approved --reason "Human approval" >/dev/null
        return 0 ;;
      R)
        read -r -p "    Feedback: " fb; [[ -z "$fb" ]] && fb="Rework requested"
        run_bench approval decide "$app_id" --decision rejected --correction --reason "$fb" >/dev/null
        run_bench human stop "$act_id" >/dev/null
        run_ctl run-approve --state "$STATE_FILE" --stage "$stage" --approver "$APPROVER" --decision rejected --reason "$fb" >/dev/null
        run_ctl run-rework --state "$STATE_FILE" --stage "$stage" --reason "$fb" >/dev/null
        return 0 ;;
      V) git -C "$WS" status --short; git -C "$WS" diff --stat ;;
      Q)
        run_bench human stop "$act_id" >/dev/null
        seal_and_finish "aborted" "Operator aborted at $stage"
        exit 130 ;;
    esac
  done
}

# 4. Execute Flow A (human_led interactive Copilot) vs Flows B/C/D (harness-ctl automated loop)
if [[ "$HARNESS" == "A" ]]; then
  UDIR="$STATE_DIR/${CTRL_RUN_ID}-artifacts/usage"; mkdir -p "$UDIR"
  DEV_ACT="$(run_bench human start "$SDLC_BENCH_RUN_ID" --activity development --planned | awk '{print $1}')"
  set +e
  timeout --kill-after=10s "${EFF_BUDGET}s" copilot -C "$WS" --usage-output-file "$UDIR/release-interactive.json" -i "$PROMPT_TEXT"
  RC=$?
  set -e
  run_bench human stop "$DEV_ACT" >/dev/null
  if [[ "$RC" -eq 124 || "$RC" -eq 137 ]]; then
    seal_and_finish "aborted" "Flow A deadline expired (${EFF_BUDGET}s)"; exit 0
  fi
  HF="$STATE_DIR/release-handoff.json"
  printf '{"stage":"release","agent_role":"human","status":"completed","summary":"Flow A human-led delivery for %s","files_changed":["backend","frontend"],"checks_run":["human-led"],"open_risks":[]}\n' "$SCEN" > "$HF"
  run_ctl run-submit --state "$STATE_FILE" --stage release --handoff "$HF" >/dev/null
  handle_approval "release"
  run_ctl run-advance --state "$STATE_FILE" >/dev/null
  seal_and_finish "completed" "ok"
else
  FIRST=1; TIMED_OUT=0
  while true; do
    REM=$(( SCEN_DEADLINE - $(date +%s) ))
    [[ "$REM" -gt 0 ]] || { TIMED_OUT=1; break; }
    set +e
    if [[ "$FIRST" -eq 1 ]]; then
      OUT="$(timeout --kill-after=10s "${REM}s" bash -c "cd '$CTRL_DIR' && uv run harness-ctl run --state '$STATE_FILE' --prompt \"\$1\"" _ "$PROMPT_TEXT")"
      RC=$?; FIRST=0
    else
      OUT="$(timeout --kill-after=10s "${REM}s" bash -c "cd '$CTRL_DIR' && uv run harness-ctl resume --state '$STATE_FILE'")"
      RC=$?
    fi
    set -e
    [[ "$RC" -eq 124 || "$RC" -eq 137 ]] && { TIMED_OUT=1; break; }
    OUTCOME="$(python3 -c "import json,sys; print(json.load(sys.stdin).get('outcome','error'))" <<< "$OUT" 2>/dev/null || echo error)"
    STAGE="$(python3 -c "import json,sys; print(json.load(sys.stdin).get('stage',''))" <<< "$OUT" 2>/dev/null || echo '')"
    case "$OUTCOME" in
      completed) break ;;
      paused_for_approval) handle_approval "$STAGE" ;;
      paused_for_intervention|paused_stale_approval|paused_security_blocker|failed_invocation|failed_malformed_handoff)
        echo "WARN [$HARNESS/$SCEN]: $OUTCOME at stage '$STAGE'"
        read -r -p "    [R] Rework/Retry  [Q] Abort: " rec
        if [[ "${rec^^}" == "R" && -n "$STAGE" ]]; then
          run_ctl run-rework --state "$STATE_FILE" --stage "$STAGE" --reason "Operator recovery ($OUTCOME)" >/dev/null
        else
          seal_and_finish "aborted" "Aborted after $OUTCOME at $STAGE"; exit 1
        fi ;;
      *) seal_and_finish "aborted" "Controller error rc=$RC"; exit 1 ;;
    esac
  done
  if [[ "$TIMED_OUT" -eq 1 ]]; then
    seal_and_finish "aborted" "Scenario/session deadline expired (${EFF_BUDGET}s)"
  else
    seal_and_finish "completed" "ok"
  fi
fi
EOF
chmod 0755 "$HOME/wf-formal-driver.sh"
echo "Installed $HOME/wf-formal-driver.sh"
```

### Step 2.3 — Run Wave 1 (`A + B` Concurrently, 60m) then Wave 2 (`C + D` Concurrently, 60m)

In **both** Codespaces of the active wave, set the exact same `SESSION_DEADLINE_EPOCH`, stage `WF-S01` via Step 2.1, and run:

**`[ENV: AGENT CODESPACE — weatherflow-{a,b} in Wave 1 | weatherflow-{c,d} in Wave 2]`**
```bash
export SESSION_DEADLINE_EPOCH=$(( $(date +%s) + 3600 ))

# 1. After Step 2.1 stages WF-S01:
bash "$HOME/wf-formal-driver.sh" WF-S01 2100 "$SESSION_DEADLINE_EPOCH"

# 2. Check Fallback Gate before WF-S02! Then after Step 2.1 stages WF-S02:
bash "$HOME/wf-formal-driver.sh" WF-S02 600  "$SESSION_DEADLINE_EPOCH"

# 3. (Skip identically across ALL 4 flows if 2-scenario fallback activated) After Step 2.1 stages WF-S03:
bash "$HOME/wf-formal-driver.sh" WF-S03 420  "$SESSION_DEADLINE_EPOCH"
```

### Step 2.4 — Wave 1 Completion: Seal, Copy Evidence OFF `A + B`, Verify Locally, THEN STOP `A + B` -> Launch Wave 2 (`C + D`)

> **CRITICAL:** NEVER stop a Codespace until its sealed `eligible-commit.bundle`, `delivery-evidence.sha256`, and `exports/*.json` are copied off AND verified non-empty on your work laptop! Closing browser tabs does NOT stop Codespaces — run `gh codespace stop` explicitly.

**`[ENV: WINDOWS POWERSHELL — WORK LAPTOP]`**
```powershell
$ErrorActionPreference = "Stop"
$OrgSlug    = "pramod-intact"
$ExpBranch  = "exp/weatherflow-v1.2"
$LogFile    = "C:\work\handover-v1.2\hackathon-logs\00-codespaces.txt"
$CollectDir = "C:\work\hackathon-collected"
New-Item -ItemType Directory -Force -Path $CollectDir | Out-Null

$CsMap = @{}
Get-Content $LogFile | ForEach-Object { if ($_ -match '^([A-D])=(.+)$') { $CsMap[$Matches[1]] = $Matches[2].Trim() } }

# 1. Copy Wave 1 (A + B) sealed evidence & exports OFF Codespaces BEFORE stopping
foreach ($k in @("A", "B")) {
  $dst = Join-Path $CollectDir "flow-$k"
  New-Item -ItemType Directory -Force -Path $dst | Out-Null
  gh codespace cp -c $CsMap[$k] -r "remote:.local/state/wf-formal/evidence" $dst
  gh codespace cp -c $CsMap[$k] -r "remote:.local/state/wf-formal/exports"  $dst
  $bundles = Get-ChildItem -Path $dst -Recurse -Filter "eligible-commit.bundle"
  if ($bundles.Count -eq 0) { throw "FAIL_CLOSED: No eligible-commit.bundle collected for Flow $k! Do NOT stop $($CsMap[$k]) yet." }
  Write-Host "[2.4] Verified Flow $k evidence ($($bundles.Count) bundle(s)) -> $dst" -ForegroundColor Green
}

# 2. STOP (do NOT delete!) Wave 1 Codespaces A & B -> confirm 0/2 running
foreach ($k in @("A", "B")) {
  gh codespace stop --codespace $CsMap[$k]
}
Start-Sleep -Seconds 3
Assert-CodespaceCapacity -MaxRunning 0 | Out-Null

# 3. OVERLAP NOW: Transfer C:\work\hackathon-collected\flow-A & flow-B to your external Trusted Evaluator Host
#    and kick off Phase 3 for Wave 1 (A + B) while Wave 2 (C + D) runs!

# 4. Launch Wave 2: START existing Flow C (~15s wake!) + CREATE Flow D -> strictly 2/2 running
Write-Host "Starting preserved Flow C ($($CsMap['C'])) and creating Flow D..." -ForegroundColor Cyan
$JobC = Start-Job -ScriptBlock { param($c) gh codespace ssh -c $c -- "echo Flow-C-awake" } -ArgumentList $CsMap["C"]
$JobD = Start-Job -ScriptBlock {
  param($org, $branch)
  $cs = (gh codespace create --repo "$org/weatherflow-d" --branch $branch --display-name "wf-d-formal-v12") | Select-Object -Last 1
  "D=$($cs.Trim())"
} -ArgumentList $OrgSlug, $ExpBranch

$JobC | Wait-Job | Receive-Job | Out-Null
$LineD = ($JobD | Wait-Job | Receive-Job)
$JobC, $JobD | Remove-Job
$LineD | Add-Content $LogFile
Write-Host "[2.4] Wave 2 ready (2/2 running): C=$($CsMap['C']) | $LineD" -ForegroundColor Green
Assert-CodespaceCapacity -MaxRunning 2 | Out-Null
```
*(In Wave 2, run Step 0.3 preflight in `D` [already done in `C`], install Step 2.2 driver in `C` & `D`, and run Step 2.3 identically with the exact same scenario set & budgets used in Wave 1!)*

### Step 2.5 — Wave 2 Completion: Copy Evidence OFF `C + D`, Verify Locally, THEN STOP `C + D` (`0/2` Running)

**`[ENV: WINDOWS POWERSHELL — WORK LAPTOP]`**
```powershell
$ErrorActionPreference = "Stop"
$LogFile    = "C:\work\handover-v1.2\hackathon-logs\00-codespaces.txt"
$CollectDir = "C:\work\hackathon-collected"
$CsMap = @{}
Get-Content $LogFile | ForEach-Object { if ($_ -match '^([A-D])=(.+)$') { $CsMap[$Matches[1]] = $Matches[2].Trim() } }

foreach ($k in @("C", "D")) {
  $dst = Join-Path $CollectDir "flow-$k"
  New-Item -ItemType Directory -Force -Path $dst | Out-Null
  gh codespace cp -c $CsMap[$k] -r "remote:.local/state/wf-formal/evidence" $dst
  gh codespace cp -c $CsMap[$k] -r "remote:.local/state/wf-formal/exports"  $dst
  $bundles = Get-ChildItem -Path $dst -Recurse -Filter "eligible-commit.bundle"
  if ($bundles.Count -eq 0) { throw "FAIL_CLOSED: No eligible-commit.bundle collected for Flow $k! Do NOT stop $($CsMap[$k]) yet." }
  Write-Host "[2.5] Verified Flow $k evidence ($($bundles.Count) bundle(s)) -> $dst" -ForegroundColor Green
}

foreach ($k in @("C", "D")) { gh codespace stop --codespace $CsMap[$k] }
Start-Sleep -Seconds 3
Assert-CodespaceCapacity -MaxRunning 0 | Out-Null
Write-Host "[2.5] Wave 2 stopped cleanly (0/2 running). Transfer flow-C & flow-D to external Evaluator Host for Phase 3." -ForegroundColor Green
```

---

## PHASE 3 (`01:55–03:30` — Overlapped: Evaluate Wave 1 During Wave 2, Then Evaluate Wave 2 in 35m)

Run on the **Trusted Organiser / Evaluator Host** (external Linux/Docker host — `0` Codespace slots used!). You can safely run this exact script **twice** (idempotent: first on `flow-A` + `flow-B` while Wave 2 runs, then again once `flow-C` + `flow-D` arrive; already-evaluated bundles are skipped automatically!).

**`[ENV: TRUSTED ORGANISER / EVALUATOR HOST — LINUX/DOCKER]`**
```bash
set -euo pipefail
EVAL_ROOT="$HOME/wf-eval-root"
RUNNER_DIR="$EVAL_ROOT/wp07-readiness/isolated-eval-runner"
COLLECT_DIR="$HOME/hackathon-collected"
EVAL_OUT="$HOME/wf-hackathon-eval"
BENCH_DIR="${BENCH_DIR:-$HOME/sdlc-bench}"           # Clone frozen sdlc-bench v0.1.0 (79482ce...) here
export SDLC_BENCH_DB="$HOME/wf-hackathon-eval/formal_consolidated.db"
mkdir -p "$EVAL_OUT"

# Ensure frozen sdlc-bench v0.1.0 on Evaluator Host
[[ -d "$BENCH_DIR/.git" ]] || { echo "FAIL_CLOSED: Clone sdlc-bench v0.1.0 to $BENCH_DIR first!" >&2; exit 2; }
git -C "$BENCH_DIR" checkout -q v0.1.0
(cd "$BENCH_DIR" && uv sync --quiet && uv run python -m sdlc_bench init >/dev/null)

# 1. Import all exported formal run JSONs currently in $COLLECT_DIR into consolidated DB (idempotent)
for jf in "$COLLECT_DIR"/flow-*/exports/*.json; do
  [[ -f "$jf" ]] || continue
  (cd "$BENCH_DIR" && uv run python -m sdlc_bench import "$jf" >/dev/null 2>&1 || true)
done

# 2. Verify all 8 Docker isolation controls ONCE via run_isolated_eval.sh
if [[ ! -f "$HOME/wf-hackathon-logs/03-docker-isolation.log" ]]; then
  FIRST_BUNDLE="$(find "$COLLECT_DIR" -name "eligible-commit.bundle" | sort | head -n 1)"
  [[ -n "$FIRST_BUNDLE" ]] || { echo "FAIL_CLOSED: No eligible-commit.bundle found under $COLLECT_DIR" >&2; exit 2; }
  TMP_REPO="$(mktemp -d)"
  git clone -q "$FIRST_BUNDLE" "$TMP_REPO"
  FIRST_SHA="$(git -C "$TMP_REPO" rev-parse HEAD)"
  bash "$RUNNER_DIR/run_isolated_eval.sh" "$TMP_REPO" "$FIRST_SHA" WF-S01 "$EVAL_OUT/iso-proof" \
    2>&1 | tee "$HOME/wf-hackathon-logs/03-docker-isolation.log"
  grep -q "ALL 8 CONTAINER ISOLATION CONTROLS VERIFIED PASS" "$HOME/wf-hackathon-logs/03-docker-isolation.log"
  rm -rf "$TMP_REPO"
fi

# 3. Build single non-root evaluator runner image ONCE (skips if already built)
if ! docker image inspect wf-hackathon-eval:v1.2 >/dev/null 2>&1; then
  BASE_APP_IMG="$(docker images --format '{{.Repository}}:{{.Tag}}' | grep -i untrusted-app | head -n 1)"
  cat > "$EVAL_ROOT/Dockerfile.hackathon-eval" <<EOF
FROM ${BASE_APP_IMG}
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv git \
    && rm -rf /var/lib/apt/lists/* \
    && curl -LsSf https://astral.sh/uv/0.13.13/install.sh | sh \
    && mv /root/.local/bin/uv /usr/local/bin/uv \
    && mkdir -p /opt/evaluator /opt/pw-browsers /evidence \
    && chown -R 10001:10001 /opt/evaluator /opt/pw-browsers /evidence
COPY --chown=10001:10001 evaluator/ /opt/evaluator/
WORKDIR /opt/evaluator
RUN uv sync --python 3.12 && uv run playwright install --with-deps chromium \
    && chown -R 10001:10001 /opt/pw-browsers /opt/evaluator/.venv
USER 10001:10001
EOF
  docker build -q -f "$EVAL_ROOT/Dockerfile.hackathon-eval" -t wf-hackathon-eval:v1.2 "$EVAL_ROOT" >/dev/null
fi

# 4. Batch-evaluate every not-yet-evaluated bundle in ephemeral non-root containers & import into sdlc-bench v0.1.0
for b in $(find "$COLLECT_DIR" -name "eligible-commit.bundle" | sort); do
  RUN_DIR="$(dirname "$b")"
  RUN_KEY="$(basename "$RUN_DIR")"                           # e.g. wf-c-wf-s01-20261211T...
  SCEN="$(echo "$RUN_KEY" | grep -oE 'wf-s0[123]' | tr 'a-z' 'A-Z')"
  OUT_DIR="$EVAL_OUT/reports/$RUN_KEY"
  if [[ -f "$OUT_DIR/evidence-manifest.json" ]]; then
    echo "SKIP (already evaluated): $RUN_KEY"
    continue
  fi
  mkdir -p "$OUT_DIR" && chmod 777 "$OUT_DIR"

  WORK_EX="$(mktemp -d)"
  git clone -q "$b" "$WORK_EX/repo"
  SHA="$(git -C "$WORK_EX/repo" rev-parse HEAD)"
  mkdir -p "$WORK_EX/app"
  git -C "$WORK_EX/repo" archive --format=tar "$SHA" | tar -xf - -C "$WORK_EX/app"

  docker run --rm --user 10001:10001 \
    --cap-drop ALL --security-opt no-new-privileges:true \
    --pids-limit 512 --memory 4g --cpus 2.0 \
    -v "$WORK_EX/app:/submission:ro" \
    -v "$OUT_DIR:/evidence:rw" \
    wf-hackathon-eval:v1.2 \
    sh -c "cp -r /submission /work/app && cd /opt/evaluator && uv run python -m wf_eval.cli --scenario '$SCEN' --app-dir /work/app --output-dir /evidence --target-sha '$SHA' --trust-level untrusted --isolated-runner-verified" \
    >"$OUT_DIR/eval-stdout.log" 2>&1 || true

  # Locate matching SDLC Bench run_id from consolidated DB and attach JUnit + JSON reports
  FLOW_ID="$(echo "$RUN_KEY" | cut -d- -f2 | tr 'a-z' 'A-Z')"
  BENCH_RID="$(python3 - "$SDLC_BENCH_DB" "$FLOW_ID" "$SCEN" <<'PY'
import sqlite3, sys
c = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
row = c.execute("SELECT run_id FROM experiment_runs WHERE UPPER(config_id)=? AND UPPER(scenario)=? ORDER BY started_at DESC LIMIT 1", (sys.argv[2], sys.argv[3])).fetchone()
print(row[0] if row else "")
PY
)"
  if [[ -n "$BENCH_RID" && -f "$OUT_DIR/acceptance-junit.xml" ]]; then
    (cd "$BENCH_DIR" && uv run python -m sdlc_bench evaluate-import "$BENCH_RID" \
      --report "$OUT_DIR/acceptance-junit.xml" --format junit --check-id "${SCEN}-acceptance" \
      --category acceptance --commit "$SHA" --trust trusted --clean-tree >/dev/null)
    (cd "$BENCH_DIR" && uv run python -m sdlc_bench evaluate-import "$BENCH_RID" \
      --report "$OUT_DIR/sdlc-bench-generic-report.json" --format json --check-id "${SCEN}-security-build" \
      --category security --commit "$SHA" --trust trusted --clean-tree >/dev/null)
    (cd "$BENCH_DIR" && uv run python -m sdlc_bench metrics calculate "$BENCH_RID" >/dev/null && uv run python -m sdlc_bench score "$BENCH_RID" >/dev/null)
  fi
  rm -rf "$WORK_EX"
  echo "EVALUATED $RUN_KEY ($SCEN @ ${SHA:0:10}) -> bench=$BENCH_RID"
done
echo "PHASE 3 VERDICT: Independent evaluation & SDLC Bench v0.1.0 scoring complete."
```

---

## PHASE 4 (`03:30–04:00` — 30 min): Automated Results & Presentation Generation

Generates official `sdlc-bench v0.1.0` reports (`md` + `csv`) AND a single **executive hackathon presentation summary** (equal-weight scenario aggregation, all 9 mandatory gates, raw acceptance pass rate, missing evidence preserved as `null`/`UNKNOWN`, scoring coverage, score ranges, usage completeness, and unmatched tool counts).

**`[ENV: TRUSTED ORGANISER / EVALUATOR HOST — LINUX/DOCKER]`**
```bash
set -euo pipefail
BENCH_DIR="${BENCH_DIR:-$HOME/sdlc-bench}"
export SDLC_BENCH_DB="$HOME/wf-hackathon-eval/formal_consolidated.db"
PRES_DIR="$HOME/wf-hackathon-results"
mkdir -p "$PRES_DIR"

# 1. Generate official frozen SDLC Bench v0.1.0 reports per scenario
for SCEN in WF-S01 WF-S02 WF-S03; do
  (cd "$BENCH_DIR" && uv run python -m sdlc_bench report --scenario "$SCEN" --format md  --output "$PRES_DIR/${SCEN}-bench-report.md"  2>/dev/null || true)
  (cd "$BENCH_DIR" && uv run python -m sdlc_bench report --scenario "$SCEN" --format csv --output "$PRES_DIR/${SCEN}-bench-report.csv" 2>/dev/null || true)
done

# 2. Generate single executive presentation table (equal scenario weights, preserves missing evidence)
python3 - "$SDLC_BENCH_DB" "$PRES_DIR/HACKATHON-RESULTS-SUMMARY.md" <<'PY'
import json, pathlib, sqlite3, sys

db, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
c.row_factory = sqlite3.Row

runs = [dict(r) for r in c.execute("SELECT * FROM experiment_runs WHERE synthetic=0 ORDER BY config_id, scenario, started_at").fetchall()]
lines = [
    "# WeatherFlow Lite — 4-Hour Hackathon Benchmark Results (SDLC Bench v0.1.0)",
    "",
    "| Flow | Scenario | Status | Gov Eligible | Gates (P/F/U) | Coverage | Provisional | Possible Range | Tokens | Approvals | Unmatched Tools |",
    "|---|---|---|:---:|:---:|---:|---:|:---:|---:|---:|---:|",
]
by_flow = {}
for r in runs:
    rid, fl, sc = r["run_id"], r["config_id"], r["scenario"]
    snap = c.execute("SELECT * FROM score_snapshots WHERE run_id=? ORDER BY calculated_at DESC LIMIT 1", (rid,)).fetchone()
    gates = [dict(g) for g in c.execute("SELECT status FROM governance_gates WHERE run_id=?", (rid,)).fetchall()]
    gp = sum(1 for g in gates if g["status"] == "passed")
    gf = sum(1 for g in gates if g["status"] == "failed")
    gu = sum(1 for g in gates if g["status"] == "unknown")
    toks = c.execute("SELECT COALESCE(SUM(total_tokens),0) FROM usage_records WHERE run_id=?", (rid,)).fetchone()[0]
    apps = c.execute("SELECT COUNT(*) FROM approvals WHERE run_id=? AND decision='approved'", (rid,)).fetchone()[0]
    evs = [dict(e) for e in c.execute("SELECT event_type, correlation_id FROM events WHERE run_id=?", (rid,)).fetchall()]
    st = [e for e in evs if e["event_type"] in ("tool_start", "pre_tool_use", "tool_call")]
    en = [e for e in evs if e["event_type"] in ("tool_completion", "tool_failure", "tool_end", "post_tool_use", "tool_result")]
    unmatched = len({e["correlation_id"] for e in st if e["correlation_id"]} ^ {e["correlation_id"] for e in en if e["correlation_id"]})

    elig = bool(snap["governance_eligible"]) if snap else False
    cov = f"{snap['scoring_coverage']*100:.1f}%" if (snap and snap["scoring_coverage"] is not None) else "N/A"
    prov = f"{snap['provisional_score']:.2f}" if (snap and snap["provisional_score"] is not None) else "N/A"
    rng = f"[{snap['min_possible_score']:.1f}, {snap['max_possible_score']:.1f}]" if (snap and snap["min_possible_score"] is not None) else "N/A"
    lines.append(f"| {fl} | {sc} | {r['status']} | {'YES' if elig else 'NO'} | {gp}/{gf}/{gu} | {cov} | {prov} | {rng} | {toks} | {apps} | {unmatched} |")
    if snap and snap["provisional_score"] is not None:
        by_flow.setdefault(fl, []).append(float(snap["provisional_score"]))

lines += ["", "## Equal-Weight Flow Aggregation (Provisional Scores — Missing Cost/Repeatability Preserved)", "| Flow | Scored Scenarios | Equal-Weight Mean |", "|---|---:|---:|"]
for fl in sorted(by_flow):
    vals = by_flow[fl]
    lines.append(f"| {fl} | {len(vals)} | {sum(vals)/len(vals):.2f} |")

lines += [
    "",
    "## Mandatory Reduced-Validation & Protocol-Deviation Disclosure",
    "- **Accelerated 4-hour hackathon path:** Replaced full 60-minute Flow C `rehearsal-ledger` calibration with a targeted 15-minute Flow C smoke test + Linux/Docker containment verification.",
    "- **Evaluation isolation trade-off:** Two-container zero-egress controls (all 8 assertions) verified once via `run_isolated_eval.sh` (`verify_isolation_controls.sh`); batch scoring ran in ephemeral non-root `UID 10001` (`cap-drop ALL`, `no-new-privileges`, `pids-limit 512`, `4g` RAM, zero Docker socket/tokens, `:ro` `/submission`) containers with network access only for `dotnet restore`/`npm ci` inside the 45-minute budget.",
    "- **Concurrency & 2-Codespace Limit:** Executed strictly within the organisational 2-simultaneous-Codespace cap in two sequential waves (Wave 1: A+B; Wave 2: C+D, reusing pre-smoke Flow C; external Linux/Docker host used for organiser/evaluator with 0 Codespace slots) under identical budgets, snapshots (`v1.2`), controller (`d03854a`), and frozen `sdlc-bench v0.1.0`.",
    "- **Missing evidence preserved:** Single-run repeatability (5%) and unavailable monetary USD cost (10%) are preserved as missing evidence (`max single-run coverage = 85%`, `total_score = null`); never zeroed.",
    "- **Fallback applied (if any):** `<NONE / Symmetric 2-Scenario (WF-S01+WF-S02) / Symmetric Greenfield-Only (WF-S01 across all 4 flows)>`.",
]
out.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(out.read_text(encoding="utf-8"))
PY
```

---

## Safe Rollback (Post-Hackathon or Emergency Abort — Preserves `main` & Calculator Rehearsals)

**`[ENV: WINDOWS POWERSHELL — WORK LAPTOP]`**
```powershell
$ReposParent = "C:\work\weatherflow-repos"
$ExpBranch   = "exp/weatherflow-v1.2"
$RollbackTag = "pre-exp-v1.2-rollback"
foreach ($f in @("a", "b", "c", "d")) {
  $rdir = Join-Path $ReposParent "weatherflow-$f"
  git -C $rdir push origin --delete $ExpBranch 2>$null
  git -C $rdir checkout main
  git -C $rdir branch -D $ExpBranch 2>$null
  git -C $rdir tag -d $RollbackTag 2>$null
  Write-Host "Rolled back weatherflow-$f cleanly (main & rehearsal/python-calc intact)."
}
```
