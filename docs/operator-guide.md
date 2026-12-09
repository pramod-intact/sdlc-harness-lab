# Operator Guide — `sdlc-harness-lab`

Concise operational runbook for deploying Harnesses `A`, `B`, `C`, and `D`, executing them in Linux Codespaces with GitHub Copilot CLI, and collecting independent measurements with **SDLC Bench v0.1.0** (unmodified).

---

## 1. Deploy Harnesses into `weatherflow-{a,b,c,d}`

Each harness is deployed independently into a clean target directory with a byte-identical copy of the WeatherFlow application pack and selected scenario (`01-greenfield`, `02-change`, or `03-defect`).

### Linux / Codespaces
```bash
uv sync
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

Store trusted controller state **outside** the agent-writable application workspace (e.g., `/tmp/harness-state/<run-id>.json`).

### Initialize Run State
```bash
uv run harness-ctl run-init \
  --harness D \
  --workspace ../weatherflow-d \
  --state /tmp/harness-state/wf-d-01.json \
  --run-id wf-d-01
```

### Verified Copilot CLI Stage Invocation
- **Harness A (`human_led`, 0 custom agents)**:
  ```bash
  copilot -C ../weatherflow-a -i "Read application-pack/ and implement Scenario 01-greenfield."
  ```
- **Harness B (`autonomous`, 1 custom agent)**:
  ```bash
  copilot -C ../weatherflow-b --agent autonomous-sdlc --trust-folder --output-format json \
    --usage-output-file /tmp/harness-state/wf-b-usage.json \
    -p "Read application-pack/ and execute Scenario 01-greenfield end-to-end."
  ```
- **Harnesses C & D (`specialist`, 7 identical agents)**:
  Generate or execute each stage command (`requirements`, `architecture`, `implementation`, `testing`, `security_review`, `release`):
  ```bash
  uv run harness-ctl run-stage-cmd \
    --state /tmp/harness-state/wf-d-01.json \
    --stage requirements \
    --prompt "Analyze application-pack/ and produce the requirements handoff."
  # Add --execute to run directly via verified native `copilot` CLI
  ```

### Stage Submission, Operator Approval, Rework, and Progression
```bash
# 1. Submit structured stage handoff (validated against shared/handoff-schema.yaml)
uv run harness-ctl run-submit --state /tmp/harness-state/wf-d-01.json --stage requirements --handoff /tmp/harness-state/req-handoff.json

# 2. Operator-controlled approval bound to stage + workspace/commit digest (no agent self-approval)
uv run harness-ctl run-approve --state /tmp/harness-state/wf-d-01.json --stage requirements --approver operator-name --decision approved --reason "Reviewed spec"

# 3. Advance one stage (blocks on missing/rejected/stale approvals or high/critical security findings)
uv run harness-ctl run-advance --state /tmp/harness-state/wf-d-01.json

# Optional: Reset stage (and downstream stages) for rework after rejection or workspace edits
uv run harness-ctl run-rework --state /tmp/harness-state/wf-d-01.json --stage requirements --reason "Address review feedback"
```

---

## 4. SDLC Bench v0.1.0 Measurement Workflow (Unmodified)

SDLC Bench v0.1.0 runs independently outside the harness bundle. Approval logging in SDLC Bench is **observational only**; enforcement is performed exclusively by `harness-ctl`.

```bash
# Start a benchmark run in the target workspace (adjust flags to match your installed SDLC Bench v0.1.0 CLI)
sdlc-bench start --run-id wf-d-01 --repo ../weatherflow-d --harness D --scenario 01-greenfield

# Install/verify observational telemetry hooks (never baked into harness packages)
sdlc-bench hooks install --repo ../weatherflow-d

# Record human review/intervention activity and observational approval events
sdlc-bench log-human --run-id wf-d-01 --activity "architecture-review" --duration-sec 420
sdlc-bench log-approval --run-id wf-d-01 --stage release --decision approved --actor operator-name

# Finish run, compute metrics, and export evidence bundle
sdlc-bench finish --run-id wf-d-01
sdlc-bench metrics --run-id wf-d-01
sdlc-bench export --run-id wf-d-01 --output /tmp/evidence/wf-d-01/
```

If Copilot CLI usage output (`--usage-output-file`) is missing or unavailable, record token/credit usage as **`unavailable` (`null`), never `0`**.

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
