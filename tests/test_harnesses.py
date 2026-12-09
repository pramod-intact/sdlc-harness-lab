"""Validation tests for reusable GitHub Copilot CLI harnesses A, B, C, and D."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
HARNESS_IDS = ("A", "B", "C", "D")

REQUIRED_MANIFEST_KEYS = {"id", "version", "mode", "agents", "stages", "approval_policy"}
VALID_HARNESS_MODES = {"human_led", "autonomous", "specialist"}

REQUIRED_POLICY_KEYS = {"mode", "mandatory_stages", "risk_triggers"}
VALID_POLICY_MODES = {"final_only", "stage_based", "risk_based"}

SPECIALIST_STAGES = [
    "requirements",
    "architecture",
    "implementation",
    "testing",
    "security_review",
    "release",
]

EXPECTED_D_RISK_TRIGGERS = {
    "authentication",
    "authorization",
    "api_contract",
    "external_endpoint",
    "dependency",
    "schema_change",
    "destructive_migration",
    "data_integrity",
    "cache_correctness",
    "ambiguous_requirement",
    "unknown_risk",
}

EXPECTED_AGENT_COUNTS = {"A": 0, "B": 1, "C": 7, "D": 7}
EXPECTED_HARNESS_MODES = {
    "A": "human_led",
    "B": "autonomous",
    "C": "specialist",
    "D": "specialist",
}
EXPECTED_POLICY_MODES = {
    "A": "final_only",
    "B": "final_only",
    "C": "stage_based",
    "D": "risk_based",
}

REQUIRED_AGENT_SECTIONS = (
    "Responsibilities",
    "Inputs",
    "Outputs",
    "Tools",
    "Handoffs",
    "Completion Criteria",
)

# Verified GitHub Copilot CLI .agent.md frontmatter fields (copilot help agents).
VALID_COPILOT_FRONTMATTER_KEYS = {
    "name",
    "description",
    "tools",
    "model",
    "disable-model-invocation",
    "user-invocable",
    "reasoning-effort",
    "model-policy",
    "mcp-servers",
    "skills",
    "hooks",
    "include-custom-instructions",
    "strict-tools-list",
    "deferred-tool-loading",
    "github",
    "infer",
}

READ_ONLY_SPECIALISTS = {"analyst", "architect", "security-reviewer"}
MUTATING_TOOLS = {"edit", "write", "shell", "bash", "execute"}

FORBIDDEN_APP_AND_STACK_TOKENS = (
    "weatherflow",
    "open-meteo",
    "dotnet",
    "asp.net",
    "entityframework",
    "sqlite",
    "react",
    "vite",
    "xunit",
    "vitest",
    "playwright",
)


def _load_yaml(path: Path) -> dict[str, Any]:
    assert path.is_file(), f"Missing YAML file: {path}"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"YAML root must be a mapping: {path}"
    return data


def _load_manifest(harness_id: str) -> dict[str, Any]:
    return _load_yaml(REPO_ROOT / "harnesses" / harness_id / "manifest.yaml")


def _parse_agent_markdown(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n(.*)$", text, flags=re.DOTALL)
    assert match is not None, f"Agent profile missing valid YAML frontmatter: {path}"
    frontmatter = yaml.safe_load(match.group(1))
    assert isinstance(frontmatter, dict), f"Agent frontmatter must be a mapping: {path}"
    return frontmatter, match.group(2)


def _all_referenced_agent_paths() -> list[Path]:
    seen: dict[str, Path] = {}
    for hid in HARNESS_IDS:
        manifest = _load_manifest(hid)
        for rel in manifest["agents"]:
            seen[rel] = REPO_ROOT / rel
    return [seen[k] for k in sorted(seen)]


@pytest.mark.parametrize("harness_id", HARNESS_IDS)
def test_manifest_schema_modes_stages_and_references(harness_id: str) -> None:
    manifest = _load_manifest(harness_id)
    assert REQUIRED_MANIFEST_KEYS.issubset(manifest.keys())
    assert manifest["id"] == harness_id
    assert isinstance(manifest["version"], str) and manifest["version"].strip()
    assert manifest["mode"] in VALID_HARNESS_MODES
    assert manifest["mode"] == EXPECTED_HARNESS_MODES[harness_id]

    agents = manifest["agents"]
    assert isinstance(agents, list)
    assert len(agents) == EXPECTED_AGENT_COUNTS[harness_id]
    for rel in agents:
        assert isinstance(rel, str)
        assert "\\" not in rel, f"Use forward slashes in agent path: {rel}"
        assert rel.startswith("agents/") and rel.endswith(".agent.md")
        assert (REPO_ROOT / rel).is_file(), f"Referenced agent profile missing: {rel}"

    stages = manifest["stages"]
    assert isinstance(stages, list) and stages
    if harness_id in {"A", "B"}:
        assert stages == ["release"]
    else:
        assert stages == SPECIALIST_STAGES

    policy_rel = manifest["approval_policy"]
    assert isinstance(policy_rel, str)
    assert "\\" not in policy_rel
    assert policy_rel.startswith("policies/") and policy_rel.endswith(".yaml")
    assert (REPO_ROOT / policy_rel).is_file(), f"Referenced policy missing: {policy_rel}"


def test_harness_c_and_d_exact_parity() -> None:
    manifest_c = _load_manifest("C")
    manifest_d = _load_manifest("D")

    assert manifest_c["agents"] == manifest_d["agents"]
    assert len(manifest_c["agents"]) == 7
    assert manifest_c["stages"] == manifest_d["stages"] == SPECIALIST_STAGES
    assert manifest_c["approval_policy"] != manifest_d["approval_policy"]

    c_without_diff_keys = {
        k: v for k, v in manifest_c.items() if k not in {"id", "approval_policy"}
    }
    d_without_diff_keys = {
        k: v for k, v in manifest_d.items() if k not in {"id", "approval_policy"}
    }
    assert c_without_diff_keys == d_without_diff_keys


@pytest.mark.parametrize("harness_id", HARNESS_IDS)
def test_approval_policies_schema_and_invariants(harness_id: str) -> None:
    manifest = _load_manifest(harness_id)
    policy = _load_yaml(REPO_ROOT / manifest["approval_policy"])

    assert REQUIRED_POLICY_KEYS.issubset(policy.keys())
    assert policy["mode"] in VALID_POLICY_MODES
    assert policy["mode"] == EXPECTED_POLICY_MODES[harness_id]

    mandatory = policy["mandatory_stages"]
    assert isinstance(mandatory, list) and "release" in mandatory
    if harness_id == "C":
        assert mandatory == SPECIALIST_STAGES
    else:
        assert mandatory == ["release"]

    triggers = policy["risk_triggers"]
    assert isinstance(triggers, list)
    if harness_id == "D":
        assert set(triggers) == EXPECTED_D_RISK_TRIGGERS
        assert len(triggers) == len(EXPECTED_D_RISK_TRIGGERS)
    else:
        assert triggers == []

    # Governance invariants encoded in every policy.
    assert policy.get("allow_self_approval") is False
    blocking = {str(s).lower() for s in policy.get("blocking_security_severities", [])}
    assert {"high", "critical"}.issubset(blocking)


def test_agent_profiles_frontmatter_sections_and_governance() -> None:
    agent_paths = _all_referenced_agent_paths()
    assert len(agent_paths) == 8  # 1 autonomous (B) + 7 shared specialists (C & D)

    for path in agent_paths:
        frontmatter, body = _parse_agent_markdown(path)
        unknown_keys = set(frontmatter.keys()) - VALID_COPILOT_FRONTMATTER_KEYS
        assert not unknown_keys, (
            f"Unsupported Copilot CLI frontmatter keys in {path}: {unknown_keys}"
        )

        assert isinstance(frontmatter.get("name"), str) and frontmatter["name"].strip()
        assert (
            isinstance(frontmatter.get("description"), str) and frontmatter["description"].strip()
        )
        assert isinstance(frontmatter.get("tools"), list) and frontmatter["tools"]

        headings = set(re.findall(r"^##\s+(.+?)\s*$", body, flags=re.MULTILINE))
        for required_section in REQUIRED_AGENT_SECTIONS:
            assert required_section in headings, (
                f"Agent profile {path.name} missing required section '## {required_section}'"
            )

        body_lower = body.lower()
        assert "self-approval" in body_lower, f"Missing no self-approval rule in {path.name}"
        assert "high" in body_lower and "critical" in body_lower and "block" in body_lower, (
            f"Missing high/critical security release-blocking rule in {path.name}"
        )


def test_readonly_specialists_enforce_readonly_tools_and_behavior() -> None:
    for specialist in READ_ONLY_SPECIALISTS:
        path = REPO_ROOT / "agents" / f"{specialist}.agent.md"
        frontmatter, body = _parse_agent_markdown(path)
        tools = {str(t).lower() for t in frontmatter["tools"]}

        assert tools, f"{specialist} must declare explicit read-only tools"
        assert not (tools & MUTATING_TOOLS), (
            f"{specialist} must not allow mutating tools: {tools & MUTATING_TOOLS}"
        )
        assert "read" in tools

        body_lower = body.lower()
        assert "read-only" in body_lower, f"{specialist} missing explicit read-only instructions"


def test_manifests_policies_and_agents_are_application_and_stack_independent() -> None:
    checked_files: list[Path] = []
    for hid in HARNESS_IDS:
        manifest_path = REPO_ROOT / "harnesses" / hid / "manifest.yaml"
        checked_files.append(manifest_path)
        manifest = _load_yaml(manifest_path)
        checked_files.append(REPO_ROOT / manifest["approval_policy"])
        for rel in manifest["agents"]:
            checked_files.append(REPO_ROOT / rel)

    for path in sorted(set(checked_files)):
        content = path.read_text(encoding="utf-8").lower()
        for token in FORBIDDEN_APP_AND_STACK_TOKENS:
            assert token not in content, (
                f"Application/stack token '{token}' leaked into {path.relative_to(REPO_ROOT)}"
            )
