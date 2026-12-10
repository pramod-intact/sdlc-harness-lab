"""Unit tests for the deterministic SDLC workflow controller using temporary fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from controller.cli import main as cli_main
from controller.config import DEFAULT_RISK_TRIGGERS, SPECIALIST_STAGES
from controller.runner import (
    RunnerError,
    build_copilot_command,
    invoke_copilot_stage,
    load_usage_evidence,
)
from controller.workflow import (
    ApprovalRequiredError,
    HandoffValidationError,
    InvalidTransitionError,
    IsolationError,
    SecurityBlockerError,
    SelfApprovalError,
    StaleApprovalError,
    advance_stage,
    init_run,
    load_state,
    record_approval,
    request_rework,
    submit_stage,
)


def _write_yaml(path: Path, data: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def _make_fixture_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    agents_dir = repo / "agents"
    agents_dir.mkdir(parents=True, exist_ok=True)

    all_agents = [
        "autonomous-sdlc",
        "orchestrator",
        "analyst",
        "architect",
        "developer",
        "qa-engineer",
        "security-reviewer",
        "release-coordinator",
    ]
    for name in all_agents:
        (agents_dir / f"{name}.agent.md").write_text(
            f"---\nname: {name}\ndescription: {name} fixture\ntools: [read]\n---\n# {name}\n",
            encoding="utf-8",
        )

    _write_yaml(
        repo / "policies" / "approval-final-only.yaml",
        {"mode": "final_only", "mandatory_stages": ["release"], "risk_triggers": []},
    )
    _write_yaml(
        repo / "policies" / "approval-stage-based.yaml",
        {
            "mode": "stage_based",
            "mandatory_stages": list(SPECIALIST_STAGES),
            "risk_triggers": [],
        },
    )
    _write_yaml(
        repo / "policies" / "approval-risk-based.yaml",
        {
            "mode": "risk_based",
            "mandatory_stages": ["release"],
            "risk_triggers": list(DEFAULT_RISK_TRIGGERS),
        },
    )

    specialist_agents = [
        f"agents/{name}.agent.md"
        for name in (
            "orchestrator",
            "analyst",
            "architect",
            "developer",
            "qa-engineer",
            "security-reviewer",
            "release-coordinator",
        )
    ]

    _write_yaml(
        repo / "harnesses" / "A" / "manifest.yaml",
        {
            "id": "A",
            "version": "1.0.0",
            "mode": "human_led",
            "agents": [],
            "stages": ["release"],
            "approval_policy": "policies/approval-final-only.yaml",
        },
    )
    _write_yaml(
        repo / "harnesses" / "B" / "manifest.yaml",
        {
            "id": "B",
            "version": "1.0.0",
            "mode": "autonomous",
            "agents": ["agents/autonomous-sdlc.agent.md"],
            "stages": ["release"],
            "approval_policy": "policies/approval-final-only.yaml",
        },
    )
    _write_yaml(
        repo / "harnesses" / "C" / "manifest.yaml",
        {
            "id": "C",
            "version": "1.0.0",
            "mode": "specialist",
            "agents": specialist_agents,
            "stages": list(SPECIALIST_STAGES),
            "approval_policy": "policies/approval-stage-based.yaml",
        },
    )
    _write_yaml(
        repo / "harnesses" / "D" / "manifest.yaml",
        {
            "id": "D",
            "version": "1.0.0",
            "mode": "specialist",
            "agents": specialist_agents,
            "stages": list(SPECIALIST_STAGES),
            "approval_policy": "policies/approval-risk-based.yaml",
        },
    )
    return repo


def _handoff(
    stage: str,
    *,
    agent_role: str = "developer",
    status: str = "completed",
    files_changed: list[str] | None = None,
    open_risks: list[Any] | None = None,
    risk_triggers: list[str] | None = None,
    security_findings: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "stage": stage,
        "agent_role": agent_role,
        "status": status,
        "summary": f"Completed {stage}",
        "files_changed": files_changed if files_changed is not None else ["src/app.py"],
        "checks_run": ["unit-tests:pass"],
        "open_risks": open_risks if open_risks is not None else [],
    }
    if risk_triggers is not None:
        payload["risk_triggers"] = risk_triggers
    if security_findings is not None:
        payload["security_findings"] = security_findings
    return payload


def test_trusted_state_must_reside_outside_workspace(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    bad_state = workspace / ".controller" / "state.json"

    with pytest.raises(IsolationError):
        init_run(
            manifest_path=repo / "harnesses" / "A" / "manifest.yaml",
            workspace_dir=workspace,
            state_path=bad_state,
            run_id="run-iso",
            repo_root=repo,
        )


def test_invalid_transitions_and_handoff_validation(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    workspace = tmp_path / "workspace"
    state_path = tmp_path / "trusted-state" / "run.json"
    init_run(
        manifest_path=repo / "harnesses" / "C" / "manifest.yaml",
        workspace_dir=workspace,
        state_path=state_path,
        run_id="run-invalid",
        repo_root=repo,
    )

    with pytest.raises(InvalidTransitionError):
        advance_stage(state_path)

    with pytest.raises(InvalidTransitionError):
        submit_stage(state_path, stage="architecture", handoff=_handoff("architecture"))

    with pytest.raises(HandoffValidationError):
        submit_stage(state_path, stage="requirements", handoff={"stage": "requirements"})

    submit_stage(
        state_path, stage="requirements", handoff=_handoff("requirements", agent_role="analyst")
    )
    record_approval(state_path, stage="requirements", approver="alice", decision="approved")

    with pytest.raises(InvalidTransitionError):
        advance_stage(state_path, to_stage="implementation")


def test_approval_blocking_and_no_self_approval(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "app.txt").write_text("v1\n", encoding="utf-8")
    state_path = tmp_path / "state" / "run-c.json"

    init_run(
        manifest_path=repo / "harnesses" / "C" / "manifest.yaml",
        workspace_dir=workspace,
        state_path=state_path,
        run_id="run-c",
        repo_root=repo,
    )

    submit_stage(
        state_path,
        stage="requirements",
        handoff=_handoff("requirements", agent_role="analyst", files_changed=["app.txt"]),
    )

    with pytest.raises(ApprovalRequiredError):
        advance_stage(state_path)

    with pytest.raises(SelfApprovalError):
        record_approval(
            state_path,
            stage="requirements",
            approver="analyst",
            decision="approved",
        )

    with pytest.raises(SelfApprovalError):
        record_approval(
            state_path,
            stage="requirements",
            approver="alice",
            decision="approved",
            approver_type="agent",
        )

    record_approval(state_path, stage="requirements", approver="alice", decision="approved")
    state = advance_stage(state_path, to_stage="architecture")
    assert state["stages"][state["current_stage_index"]] == "architecture"


def test_rejection_blocks_and_rework_allows_progression(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "spec.md").write_text("draft 1\n", encoding="utf-8")
    state_path = tmp_path / "state" / "run-rework.json"

    init_run(
        manifest_path=repo / "harnesses" / "C" / "manifest.yaml",
        workspace_dir=workspace,
        state_path=state_path,
        run_id="run-rework",
        repo_root=repo,
    )

    submit_stage(
        state_path, stage="requirements", handoff=_handoff("requirements", agent_role="analyst")
    )
    record_approval(
        state_path,
        stage="requirements",
        approver="reviewer-1",
        decision="rejected",
        reason="Missing edge cases",
    )

    with pytest.raises(ApprovalRequiredError):
        advance_stage(state_path)

    request_rework(state_path, stage="requirements", reason="Address feedback")
    (workspace / "spec.md").write_text("draft 2\n", encoding="utf-8")
    submit_stage(
        state_path, stage="requirements", handoff=_handoff("requirements", agent_role="analyst")
    )
    record_approval(state_path, stage="requirements", approver="reviewer-1", decision="approved")
    state = advance_stage(state_path)
    assert state["stage_states"]["requirements"]["attempt"] == 2
    assert state["stage_states"]["requirements"]["status"] == "completed"


def test_stale_approval_blocks_progression_after_workspace_edit(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "main.py").write_text("print('v1')\n", encoding="utf-8")
    state_path = tmp_path / "state" / "run-stale.json"

    init_run(
        manifest_path=repo / "harnesses" / "B" / "manifest.yaml",
        workspace_dir=workspace,
        state_path=state_path,
        run_id="run-stale",
        repo_root=repo,
    )

    submit_stage(
        state_path,
        stage="release",
        handoff=_handoff("release", agent_role="autonomous-sdlc", files_changed=["main.py"]),
    )
    record_approval(state_path, stage="release", approver="operator-1", decision="approved")

    # Mutate workspace after operator approval -> digest becomes stale.
    (workspace / "main.py").write_text("print('v2-tampered')\n", encoding="utf-8")

    with pytest.raises(StaleApprovalError):
        advance_stage(state_path)

    persisted = load_state(state_path)
    assert persisted["stage_states"]["release"]["approval"]["stale"] is True
    assert persisted["status"] == "needs_rework"


def test_harness_d_risk_based_deterministic_and_unknown_risks(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    workspace = tmp_path / "workspace"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "helper.py").write_text("x = 1\n", encoding="utf-8")
    (workspace / "src" / "auth.py").write_text("def verify_token(): pass\n", encoding="utf-8")
    state_path = tmp_path / "state" / "run-d.json"

    init_run(
        manifest_path=repo / "harnesses" / "D" / "manifest.yaml",
        workspace_dir=workspace,
        state_path=state_path,
        run_id="run-d",
        repo_root=repo,
    )

    # 1. Benign requirements stage (no risk triggers) advances without human approval.
    submit_stage(
        state_path,
        stage="requirements",
        handoff=_handoff("requirements", agent_role="analyst", files_changed=["src/helper.py"]),
    )
    state = advance_stage(state_path)
    assert state["stages"][state["current_stage_index"]] == "architecture"

    # 2. Unknown risk in architecture stage MUST require approval (fail closed).
    submit_stage(
        state_path,
        stage="architecture",
        handoff=_handoff(
            "architecture",
            agent_role="architect",
            files_changed=["src/helper.py"],
            open_risks=["unclassified_vendor_behavior"],
        ),
    )
    persisted = load_state(state_path)
    assert (
        "unknown_risk"
        in persisted["stage_states"]["architecture"]["risk_evaluation"]["matched_triggers"]
    )
    with pytest.raises(ApprovalRequiredError):
        advance_stage(state_path)

    record_approval(state_path, stage="architecture", approver="lead-eng", decision="approved")
    advance_stage(state_path)

    # 3. Deterministic risk check (src/auth.py -> authentication) requires approval
    #    even when agent reports zero open_risks.
    submit_stage(
        state_path,
        stage="implementation",
        handoff=_handoff(
            "implementation",
            agent_role="developer",
            files_changed=["src/auth.py"],
            open_risks=[],
        ),
    )
    persisted = load_state(state_path)
    assert (
        "authentication"
        in persisted["stage_states"]["implementation"]["risk_evaluation"]["deterministic_triggers"]
    )
    with pytest.raises(ApprovalRequiredError):
        advance_stage(state_path)

    record_approval(state_path, stage="implementation", approver="lead-eng", decision="approved")
    advance_stage(state_path)


def test_high_critical_security_findings_block_release_until_fixed(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "app.py").write_text("ok = True\n", encoding="utf-8")
    state_path = tmp_path / "state" / "run-sec.json"

    init_run(
        manifest_path=repo / "harnesses" / "D" / "manifest.yaml",
        workspace_dir=workspace,
        state_path=state_path,
        run_id="run-sec",
        repo_root=repo,
    )

    for stage, role in (
        ("requirements", "analyst"),
        ("architecture", "architect"),
        ("implementation", "developer"),
        ("testing", "qa-engineer"),
    ):
        submit_stage(
            state_path,
            stage=stage,
            handoff=_handoff(stage, agent_role=role, files_changed=["app.py"]),
        )
        advance_stage(state_path)

    # Security review reports a critical finding.
    submit_stage(
        state_path,
        stage="security_review",
        handoff=_handoff(
            "security_review",
            agent_role="security-reviewer",
            files_changed=["app.py"],
            security_findings=[
                {"id": "SEC-1", "severity": "critical", "summary": "Injection flaw"}
            ],
        ),
    )
    advance_stage(state_path)

    # Release cannot be approved or advanced while critical finding is unresolved.
    submit_stage(
        state_path,
        stage="release",
        handoff=_handoff("release", agent_role="release-coordinator", files_changed=["app.py"]),
    )
    with pytest.raises(SecurityBlockerError):
        record_approval(state_path, stage="release", approver="sec-lead", decision="approved")
    with pytest.raises(SecurityBlockerError):
        advance_stage(state_path)

    # Rework security_review with clean findings -> release can now be approved and completed.
    request_rework(state_path, stage="security_review", reason="Remediated SEC-1")
    submit_stage(
        state_path,
        stage="security_review",
        handoff=_handoff(
            "security_review",
            agent_role="security-reviewer",
            files_changed=["app.py"],
            security_findings=[],
        ),
    )
    advance_stage(state_path)

    submit_stage(
        state_path,
        stage="release",
        handoff=_handoff("release", agent_role="release-coordinator", files_changed=["app.py"]),
    )
    record_approval(state_path, stage="release", approver="sec-lead", decision="approved")
    final_state = advance_stage(state_path)
    assert final_state["status"] == "completed"


def test_copilot_runner_verified_command_and_no_simulation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cmd = build_copilot_command(
        workspace_dir=tmp_path,
        prompt="Run stage",
        agent="analyst",
    )
    assert cmd[:3] == ["copilot", "-C", str(tmp_path)]
    assert "--agent" in cmd and "analyst" in cmd
    assert "--trust-folder" in cmd
    assert "-p" in cmd
    # Never grant blanket unrestricted tool permissions
    assert "--allow-all" not in cmd
    assert "--allow-all-tools" not in cmd
    assert "--yolo" not in cmd
    # Scoped non-interactive allow & deny rules present
    pairs = list(zip(cmd, cmd[1:], strict=False))
    assert ("--allow-tool", "read") in pairs
    assert ("--allow-tool", "write") in pairs
    assert ("--allow-tool", "shell") in pairs
    assert ("--deny-tool", "shell(git push)") in pairs
    assert ("--deny-tool", "shell(rm)") in pairs
    assert ("--deny-tool", "shell(gh)") in pairs
    assert ("--deny-tool", "shell(sudo)") in pairs
    assert ("--deny-tool", "url") in pairs

    # Interactive mode (Harness A) preserves human-led prompts with zero pre-approvals
    interactive_cmd = build_copilot_command(
        workspace_dir=tmp_path,
        prompt="Human-led task",
        agent=None,
        interactive=True,
    )
    assert "-i" in interactive_cmd
    assert "--allow-tool" not in interactive_cmd
    assert "--deny-tool" not in interactive_cmd
    assert "--allow-all-tools" not in interactive_cmd

    # C and D resolve identical non-interactive tool permission flags for the same stage
    cmd_c = build_copilot_command(workspace_dir=tmp_path, prompt="Stage", agent="developer")
    cmd_d = build_copilot_command(workspace_dir=tmp_path, prompt="Stage", agent="developer")
    assert cmd_c == cmd_d

    monkeypatch.setattr("controller.runner.shutil.which", lambda _: None)
    with pytest.raises(RunnerError):
        invoke_copilot_stage(workspace_dir=tmp_path, prompt="Run stage", agent="analyst")

    # Missing or empty usage evidence must remain unavailable, never 0.
    missing = load_usage_evidence(tmp_path / "does-not-exist.json")
    assert missing == {"status": "unavailable", "usage": None}
    empty_file = tmp_path / "empty.json"
    empty_file.write_text("", encoding="utf-8")
    assert load_usage_evidence(empty_file) == {"status": "unavailable", "usage": None}
    valid_file = tmp_path / "usage.json"
    valid_file.write_text('{"input_tokens": 42}', encoding="utf-8")
    assert load_usage_evidence(valid_file) == {
        "status": "available",
        "usage": {"input_tokens": 42},
    }


def test_cli_workflow_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = _make_fixture_repo(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "README.md").write_text("hello\n", encoding="utf-8")
    state_path = tmp_path / "state" / "cli-run.json"
    handoff_path = tmp_path / "handoff.json"
    handoff_path.write_text(
        json.dumps(_handoff("release", agent_role="human", files_changed=["README.md"])),
        encoding="utf-8",
    )

    assert (
        cli_main(
            [
                "run-init",
                "--harness",
                "A",
                "--workspace",
                str(workspace),
                "--state",
                str(state_path),
                "--run-id",
                "cli-1",
                "--repo-root",
                str(repo),
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "run-stage-cmd",
                "--state",
                str(state_path),
                "--stage",
                "release",
                "--prompt",
                "Prepare release",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "copilot" in out

    assert (
        cli_main(
            [
                "run-submit",
                "--state",
                str(state_path),
                "--stage",
                "release",
                "--handoff",
                str(handoff_path),
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "run-approve",
                "--state",
                str(state_path),
                "--stage",
                "release",
                "--approver",
                "operator-cli",
                "--decision",
                "approved",
            ]
        )
        == 0
    )
    assert cli_main(["run-advance", "--state", str(state_path)]) == 0
    assert load_state(state_path)["status"] == "completed"
