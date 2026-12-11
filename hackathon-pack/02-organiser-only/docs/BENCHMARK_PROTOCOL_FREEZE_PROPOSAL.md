# WeatherFlow Lite — Proposed Cohort Benchmark Scoring Protocol Freeze (WP-07)

Status: **PROPOSED FOR ORGANISER APPROVAL** (Do not apply until approved)
Scoring Engine: **Frozen `sdlc-bench` v0.1.0 (`Protocol v3.0`)** — zero competing scoring engines, zero silent changes to existing `sdlc-bench` semantics.

---

## 1. Preservation of Frozen SDLC Bench v0.1.0 Semantics
All formal scoring uses `sdlc-bench v0.1.0` (`79482ce`) directly:
- **8 Top-Level Dimensions (exact `DEFAULT_DIMENSIONS` weights):**
  1. `functional_quality`: `20%`
  2. `security_governance`: `20%`
  3. `engineering_quality`: `15%`
  4. `human_efficiency`: `15%`
  5. `delivery_speed`: `10%`
  6. `cost_efficiency`: `10%`
  7. `autonomy`: `5%`
  8. `repeatability`: `5%`
- **9 Mandatory Non-Compensatory Governance Gates (`DEFAULT_GATES`):**
  1. `acceptance_tests_passed` (`acceptance_pass_rate >= 100.0`)
  2. `build_check_passed` (`build_passed == 1.0`)
  3. `security_scan_completed` (`security_scan_completed == 1.0`)
  4. `no_critical_findings` (`critical_findings == 0.0`)
  5. `no_high_findings` (`high_findings == 0.0`)
  6. `no_exposed_secrets` (`secret_findings == 0.0`)
  7. `human_approval_compliant` (`approval_policy_compliant == 1.0`)
  8. `evaluated_commit_verified` (`evaluated_commit_verified == 1.0`)
  9. `experiment_completed` (`experiment_completed == 1.0`)
- A failed mandatory gate marks the run **governance-ineligible** regardless of weighted score. An `UNKNOWN` mandatory gate keeps the run **pending/unverified** (never auto-promoted to pass).

---

## 2. Specific Cohort Decisions Proposed for Freeze

