# Operator Guide — `sdlc-harness-lab`

Concise operational runbook for deploying Harnesses `A`, `B`, `C`, and `D`, executing them in Linux Codespaces with GitHub Copilot CLI, and collecting independent measurements with **SDLC Bench v0.1.0** (unmodified).

---

## 1. Deploy Harnesses into `weatherflow-{a,b,c,d}`

Each harness is deployed independently into a clean target directory with a byte-identical copy of the WeatherFlow application pack and selected scenario (`01-greenfield`, `02-change`, or `03-defect`).

### Linux / Codespaces
```bash
uv sync --locked
uv run harness-ctl validate

for h in A B C D; do
  lower=$(echo "$h" | tr '[:upper:]' '[:lower:]')
  ./scripts/deploy_harness.sh "$h" weatherflow "../weatherflow-${lower}" 01-greenfield
done
```

### Windows PowerShell (Preparation)
```powershell
uv sync
uv run harness-ctl validate

foreach ($h in @("A","B","C","D")) {
  .\scripts\deploy_harness.ps1 -Harness $h -Pack weatherflow -Target "..\weatherflow-$($h.ToLower())" -Scenario 01-greenfield
}
```

Use `--dry-run` (or `-DryRun`) to verify checksums and conflicts without writing files. Confirm `pack_sha256` in each `deployment-manifest.json` is identical across `A`–`D` and custom agent counts are `A=0`, `B=1`, `C=7`, `D=7` (with identical `.github/agents/*.agent.md` checksums between `C` and `D`).

---

## 2. Linux Codespaces Setup (.NET 10 & Node Compatibility)

Target stack (`specifications/weatherflow/stack.yaml`):
- **.NET SDK**: `10.0.100` (`net10.0`, ASP.NET Core, EF Core SQLite `10.0.0`, xUnit `2.9.3`)
- **Node.js**: `22.14.0` (React `19.0.0`, TypeScript `5.7.3`, Vite `6.2.0`, Vitest `3.0.8`, Playwright `1.50.1`)
- **Python**: `3.12` + `uv` (for `harness-ctl`)
- **GitHub Copilot CLI**: `copilot` (`>=1.0.x`), authenticated via `copilot login`
- **Docker Compose**: v2 (`docker compose version`)

Verify versions in the Codespace:
```bash
dotnet --info | grep -E "Version:|10\.0"
node -v        # v22.14.x
npm -v
uv --version
copilot --version
docker compose version
```

If `.NET 10` is not preinstalled in the base Codespace image, install via the official Microsoft install script:
```bash
curl -sSL https://dot.net/v1/dotnet-install.sh | bash /dev/stdin --channel 10.0 --install-dir "$HOME/.dotnet"
export PATH="$HOME/.dotnet:$PATH"
```

---

## 3. Running Each Harness with Copilot CLI & Trusted Controller

Store trusted controller state, handoffs, approval records, and usage evidence in **persistent storage outside** the agent-writable application workspace (e.g., `$HOME/.local/state/sdlc-harness-lab/<run-id>/`, never `/tmp/`):

### Initialize Run State
```bash
export STATE_DIR="$HOME/.local/state/sdlc-harness-lab/wf-d-01"
mkdir -p "$STATE_DIR"

uv run harness-ctl run-init \
  --harness D \
  --workspace /workspaces/weatherflow-d \
  --state "$STATE_DIR/state.json" \
  --run-id wf-d-01
```

### Automated Stage Orchestration (`run` / `resume`)
`harness-ctl run` and `harness-ctl resume` automate stage execution, unique Copilot usage capture (`<run-id>-artifacts/usage/*.json`), structured handoff validation, submission, and permitted progression while pausing at every genuine human approval or intervention gate:
```bash
# Start or continue execution until human approval, intervention, or completion
uv run harness-ctl run --state "$STATE_DIR/state.json" --prompt "Execute Scenario 01-greenfield."

# Inspect status, approve/reject as human operator, or request rework
uv run harness-ctl run-status --state "$STATE_DIR/state.json"
uv run harness-ctl run-approve --state "$STATE_DIR/state.json" --stage <stage> --approver "$USER" --decision approved --reason "Reviewed"
uv run harness-ctl run-rework --state "$STATE_DIR/state.json" --stage <stage> --reason "Address review feedback"

# Resume after human approval or rework (no need to repeat --prompt)
uv run harness-ctl resume --state "$STATE_DIR/state.json"
```
- **Harness A (`human_led`, 0 agents)**: `run` prints the interactive `copilot -C <workspace> --usage-output-file <unique.json> -i ...` command and pauses for manual operator execution.
- **Harness B (`autonomous`, 1 agent)**: executes `autonomous-sdlc` end-to-end and pauses for mandatory final `release` approval.
- **Harness C (`specialist`, 7 agents, `stage_based`)**: executes one specialist stage and pauses at every mandatory stage approval.
- **Harness D (`specialist`, 7 agents, `risk_based`)**: uses the identical 7 specialist agents and orchestration loop as C, auto-advancing low-risk stages and pausing only at risk-triggered approvals and mandatory final `release`.

### Manual Troubleshooting Commands (Preserved)
All low-level deterministic controller commands remain available for manual inspection or recovery:
```bash
uv run harness-ctl run-stage-cmd --state "$STATE_DIR/state.json" --stage requirements --prompt "..." --usage-output-file "$STATE_DIR/req-usage.json"
uv run harness-ctl run-submit --state "$STATE_DIR/state.json" --stage requirements --handoff "$STATE_DIR/req-handoff.json"
uv run harness-ctl run-approve --state "$STATE_DIR/state.json" --stage requirements --approver "$USER" --decision approved --reason "Reviewed"
uv run harness-ctl run-advance --state "$STATE_DIR/state.json"
uv run harness-ctl run-rework --state "$STATE_DIR/state.json" --stage requirements --reason "Address review feedback"
```

