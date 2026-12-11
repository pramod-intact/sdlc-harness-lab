# START HERE — WeatherFlow Lite Work-Environment Handover (`handover-v1.2`)

**Handover Baseline:** WeatherFlow Lite `v1.2` | Product Spec `v1.1` | Toolchain `.NET SDK 10.0.405` + `Node.js v22.24.0` (`npm 10.9.9`) | Frozen Controller `harness-ctl v0.1.2` (`d03854a1d2e96def6325d64c5d35ee823cf5f26b`) | Frozen Benchmark `sdlc-bench v0.1.0` (`79482ce`).
**Deployment Status:** **NOT DEPLOYED.** Transfer only via an **organisation-approved internal transfer channel** (do NOT use personal cloud storage, public GitHub repos, or unapproved sharing links).

---

## 1. Package Inventory, Security Classification & Permitted Destinations

| Archive | Security Classification | Permitted Destination | MUST NOT Be Placed In |
|---|---|---|---|
| `01-pilot-deployment.zip` | **AGENT-SAFE (Pilot Only)** | Disposable pilot branch `pilot/wp07-flow-c-calibration` of `weatherflow-c` | `main` branch before approval |
| `02-organiser-orchestration.zip` | **ORGANISER-ONLY** | Organiser work laptop or separate organiser control host | Any agent-accessible Codespace where `vscode` has `sudo` or `docker` access |
| `03-independent-evaluator.zip` | **RESTRICTED — EVALUATOR ONLY** | Dedicated organiser-controlled Linux/Docker evaluation runner (separate from `weatherflow-a`–`d`) | Any experiment Codespace, any agent repo, or personal laptop for untrusted code |

> **Formal WeatherFlow Lite Separation:** Formal `snapshots/v1.2/`, `weatherflow-spec-v1.1/`, `canonical-app/`, `private-enhanced-app/`, and `private-defect/` are intentionally **NOT** included in `01-pilot-deployment.zip`. They remain on the organiser machine until Flow C pilot GO is achieved.

---

## 2. Prerequisites & Required Organisational Permissions

### Automatable Locally / In Pilot Codespace
- Git, `uv 0.13.13`, `Python 3.12.16`, `.NET SDK 10.0.405`, `Node.js v22.24.0` (`npm 10.9.9`), `gh`, GitHub Copilot CLI (`--allow-tool`, `--deny-tool`, `--usage-output-file`).
- Disposable pilot branch creation, Codespace rebuild, automated `pilot-preflight.sh`, Linux containment verification, and `calibration_timer.py` capture.

### Cannot Be Automated / Requires Organisational Administrator Sign-Off
1. **Approved internal file-transfer mechanism** from personal laptop to work environment.
2. **Organiser-controlled Linux/Docker evaluation runner** (separate from `weatherflow-a`–`d` Codespaces) with Docker Engine enabled for `03-independent-evaluator.zip`.
3. **Codespace privilege boundary decision:** In standard Codespaces, `vscode` has passwordless `sudo` and `docker` group access. Confirm external control-plane orchestration (work laptop / separate runner) OR administrator-configured non-sudo/non-docker agent container before hosting any organiser assets near agent workspaces.
4. **Formal benchmark protocol freeze sign-off** on `docs/BENCHMARK_PROTOCOL_FREEZE_PROPOSAL.md` and Open-Meteo non-commercial / paid plan confirmation (only needed if live provider checks are added; offline mock is used for formal scoring).

---

## 3. Minimal Work-Laptop Actions (First Steps After Transfer)

