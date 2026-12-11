# START HERE — Browser + Codespaces Operator Guide (Zero PowerShell)

**No PowerShell scripts, no ZIP extraction, no local Docker/WSL, no TLS disabling.**
All deployment and orchestration run inside a private GitHub Codespace on **`pramod-intact/weatherflow-orchestrator`**, respecting the **MAX 2 simultaneously running Codespaces** hard limit at every step.

---

## Step 1 — Create Private Orchestrator Repo & Upload Files via Browser (`1/2` Running)

1. In your browser (`https://github.com/codespaces`), **STOP** (do **NOT** delete!) any running historical calculator rehearsal Codespaces (`...` -> **Stop codespace**) so **0/2** are running.
2. In GitHub Web UI, create a **PRIVATE** repository: **`pramod-intact/weatherflow-orchestrator`** (check *Add a README file*).
3. Open a Codespace on `pramod-intact/weatherflow-orchestrator` in your browser (**Code -> Codespaces -> Create codespace on main** -> `1/2` running).
4. **Browser File Transfer (Zero PowerShell):** In the VS Code Web Explorer sidebar on the left, **drag-and-drop** these folders/files from your work laptop's `$HOME\Downloads\pack\` into the repository root:
   - `CHECKSUMS.sha256`
   - `scripts/`
   - `01-agent-safe/`
   - `02-organiser-only/`
   - `04-formal-scenarios/`
   - **DO NOT upload `03-restricted-evaluator/` here!** Keep `03-restricted-evaluator/` strictly on your work laptop until Step 6 (separate private `weatherflow-evaluator` Codespace).

---

## Step 2 — Verify Integrity & Deploy All 4 Repos (`[ORCHESTRATOR CODESPACE]`, `1/2` Running)

```bash
chmod 0755 scripts/*.sh
bash scripts/01-verify-pack.sh
bash scripts/02-deploy-repos.sh
```
- **Expected output:**
  - `PASS separation: 03-restricted-evaluator/ is properly excluded from orchestrator repo.`
  - `PASS: All <N> present pack files verified intact via sha256sum.` -> `=== [01] VERDICT: GO ===`
  - `02-deploy-repos.sh` safely resumes `weatherflow-a` + updates `exp/weatherflow-v1.2` across `weatherflow-a..d` (preserves `main` & `rehearsal/python-calc`). Review the diff list and type **`Y`** to push.
- **If `gh auth status` fails:** Run `gh auth login` (browser device code), then re-run.

---

## Step 3 — How Execution Works While Orchestrator Is Stopped (Zero Leakage, `<= 2` Slots)

Because only **2 Codespaces** can run at once, `weatherflow-orchestrator` is **STOPPED** while `A+B` (or `C+D`) execute concurrently:
- **Scenario Activation (No Future Leakage):** `04-stage-scenario.sh` wakes Flow 1 (`2/2`), copies **only** the single active scenario's independent `v1.2` baseline + spec into `/tmp/active-scen/`, stops Flow 1 (`1/2`), stages Flow 2 (`2/2`), and stops Flow 2 (`1/2`). You then **STOP the orchestrator** (`0/2`) and open both wave Codespaces (`2/2`). Neither agent ever sees future scenarios (`WF-S02`/`WF-S03`) or restricted evaluator assets.
- **Deadlines, Approvals & Evidence Sealing While Orchestrator Is Stopped:** Inside each agent Codespace, `~/cs-run-scenario.sh` independently enforces the scenario budget (`WF-S01` 35m / `WF-S02` 10m / `WF-S03` 7m) and overall 60m hard ceiling (`SESSION_DEADLINE_EPOCH`) via `timeout --kill-after=10s`, runs `harness-ctl v0.1.2` (`d03854a`), pauses interactively for genuine human approvals (`[A] Approve`, `[R] Reject`, `[V] Diff`, `[Q] Abort`), imports Copilot usage into `formal_weatherflow_v1.2.db`, and seals `eligible-commit.bundle` + SHA-256 + `sdlc-bench` JSON exports under `~/.local/state/wf-formal/`.
- **Between Scenarios (`WF-S01` -> `WF-S02` -> `WF-S03`):** Stop both wave Codespaces (`0/2`) -> wake `orchestrator` (`1/2`) -> run `04-stage-scenario.sh <WAVE> <NEXT_SCEN>` (~90s) -> stop `orchestrator` (`0/2`) -> wake both wave Codespaces (`2/2`)!

