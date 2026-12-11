# START HERE — Hackathon Turnkey Operator Guide (`hackathon-pack`)

**No ZIP extraction required on your work laptop.** Copy this entire `hackathon-pack` folder to **`$HOME\Downloads\pack`** on your work laptop via your organisation-approved transfer channel.

### Fixed Environment Defaults (Pre-Configured in All Scripts)
- Pack folder: `$HOME\Downloads\pack` | Repos folder: `$HOME\Downloads\weatherflow-repos` | Org: `pramod-intact`
- **Hard Limit:** **MAX 2 running GitHub Codespaces** (closing a browser tab does **NOT** stop a Codespace — scripts run `gh codespace stop` explicitly and **NEVER delete** historical calculator Codespaces).
- **All 3 Scenarios Per Flow (60m Hard Cap):** `WF-S01` (35m / `2100s`), `WF-S02` (10m / `600s`), `WF-S03` (7m / `420s`), transitions (`8m`). Each scenario resets to its own independent `v1.2` baseline.
- **Security Boundary:** `02-organiser-only/` and `03-restricted-evaluator/` are **NEVER** copied into `weatherflow-a`–`d` Codespaces.

---

## Step 1 — Verify Pack Integrity & Git TLS (`[WORK LAPTOP — PowerShell 5.1]`)
```powershell
powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\pack\scripts\01-verify-pack.ps1"
```
- **Expected output:** `PASS: All <N> pack files verified intact (SHA-256).`, `PASS: Git TLS verification is enabled`, `=== [01] VERDICT: GO ===`.
- **If it fails on `http.sslVerify=false`:** Run the exact two `git config` lines printed by the script (`git config --global --unset-all http.sslVerify` and `git config --global http.sslBackend schannel`), then re-run Step 1.

---

## Step 2 — Deploy Configs Across All 4 Repos (`[WORK LAPTOP — PowerShell 5.1]`)
*(Safely resumes `weatherflow-a` and deploys `exp/weatherflow-v1.2` across `weatherflow-a..d`; leaves `main` and `rehearsal/python-calc` untouched.)*
```powershell
powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\pack\scripts\02-deploy-repos.ps1"
```
- **Action:** Review the listed changes (only `.devcontainer/devcontainer.json` + `stack.yaml`) and enter `Y` when prompted.
- **Expected output:** `=== [02] VERDICT: ALL 4 REPOS DEPLOYED TO exp/weatherflow-v1.2 ===`.

---

## Step 3 — Run Wave 1 (`Flow A + Flow B`, 60m Cap)

### 3A. Start Wave 1 Codespaces (`[WORK LAPTOP — PowerShell 5.1]`)
```powershell
powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\pack\scripts\03-start-wave.ps1" -Wave 1
```
- **Expected output:** Stops any running rehearsal Codespaces (preserved), starts `A` & `B` (`2/2` running), and prints the exact `gh codespace ssh -c <NAME>` command for both terminals.

### 3B. Open 2 Terminals (Terminal 1 = Flow A, Terminal 2 = Flow B) & Run Preflight (`[CODESPACES A & B]`)
```bash
bash ~/cs-preflight.sh
export SESSION_DEADLINE_EPOCH=$(( $(date +%s) + 3600 ))
```
- **Expected output (in BOTH):** `PREFLIGHT VERDICT: GO` (`dotnet=10.0.405`, `node=v22.24.0`, `ctrl=d03854a`, `bench=v0.1.0`).

### 3C. Execute All 3 Scenarios Sequentially (`WF-S01` -> `WF-S02` -> `WF-S03`)
For **each** scenario, stage it from PowerShell, then run it in **both** Codespace terminals:

| Scenario | 1. Run on `[WORK LAPTOP — PowerShell 5.1]` | 2. Run in `[BOTH CODESPACES A & B]` |
|---|---|---|
| **WF-S01** (35m) | `powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\pack\scripts\04-stage-scenario.ps1" -Wave 1 -Scenario WF-S01` | `bash ~/cs-run-scenario.sh WF-S01 2100 "$SESSION_DEADLINE_EPOCH"` |
| **WF-S02** (10m) | `powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\pack\scripts\04-stage-scenario.ps1" -Wave 1 -Scenario WF-S02` | `bash ~/cs-run-scenario.sh WF-S02 600 "$SESSION_DEADLINE_EPOCH"` |
| **WF-S03** (7m)  | `powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\pack\scripts\04-stage-scenario.ps1" -Wave 1 -Scenario WF-S03` | `bash ~/cs-run-scenario.sh WF-S03 420 "$SESSION_DEADLINE_EPOCH"` |

