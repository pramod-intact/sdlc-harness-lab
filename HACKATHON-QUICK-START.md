# WeatherFlow Lite — Hackathon quick start

Use this as your operator checklist alongside `WORK-LAPTOP-PILOT-RUNBOOK.md`. It is not a replacement for the deployment scripts. Do not execute the original runbook end-to-end until the blocking corrections below are addressed.

## 1. Before touching GitHub (5 minutes)

- [ ] Confirm the handover folder location on the work laptop.
- [ ] Confirm an approved separate Linux/Docker host (including approved WSL2 if available) that agents cannot access.
- [ ] Confirm the three formal snapshots and agent specifications are available there. They are separate from the three handover ZIPs.
- [ ] Confirm GitHub CLI authentication and access to all four repositories.

In Windows PowerShell, from the handover folder:

```powershell
Get-ChildItem -Name
Get-FileHash -Algorithm SHA256 -Path *.zip
 gh auth status
 gh codespace list
```

Compare the archive hashes with the original runbook Step 0.1. If the trusted host or formal assets are missing, stop formal deployment; use the existing calculator evidence for an explicitly rehearsal-only presentation if necessary.

## 2. Choose scope before starting any formal run

The hackathon clock is already running. Reserve 30 minutes for presentation and at least 35–45 minutes for evaluation (overlap evaluation with the second wave if possible). Prefer greenfield only across all four flows if time is tight. Keep the original 35-minute greenfield budget for every flow; do not retrospectively extend it for later flows. Record the reduced scenario scope as a protocol deviation.

| Order | Running Codespaces | Action |
|---|---|---|
| 1 | None | Stop your own historical rehearsal Codespaces in GitHub UI; never delete them. |
| 2 | C only | Build fresh environment; essential smoke and trusted containment checks. |
| 3 | A + B | Stop C first. Run identical chosen scenario scope in A and B. |
| 4 | None | Export and verify A/B evidence, then stop both. |
| 5 | C + D | Resume C only if clean and equivalent to fresh baseline; otherwise create fresh C. Evaluate A/B externally. |
| 6 | None | Export and verify C/D evidence, stop both, finish evaluation and presentation. |

Use https://github.com/codespaces to start/stop your own Codespaces. Closing a tab does not release a slot. Never start a third Codespace. Do not stop unrelated Codespaces automatically.

## 3. Deployment — original steps 0.1–1.3

After the corrections below, use Step 0.1 for branch preparation and review the two intended configuration changes before approving pushes. Use fresh experiment branches; do not alter historical rehearsal branches. Step 0.3 checks each fresh Codespace. Step 1.1 runs only on the trusted host. Step 1.2 is the smoke test; it must actually verify usage, correlation and containment, not just print PASS. Stop C before creating A+B (Step 1.3).

Expected pins: controller `d03854a1d2e96def6325d64c5d35ee823cf5f26b`; bench `79482ce926fa85db9db55e03f7a8b819e046e66a`; .NET 10.0.405; Node 22.24.0; npm 10.9.9; Python 3.12.16; uv 0.13.13.

## 4. Formal runs — original steps 2.1–2.5, after correction

Keep two agent terminals side by side. In wave 1, work with A while B runs autonomously. In wave 2, review C's mandatory stages and D's risk-based approvals. Never approve without reviewing. Stage only the current scenario, and never expose private evaluator files. Record actual start/end, approvals, recovery and timeout status. Export and verify each delivery before moving to another scenario or stopping a Codespace. Do not rerun a timed-out scenario to improve results.

## 5. Evaluation and presentation

Use the existing verified two-container isolated evaluator for EVERY submission, not the original runbook's single-container shortcut. Evaluate exact sealed SHAs, match evidence by run ID, and retain failed/unknown gates and missing metrics. Use frozen SDLC Bench outputs. Compare only common scenario cohorts; no definitive ranking from incomplete evidence. Report actual scope and deviations, not planned accomplishments.

## Blocking corrections for Cursor (one pass, no new development)

The uploaded runbook contains issues that make its current commands unsafe or unreliable for formal execution:

1. Phase 3 replaces the two-container evaluator with a single container containing hidden tests and untrusted application code, with network access. Remove that shortcut; use the existing isolated runner per submission and fail closed on isolation failure.
2. Phase 2 runs deadlines and sealing inside the privileged agent environment. `timeout` does not guarantee detached-process termination, and approval `read` calls are unbounded. Use the prepared external trusted orchestration/containment mechanism for actual runs, including approval waits, transitions and immutable external evidence. If it cannot be deployed, do not claim formal hard-stop compliance.
3. Phase 2.1 creates staging directories then deletes them. Correct order; ensure scenario destination exists. Use prepared snapshot transition logic rather than overlaying files on prior scenario work; do not swallow restore or baseline commit errors.
4. Choose identical scenario scope and budgets BEFORE wave 1. Do not retroactively change 35 minutes to 45 or 38. A reduced common cohort is acceptable if disclosed.
5. Use one shared deadline per wave from the trusted organiser, not separately computed timestamps. Ensure the overall hackathon deadline is based on remaining time, not a fresh four-hour clock.
6. Verify native Git/gh exit codes in PowerShell, avoid force-moving existing branches/tags, and stop only explicitly selected rehearsal Codespaces. Check all relevant active/transitional states and wait for capacity. Do not execute destructive rollback automatically.
7. Smoke assertions must verify correlation, usage completeness, deadline and external seal, not merely positive usage counts. Clean or recreate C before formal execution; ensure smoke history cannot influence it.
8. Verify evidence hashes, non-empty exports, exact run-ID/SHA association and frozen bench commit on evaluator host. Do not silently suppress import/evaluation failures or present missing token counts as zero. Generate results from actual observed outcomes.

## Final compact evidence to retain

For each flow/scenario: run ID, delivered SHA, status, elapsed/human time, approvals required/completed, usage completeness, unmatched events, ingestion failures, independent acceptance results, nine gate statuses, score coverage/range and any deviations. Keep raw restricted evidence on the approved trusted host.

If a blocker cannot be resolved in time, present the four verified calculator rehearsals as infrastructure results, not as WeatherFlow Lite performance results. Do not weaken isolation to meet the deadline.
