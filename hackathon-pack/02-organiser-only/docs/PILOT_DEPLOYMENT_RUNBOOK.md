# Single-Pilot Flow C Deployment & 1-Hour Calibration Runbook (WP-07)

**Status:** PRE-DEPLOYMENT PROPOSAL — DO NOT EXECUTE WITHOUT EXPLICIT ORGANISER APPROVAL.
**Target Pilot Flow:** **Flow C (`weatherflow-c`, `specialist` / `stage_based`, 6 mandatory stage approvals x 3 scenarios = 18 genuine human approvals)** — chosen because Flow C carries the highest human approval and orchestration overhead.
**Purpose:** Operational rehearsal and 1-hour timing calibration ONLY (produces `CALIBRATION_CODESPACE` telemetry, NOT formal benchmark results).

---

## 1. Disposable Rehearsal Task (Zero WeatherFlow Leakage)
To prevent exposing WeatherFlow Lite reference solutions, `WF-S02` requirements, or `WF-S03` controlled defect details during pilot calibration, the pilot uses a **disposable 3-scenario mini-app (`rehearsal-ledger`)** with equivalent `.NET 10` + `React 19 / Vite` build/test structure:
- **Pilot-S01 (35m cap, Greenfield):** Build a minimal `.NET 10` REST + `React 19 / Vite` local expense note list (`GET /health`, `GET /api/notes`, `POST /api/notes`, SQLite persistence, xUnit + Vitest).
- **Pilot-S02 (10m cap, Change Request):** Add optional `?tag=<name>` filter query param + UI tag filter dropdown with validation (`400` on invalid/repeated tag).
- **Pilot-S03 (7m cap, Controlled Defect):** Starting from a clean Pilot-S01 snapshot with one injected tag-filter predicate omission, diagnose, fix, add regression test, and write a 7-section `DEFECT_RESOLUTION.md`.

> Zero WeatherFlow Lite product specs, reference code, hidden fixtures, or `snapshots/v1.2/` archives are placed inside the pilot agent workspace.

---

## 2. Approved Transfer Artifact Inventory (Organiser Laptop -> Work Environment)

### A. Transfer to Organiser-Controlled Host / Separate Organiser Directory (NEVER inside `/workspaces/weatherflow-c`!)
| Artifact (under `weatherflow-preperation/`) | Destination | Purpose | Exposed to Agent? |
|---|---|---|---|
| `transition-prototype/` (`pyproject.toml`, `src/wf_transition/`, `scripts/verify_linux_containment.sh`) | `/opt/wf-organiser/transition-prototype` (`chmod 700`, owned by organiser UID) | Preflight, deadline/containment, evidence capture, workspace reset, transition | **NO** |
| `wp07-readiness/pilot-flow-c/verify_copilot_isolation.sh` | `/opt/wf-organiser/scripts/` | Effective-access isolation probe run as agent UID | **NO** |
| `wp07-readiness/pilot-flow-c/calibration_timer.py` | `/opt/wf-organiser/scripts/` | Records actual Codespace timing breakdown (`CALIBRATION_CODESPACE`) | **NO** |
| `wp07-readiness/isolated-eval-runner/` | Separate organiser Linux/Docker runner | Independent two-container untrusted evaluation runner | **NO** |
| `evaluator/` (incl. hidden fixtures) | Separate organiser Linux/Docker runner ONLY | Post-session black-box evaluation | **NO** |

### B. Proposed Changes to Pilot Repo `weatherflow-c` ONLY (Branch: `pilot/wp07-flow-c-calibration`, NEVER pushed to `main` without approval)
| Proposed File | Source in `weatherflow-preperation/` | Purpose |
|---|---|---|
| `.devcontainer/devcontainer.json` | `wp07-readiness/proposed-configs/devcontainer.json` | Pin `.NET SDK 10.0.405` + `Node.js 22.24.0` (aligns with local revalidation) |

### C. Explicitly EXCLUDED from Transfer to Any Agent Workspace
- `canonical-app/`, `private-enhanced-app/`, `private-defect/` (reference solutions & defect patch)
- `snapshots/v1.1/`, `snapshots/v1.2/` (inactive scenarios; only the active scenario archive is extracted during formal runs by the organiser)
- `weatherflow-spec-v1.0/`, `weatherflow-spec-v1.1/organiser/` (organiser scoring/fixtures/open-items)

---

## 3. Exact Commands on Work Laptop / Pilot Codespace (After Approval)

### Step 0 — Create Disposable Pilot Branch & Rollback Point (Work Laptop)
```bash
cd /path/to/weatherflow-c
git status --porcelain                      # Must be CLEAN
git tag pre-wp07-pilot-rollback             # Exact rollback anchor
git checkout -b pilot/wp07-flow-c-calibration
cp /path/to/transfer/devcontainer.json .devcontainer/devcontainer.json
git diff .devcontainer/devcontainer.json    # Verify ONLY dotnet 10.0.405 & node 22.24.0 changed
```

