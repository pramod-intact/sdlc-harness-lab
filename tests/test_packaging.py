"""Unit tests for independent harness deployment and packaging isolation."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from controller.cli import main as cli_main
from controller.config import DEFAULT_RISK_TRIGGERS, HARNESS_IDS, SPECIALIST_STAGES
from controller.packager import PackagingError, deploy_harness

REPO_ROOT = Path(__file__).resolve().parent.parent


def _write_yaml(path: Path, data: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def _make_packaging_fixture_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "fixture-repo"

    for name in (
        "autonomous-sdlc",
        "orchestrator",
        "analyst",
        "architect",
        "developer",
        "qa-engineer",
        "security-reviewer",
        "release-coordinator",
    ):
        agent_path = repo / "agents" / f"{name}.agent.md"
        agent_path.parent.mkdir(parents=True, exist_ok=True)
        agent_path.write_text(
            f"---\nname: {name}\ndescription: {name}\ntools: [read]\n---\n# {name}\n",
            encoding="utf-8",
        )

    (repo / "policies").mkdir(parents=True, exist_ok=True)
    (repo / "policies" / "engineering-standards.md").write_text(
        "# Eng Standards\n", encoding="utf-8"
    )
    (repo / "policies" / "security-standards.md").write_text("# Sec Standards\n", encoding="utf-8")
    _write_yaml(
        repo / "policies" / "approval-final-only.yaml",
        {"mode": "final_only", "mandatory_stages": ["release"], "risk_triggers": []},
    )
    _write_yaml(
        repo / "policies" / "approval-stage-based.yaml",
        {"mode": "stage_based", "mandatory_stages": list(SPECIALIST_STAGES), "risk_triggers": []},
    )
    _write_yaml(
        repo / "policies" / "approval-risk-based.yaml",
        {
            "mode": "risk_based",
            "mandatory_stages": ["release"],
            "risk_triggers": list(DEFAULT_RISK_TRIGGERS),
        },
    )

    specialists = [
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
            "agents": specialists,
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
            "agents": specialists,
            "stages": list(SPECIALIST_STAGES),
            "approval_policy": "policies/approval-risk-based.yaml",
        },
    )

    # Generic sample application pack fixture
    (repo / "specifications" / "sampleapp").mkdir(parents=True, exist_ok=True)
    (repo / "specifications" / "sampleapp" / "requirements.md").write_text(
        "# Sample App Requirements\n", encoding="utf-8"
    )
    _write_yaml(
        repo / "specifications" / "sampleapp" / "pack.yaml",
        {
            "pack_id": "sampleapp",
            "specification_files": [
                "specifications/sampleapp/pack.yaml",
                "specifications/sampleapp/requirements.md",
            ],
            "scenario_files": [
                "scenarios/sampleapp/manifest.yaml",
                "scenarios/sampleapp/01-greenfield.yaml",
                "scenarios/sampleapp/02-change.yaml",
            ],
        },
    )
    _write_yaml(
        repo / "scenarios" / "sampleapp" / "manifest.yaml",
        {
            "scenarios": [
                {"id": "01-greenfield", "file": "scenarios/sampleapp/01-greenfield.yaml"},
                {"id": "02-change", "file": "scenarios/sampleapp/02-change.yaml"},
            ]
        },
    )
    _write_yaml(
        repo / "scenarios" / "sampleapp" / "01-greenfield.yaml",
        {"id": "01-greenfield", "type": "greenfield"},
    )
    _write_yaml(
        repo / "scenarios" / "sampleapp" / "02-change.yaml",
        {
            "id": "02-change",
            "type": "change",
            "baseline": {
                "source": "frozen-reference-snapshot",
                "uses_scenario_1_output": False,
            },
        },
    )
    return repo


def test_independent_packaging_agent_counts_cd_parity_and_byte_identical_pack(
    tmp_path: Path,
) -> None:
    repo = _make_packaging_fixture_repo(tmp_path)
    expected_counts = {"A": 0, "B": 1, "C": 7, "D": 7}
    pack_digests: dict[str, str] = {}
    agent_hashes: dict[str, dict[str, str]] = {}

    for hid in HARNESS_IDS:
        target = tmp_path / f"deploy-{hid}"
        manifest = deploy_harness(
            repo_root=repo,
            harness_id=hid,
            pack_id="sampleapp",
            scenario_id="01-greenfield",
            target_dir=target,
        )
        assert manifest["agent_count"] == expected_counts[hid]
        assert (target / ".github" / "copilot-instructions.md").is_file()
        assert (target / "deployment-manifest.json").is_file()

        # Selected scenario copied; unselected scenario NOT copied.
        assert (
            target / "application-pack" / "scenarios" / "sampleapp" / "01-greenfield.yaml"
        ).is_file()
        assert not (
            target / "application-pack" / "scenarios" / "sampleapp" / "02-change.yaml"
        ).exists()

        installed_agents = (
            sorted((target / ".github" / "agents").glob("*.agent.md"))
            if (target / ".github" / "agents").is_dir()
            else []
        )
        assert len(installed_agents) == expected_counts[hid]

        # LF line endings for Linux Codespaces portability.
        raw_instructions = (target / ".github" / "copilot-instructions.md").read_bytes()
        assert b"\r\n" not in raw_instructions

        pack_digests[hid] = manifest["pack_sha256"]
        agent_hashes[hid] = {
            k: v for k, v in manifest["files"].items() if k.startswith(".github/agents/")
        }

    assert len(set(pack_digests.values())) == 1
    assert agent_hashes["C"] == agent_hashes["D"]
    assert len(agent_hashes["C"]) == 7


def test_deploy_dry_run_writes_nothing(tmp_path: Path) -> None:
    repo = _make_packaging_fixture_repo(tmp_path)
    target = tmp_path / "dry-run-target"

    manifest = deploy_harness(
        repo_root=repo,
        harness_id="D",
        pack_id="sampleapp",
        scenario_id="01-greenfield",
        target_dir=target,
        dry_run=True,
    )
    assert manifest["dry_run"] is True
    assert manifest["agent_count"] == 7
    assert ".github/copilot-instructions.md" in manifest["files"]
    assert not target.exists()


def test_deploy_rejects_dirty_target_and_dirty_git_repo(tmp_path: Path) -> None:
    repo = _make_packaging_fixture_repo(tmp_path)

    non_empty = tmp_path / "non-empty"
    non_empty.mkdir()
    (non_empty / "existing.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(PackagingError, match="not clean"):
        deploy_harness(
            repo_root=repo,
            harness_id="A",
            pack_id="sampleapp",
            target_dir=non_empty,
        )

    git_target = tmp_path / "git-dirty"
    git_target.mkdir()
    subprocess.run(["git", "init", str(git_target)], check=True, capture_output=True)
    (git_target / "untracked.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(PackagingError, match="dirty"):
        deploy_harness(
            repo_root=repo,
            harness_id="A",
            pack_id="sampleapp",
            target_dir=git_target,
        )


@pytest.mark.parametrize(
    "bad_rel",
    [
        "specifications/sampleapp/.env",
        "specifications/sampleapp/telemetry.db",
        "specifications/sampleapp/hidden_tests/test_grader.py",
        ".github/workflows/auto-run.yaml",
    ],
)
def test_deploy_rejects_forbidden_artifacts(tmp_path: Path, bad_rel: str) -> None:
    repo = _make_packaging_fixture_repo(tmp_path)
    bad_file = repo / bad_rel
    bad_file.parent.mkdir(parents=True, exist_ok=True)
    bad_file.write_text("forbidden\n", encoding="utf-8")

    pack_yaml = repo / "specifications" / "sampleapp" / "pack.yaml"
    pack_data = yaml.safe_load(pack_yaml.read_text(encoding="utf-8"))
    pack_data["specification_files"].append(bad_rel)
    _write_yaml(pack_yaml, pack_data)

    with pytest.raises(PackagingError, match="Forbidden artifact"):
        deploy_harness(
            repo_root=repo,
            harness_id="A",
            pack_id="sampleapp",
            target_dir=tmp_path / "out",
            dry_run=True,
        )


def test_cli_deploy_dry_run_weatherflow_parity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    digests: set[str] = set()
    counts: dict[str, int] = {}
    for hid in HARNESS_IDS:
        rc = cli_main(
            [
                "deploy",
                "--harness",
                hid,
                "--pack",
                "weatherflow",
                "--scenario",
                "01-greenfield",
                "--target",
                str(tmp_path / f"wf-{hid}"),
                "--dry-run",
                "--repo-root",
                str(REPO_ROOT),
            ]
        )
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        digests.add(payload["pack_sha256"])
        counts[hid] = payload["agent_count"]

    assert len(digests) == 1
    assert counts == {"A": 0, "B": 1, "C": 7, "D": 7}
