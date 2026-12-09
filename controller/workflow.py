"""Deterministic SDLC workflow controller with trusted external run state.

Isolation note:
    The controller enforces that its persistent JSON state file resides outside the
    agent-writable application workspace directory. Path separation alone is NOT a
    kernel security boundary: a shell-capable agent running under the same OS user
    could still access sibling paths unless OS-level isolation (separate UID/file
    permissions, container mounts, or sandboxed execution) is applied.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from controller.config import load_approval_policy, load_manifest
from controller.risk import evaluate_stage_approval

REQUIRED_HANDOFF_FIELDS = (
    "stage",
    "agent_role",
    "status",
    "summary",
    "files_changed",
    "checks_run",
    "open_risks",
)
ALLOWED_HANDOFF_STATUSES = frozenset({"completed", "blocked", "needs_rework"})
_IGNORED_DIGEST_DIRS = frozenset({".git", "__pycache__", ".venv", ".pytest_cache", ".ruff_cache"})


class WorkflowError(RuntimeError):
    """Base error for workflow controller violations."""


class IsolationError(WorkflowError):
    """Raised when trusted controller state is placed inside the agent-writable workspace."""


class InvalidTransitionError(WorkflowError):
    """Raised on out-of-order, skipped, or otherwise invalid stage transitions."""


class HandoffValidationError(WorkflowError):
    """Raised when a stage handoff fails schema validation."""


class ApprovalRequiredError(WorkflowError):
    """Raised when stage progression is attempted without a valid required approval."""


class StaleApprovalError(WorkflowError):
    """Raised when workspace artifacts or commits changed after review/approval."""


class SelfApprovalError(WorkflowError):
    """Raised when an agent or non-human actor attempts to approve a stage."""


class SecurityBlockerError(WorkflowError):
    """Raised when unresolved high or critical security findings block release."""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _assert_state_outside_workspace(state_path: Path, workspace_dir: Path) -> None:
    resolved_state = state_path.resolve()
    resolved_workspace = workspace_dir.resolve()
    if resolved_state == resolved_workspace or resolved_state.is_relative_to(resolved_workspace):
        raise IsolationError(
            f"Trusted controller state '{resolved_state}' must reside outside "
            f"agent-writable workspace '{resolved_workspace}'"
        )


def _git_head_commit(workspace_dir: Path) -> str | None:
    git_dir = workspace_dir / ".git"
    if not git_dir.exists():
        return None
    proc = subprocess.run(
        ["git", "-C", str(workspace_dir), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def compute_artifact_digest(
    workspace_dir: Path,
    handoff: dict[str, Any] | None = None,
) -> str:
    """Compute a deterministic SHA-256 digest of workspace files, git HEAD, and handoff."""
    resolved = workspace_dir.resolve()
    if not resolved.is_dir():
        raise WorkflowError(f"Workspace directory does not exist: {resolved}")

    hasher = hashlib.sha256()
    head = _git_head_commit(resolved)
    hasher.update(f"git_head:{head or 'none'}\n".encode())

    files: list[Path] = []
    for root, dirs, filenames in os.walk(resolved):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORED_DIGEST_DIRS)
        root_path = Path(root)
        for name in sorted(filenames):
            files.append(root_path / name)

    for file_path in sorted(files, key=lambda p: p.relative_to(resolved).as_posix()):
        rel = file_path.relative_to(resolved).as_posix()
        file_hash = hashlib.sha256(file_path.read_bytes()).hexdigest()
        hasher.update(f"file:{rel}:{file_hash}\n".encode())

    if handoff is not None:
        canonical = json.dumps(handoff, sort_keys=True, separators=(",", ":"))
        hasher.update(f"handoff:{hashlib.sha256(canonical.encode()).hexdigest()}\n".encode())

    return hasher.hexdigest()


def validate_handoff(handoff: Any, expected_stage: str) -> dict[str, Any]:
    """Validate a structured agent handoff payload against shared/handoff-schema.yaml."""
    if not isinstance(handoff, dict):
        raise HandoffValidationError("Handoff payload must be a JSON/YAML object")

    missing = [field for field in REQUIRED_HANDOFF_FIELDS if field not in handoff]
    if missing:
        raise HandoffValidationError(f"Handoff missing required fields: {', '.join(missing)}")

    if handoff["stage"] != expected_stage:
        raise HandoffValidationError(
            f"Handoff stage '{handoff['stage']}' does not match expected stage '{expected_stage}'"
        )

    if not isinstance(handoff["agent_role"], str) or not handoff["agent_role"].strip():
        raise HandoffValidationError("Handoff 'agent_role' must be a non-empty string")

    if handoff["status"] not in ALLOWED_HANDOFF_STATUSES:
        raise HandoffValidationError(
            f"Handoff status '{handoff['status']}' must be one of "
            f"{sorted(ALLOWED_HANDOFF_STATUSES)}"
        )

    if not isinstance(handoff["summary"], str) or not handoff["summary"].strip():
        raise HandoffValidationError("Handoff 'summary' must be a non-empty string")

    for list_field in ("files_changed", "checks_run", "open_risks"):
        if not isinstance(handoff[list_field], list):
            raise HandoffValidationError(f"Handoff '{list_field}' must be a list")

    return dict(handoff)


def save_state(state_path: Path, state: dict[str, Any]) -> None:
    workspace_dir = Path(state["workspace_dir"])
    _assert_state_outside_workspace(state_path, workspace_dir)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_path.with_suffix(state_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp_path, state_path)


def load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.is_file():
        raise WorkflowError(f"Run state file not found: {state_path}")
    data = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "workspace_dir" not in data:
        raise WorkflowError(f"Invalid run state file: {state_path}")
    _assert_state_outside_workspace(state_path, Path(data["workspace_dir"]))
    return data


def _current_stage(state: dict[str, Any]) -> str | None:
    idx = state["current_stage_index"]
    stages = state["stages"]
    if idx < 0 or idx >= len(stages):
        return None
    return str(stages[idx])


def _unresolved_security_blockers(state: dict[str, Any]) -> list[dict[str, str]]:
    blockers: list[dict[str, str]] = []
    for stage_id in ("security_review", "release"):
        entry = state["stage_states"].get(stage_id)
        if not entry:
            continue
        stage_blockers = entry.get("security_blockers", [])
        if stage_blockers:
            blockers.extend(stage_blockers)
    return blockers


def init_run(
    *,
    manifest_path: Path,
    workspace_dir: Path,
    state_path: Path,
    run_id: str,
    repo_root: Path | None = None,
    policy_path: Path | None = None,
) -> dict[str, Any]:
    """Initialize a new persistent workflow run with state stored outside workspace_dir."""
    resolved_workspace = workspace_dir.resolve()
    resolved_workspace.mkdir(parents=True, exist_ok=True)
    _assert_state_outside_workspace(state_path, resolved_workspace)

    resolved_manifest = manifest_path.resolve()
    base_root = (
        repo_root.resolve() if repo_root is not None else resolved_manifest.parent.parent.parent
    )
    manifest = load_manifest(resolved_manifest, repo_root=repo_root)
    resolved_policy = (
        policy_path.resolve()
        if policy_path is not None
        else (base_root / manifest["approval_policy"]).resolve()
    )
    policy = load_approval_policy(resolved_policy)

    agent_names = [Path(rel).name.removesuffix(".agent.md") for rel in manifest["agents"]]
    stage_states = {
        stage: {
            "status": "pending",
            "attempt": 0,
            "handoff": None,
            "artifact_digest": None,
            "risk_evaluation": None,
            "security_blockers": [],
            "approval": None,
        }
        for stage in manifest["stages"]
    }

    state: dict[str, Any] = {
        "schema_version": "1.0",
        "run_id": run_id,
        "harness_id": manifest["id"],
        "harness_version": manifest["version"],
        "harness_mode": manifest["mode"],
        "agents": agent_names,
        "manifest_path": str(resolved_manifest),
        "policy_path": str(resolved_policy),
        "policy": policy,
        "workspace_dir": str(resolved_workspace),
        "stages": list(manifest["stages"]),
        "current_stage_index": 0,
        "status": "in_progress",
        "stage_states": stage_states,
        # Observational audit log only; enforcement relies strictly on structured state checks.
        "history": [
            {
                "timestamp": _utc_now(),
                "event": "run_initialized",
                "harness_id": manifest["id"],
                "policy_mode": policy["mode"],
            }
        ],
    }
    save_state(state_path, state)
    return state


def submit_stage(
    state_path: Path,
    *,
    stage: str,
    handoff: dict[str, Any],
) -> dict[str, Any]:
    """Validate and record a stage handoff, computing artifact digest and risk evaluation."""
    state = load_state(state_path)
    if state["status"] == "completed":
        raise InvalidTransitionError("Workflow run is already completed")

    active_stage = _current_stage(state)
    if active_stage is None or stage != active_stage:
        raise InvalidTransitionError(
            f"Cannot submit stage '{stage}'; active stage is '{active_stage}'"
        )

    validated = validate_handoff(handoff, expected_stage=stage)
    workspace_dir = Path(state["workspace_dir"])
    digest = compute_artifact_digest(workspace_dir, handoff=validated)
    evaluation = evaluate_stage_approval(
        stage=stage,
        policy=state["policy"],
        handoff=validated,
        workspace_dir=workspace_dir,
    )

    stage_entry = state["stage_states"][stage]
    stage_entry["attempt"] = int(stage_entry["attempt"]) + 1
    stage_entry["handoff"] = validated
    stage_entry["artifact_digest"] = digest
    stage_entry["risk_evaluation"] = evaluation
    stage_entry["security_blockers"] = evaluation["security_blockers"]
    stage_entry["approval"] = None  # Any new submission invalidates prior approvals.

    if validated["status"] == "blocked":
        stage_entry["status"] = "blocked"
        state["status"] = "blocked"
    elif validated["status"] == "needs_rework":
        stage_entry["status"] = "rejected"
        state["status"] = "needs_rework"
    elif stage == "release" and _unresolved_security_blockers(state):
        stage_entry["status"] = "blocked"
        state["status"] = "blocked"
    elif evaluation["requires_approval"]:
        stage_entry["status"] = "awaiting_approval"
        state["status"] = "awaiting_approval"
    else:
        stage_entry["status"] = "submitted"
        state["status"] = "in_progress"

    state["history"].append(
        {
            "timestamp": _utc_now(),
            "event": "stage_submitted",
            "stage": stage,
            "attempt": stage_entry["attempt"],
            "handoff_status": validated["status"],
            "artifact_digest": digest,
            "requires_approval": evaluation["requires_approval"],
            "matched_triggers": evaluation["matched_triggers"],
            "security_blocker_count": len(evaluation["security_blockers"]),
        }
    )
    save_state(state_path, state)
    return state


def record_approval(
    state_path: Path,
    *,
    stage: str,
    approver: str,
    decision: str,
    approver_type: str = "human",
    expected_digest: str | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """Operator-controlled approval interface. Rejects agent self-approval and stale digests."""
    state = load_state(state_path)
    if state["status"] == "completed":
        raise InvalidTransitionError("Workflow run is already completed")

    active_stage = _current_stage(state)
    if active_stage is None or stage != active_stage:
        raise InvalidTransitionError(
            f"Cannot record approval for stage '{stage}'; active stage is '{active_stage}'"
        )

    if decision not in {"approved", "rejected"}:
        raise WorkflowError(f"Decision must be 'approved' or 'rejected', got '{decision}'")

    clean_approver = approver.strip()
    if not clean_approver:
        raise SelfApprovalError("Approver identity must be a non-empty human operator identifier")

    if approver_type.strip().lower() != "human":
        raise SelfApprovalError(
            f"Only human operators may approve stages; got approver_type='{approver_type}'"
        )

    stage_entry = state["stage_states"][stage]
    handoff = stage_entry.get("handoff")
    if handoff is None:
        raise InvalidTransitionError(f"Stage '{stage}' has no submitted handoff to review")

    disallowed_actors = {name.lower() for name in state.get("agents", [])}
    disallowed_actors.add(str(handoff.get("agent_role", "")).strip().lower())
    actor_lower = clean_approver.lower()
    if (
        actor_lower in disallowed_actors
        or actor_lower.startswith("agent:")
        or actor_lower.startswith("copilot")
    ):
        raise SelfApprovalError(
            f"Self-approval or agent approval is prohibited: '{clean_approver}'"
        )

    if decision == "approved" and stage == "release":
        blockers = _unresolved_security_blockers(state)
        if blockers:
            raise SecurityBlockerError(
                f"Cannot approve release while {len(blockers)} high/critical security "
                "finding(s) remain unresolved"
            )

    submitted_digest = stage_entry.get("artifact_digest")
    current_digest = compute_artifact_digest(Path(state["workspace_dir"]), handoff=handoff)
    if submitted_digest != current_digest:
        stage_entry["approval"] = None
        state["status"] = "needs_rework"
        save_state(state_path, state)
        raise StaleApprovalError(
            f"Workspace changed since stage '{stage}' was submitted "
            f"(submitted={submitted_digest[:12]}, current={current_digest[:12]})"
        )

    if expected_digest is not None and expected_digest != submitted_digest:
        raise StaleApprovalError(
            f"Provided digest '{expected_digest}' does not match stage '{stage}' "
            f"reviewed digest '{submitted_digest}'"
        )

    approval_record = {
        "stage": stage,
        "decision": decision,
        "approver": clean_approver,
        "approver_type": "human",
        "artifact_digest": submitted_digest,
        "timestamp": _utc_now(),
        "reason": reason,
    }
    stage_entry["approval"] = approval_record

    if decision == "approved":
        stage_entry["status"] = "approved"
        state["status"] = "in_progress"
    else:
        stage_entry["status"] = "rejected"
        state["status"] = "needs_rework"

    state["history"].append(
        {
            "timestamp": approval_record["timestamp"],
            "event": f"stage_{decision}",
            "stage": stage,
            "approver": clean_approver,
            "artifact_digest": submitted_digest,
            "reason": reason,
        }
    )
    save_state(state_path, state)
    return state


def request_rework(
    state_path: Path,
    *,
    stage: str,
    reason: str = "",
) -> dict[str, Any]:
    """Reset the active stage (or rewind to a completed earlier stage) for rework."""
    state = load_state(state_path)
    if state["status"] == "completed":
        raise InvalidTransitionError("Cannot rework a completed workflow run")

    stages = state["stages"]
    if stage not in stages:
        raise InvalidTransitionError(f"Unknown stage '{stage}'")

    target_idx = stages.index(stage)
    current_idx = state["current_stage_index"]
    if target_idx > current_idx:
        raise InvalidTransitionError(
            f"Cannot rework future stage '{stage}'; active stage is '{stages[current_idx]}'"
        )

    # Invalidate target stage and any downstream stages so stale approvals can never survive.
    for idx in range(target_idx, len(stages)):
        sid = stages[idx]
        entry = state["stage_states"][sid]
        entry["status"] = "pending"
        entry["approval"] = None
        if idx > target_idx:
            entry["handoff"] = None
            entry["artifact_digest"] = None
            entry["risk_evaluation"] = None
            entry["security_blockers"] = []

    state["current_stage_index"] = target_idx
    state["status"] = "needs_rework"
    state["history"].append(
        {
            "timestamp": _utc_now(),
            "event": "stage_rework_requested",
            "stage": stage,
            "reason": reason,
        }
    )
    save_state(state_path, state)
    return state


def advance_stage(
    state_path: Path,
    *,
    to_stage: str | None = None,
) -> dict[str, Any]:
    """Validate approvals, digest freshness, and security gates, then advance one stage."""
    state = load_state(state_path)
    if state["status"] == "completed":
        raise InvalidTransitionError("Workflow run is already completed")

    stages = state["stages"]
    idx = state["current_stage_index"]
    active_stage = _current_stage(state)
    if active_stage is None:
        raise InvalidTransitionError("No active stage to advance")

    expected_next = stages[idx + 1] if idx + 1 < len(stages) else None
    if to_stage is not None and to_stage != expected_next:
        raise InvalidTransitionError(
            f"Invalid transition from '{active_stage}' to '{to_stage}'; expected '{expected_next}'"
        )

    stage_entry = state["stage_states"][active_stage]
    handoff = stage_entry.get("handoff")
    if handoff is None:
        raise InvalidTransitionError(
            f"Cannot advance stage '{active_stage}' before a handoff is submitted"
        )
    if handoff["status"] != "completed":
        raise InvalidTransitionError(
            f"Cannot advance stage '{active_stage}' with handoff status '{handoff['status']}'"
        )

    if active_stage == "release":
        blockers = _unresolved_security_blockers(state)
        if blockers:
            stage_entry["status"] = "blocked"
            state["status"] = "blocked"
            save_state(state_path, state)
            raise SecurityBlockerError(
                f"Release blocked by {len(blockers)} unresolved high/critical security finding(s)"
            )

    current_digest = compute_artifact_digest(Path(state["workspace_dir"]), handoff=handoff)
    submitted_digest = stage_entry.get("artifact_digest")
    if current_digest != submitted_digest:
        stage_entry["status"] = "rejected"
        if stage_entry.get("approval") is not None:
            stage_entry["approval"]["stale"] = True
        state["status"] = "needs_rework"
        save_state(state_path, state)
        raise StaleApprovalError(
            f"Stage '{active_stage}' artifacts/commits changed after submission/approval "
            f"(reviewed={str(submitted_digest)[:12]}, current={current_digest[:12]})"
        )

    evaluation = stage_entry.get("risk_evaluation") or {}
    if evaluation.get("requires_approval"):
        approval = stage_entry.get("approval")
        if not approval:
            raise ApprovalRequiredError(
                f"Stage '{active_stage}' requires explicit human approval before progression"
            )
        if approval.get("decision") != "approved":
            raise ApprovalRequiredError(
                f"Stage '{active_stage}' approval decision is '{approval.get('decision')}'; "
                "rework required before progression"
            )
        if approval.get("approver_type") != "human":
            raise SelfApprovalError(f"Stage '{active_stage}' approval is not from a human operator")
        if approval.get("stage") != active_stage:
            raise ApprovalRequiredError(
                f"Approval is bound to stage '{approval.get('stage')}', not '{active_stage}'"
            )
        if approval.get("artifact_digest") != current_digest:
            raise StaleApprovalError(
                f"Approval digest mismatch for stage '{active_stage}'; re-approval required"
            )

    stage_entry["status"] = "completed"
    state["current_stage_index"] = idx + 1
    if state["current_stage_index"] >= len(stages):
        state["status"] = "completed"
    else:
        state["status"] = "in_progress"

    state["history"].append(
        {
            "timestamp": _utc_now(),
            "event": "stage_advanced",
            "from_stage": active_stage,
            "to_stage": expected_next,
            "artifact_digest": current_digest,
        }
    )
    save_state(state_path, state)
    return state