---

## 4. SDLC Bench v0.1.0 Measurement Workflow (Unmodified)

SDLC Bench v0.1.0 runs independently outside the harness bundle (e.g., `/workspaces/sdlc-bench`). Approval logging in SDLC Bench is **observational only**; enforcement is performed exclusively by `harness-ctl`.

```bash
# Run from /workspaces/sdlc-bench (SQLite DB stored outside workspaces; override with SDLC_BENCH_DB)
uv run python -m sdlc_bench init

# Start a benchmark run (prints RUN_ID and shell env exports)
uv run python -m sdlc_bench start --config D --scenario 01-greenfield --repo /workspaces/weatherflow-d
export SDLC_BENCH_RUN_ID="<RUN_ID>"

# Generate observational Copilot hooks (never baked into harness packages)
uv run python -m sdlc_bench hooks generate --run-id "$SDLC_BENCH_RUN_ID" --repo /workspaces/weatherflow-d

# Record active human work and every actual controller approval
uv run python -m sdlc_bench human start "$SDLC_BENCH_RUN_ID" --activity review
uv run python -m sdlc_bench human stop "<ACTIVITY_ID>"
uv run python -m sdlc_bench approval request "$SDLC_BENCH_RUN_ID" --stage release --agent release-coordinator --trigger mandatory
uv run python -m sdlc_bench approval review "<APPROVAL_ID>"
uv run python -m sdlc_bench approval decide "<APPROVAL_ID>" --decision approved --reason "Reviewed"

# Import each unique Copilot usage JSON file (SHA-256 deduplicated; summed across files; cost_usd stays unavailable)
for f in "$STATE_DIR/wf-d-01-artifacts/usage/"*.json; do
  [ -f "$f" ] && uv run python -m sdlc_bench usage import-copilot "$SDLC_BENCH_RUN_ID" "$f"
done

# After local deliverable commit: finish, collect GitHub evidence, calculate metrics, score, and export
uv run python -m sdlc_bench finish "$SDLC_BENCH_RUN_ID"
uv run python -m sdlc_bench github collect "$SDLC_BENCH_RUN_ID"
uv run python -m sdlc_bench metrics calculate "$SDLC_BENCH_RUN_ID"
uv run python -m sdlc_bench metrics show "$SDLC_BENCH_RUN_ID"
uv run python -m sdlc_bench score "$SDLC_BENCH_RUN_ID"
uv run python -m sdlc_bench export "$SDLC_BENCH_RUN_ID" --output "$HOME/.local/state/sdlc-bench/exports/$SDLC_BENCH_RUN_ID.json"
```

If Copilot CLI usage output (`--usage-output-file`) is missing or unavailable, record token/credit usage as **`unavailable` (`null`), never `0`**. Raw Copilot stdout logs saved under `<run-id>-artifacts/outputs/` may contain sensitive prompts, code, or environment details—keep them strictly outside application repositories with restricted permissions (`chmod 700`).

---

## 5. Fresh Workspace Preparation & Evidence Consolidation

- **Scenario 1 (`01-greenfield`)**: Initialize a fresh, clean Git repository per harness (`git init && git commit --allow-empty -m "init"`), then run `harness-ctl deploy`.
- **Scenario 2 (`02-change`) & Scenario 3 (`03-defect`)**: Clone/extract the frozen common reference snapshot (`weatherflow-ref-v1.0.0-clean` or `weatherflow-ref-v1.0.0-cache-defect`) identically for `A`–`D`; never reuse Scenario 1 outputs.
- **Consolidation**: Collect into `/tmp/evidence/<run-id>/`:
  1. `deployment-manifest.json` from the deployed workspace
  2. Trusted controller state JSON (`/tmp/harness-state/<run-id>.json`)
  3. Copilot CLI usage JSON (if present; otherwise marked `unavailable`)
  4. Deterministic test reports (xUnit, Vitest, Playwright) and SDLC Bench export

---

## 6. Deterministic Weather Provider Fixtures vs. Live API Validation

- **Deterministic benchmark execution (required for scoring)**: Point the backend at a local wire-compatible mock HTTP server implementing Open-Meteo Forecast & Geocoding contracts:
  ```bash
  export WEATHERFLOW_FORECAST_BASE_URL="http://127.0.0.1:18080/v1"
  export WEATHERFLOW_GEOCODING_BASE_URL="http://127.0.0.1:18081/v1"
  ```
- **Live Open-Meteo API validation (separate, opt-in smoke check)**: Run after deterministic scoring using default endpoints (`https://api.open-meteo.com/v1`, `https://geocoding-api.open-meteo.com/v1`). Do not mix live API calls into deterministic test suites.

---

## 7. Known Limitations, Licensing & Remaining Live Validation

- **Workspace Isolation**: `harness-ctl` refuses to store run state inside the agent-writable workspace, but path separation alone is not a kernel boundary. Run agents in a separate container/UID or OS sandbox to prevent shell-capable agents from modifying external paths.
- **Open-Meteo Licensing**: Open-Meteo's free tier is licensed under **CC BY 4.0 (Non-Commercial)** and requires visible attribution (`Weather data by Open-Meteo.com`). Commercial deployments require a paid Open-Meteo API plan.
- **Remaining Live Validation**: Local unit/packaging tests verify manifests, policies, controller gates, and dry-run/local deployments. End-to-end authenticated GitHub Copilot CLI execution in Linux Codespaces, `.NET 10` + `Node 22` WeatherFlow builds, and live SDLC Bench v0.1.0 CLI runs remain to be executed in the target Codespaces environment.
