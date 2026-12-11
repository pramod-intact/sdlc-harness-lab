# Infrastructure Compatibility & Controller Revision Reconciliation

Date: 2026-12-10 | Status: Verified read-only against local `sdlc-harness-lab` and `weatherflow-a`–`weatherflow-d` (zero repo modifications).

## 1. `CTRL_COMMIT` Reconciliation (`d03854a` vs `a486675`)
All four deployed experiment repositories (`weatherflow-a`, `weatherflow-b`, `weatherflow-c`, `weatherflow-d`) pin `validate.sh` to:
- `CTRL_COMMIT=d03854a1d2e96def6325d64c5d35ee823cf5f26b` (`fix(orchestrator): enforce handoff schema prompt, corrective retries, and monotonic attempts (v0.1.2)`).

Read-only inspection of `git log --oneline d03854a1d2e96def6325d64c5d35ee823cf5f26b..HEAD` and `git diff --stat d03854a..a486675` in `sdlc-harness-lab` confirms only three commits follow `d03854a`:
1. `0608db2` — `chore(scripts): pin validate.sh to controller v0.1.2 (d03854a)` (`scripts/validate.sh`: 2 lines)
2. `3173dc5` — `Add read-only live validation evidence review script and tests` (`scripts/review-validation.sh`, `tests/test_review_validation.py`)
3. `a486675` — `Fix case-insensitive harness/config_id matching in review-validation.sh` (`scripts/review-validation.sh`)

### Exact Findings
- **Zero changes to `controller/`, `pyproject.toml`, or `uv.lock`** occurred between `d03854a` and `a486675`. The `harness-ctl v0.1.2` controller package and governance engine are **byte-for-byte identical** across both commits.
- **Required Controller Revision for Pilot & Formal Execution:** Pin **`d03854a1d2e96def6325d64c5d35ee823cf5f26b`** (`harness-ctl v0.1.2`) across all pilot and formal runs to match `validate.sh` identically across `weatherflow-a`–`weatherflow-d` without unpinned drift.

## 2. Dependency Analysis: `review-validation.sh` Workstream
- `review-validation.sh` (already deployed into `weatherflow-a`–`weatherflow-d` with the `a486675` case-insensitive `LOWER(config_id) = LOWER(?)` fix) is a **read-only (`mode=ro`) evidence review script built specifically for the separate Python calculator infrastructure validation workstream** (`rehearsal/calculator.py`, `rehearsal/test_calculator.py`).
- **Impact on Flow C Pilot & Formal WeatherFlow Lite Runs:** **None (zero breaking dependency).**
  - `review-validation.sh` never writes to the workspace or SDLC Bench SQLite DB.
  - Pilot (`rehearsal-ledger`) and formal WeatherFlow Lite runs do NOT depend on `review-validation.sh`'s calculator deliverable checks; they use `wf-transition` + frozen `harness-ctl v0.1.2` (`d03854a`) + frozen `sdlc-bench v0.1.0` (`79482ce`) + independent `evaluator`.
  - Operators continuing to run the separate calculator infrastructure validation workstream should keep using the `a486675`-level `review-validation.sh` already present in `weatherflow-a`–`weatherflow-d`.
