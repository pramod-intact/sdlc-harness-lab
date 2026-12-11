# Untrusted Evaluation Isolation Design, Recovery Runbook & Organisational Deployment Proposal

## 1. Untrusted Code Evaluation Isolation Design (Honest Security Boundary)
Host OS subprocess execution (`subprocess.Popen`) is **NOT** a security sandbox, and a CLI flag (`--isolated-runner-verified`) is **NOT** proof of isolation. Local preparation runs (`trusted_reference`) evaluated organiser-authored reference code on the local host only.

For formal evaluation of untrusted agent submissions, run the evaluator in a **disposable, non-privileged container** with the following enforced controls:
1. **Separate non-root container UID** (`USER 10001:10001`), `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, `--pids-limit=256`, `--memory=4g`, `--cpus=2`.
2. **Two-container / network-isolated topology:**
   - **Container A (`untrusted-app`):** Mounts ONLY the delivered commit snapshot (clean checkout, no `.git` history, no hidden fixtures, no secrets, no env tokens). Runs with `--network=internal-eval` (no outbound internet access; cannot reach GitHub, Open-Meteo, or cloud metadata services).
   - **Container B (`trusted-evaluator`):** Holds hidden fixtures, hidden mock Open-Meteo server, Playwright Chromium, and evidence output volume. Talks to Container A exclusively over HTTP (`5080`/`5173`) on the internal Docker bridge. Container A cannot read Container B's filesystem, hidden fixtures, other runs, or SDLC Bench DB.
3. **Current verification status on local Windows laptop:** `NOT VERIFIED` (Docker Desktop / Linux container runtime is not installed locally; `docker` is available inside experiment Codespaces via `docker-in-docker:2`, or on an organisational CI/Linux runner).

## 2. Fail-Closed Behaviour & Recovery / Rollback Procedures
- **Preflight failure (tampered protected harness file or snapshot SHA-256 mismatch):** Transition aborts immediately (`exit 2`, `FAIL_CLOSED`) before modifying the workspace. Action: inspect diff against `deployment-manifest.json` or re-verify `snapshots-manifest.json`; do not force-continue.
- **Deadline expiry:** `run-deadline` terminates the entire agent process tree (`taskkill /T /F /PID` on Windows; `killpg(SIGKILL)` on POSIX), freezes `HEAD` SHA, captures uncommitted diff (`partial-uncommitted.patch`) and untracked files separately, copies `harness-ctl` external state, and records `delivery_status: "timeout_frozen"`. Action: verify `delivery-evidence.json` exists and is non-empty before invoking `transition`.
- **Evidence capture failure:** Transition refuses to reset workspace if `delivery-evidence.json` cannot be written/verified. Action: manually archive workspace directory and external `harness-ctl` state to persistent organiser storage before resetting.
- **Rollback of a failed transition:** Because `transition` always keeps protected harness files intact and activates a clean snapshot from immutable `snapshots/v1.2/*.zip`, rollback is simply re-running `wf-transition transition --next-scenario <scenario>` (after verifying protected harness checksums via `preflight`) or restoring the pre-transition archived workspace tarball.

## 3. Proposed Organisational Deployment Changes (Approval Required — Not Applied)
1. **WeatherFlow Lite pack deployment (`weatherflow-a..d`):** Replace the currently deployed old full `weatherflow` pack with the verified `WF-S01` snapshot (`v1.2`) + `weatherflow-spec-v1.1` before formal runs.
2. **Codespaces devcontainer update (`.devcontainer/devcontainer.json`):** Recommend updating `.NET SDK 10.0.100 -> 10.0.405` and `Node.js 22.14.0 -> 22.24.0` (security patch releases within the same major versions `.NET 10` / `Node 22` LTS) alongside pre-warming NuGet/npm caches for `< 2m` transitions and consistent 1-hour execution.
3. **External organiser directory in Codespaces:** Place `wf-transition`, `snapshots/v1.2/`, and `harness-ctl` state outside `/workspaces/weatherflow-*` (e.g. `/opt/wf-organiser` with restricted permissions or separate runner) so experiment agents cannot access inactive snapshots, hidden fixtures, or controller state.
4. **Isolated evaluation runner:** Provision an organisational Linux Docker runner (or dedicated Codespace/CI job) implementing the two-container topology above for evaluating untrusted agent deliveries.
