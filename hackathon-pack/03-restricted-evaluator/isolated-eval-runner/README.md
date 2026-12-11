# Independent Isolated Evaluation Runner (WP-07 Item 4)

**Current Local Verification Status on Organiser Windows Laptop:** `NOT VERIFIED` (neither Docker nor WSL is installed on the local Windows host; untrusted submissions MUST NOT be executed on the organiser's personal laptop).

## Architecture Overview
This runner executes outside all four experiment Codespaces (`weatherflow-a`–`weatherflow-d`) on an organiser-controlled Linux/Docker host (or dedicated organisational CI runner):

1. **Stage 1 — Trusted Preparation (controlled dependency access, ZERO untrusted code execution):**
   - Verifies exact delivered commit SHA via `git rev-parse --verify` and exports clean source tree via `git archive` (no `.git` directory or history).
   - Populates NuGet and npm dependency caches into read-only volumes without executing untrusted lifecycle scripts (`npm ci --ignore-scripts`).
   - Executes static secret scan, `dotnet list package --vulnerable --include-transitive --format json`, and `npm audit --json` within the consistent cohort advisory window.
2. **Stage 2 — Untrusted Offline Execution (`internal: true` Docker bridge):**
   - `untrusted-app` runs as non-root `UID 10001:10001`, `read_only: true`, `privileged: false`, `cap_drop: [ALL]`, `no-new-privileges:true`, `pids_limit: 256`, `mem_limit: 4g`, `cpus: 2.0`, zero Docker socket, zero organiser tokens, zero hidden fixtures.
   - `internal: true` network blocks ALL outbound internet access (cannot call Open-Meteo, GitHub, or cloud metadata).
   - `trusted-evaluator` (`UID 10002:10002`) holds hidden fixtures, deterministic Open-Meteo mock, and Playwright Chromium, communicating with `untrusted-app` exclusively over internal HTTP and writing sealed SHA-256 evidence outside `untrusted-app`.
3. **Stage 3 — Reliable Teardown:**
   - `docker compose down -v --remove-orphans` removes containers, internal networks, and ephemeral tmpfs/SQLite DBs.

## Verification Procedure (Run on Approved Linux/Docker Host)
```bash
bash run_isolated_eval.sh /path/to/delivered-repo <exact-40-char-sha> WF-S01 /organiser/evidence/run-01
```
`verify_isolation_controls.sh` automatically verifies all 8 runtime container isolation assertions before any untrusted code runs.
