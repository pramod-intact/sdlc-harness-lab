"""Tests for automated stage orchestration, approval pausing, rework, resume, and usage capture."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from controller.cli import main as cli_main
from controller.orchestrator import extract_handoff_from_output, orchestrate_run
from controller.runner import RunnerError, load_usage_evidence
from controller.workflow import (
    HandoffValidationError,
    IsolationError,
    init_run,
    load_state,
    record_approval,
    request_rework,
)
from tests.test_controller import _make_fixture_repo


def _make_handoff_stdout(
    stage: str,
    agent: str,
    *,
    files_changed: list[str] | None = None,
    open_risks: list[Any] | None = None,
    wrap_envelope: bool = False,
) -> str:
    payload = {
        "stage": stage,
        "agent_role": agent,
        "status": "completed",
        "summary": f"Completed {stage} with {agent}",
        "files_changed": files_changed if files_changed is not None else ["calc.py"],
        "checks_run": ["pytest:pass"],
        "open_risks": open_risks if open_risks is not None else [],
    }
    fenced = f"Done.\n```json\n{json.dumps(payload, indent=2)}\n```\n"
    if wrap_envelope:
        return json.dumps({"result": fenced})
    return fenced


def _stub_executor(
    *,
    files_by_stage: dict[str, list[str]] | None = None,
    risks_by_stage: dict[str, list[Any]] | None = None,
    write_usage: bool = True,
    wrap_envelope: bool = False,
):
    calls: list[dict[str, Any]] = []

    def _exec(
        *,
        workspace_dir: Path,
        prompt: str,
        agent: str | None = None,
        usage_output_file: Path | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        # Extract stage from prompt line: "Active SDLC stage: <stage> ..."
        stage = "release"
        for line in prompt.splitlines():
            if line.startswith("Active SDLC stage: "):
                stage = line.split("Active SDLC stage: ", 1)[1].split(" ", 1)[0].strip()
                break

        calls.append({"stage": stage, "agent": agent, "usage_file": usage_output_file})
        if write_usage and usage_output_file is not None:
            usage_output_file.parent.mkdir(parents=True, exist_ok=True)
            usage_output_file.write_text(
                json.dumps({"input_tokens": 100, "output_tokens": 50, "stage": stage}),
                encoding="utf-8",
            )

        stdout = _make_handoff_stdout(
            stage,
            agent or "human",
            files_changed=(files_by_stage or {}).get(stage, ["calc.py"]),
            open_risks=(risks_by_stage or {}).get(stage, []),
            wrap_envelope=wrap_envelope,
        )
        return {
            "command": ["copilot"],
            "returncode": 0,
            "stdout": stdout,
            "stderr": "",
            "usage_evidence": load_usage_evidence(usage_output_file),
        }

    return _exec, calls


def test_harness_b_autonomous_runs_end_to_end_and_pauses_at_final_approval(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    ws = tmp_path / "ws-b"
    ws.mkdir()
    (ws / "calc.py").write_text("def add(a, b): return a + b\n", encoding="utf-8")
    state_path = tmp_path / "persistent" / "wf-b.json"

    init_run(
        manifest_path=repo / "harnesses" / "B" / "manifest.yaml",
        workspace_dir=ws,
        state_path=state_path,
        run_id="wf-b",
        repo_root=repo,
    )
    executor, calls = _stub_executor(wrap_envelope=True)

    res = orchestrate_run(state_path, task_prompt="Build Python calculator", executor=executor)
    assert res["outcome"] == "paused_for_approval"
    assert res["stage"] == "release"
    assert len(calls) == 1 and calls[0]["agent"] == "autonomous-sdlc"

    # Re-running without human approval stays paused (never auto-approves).
    res_again = orchestrate_run(state_path, executor=executor)
    assert res_again["outcome"] == "paused_for_approval"
    assert len(calls) == 1

    # Human approves -> resume completes run.
    record_approval(state_path, stage="release", approver="human-op", decision="approved")
    done = orchestrate_run(state_path, executor=executor)
    assert done["outcome"] == "completed"
    assert load_state(state_path)["status"] == "completed"


def test_harness_c_pauses_at_every_mandatory_stage(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    ws = tmp_path / "ws-c"
    ws.mkdir()
    (ws / "calc.py").write_text("x = 1\n", encoding="utf-8")
    state_path = tmp_path / "persistent" / "wf-c.json"

    init_run(
        manifest_path=repo / "harnesses" / "C" / "manifest.yaml",
        workspace_dir=ws,
        state_path=state_path,
        run_id="wf-c",
        repo_root=repo,
    )
    executor, calls = _stub_executor()

    res1 = orchestrate_run(state_path, task_prompt="Build calculator", executor=executor)
    assert res1["outcome"] == "paused_for_approval"
    assert res1["stage"] == "requirements"
    assert [c["agent"] for c in calls] == ["analyst"]

    record_approval(state_path, stage="requirements", approver="human-op", decision="approved")
    res2 = orchestrate_run(state_path, executor=executor)
    assert res2["outcome"] == "paused_for_approval"
    assert res2["stage"] == "architecture"
    assert [c["agent"] for c in calls] == ["analyst", "architect"]


def test_harness_d_auto_progresses_low_risk_and_pauses_at_risk_and_release(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    ws = tmp_path / "ws-d"
    (ws / "src").mkdir(parents=True)
    (ws / "calc.py").write_text("def add(a, b): return a + b\n", encoding="utf-8")
    (ws / "src" / "auth.py").write_text("def check(): pass\n", encoding="utf-8")
    state_path = tmp_path / "persistent" / "wf-d.json"

    init_run(
        manifest_path=repo / "harnesses" / "D" / "manifest.yaml",
        workspace_dir=ws,
        state_path=state_path,
        run_id="wf-d",
        repo_root=repo,
    )
    executor, calls = _stub_executor(files_by_stage={"implementation": ["src/auth.py"]})

    # Low-risk requirements & architecture auto-advance; implementation hits `authentication` risk.
    res = orchestrate_run(state_path, task_prompt="Build calculator", executor=executor)
    assert res["outcome"] == "paused_for_approval"
    assert res["stage"] == "implementation"
    assert "authentication" in res["matched_triggers"]
    assert res["executed_stages"] == ["requirements", "architecture", "implementation"]

    # After human approval, testing & security_review auto-advance, then pause at mandatory release.
    record_approval(state_path, stage="implementation", approver="human-op", decision="approved")
    res2 = orchestrate_run(state_path, executor=executor)
    assert res2["outcome"] == "paused_for_approval"
    assert res2["stage"] == "release"
    assert res2["executed_stages"] == ["testing", "security_review", "release"]

    # Unique usage filenames recorded for all 6 invocations.
    persisted = load_state(state_path)
    usage_files = [u["usage_file"] for u in persisted["usage_records"]]
    assert len(usage_files) == 6
    assert len(set(usage_files)) == 6
    assert all(u["status"] == "available" for u in persisted["usage_records"])

    # Final human approval completes run.
    record_approval(state_path, stage="release", approver="human-op", decision="approved")
    done = orchestrate_run(state_path, executor=executor)
    assert done["outcome"] == "completed"


def test_rejection_rework_resume_and_stale_approval(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    ws = tmp_path / "ws-rework"
    ws.mkdir()
    (ws / "calc.py").write_text("v1\n", encoding="utf-8")
    state_path = tmp_path / "persistent" / "wf-rework.json"

    init_run(
        manifest_path=repo / "harnesses" / "C" / "manifest.yaml",
        workspace_dir=ws,
        state_path=state_path,
        run_id="wf-rework",
        repo_root=repo,
    )
    executor, calls = _stub_executor()

    orchestrate_run(state_path, task_prompt="Build calculator", executor=executor)
    record_approval(
        state_path,
        stage="requirements",
        approver="human-op",
        decision="rejected",
        reason="Fix spec",
    )

    # Resuming a rejected stage pauses for intervention until rework is requested.
    paused = orchestrate_run(state_path, executor=executor)
    assert paused["outcome"] == "paused_for_intervention"
    assert paused["stage_status"] == "rejected"

    # Rework resets stage -> resume re-executes requirements (attempt 2).
    request_rework(state_path, stage="requirements", reason="Fixing spec")
    res2 = orchestrate_run(state_path, executor=executor)
    assert res2["outcome"] == "paused_for_approval"
    assert load_state(state_path)["stage_states"]["requirements"]["attempt"] == 2
    assert len(calls) == 2

    # Approve, then mutate workspace -> resume detects stale approval and pauses.
    record_approval(state_path, stage="requirements", approver="human-op", decision="approved")
    (ws / "calc.py").write_text("v2-mutated\n", encoding="utf-8")
    stale = orchestrate_run(state_path, executor=executor)
    assert stale["outcome"] == "paused_stale_approval"


def test_malformed_handoff_failed_invocation_and_unavailable_usage(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    ws = tmp_path / "ws-err"
    ws.mkdir()
    state_path = tmp_path / "persistent" / "wf-err.json"

    init_run(
        manifest_path=repo / "harnesses" / "B" / "manifest.yaml",
        workspace_dir=ws,
        state_path=state_path,
        run_id="wf-err",
        repo_root=repo,
    )

    # 1. Malformed handoff (no valid JSON) -> does NOT fabricate handoff, usage remains unavailable.
    def _bad_output(**kwargs: Any) -> dict[str, Any]:
        return {
            "command": ["copilot"],
            "returncode": 0,
            "stdout": "I did some work without a JSON handoff.",
            "stderr": "",
            "usage_evidence": load_usage_evidence(kwargs.get("usage_output_file")),
        }

    bad = orchestrate_run(state_path, task_prompt="Build calculator", executor=_bad_output)
    assert bad["outcome"] == "failed_malformed_handoff"
    assert bad["usage_evidence"] == {"status": "unavailable", "usage": None}
    assert Path(bad["output_file"]).is_file()
    persisted = load_state(state_path)
    assert persisted["stage_states"]["release"]["status"] == "pending"
    assert persisted["usage_records"][-1]["status"] == "unavailable"
    assert persisted["usage_records"][-1]["usage"] is None

    # 2. Failed CLI invocation -> failed_invocation, never fabricates success.
    def _failing_exec(**_: Any) -> dict[str, Any]:
        raise RunnerError("copilot exited with code 2")

    fail = orchestrate_run(state_path, executor=_failing_exec)
    assert fail["outcome"] == "failed_invocation"
    assert fail["usage_evidence"] == {"status": "unavailable", "usage": None}

    # 3. Artifacts directory inside workspace is rejected.
    with pytest.raises(IsolationError):
        orchestrate_run(state_path, artifacts_dir=ws / "inside-ws", executor=_bad_output)

    # 4. Direct extractor rejects wrong stage or missing fields.
    with pytest.raises(HandoffValidationError):
        extract_handoff_from_output('{"stage": "wrong"}', expected_stage="release")


def test_harness_a_human_led_and_cli_run_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _make_fixture_repo(tmp_path)
    ws_a = tmp_path / "ws-a"
    ws_a.mkdir()
    state_a = tmp_path / "persistent" / "wf-a.json"
    init_run(
        manifest_path=repo / "harnesses" / "A" / "manifest.yaml",
        workspace_dir=ws_a,
        state_path=state_a,
        run_id="wf-a",
        repo_root=repo,
    )
    res_a = orchestrate_run(state_a, task_prompt="Build calculator")
    assert res_a["outcome"] == "paused_human_led"
    assert "copilot -C" in res_a["interactive_command"]

    # CLI `run` + `resume` on Harness B with monkeypatched invoke_copilot_stage
    ws_b = tmp_path / "ws-b-cli"
    ws_b.mkdir()
    (ws_b / "calc.py").write_text("x = 1\n", encoding="utf-8")
    state_b = tmp_path / "persistent" / "wf-b-cli.json"
    init_run(
        manifest_path=repo / "harnesses" / "B" / "manifest.yaml",
        workspace_dir=ws_b,
        state_path=state_b,
        run_id="wf-b-cli",
        repo_root=repo,
    )
    executor, _ = _stub_executor(write_usage=False)
    monkeypatch.setattr("controller.orchestrator.invoke_copilot_stage", executor)

    rc = cli_main(["run", "--state", str(state_b), "--prompt", "Build calculator"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["outcome"] == "paused_for_approval"

    record_approval(state_b, stage="release", approver="op", decision="approved")
    rc2 = cli_main(["resume", "--state", str(state_b)])
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["outcome"] == "completed"


@pytest.mark.parametrize("bad_status", ["complete", "needs_approval", "needs_human_approval"])
def test_observed_invalid_handoff_statuses_rejected_and_retried(
    tmp_path: Path, bad_status: str
) -> None:
    repo = _make_fixture_repo(tmp_path)
    ws = tmp_path / f"ws-{bad_status}"
    ws.mkdir()
    (ws / "calc.py").write_text("x = 1\n", encoding="utf-8")
    state_path = tmp_path / "persistent" / f"wf-{bad_status}.json"

    init_run(
        manifest_path=repo / "harnesses" / "C" / "manifest.yaml",
        workspace_dir=ws,
        state_path=state_path,
        run_id=f"wf-{bad_status}",
        repo_root=repo,
    )

    prompts_seen: list[str] = []

    def _retry_exec(
        *,
        workspace_dir: Path,
        prompt: str,
        agent: str | None = None,
        usage_output_file: Path | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        prompts_seen.append(prompt)
        assert '"blocked", "completed", "needs_rework"' in prompt
        assert "does NOT mean human approval" in prompt
        assert "Valid JSON handoff example:" in prompt
        if usage_output_file is not None:
            usage_output_file.parent.mkdir(parents=True, exist_ok=True)
            usage_output_file.write_text(
                json.dumps({"input_tokens": 10 * len(prompts_seen), "output_tokens": 5}),
                encoding="utf-8",
            )
        status_val = bad_status if len(prompts_seen) == 1 else "completed"
        payload = {
            "stage": "requirements",
            "agent_role": agent or "analyst",
            "status": status_val,
            "summary": "Spec done",
            "files_changed": ["calc.py"],
            "checks_run": ["pytest:pass"],
            "open_risks": [],
        }
        return {
            "command": ["copilot"],
            "returncode": 0,
            "stdout": f"```json\n{json.dumps(payload)}\n```",
            "stderr": "",
            "usage_evidence": load_usage_evidence(usage_output_file),
        }

    res = orchestrate_run(state_path, task_prompt="Build calculator", executor=_retry_exec)
    assert res["outcome"] == "paused_for_approval"
    assert res["stage"] == "requirements"
    assert len(prompts_seen) == 2
    assert bad_status in prompts_seen[1]
    assert "CORRECTION REQUIRED" in prompts_seen[1]

    persisted = load_state(state_path)
    assert persisted["stage_states"]["requirements"]["execution_attempts"] == 2
    assert persisted["stage_states"]["requirements"]["last_validation_error"] is None
    assert len(persisted["usage_records"]) == 2
    assert [u["attempt"] for u in persisted["usage_records"]] == [1, 2]
    assert "attempt1" in persisted["usage_records"][0]["output_file"]
    assert "attempt2" in persisted["usage_records"][1]["output_file"]


def test_malformed_handoff_retry_exhaustion_and_v011_flow_c_resume(tmp_path: Path) -> None:
    repo = _make_fixture_repo(tmp_path)
    ws = tmp_path / "ws-exhaust"
    ws.mkdir()
    (ws / "calc.py").write_text("x = 1\n", encoding="utf-8")
    state_path = tmp_path / "persistent" / "wf-exhaust.json"

    init_run(
        manifest_path=repo / "harnesses" / "C" / "manifest.yaml",
        workspace_dir=ws,
        state_path=state_path,
        run_id="wf-exhaust",
        repo_root=repo,
    )

    # Simulate Flow C already having 5 approved stages completed and failing on release (v0.1.1)
    state = load_state(state_path)
    for st in ("requirements", "architecture", "implementation", "testing", "security_review"):
        state["stage_states"][st]["status"] = "completed"
        state["stage_states"][st]["attempt"] = 1
    state["current_stage_index"] = 5
    state["task_prompt"] = "Build calculator"
    state["history"].append(
        {
            "timestamp": "2026-12-10T17:00:00+00:00",
            "event": "stage_handoff_malformed",
            "stage": "release",
            "attempt": 1,
            "agent": "release-coordinator",
            "output_file": "/tmp/prev.txt",
            "error": "Handoff status 'needs_human_approval' must be one of "
            "['blocked', 'completed', 'needs_rework']",
        }
    )
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

    bad_seq = ["complete", "needs_approval", "needs_human_approval"]
    seen_prompts: list[str] = []

    def _always_bad(
        *,
        workspace_dir: Path,
        prompt: str,
        agent: str | None = None,
        usage_output_file: Path | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        idx = len(seen_prompts)
        seen_prompts.append(prompt)
        payload = {
            "stage": "release",
            "agent_role": agent or "release-coordinator",
            "status": bad_seq[idx],
            "summary": "Release ready",
            "files_changed": ["calc.py"],
            "checks_run": ["pytest:pass"],
            "open_risks": [],
        }
        return {
            "command": ["copilot"],
            "returncode": 0,
            "stdout": f"```json\n{json.dumps(payload)}\n```",
            "stderr": "",
            "usage_evidence": load_usage_evidence(usage_output_file),
        }

    # 1) Exhausts initial attempt + 2 corrective retries (3 calls), starting at attempt 2
    res = orchestrate_run(state_path, executor=_always_bad)
    assert res["outcome"] == "failed_malformed_handoff"
    assert res["stage"] == "release"
    assert res["retries_attempted"] == 2
    assert res["attempt"] == 4
    assert len(seen_prompts) == 3
    # First resumed prompt carried forward v0.1.1's prior 'needs_human_approval' error!
    assert "needs_human_approval" in seen_prompts[0]
    assert "complete" in seen_prompts[1]
    assert "needs_approval" in seen_prompts[2]

    persisted = load_state(state_path)
    assert persisted["current_stage_index"] == 5  # Did NOT repeat prior 5 stages
    assert [u["attempt"] for u in persisted["usage_records"]] == [2, 3, 4]
    assert persisted["stage_states"]["release"]["malformed_handoff_count"] == 3
    assert "needs_human_approval" in persisted["stage_states"]["release"]["last_validation_error"]

    # 2) Subsequent manual recovery passes the actual last validation error and succeeds
    recovery_prompts: list[str] = []

    def _recover_exec(
        *,
        workspace_dir: Path,
        prompt: str,
        agent: str | None = None,
        usage_output_file: Path | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        recovery_prompts.append(prompt)
        payload = {
            "stage": "release",
            "agent_role": agent or "release-coordinator",
            "status": "completed",
            "summary": "Release ready",
            "files_changed": ["calc.py"],
            "checks_run": ["pytest:pass"],
            "open_risks": [],
        }
        return {
            "command": ["copilot"],
            "returncode": 0,
            "stdout": f"```json\n{json.dumps(payload)}\n```",
            "stderr": "",
            "usage_evidence": load_usage_evidence(usage_output_file),
        }

    ok = orchestrate_run(state_path, executor=_recover_exec)
    assert ok["outcome"] == "paused_for_approval"
    assert ok["stage"] == "release"
    assert "needs_human_approval" in recovery_prompts[0]
    assert load_state(state_path)["stage_states"]["release"]["execution_attempts"] == 5