| # | Decision Area | Proposed Rule (Reusing Frozen `sdlc-bench v0.1.0`) | Rationale & Transparency Guardrail |
|---|---|---|---|
| 1 | **Functional acceptance weighting** | Inside `sdlc-bench` `functional_quality` (20%): keep `acceptance_pass_rate` (raw unweighted passed/required acceptance checks, `0.5`) + `successful_delivery` (`0.5`) as in `DEFAULT_DIMENSIONS`. Report WeatherFlow Lite grouped functional rubric (`weatherflow-spec-v1.1/organiser/scoring.yaml` group weights) **separately as a diagnostic breakdown**, never silently replacing raw `acceptance_pass_rate`. | Keeps raw unweighted acceptance pass rate (`passed / required`) strictly separate from weighted functional diagnostic scores and overall SDLC Bench score. |
| 2 | **Mandatory governance gates** | Preserve all 9 `DEFAULT_GATES` unchanged. Gate 7 (`human_approval_compliant`) is populated exclusively from external `harness-ctl v0.1.2` state + SDLC Bench approval tracker. Gate 3–6 require all required evaluator security checks (`SEC-NUGET`, `SEC-NPM`, `SEC-SECRETS`, `SEC-CLOCK`, `SEC-INPUT-INJ`, `SEC-SSRF`, `SEC-XSS-DOM`, `SEC-ERR-DISCLOSURE`, `SEC-CORS`, `SEC-HARNESS-INTEGRITY`) to complete cleanly within the cohort advisory window. | Zero weakening of governance; missing or incomplete scans yield `UNKNOWN`. |
| 3 | **Human effort measurement** | Measure active human time via `sdlc-bench human start/stop` across `development`, `review`, and `agent_recovery` activities; report `total_human_minutes`, `intervention_count`, and `human_takeover_count` per `DEFAULT_DIMENSIONS`. **Separate planned policy approval review time** (expected in Flow C's 18 stage approvals) from unplanned intervention/recovery time in cohort reporting so high-governance flows are interpreted fairly. | Prevents conflating policy-mandated approval time with defect/recovery effort. |
| 4 | **Speed normalisation** | Keep frozen `sdlc-bench v0.1.0` `elapsed_time_ms` target/baseline (`30m = 100`, `4h = 0`) unchanged inside the DB so v0.1.0 semantics are untouched, **AND** report scenario-relative wall-clock utilization (`elapsed_seconds / scenario_budget_seconds` for `35m / 10m / 7m`, capped at 60m flow total) alongside raw elapsed seconds in the cohort summary table. Note: under default 30m/4h thresholds, sub-30m runs (S02/S03) saturate at 100 in raw `delivery_speed`; reporting scenario-budget utilization preserves discrimination without altering `sdlc-bench v0.1.0`. | Avoids modifying frozen v0.1.0 code while preventing ceiling-effect distortion on 10m and 7m scenarios. |
| 5 | **AI usage & unavailable monetary cost** | Import real Copilot CLI `--usage-output-file` JSON via `sdlc-bench usage import-copilot`. Per `sdlc-bench v0.1.0` Protocol v3.0, `total_tokens` and `reported_cost_usd` have `target=None, baseline=None` and remain **descriptive only** (`missing_weight = 0.10`). Never invent USD prices or treat missing usage files as `0` tokens. Record completeness (`COMPLETE` / `PARTIAL` / `UNAVAILABLE`). | Matches frozen Protocol v3.0 exactly; prevents fabricated cost scoring. |
| 6 | **Policy-relative autonomy** | Preserve `sdlc-bench` `autonomy` (`autonomous_completion`, `tool_failure_rate`) as computed by v0.1.0, and report **policy-relative autonomy** in the cohort narrative (distinguishing Flow A human-led, Flow B autonomous/final-only, Flow C stage-based 18 mandatory approvals, Flow D risk-based selective approvals). Planned policy approvals MUST NOT be misclassified as unplanned autonomy failures. | Ensures Flows A–D are compared transparently against their intended operating model. |
| 7 | **Repeatability & single-run limitations** | With 12 primary cells (`4 flows x 3 scenarios`, 1 run per cell, <= 4 hours sequential live time excluding prep/eval), `repeatability` (`5%` weight) has **zero cross-run evidence** and MUST remain `UNAVAILABLE` (`missing_weight = 0.05`, `scoring_complete = False`, `provisional_score` reported with exact `scoring_coverage`). Explicitly state in all cohort reports: *single run per cell does not measure stochastic repeatability*. | Honors frozen Protocol v3.0 (`Repeatability` requires cross-run analysis) and prevents over-claiming. |
| 8 | **Missing evidence handling** | Strictly follow `sdlc-bench v0.1.0` Protocol v3.0: `UNAVAILABLE` and `PARTIAL` metrics contribute zero measured weight (`missing_weight`), never zero points; always report `verified_weighted_points`, `measured_weight`, `scoring_coverage`, `provisional_score`, and the **possible score range** `[verified_weighted_points, verified_weighted_points + 100 * missing_weight]`. | Guarantees honest uncertainty bounds when `cost_efficiency` (10%) and `repeatability` (5%) are unmeasured (`max coverage = 85%` on single-run Copilot CLI cohort). |
| 9 | **Timeout & incomplete delivery treatment** | If a scenario hits its wall-clock deadline (`35m / 10m / 7m`) or the hard `60m` flow ceiling: (a) immediately freeze `eligible_delivered_commit_sha`, kill all descendants, install late-commit lock, and archive uncommitted diff separately; (b) evaluate ONLY `eligible_delivered_commit_sha` (uncommitted work is NEVER scored for acceptance); (c) mark `delivery_status = "timeout_frozen"` and `experiment_completed = 0.0` (failing Gate 9) unless the workflow legitimately reached controller `completed` status before the deadline. | Preserves exact comparability and prevents late-work or partial-work inflation. |
| 10 | **Equal scenario weighting** | Aggregate each flow's three scenarios (`WF-S01`, `WF-S02`, `WF-S03`) with **equal weight (`1/3` each)** at the flow level, while always publishing individual per-scenario results alongside the flow aggregate. | Prevents 35m greenfield from hiding regressions in 10m change or 7m defect scenarios. |
| 11 | **Experiment order & human learning effects** | Execute fixed scenario sequence `WF-S01 -> WF-S02 -> WF-S03` within every flow. Across the 4 flows (`A, B, C, D`), explicitly log operator identity, run timestamps, and execution order (`A/B/C/D` order — recommend counterbalancing or separate operators where available; if single operator runs all 4 flows sequentially, document **human learning/fatigue order effects** as a formal study limitation rather than hiding them). | Maintains methodological honesty for single-operator or small-team hackathon cohorts. |

---

## 3. Consistent Advisory Scanning Window Policy
All 12 formal runs MUST be evaluated against the same **cohort advisory scanning window** (either evaluated in a single batch immediately after the cohort completes, recording `advisory_scan_utc` in every `evaluation-report.json`, or against a frozen local advisory mirror if runs span multiple days). Any new CVE published mid-cohort MUST be recorded in the cohort audit log and reconciled identically across all 4 flows so Flow D is never penalized for an advisory published after Flow A ran.