```bash
# 1. Verify archive integrity immediately after transfer (FAIL CLOSED on any mismatch!)
sha256sum -c SHA256SUMS.txt

# 2. Extract organiser orchestration locally on work laptop (NOT inside weatherflow-c!)
mkdir -p ~/wf-organiser-pilot
unzip -q 02-organiser-orchestration.zip -d ~/wf-organiser-pilot
bash ~/wf-organiser-pilot/restore-permissions.sh

# 3. Prepare disposable Flow C pilot branch with explicit rollback tag (DO NOT push until authorised)
cd /path/to/weatherflow-c
git status --porcelain                                 # Must be CLEAN
git tag pre-wp07-pilot-rollback                        # Rollback anchor
git checkout -b pilot/wp07-flow-c-calibration

# 4. Extract ONLY 01-pilot-deployment.zip to a temp dir and stage ONLY devcontainer.json + pilot-rehearsal-ledger/
TMP_PILOT="$(mktemp -d)"
unzip -q /path/to/01-pilot-deployment.zip -d "$TMP_PILOT"
cp "$TMP_PILOT/devcontainer.json" .devcontainer/devcontainer.json
cp -r "$TMP_PILOT/pilot-rehearsal-ledger" ./pilot-rehearsal-ledger
git status --short && git diff .devcontainer/devcontainer.json
```

### STOP / GO CHECKPOINT 1 (Before Pushing Pilot Branch)
- Confirm `git diff` shows ONLY `.devcontainer/devcontainer.json` (`.NET 10.0.405`, `Node 22.24.0`) and `pilot-rehearsal-ledger/`.
- Confirm ZERO WeatherFlow Lite reference files, ZERO organiser scripts, and ZERO protected harness modifications.
- Obtain explicit approval before `git push -u origin pilot/wp07-flow-c-calibration` and opening a pilot Codespace.

---

## 4. Pilot Codespace Setup & Single Preflight Entry Point

Open a Codespace on `weatherflow-c` branch `pilot/wp07-flow-c-calibration` (rebuild container so `.NET 10.0.405` and `Node v22.24.0` install).

> **Isolation Rule:** For the disposable `rehearsal-ledger` pilot (which contains zero WeatherFlow secrets), run `pilot-preflight.sh` to verify toolchain, Linux containment, and effective agent privileges. For **formal runs**, NEVER co-locate organiser assets on a Codespace where `vscode` has `sudo` or `docker`.

```bash
# 1. Restore executable permissions on organiser verification tools (staged temporarily for pilot probe)
bash /path/to/organiser-tools/restore-permissions.sh

# 2. Pin controller to exact v0.1.2 commit (matches validate.sh across weatherflow-a..d)
export CTRL_COMMIT=d03854a1d2e96def6325d64c5d35ee823cf5f26b

# 3. Run the SINGLE PILOT PREFLIGHT ENTRY POINT
#    Verifies: dotnet 10.0.405, node v22.24.0, npm 10.9.9, python 3.12.16, uv 0.13.13,
#    copilot flags, controller SHA, Linux containment (setsid + double-fork + Docker PID namespace),
#    and effective-access isolation probe (sudo / docker / git / session history).
bash /path/to/organiser-tools/pilot-preflight.sh /workspaces/weatherflow-c WF-S01
```

### STOP / GO CHECKPOINT 2 (Pre-Rehearsal Gate)
- `pilot-preflight.sh` MUST exit `0` (`PILOT PREFLIGHT VERDICT: GO`).
- Verify `verify_linux_containment.sh` passed both **Part A** (host setsid/double-fork + external git bundle seal) and **Part B** (Docker kernel PID-namespace kill against `env -i` + `setsid()` + double-fork).
- Review `verify_copilot_isolation.sh` output for `sudo` / `docker` warnings and confirm no organiser secrets are present on the Codespace.

---

## 5. Flow C 60-Minute Disposable Rehearsal & Telemetry Verification

1. **Initialize calibration timer (`CALIBRATION_CODESPACE` class — never mixed with formal runs):**
   ```bash
   python3 /path/to/organiser-tools/scripts/calibration_timer.py \
     --log-file /tmp/pilot-c-calibration-timings.json init \
     --flow C --measurement-class CALIBRATION_CODESPACE --operator "<your-name>"
   ```
2. **Set hard 60-minute overall session ceiling:**
   ```bash
   export SESSION_DEADLINE_EPOCH=$(( $(date +%s) + 3600 ))
   ```
3. **Verify Copilot CLI & `--usage-output-file` telemetry:**
   - Run a short smoke check confirming `copilot --usage-output-file <file.json>` produces valid JSON with `modelMetrics` and imports cleanly via `sdlc-bench usage import-copilot`.