- **Human Approvals:** When prompted `HUMAN APPROVAL [...]`, review the printed summary/files (`[V]` for diffstat), then press **`A`** (Approve) or **`R`** (Reject with feedback). Never auto-approve. In Flow A, exit interactive Copilot (`/exit` or `Ctrl+D`) when ready for final release approval.

### 3D. Collect Wave 1 Evidence & Stop `A + B` (`[WORK LAPTOP — PowerShell 5.1]`)
```powershell
powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\pack\scripts\05-collect-and-stop-wave.ps1" -Wave 1
```
- **Expected output:** `PASS: Flow A verified (...)`, `PASS: Flow B verified (...)`, `0/2 Codespaces running`.

---

## Step 4 — Run Wave 2 (`Flow C + Flow D`, 60m Cap)
Repeat Step 3 with **`-Wave 2`**:
1. Start Wave 2 (`[PowerShell]`): `powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\pack\scripts\03-start-wave.ps1" -Wave 2`
2. Open 2 Terminals (Flow C & Flow D) and run: `bash ~/cs-preflight.sh` then `export SESSION_DEADLINE_EPOCH=$(( $(date +%s) + 3600 ))`
3. Run all 3 scenarios (`WF-S01` `2100`, `WF-S02` `600`, `WF-S03` `420`) using `04-stage-scenario.ps1 -Wave 2 -Scenario <SCEN>` and `bash ~/cs-run-scenario.sh <SCEN> <SEC> "$SESSION_DEADLINE_EPOCH"`.
   - *Approval Pacing:* Flow C pauses at all 6 stages per scenario; Flow D auto-progresses low-risk stages and pauses on risk triggers. Keep both terminals visible side-by-side.
4. Collect & stop Wave 2 (`[PowerShell]`): `powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\pack\scripts\05-collect-and-stop-wave.ps1" -Wave 2`

---

## Step 5 — Independent Evaluation & Consolidated Results (`1/2` Restricted Evaluator Codespace)

### 5A. Launch Separate Restricted Private Evaluator Codespace (`[WORK LAPTOP — PowerShell 5.1]`)
```powershell
powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\pack\scripts\06-eval-setup.ps1"
```
- **If a separate private evaluator Codespace cannot be created** (org repo permission restriction), run the honest fallback immediately (retains all sealed bundles without fabricating scores):
  ```powershell
  powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\pack\scripts\06-eval-setup.ps1" -PendingOnly
  ```

### 5B. Run Independent Evaluation & Generate Presentation Table (`[RESTRICTED EVALUATOR CODESPACE]`)
SSH using the command printed by Step 5A, then run:
```bash
bash ~/eval-run-all.sh && bash ~/eval-generate-results.sh
```
- **Expected output:** `ALL 8 CONTAINER ISOLATION CONTROLS VERIFIED PASS`, `EVAL-RUN-ALL VERDICT: PASS`, and the printed `HACKATHON-RESULTS-SUMMARY.md` executive table!
- **Copy results back to work laptop (`[PowerShell]`):**
  ```powershell
  $evalCs = (Get-Content "$HOME\Downloads\pack\evaluator-codespace.txt").Trim()
  gh codespace cp -c $evalCs -r "remote:wf-hackathon-results" "$HOME\Downloads\pack\results"
  gh codespace stop --codespace $evalCs
  ```

---

## Troubleshooting Quick Reference
- **Any script exits non-zero:** Stop and read the red `FAIL_CLOSED:` line — scripts never continue silently after a failed native command.
- **Codespace limit error (`2/2` active):** Run `gh codespace list` and `gh codespace stop --codespace <NAME>` on any finished or historical Codespace (never `delete`).
- **Scenario hits deadline:** Normal — `cs-run-scenario.sh` automatically seals `eligible-commit.bundle` + `partial-uncommitted.patch`, records timeout cleanly in `sdlc-bench`, and lets you proceed to the next scenario.