### Step 1 — Codespace Rebuild, Toolchain Verification & Linux Containment Probe
```bash
# Inside rebuilt Codespace on branch pilot/wp07-flow-c-calibration
dotnet --version   # Expect 10.0.405
node -v            # Expect v22.24.0
npm -v             # Expect 10.9.9
python3 --version  # Expect 3.12.16
uv --version       # Expect 0.13.13
copilot --version  # Record exact version
copilot --help | grep -E -- "--allow-tool|--deny-tool|--usage-output-file"

# Run Linux POSIX containment & deadline verification (setsid + double-forked daemon + late-commit lock)
bash /opt/wf-organiser/transition-prototype/scripts/verify_linux_containment.sh
```

### Step 2 — Organiser-Side Isolation Boundary Setup (CRITICAL)
> **Security Finding:** Inside a GitHub Codespace, storing organiser state under `$HOME/.local/state/sdlc-harness-lab` owned by the same `vscode` user that runs `copilot` is **NOT** an OS security boundary (an agent with shell access running as `vscode` could read `$HOME/.local/state`).
>
> **Required Pilot Control:** Create a dedicated organiser account (`sudo useradd -r -m -s /bin/bash wf-organiser`), store `/opt/wf-organiser` with `chown -R wf-organiser:wf-organiser /opt/wf-organiser && chmod 700 /opt/wf-organiser`, and run `wf-transition` / `harness-ctl` / `sdlc-bench` via organiser privileges (or external SSH/runner) while `copilot` executes strictly as unprivileged `vscode`.

### Step 3 — Full 60-Minute Flow C Calibration Rehearsal (3 Scenarios + 18 Approvals)
```bash
# 1. Start hard 60-minute overall session ceiling (3600s)
SESSION_DEADLINE_EPOCH=$(( $(date +%s) + 3600 ))

# 2. Preflight & effective-access isolation verification BEFORE Pilot-S01
sudo -u wf-organiser uv --project /opt/wf-organiser/transition-prototype run wf-transition preflight \
  --workspace /workspaces/weatherflow-c \
  --snapshots-dir /opt/wf-organiser/pilot-snapshots \
  --scenario WF-S01 \
  --harness-ctl /opt/wf-organiser/sdlc-harness-lab/.venv/bin/harness-ctl

bash /opt/wf-organiser/scripts/verify_copilot_isolation.sh \
  /workspaces/weatherflow-c /opt/wf-organiser WF-S01

# 3. Execute Pilot-S01 (35m = 2100s, clamped to SESSION_DEADLINE_EPOCH)
#    Record timings for: dotnet restore / npm ci, copilot startup, each of the 6 human approval gates,
#    execution, evidence capture, and transition -> Pilot-S02 (10m = 600s) -> Pilot-S03 (7m = 420s).
sudo -u wf-organiser uv --project /opt/wf-organiser/transition-prototype run wf-transition run-deadline \
  --workspace /workspaces/weatherflow-c \
  --state /opt/wf-organiser/states/pilot-c-s01.json \
  --evidence-dir /opt/wf-organiser/evidence/pilot-c-s01 \
  --scenario WF-S01 --run-id pilot-c-s01 \
  --deadline-seconds 2100 \
  --session-deadline-epoch "$SESSION_DEADLINE_EPOCH" \
  -- bash /opt/wf-organiser/scripts/run_pilot_scenario.sh WF-S01

# 4. Verify Copilot telemetry completeness & approval logs
#    - Confirm --usage-output-file JSON produced non-empty tokens/usage and imports cleanly into sdlc-bench
#    - Confirm all 6 stage approvals per scenario (18 total) were genuine human decisions (zero auto-approvals)
#    - Transition to Pilot-S02 and Pilot-S03 measuring actual wall-clock transition time (< 2m target)
```

### Step 4 — Rollback Commands (If Pilot Aborted or Complete)
```bash
cd /path/to/weatherflow-c
git checkout main
git branch -D pilot/wp07-flow-c-calibration
git tag -d pre-wp07-pilot-rollback
# Verify repo is 100% clean and matches origin/main
git status --porcelain && git diff origin/main
```

---

## 4. Calibration Go/No-Go Thresholds (Observed in Codespaces)
1. **Linux containment:** `verify_linux_containment.sh` passes 100% (`setsid`, double-forked daemon, late-commit lock).
2. **Effective isolation:** `verify_copilot_isolation.sh` passes 100% as `vscode` (zero read access to `/opt/wf-organiser`, zero prior commits/remotes/sessions).
3. **Transition time:** Actual Codespace transition (reset + extract + git init + `harness-ctl run-init` + package restore) `< 120s` per transition.
4. **Copilot telemetry:** `--usage-output-file` imports cleanly via `sdlc-bench usage import-copilot` with `COMPLETE` status.
5. **60-minute feasibility:** Total Flow C wall clock (3 scenarios + 18 genuine human approvals + 2 transitions) fits within 60 minutes without weakening governance or acceptance criteria; if Flow C systematically exceeds 60 minutes, propose revised common budgets transparently before formal runs.