4. **Execute 3 disposable `rehearsal-ledger` scenarios (`PILOT-S01` 35m -> `PILOT-S02` 10m -> `PILOT-S03` 7m) through frozen `harness-ctl v0.1.2` (`d03854a`):**
   - Complete all **18 genuine human approvals** (6 mandatory stages x 3 scenarios); NEVER auto-approve.
   - Record phase timings (`dependency_restore`, `copilot_startup`, `approval_wait`, `scenario_execution`, `transition`, `evidence_preservation`, `cleanup`) via `calibration_timer.py record`.
   - Enforce scenario deadlines and `SESSION_DEADLINE_EPOCH` via `wf-transition run-deadline` (using `--docker-container-name` where running inside a dedicated container PID namespace).
   - Confirm each scenario produces an externally sealed `eligible-commit.bundle`, `delivery-evidence.json`, `delivery-evidence.sha256`, external `controller-state.json`, and separate `partial-uncommitted.patch` on timeout.
5. **Export calibration summary (separate from formal DB):**
   ```bash
   python3 /path/to/organiser-tools/scripts/calibration_timer.py \
     --log-file /tmp/pilot-c-calibration-timings.json summary
   ```

---

## 6. Independent Evaluator Runner Setup (Separate Linux/Docker Host ONLY)

On an **organiser-controlled Linux/Docker host** (separate from all four experiment Codespaces):

```bash
# 1. Verify checksum and extract 03-independent-evaluator.zip
sha256sum -c SHA256SUMS.txt
mkdir -p /opt/wf-evaluator-runner
unzip -q 03-independent-evaluator.zip -d /opt/wf-evaluator-runner
bash /opt/wf-evaluator-runner/restore-permissions.sh

# 2. Verify two-container isolation controls + evaluate an exact delivered commit SHA
bash /opt/wf-evaluator-runner/isolated-eval-runner/run_isolated_eval.sh \
  /path/to/delivered-repo <exact-40-char-sha> WF-S01 /opt/wf-evaluator-evidence/pilot-verify
```

`verify_isolation_controls.sh` automatically enforces and proves: non-root `UID 10001`, `CapEff=0`, no `/var/run/docker.sock`, no organiser tokens/secrets, hidden fixtures & `.git` inaccessible, read-only submission mount, blocked outbound internet (`internal: true`), bounded `pids_limit`/`mem_limit`/`cpus`, and clean `docker compose down -v` teardown.

---

## 7. Rollback & Recovery Procedures

### Rollback Disposable Pilot Branch (`weatherflow-c`)
```bash
cd /path/to/weatherflow-c
git checkout main
git branch -D pilot/wp07-flow-c-calibration
git tag -d pre-wp07-pilot-rollback
# If pushed to remote pilot branch only:
# git push origin --delete pilot/wp07-flow-c-calibration
git status --porcelain && git diff origin/main
```

### Fail-Closed Recovery During Rehearsal
- **Preflight failure:** Abort immediately (`exit 2`). Do not bypass protected-file or checksum errors.
- **Timeout expiry:** Verify `eligible-commit.bundle` and `delivery-evidence.sha256` exist externally before resetting workspace for the next scenario.
- **Interrupted transition:** Re-run `wf-transition preflight` then re-activate the verified snapshot archive cleanly.

---

## 8. Final STOP / GO Checkpoint (Before Formal 12-Run Benchmark Cohort)

Proceed to formal WeatherFlow Lite deployment ONLY when **ALL** of the following pass:
1. Flow C pilot confirms `< 2m` real Codespace transitions (including restore) and realistic 60-minute feasibility across 18 genuine human approvals.
2. `verify_linux_containment.sh` passes Part A + Part B (kernel PID namespace) on Linux.
3. `verify_isolation_controls.sh` passes all 8 Docker isolation assertions on the separate organiser evaluator host.
4. Copilot CLI `--usage-output-file` imports with `COMPLETE` status into `sdlc-bench v0.1.0` and hooks emit correlated `tool_start`/`tool_completion` events.
5. `docs/BENCHMARK_PROTOCOL_FREEZE_PROPOSAL.md` is formally signed off and organiser-only assets are kept completely off any agent-accessible Codespace.