> **Sequential Alternative (Continuous External Orchestration — Only If Required):** Keep `orchestrator` running continuously (`Slot 1/2`) and run **one flow at a time** in `Slot 2/2` (`A`, then `B`, then `C`, then `D`). **Timing impact:** `4 x 60m = 240m` for experiments alone (plus ~45m eval + 30m results = **~5.25 hours total**), which exceeds a 4-hour hackathon unless scenario budgets are symmetrically reduced.

---

## Step 4 — Run Wave 1 (`Flow A + Flow B`, All 3 Scenarios, 60m Cap)

1. **`[ORCHESTRATOR CODESPACE]`** — Prepare Wave 1 & stage `WF-S01`:
   ```bash
   bash scripts/03-start-wave.sh 1
   bash scripts/04-stage-scenario.sh 1 WF-S01
   ```
2. **STOP Orchestrator** (`https://github.com/codespaces` -> `...` -> **Stop codespace** -> `0/2` running).
3. Open **`wf-a-formal-v12`** & **`wf-b-formal-v12`** in two browser tabs (`2/2` running) and run in **BOTH**:
   ```bash
   bash ~/cs-preflight.sh
   export SESSION_DEADLINE_EPOCH=$(( $(date +%s) + 3600 ))
   bash ~/cs-run-scenario.sh WF-S01 2100 "$SESSION_DEADLINE_EPOCH"
   ```
   - **Expected preflight:** `PREFLIGHT VERDICT: GO` (`dotnet=10.0.405`, `node=v22.24.0`, `ctrl=d03854a`, `bench=v0.1.0`).
   - **Approvals:** Press `A` (Approve) or `R` (Reject+Rework) when prompted. In Flow A, exit interactive Copilot (`/exit`) when ready for final release approval.
4. **Transition to `WF-S02` (10m) & `WF-S03` (7m):**
   - Stop `A` & `B` in GitHub Web UI (`0/2`) -> wake `orchestrator` -> run `bash scripts/04-stage-scenario.sh 1 WF-S02` -> stop `orchestrator` -> wake `A` & `B` -> run `bash ~/cs-run-scenario.sh WF-S02 600 "$SESSION_DEADLINE_EPOCH"` (note: save/re-export the same `SESSION_DEADLINE_EPOCH` epoch number printed before `WF-S01`!).
   - Repeat identically for `WF-S03` (`420` seconds).
5. **Collect Wave 1 Evidence (`[ORCHESTRATOR CODESPACE]`):** Stop `A` & `B` (`0/2`) -> wake `orchestrator` (`1/2`) -> run:
   ```bash
   bash scripts/05-collect-and-stop-wave.sh 1
   ```
   - **Expected output:** `PASS: Flow A verified (...)`, `PASS: Flow B verified (...)`, all experiment Codespaces STOPPED.

---

## Step 5 — Run Wave 2 (`Flow C + Flow D`, All 3 Scenarios, 60m Cap)
Repeat Step 4 identically with **`Wave 2`** (`03-start-wave.sh 2`, `04-stage-scenario.sh 2 WF-S01|WF-S02|WF-S03`, `05-collect-and-stop-wave.sh 2`).
- *Approval pacing:* Flow C pauses at all 6 stages per scenario; Flow D auto-progresses low-risk stages and pauses on risk triggers. Keep both browser tabs visible side-by-side.

---

## Step 6 — Separate Restricted Evaluator Codespace & Results (`1/2` Running)

1. **`[ORCHESTRATOR CODESPACE]`** (confirm all 4 experiment Codespaces are STOPPED):
   ```bash
   bash scripts/06-eval-setup.sh
   ```
   *(If a separate private evaluator Codespace cannot be created, run `bash scripts/06-eval-setup.sh --pending-only` to retain all sealed delivery bundles and emit an honest `EVALUATION-PENDING-REPORT.md` without fabricating scores.)*
2. **STOP Orchestrator** (`1/2` running: `wf-restricted-evaluator` only).
3. Open **`wf-restricted-evaluator`** in browser (VS Code Web) -> **drag-and-drop ONLY `03-restricted-evaluator/`** from your work laptop into `~/wf-eval-root/`.
4. **`[RESTRICTED EVALUATOR CODESPACE]`**:
   ```bash
   bash ~/wf-eval-root/restore-permissions.sh
   bash ~/eval-run-all.sh && bash ~/eval-generate-results.sh
   ```
   - **Expected output:** `ALL 8 CONTAINER ISOLATION CONTROLS VERIFIED PASS`, `EVAL-RUN-ALL VERDICT: PASS`, and the printed `HACKATHON-RESULTS-SUMMARY.md` executive table (saved in `~/wf-hackathon-results/` — right-click in VS Code Web Explorer -> **Download...** to save straight to your work laptop!).
