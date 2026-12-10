"""Lightweight runtime orchestrator wrapping the deterministic workflow controller.

Automates mechanical stage execution, Copilot usage capture, structured handoff
extraction/validation, submission, and permitted progression while strictly
preserving human approval gates and external persistent state.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from controller.runner import (
    RunnerError,
    build_copilot_command,
    format_shell_command,
    invoke_copilot_stage,
    load_usage_evidence,
    resolve_stage_agent,
)
from controller.workflow import (
    ALLOWED_HANDOFF_STATUSES,
    REQUIRED_HANDOFF_FIELDS,
    HandoffValidationError,
    SecurityBlockerError,
    StaleApprovalError,
    WorkflowError,
    _assert_state_outside_workspace,
    advance_stage,
    load_state,
    save_state,
    submit_stage,
    validate_handoff,
)

StageExecutor = Callable[..., dict[str, Any]]

MAX_MALFORMED_HANDOFF_RETRIES = 2

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", re.IGNORECASE)


class OrchestrationError(WorkflowError):
    """Raised when automated orchestration encounters an unrecoverable error."""


def _utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _default_artifacts_dir(state_path: Path, run_id: str) -> Path:
    return state_path.resolve().parent / f"{run_id}-artifacts"


def _build_stage_prompt(
    *,
    stage: str,
    agent_role: str | None,
    task_prompt: str,
    harness_mode: str,
    previous_summary: str | None = None,
    validation_error: str | None = None,
) -> str:
    role_hint = agent_role or "human"
    allowed_statuses = ", ".join(f'"{s}"' for s in sorted(ALLOWED_HANDOFF_STATUSES))
    example_handoff = json.dumps(
        {
            "stage": stage,
            "agent_role": role_hint,
            "status": "completed",
            "summary": f"Completed {stage} stage work.",
            "files_changed": ["path/to/file.py"],
            "checks_run": ["pytest:pass"],
            "open_risks": [],
        },
        indent=2,
    )
    lines = [
        f"Task: {task_prompt}",
        f"Active SDLC stage: {stage} (mode: {harness_mode}, agent_role: {role_hint}).",
    ]
    if previous_summary:
        lines.append(f"Previous stage summary: {previous_summary}")
    if validation_error:
        lines.extend(
            [
                "",
                "CORRECTION REQUIRED — your previous handoff failed strict schema validation:",
                f"Validation error: {validation_error}",
                "Fix the handoff JSON so it strictly satisfies the schema below.",
                "",
            ]
        )
    lines.extend(
        [
            "Perform only the work appropriate for this stage in the repository.",
            "When finished, include a single fenced ```json``` block containing a valid "
            "handoff object matching shared/handoff-schema.yaml.",
            "Required fields: " + ", ".join(REQUIRED_HANDOFF_FIELDS) + ".",
            "Optional list fields: risk_triggers, security_findings.",
            f"Permitted status enum values (ONLY these three): {allowed_statuses}.",
            'IMPORTANT: "status": "completed" means you have completed your assigned stage work; '
            "it does NOT mean human approval has been granted. Human approval is exclusively "
            'controlled by the external controller. NEVER use "complete", "needs_approval", '
            '"needs_human_approval", "awaiting_approval", or "approved".',
            f'Set "stage": "{stage}" and "agent_role": "{role_hint}".',
            "Do not fabricate test results or claim approvals.",
            "Valid JSON handoff example:",
            "```json",
            example_handoff,
            "```",
        ]
    )
    return "\n".join(lines)


def _extract_candidate_texts(raw_stdout: str) -> list[str]:
    """Collect candidate text payloads from raw stdout or Copilot JSON/NDJSON envelopes."""
    stripped = raw_stdout.strip()
    if not stripped:
        return []

    candidates: list[str] = [stripped]

    # Single JSON object (could be a direct handoff or a Copilot CLI JSON wrapper)
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            for key in ("result", "response", "content", "message", "text", "output"):
                val = parsed.get(key)
                if isinstance(val, str) and val.strip():
                    candidates.append(val.strip())
                elif isinstance(val, dict):
                    candidates.append(json.dumps(val))
    except json.JSONDecodeError:
        pass

    # NDJSON lines (Copilot CLI streaming JSON output)
    for line in reversed(stripped.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            candidates.append(line)
            for key in ("result", "response", "content", "message", "text", "output"):
                val = obj.get(key)
                if isinstance(val, str) and val.strip():
                    candidates.append(val.strip())
                elif isinstance(val, dict):
                    candidates.append(json.dumps(val))
            data = obj.get("data")
            if isinstance(data, dict):
                for key in ("content", "message", "text", "result"):
                    val = data.get(key)
                    if isinstance(val, str) and val.strip():
                        candidates.append(val.strip())

    return candidates


def extract_handoff_from_output(raw_stdout: str, *, expected_stage: str) -> dict[str, Any]:
    """Extract and validate a structured handoff JSON object from Copilot CLI stdout.

    Never fabricates a handoff. Raises HandoffValidationError if missing or malformed.
    """
    candidates = _extract_candidate_texts(raw_stdout)
    if not candidates:
        raise HandoffValidationError(
            f"Empty output from stage '{expected_stage}'; no structured handoff found"
        )

    last_error: str = "no JSON handoff object found in stage output"

    for text in candidates:
        # 1. Fenced ```json ... ``` blocks (prefer last block in output)
        fenced = _FENCED_JSON_RE.findall(text)
        for block in reversed(fenced):
            try:
                obj = json.loads(block)
            except json.JSONDecodeError as exc:
                last_error = f"invalid JSON in fenced block: {exc}"
                continue
            try:
                return validate_handoff(obj, expected_stage=expected_stage)
            except HandoffValidationError as exc:
                last_error = str(exc)

        # 2. Direct JSON object
        if text.startswith("{") and text.endswith("}"):
            try:
                obj = json.loads(text)
            except json.JSONDecodeError as exc:
                last_error = f"invalid JSON object: {exc}"
                continue
            if isinstance(obj, dict) and any(k in obj for k in REQUIRED_HANDOFF_FIELDS):
                try:
                    return validate_handoff(obj, expected_stage=expected_stage)
                except HandoffValidationError as exc:
                    last_error = str(exc)

    raise HandoffValidationError(
        f"Failed to extract valid handoff for stage '{expected_stage}': {last_error}"
    )


def _record_usage_entry(
    state_path: Path,
    *,
    stage: str,
    attempt: int,
    agent: str | None,
    usage_file: Path,
    output_file: Path,
    usage_evidence: dict[str, Any],
) -> None:
    state = load_state(state_path)
    records = state.setdefault("usage_records", [])
    records.append(
        {
            "timestamp": datetime.now(UTC).isoformat(),
            "stage": stage,
            "attempt": attempt,
            "agent": agent,
            "usage_file": str(usage_file),
            "output_file": str(output_file),
            "status": usage_evidence["status"],
            "usage": usage_evidence["usage"],
        }
    )
    save_state(state_path, state)


def _previous_stage_summary(state: dict[str, Any]) -> str | None:
    idx = int(state["current_stage_index"])
    if idx <= 0:
        return None
    prev_stage = state["stages"][idx - 1]
    prev_handoff = (state["stage_states"].get(prev_stage) or {}).get("handoff")
    if isinstance(prev_handoff, dict):
        summary = prev_handoff.get("summary")
        if isinstance(summary, str) and summary.strip():
            return f"[{prev_stage}] {summary.strip()}"
    return None


def _last_stage_validation_error(state: dict[str, Any], stage: str) -> str | None:
    """Return the most recent persisted validation error for a stage (v0.1.1+ compatible)."""
    entry = state["stage_states"].get(stage) or {}
    direct = entry.get("last_validation_error")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    for event in reversed(state.get("history", [])):
        if event.get("stage") != stage:
            continue
        if event.get("event") == "stage_submitted":
            return None
        if event.get("event") == "stage_handoff_malformed":
            err = event.get("error")
            if isinstance(err, str) and err.strip():
                return err.strip()
    return None


def _next_execution_attempt(state_path: Path, stage: str) -> int:
    """Increment and persist the monotonic per-stage execution attempt counter."""
    state = load_state(state_path)
    entry = state["stage_states"][stage]
    prior_hist = sum(
        1
        for ev in state.get("history", [])
        if ev.get("stage") == stage
        and ev.get("event")
        in {"stage_execution_failed", "stage_handoff_malformed", "stage_submitted"}
    )
    current = max(
        int(entry.get("execution_attempts", 0)),
        int(entry.get("attempt", 0)),
        prior_hist,
    )
    next_attempt = current + 1
    entry["execution_attempts"] = next_attempt
    save_state(state_path, state)
    return next_attempt


def orchestrate_run(
    state_path: Path,
    *,
    task_prompt: str | None = None,
    artifacts_dir: Path | None = None,
    executor: StageExecutor | None = None,
    max_stages: int | None = None,
    max_malformed_retries: int = MAX_MALFORMED_HANDOFF_RETRIES,
) -> dict[str, Any]:
    """Run or resume a workflow until completion, human approval gate, or error.

    - Never auto-approves on behalf of a human.
    - Uses identical logic for C and D; behavior differs strictly by approval policy.
    - Persists usage evidence, raw outputs, and handoffs outside the workspace.
    """
    resolved_state = state_path.resolve()
    state = load_state(resolved_state)
    workspace_dir = Path(state["workspace_dir"]).resolve()

    resolved_artifacts = (
        artifacts_dir.resolve()
        if artifacts_dir is not None
        else _default_artifacts_dir(resolved_state, state["run_id"])
    )
    _assert_state_outside_workspace(resolved_artifacts, workspace_dir)

    if task_prompt is not None and task_prompt.strip():
        state["task_prompt"] = task_prompt.strip()
        save_state(resolved_state, state)

    effective_prompt = state.get("task_prompt")
    run_executor = executor if executor is not None else invoke_copilot_stage

    stages_processed = 0
    executed_stages: list[str] = []

    while True:
        state = load_state(resolved_state)
        if state["status"] == "completed":
            return {
                "outcome": "completed",
                "run_id": state["run_id"],
                "harness_id": state["harness_id"],
                "policy_mode": state["policy"]["mode"],
                "executed_stages": executed_stages,
                "state_path": str(resolved_state),
                "artifacts_dir": str(resolved_artifacts),
            }

        idx = int(state["current_stage_index"])
        stages = state["stages"]
        if idx < 0 or idx >= len(stages):
            raise OrchestrationError(f"Invalid current_stage_index: {idx}")

        stage = stages[idx]
        entry = state["stage_states"][stage]
        stage_status = entry["status"]

        # 1. Already awaiting human approval -> pause cleanly.
        if stage_status == "awaiting_approval":
            evaluation = entry.get("risk_evaluation") or {}
            return {
                "outcome": "paused_for_approval",
                "run_id": state["run_id"],
                "harness_id": state["harness_id"],
                "policy_mode": state["policy"]["mode"],
                "stage": stage,
                "artifact_digest": entry.get("artifact_digest"),
                "matched_triggers": evaluation.get("matched_triggers", []),
                "reasons": evaluation.get("reasons", []),
                "executed_stages": executed_stages,
                "state_path": str(resolved_state),
                "artifacts_dir": str(resolved_artifacts),
                "next_action": (
                    f"harness-ctl run-approve --state {resolved_state} --stage {stage} "
                    f"--approver <operator> --decision approved --reason <reason>"
                ),
            }

        # 2. Already approved or submitted (low-risk) -> advance via deterministic controller.
        if stage_status in {"approved", "submitted"}:
            try:
                advance_stage(resolved_state)
            except StaleApprovalError as exc:
                return {
                    "outcome": "paused_stale_approval",
                    "run_id": state["run_id"],
                    "harness_id": state["harness_id"],
                    "stage": stage,
                    "error": str(exc),
                    "executed_stages": executed_stages,
                    "state_path": str(resolved_state),
                    "next_action": (
                        f"harness-ctl run-rework --state {resolved_state} --stage {stage} "
                        f"--reason 'Re-run after workspace changes'"
                    ),
                }
            except SecurityBlockerError as exc:
                return {
                    "outcome": "paused_security_blocker",
                    "run_id": state["run_id"],
                    "harness_id": state["harness_id"],
                    "stage": stage,
                    "error": str(exc),
                    "executed_stages": executed_stages,
                    "state_path": str(resolved_state),
                    "next_action": (
                        f"harness-ctl run-rework --state {resolved_state} "
                        f"--stage security_review --reason 'Remediate security findings'"
                    ),
                }
            continue

        # 3. Blocked or rejected -> pause for human intervention/rework.
        if stage_status in {"blocked", "rejected"}:
            return {
                "outcome": "paused_for_intervention",
                "run_id": state["run_id"],
                "harness_id": state["harness_id"],
                "stage": stage,
                "stage_status": stage_status,
                "executed_stages": executed_stages,
                "state_path": str(resolved_state),
                "next_action": (
                    f"harness-ctl run-rework --state {resolved_state} --stage {stage} "
                    f"--reason 'Address review/blocker feedback'"
                ),
            }

        # 4. Pending stage -> execute!
        if max_stages is not None and stages_processed >= max_stages:
            return {
                "outcome": "paused_max_stages",
                "run_id": state["run_id"],
                "harness_id": state["harness_id"],
                "stage": stage,
                "executed_stages": executed_stages,
                "state_path": str(resolved_state),
            }

        if not effective_prompt:
            raise OrchestrationError(
                "No task prompt recorded for this run. Supply --prompt on initial run."
            )

        # Harness A (human_led): never simulate; provide exact interactive Copilot CLI command.
        if state["harness_mode"] == "human_led":
            usage_dir = resolved_artifacts / "usage"
            usage_dir.mkdir(parents=True, exist_ok=True)
            attempt = int(entry["attempt"]) + 1
            unique = f"{stage}-attempt{attempt}-{_utc_stamp()}-{uuid.uuid4().hex[:8]}"
            usage_file = usage_dir / f"{unique}.json"
            cmd = build_copilot_command(
                workspace_dir=workspace_dir,
                prompt=effective_prompt,
                agent=None,
                interactive=True,
                usage_output_file=usage_file,
            )
            return {
                "outcome": "paused_human_led",
                "run_id": state["run_id"],
                "harness_id": state["harness_id"],
                "stage": stage,
                "usage_file": str(usage_file),
                "interactive_command": format_shell_command(cmd),
                "state_path": str(resolved_state),
                "next_action": (
                    "Run the interactive command above, then submit a handoff with "
                    "harness-ctl run-submit, approve with run-approve, and advance."
                ),
            }

        agent = resolve_stage_agent(state["harness_mode"], state["agents"], stage)
        usage_dir = resolved_artifacts / "usage"
        outputs_dir = resolved_artifacts / "outputs"
        handoffs_dir = resolved_artifacts / "handoffs"
        for d in (usage_dir, outputs_dir, handoffs_dir):
            d.mkdir(parents=True, exist_ok=True)

        # Carry forward any prior validation error for manual recovery, and persist
        # automatic retry budget so repeated resumes cannot reset retries indefinitely.
        validation_error = _last_stage_validation_error(state, stage)
        retries_used = int(entry.get("malformed_handoff_retries_used", 0))
        handoff: dict[str, Any] | None = None
        handoff_file: Path | None = None

        while True:
            attempt = _next_execution_attempt(resolved_state, stage)
            unique = f"{stage}-attempt{attempt}-{_utc_stamp()}-{uuid.uuid4().hex[:8]}"
            usage_file = usage_dir / f"{unique}.json"
            output_file = outputs_dir / f"{unique}.stdout.txt"
            handoff_file = handoffs_dir / f"{unique}.handoff.json"

            prompt = _build_stage_prompt(
                stage=stage,
                agent_role=agent,
                task_prompt=effective_prompt,
                harness_mode=state["harness_mode"],
                previous_summary=_previous_stage_summary(state),
                validation_error=validation_error,
            )

            try:
                exec_result = run_executor(
                    workspace_dir=workspace_dir,
                    prompt=prompt,
                    agent=agent,
                    usage_output_file=usage_file,
                )
            except RunnerError as exc:
                usage_evidence = load_usage_evidence(usage_file)
                _record_usage_entry(
                    resolved_state,
                    stage=stage,
                    attempt=attempt,
                    agent=agent,
                    usage_file=usage_file,
                    output_file=output_file,
                    usage_evidence=usage_evidence,
                )
                state = load_state(resolved_state)
                state["history"].append(
                    {
                        "timestamp": datetime.now(UTC).isoformat(),
                        "event": "stage_execution_failed",
                        "stage": stage,
                        "attempt": attempt,
                        "agent": agent,
                        "error": str(exc),
                        "usage_status": usage_evidence["status"],
                    }
                )
                save_state(resolved_state, state)
                return {
                    "outcome": "failed_invocation",
                    "run_id": state["run_id"],
                    "harness_id": state["harness_id"],
                    "stage": stage,
                    "attempt": attempt,
                    "agent": agent,
                    "error": str(exc),
                    "usage_evidence": usage_evidence,
                    "executed_stages": executed_stages,
                    "state_path": str(resolved_state),
                }

            raw_stdout = str(exec_result.get("stdout", ""))
            output_file.write_text(raw_stdout, encoding="utf-8")
            usage_evidence = exec_result.get("usage_evidence") or load_usage_evidence(usage_file)
            _record_usage_entry(
                resolved_state,
                stage=stage,
                attempt=attempt,
                agent=agent,
                usage_file=usage_file,
                output_file=output_file,
                usage_evidence=usage_evidence,
            )

            try:
                handoff = extract_handoff_from_output(raw_stdout, expected_stage=stage)
                break
            except HandoffValidationError as exc:
                validation_error = str(exc)
                state = load_state(resolved_state)
                stage_entry = state["stage_states"][stage]
                stage_entry["last_validation_error"] = validation_error
                stage_entry["malformed_handoff_count"] = (
                    int(stage_entry.get("malformed_handoff_count", 0)) + 1
                )
                state["history"].append(
                    {
                        "timestamp": datetime.now(UTC).isoformat(),
                        "event": "stage_handoff_malformed",
                        "stage": stage,
                        "attempt": attempt,
                        "retry_number": retries_used,
                        "agent": agent,
                        "output_file": str(output_file),
                        "error": validation_error,
                    }
                )
                save_state(resolved_state, state)
                if retries_used < max_malformed_retries:
                    retries_used += 1
                    stage_entry["malformed_handoff_retries_used"] = retries_used
                    save_state(resolved_state, state)
                    continue
                stage_entry["malformed_handoff_retries_used"] = retries_used
                save_state(resolved_state, state)
                return {
                    "outcome": "failed_malformed_handoff",
                    "run_id": state["run_id"],
                    "harness_id": state["harness_id"],
                    "stage": stage,
                    "attempt": attempt,
                    "retries_attempted": retries_used,
                    "agent": agent,
                    "output_file": str(output_file),
                    "error": validation_error,
                    "usage_evidence": usage_evidence,
                    "executed_stages": executed_stages,
                    "state_path": str(resolved_state),
                }

        assert handoff is not None and handoff_file is not None
        handoff_file.write_text(
            json.dumps(handoff, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        state = load_state(resolved_state)
        state["stage_states"][stage]["last_validation_error"] = None
        state["stage_states"][stage]["malformed_handoff_retries_used"] = 0
        save_state(resolved_state, state)
        submit_stage(resolved_state, stage=stage, handoff=handoff)
        executed_stages.append(stage)
        stages_processed += 1
        # Loop around: next iteration inspects submitted/awaiting_approval/blocked status
        # and either pauses for human approval/intervention or advances automatically.
