"""Manifest loading and validation for harnesses and application packs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

HARNESS_IDS = ("A", "B", "C", "D")
VALID_HARNESS_MODES = ("human_led", "autonomous", "specialist")
VALID_POLICY_MODES = ("final_only", "stage_based", "risk_based")
SPECIALIST_STAGES = (
    "requirements",
    "architecture",
    "implementation",
    "testing",
    "security_review",
    "release",
)
DEFAULT_RISK_TRIGGERS = (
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
)
EXPECTED_AGENT_COUNTS = {"A": 0, "B": 1, "C": 7, "D": 7}


class ValidationError(ValueError):
    """Raised when a harness, pack, or scenario manifest fails validation."""


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ValidationError(f"Missing required YAML file: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValidationError(f"YAML root must be a mapping: {path}")
    return data


def _require_relative_files(repo_root: Path, rel_paths: list[str], context: str) -> None:
    if not rel_paths:
        raise ValidationError(f"{context}: expected non-empty file list")
    for rel in rel_paths:
        target = repo_root / rel
        if not target.is_file():
            raise ValidationError(f"{context}: referenced file not found: {rel}")


def validate_harness(repo_root: Path, harness_id: str) -> dict[str, Any]:
    manifest_path = repo_root / "harnesses" / harness_id / "harness.yaml"
    data = load_yaml(manifest_path)

    if data.get("harness_id") != harness_id:
        raise ValidationError(f"{manifest_path}: harness_id must equal '{harness_id}'")
    if data.get("stack_independent") is not True:
        raise ValidationError(f"{manifest_path}: stack_independent must be true")
    if data.get("independently_deployable") is not True:
        raise ValidationError(f"{manifest_path}: independently_deployable must be true")

    runtime = data.get("runtime", {})
    if runtime.get("executor") != "github-copilot-cli":
        raise ValidationError(f"{manifest_path}: runtime.executor must be 'github-copilot-cli'")
    if runtime.get("target_environment") != "linux-codespaces":
        raise ValidationError(
            f"{manifest_path}: runtime.target_environment must be 'linux-codespaces'"
        )

    runtime_files = [
        runtime[key]
        for key in ("execution_contract", "prompt_template", "handoff_schema")
        if key in runtime
    ]
    _require_relative_files(repo_root, runtime_files, f"harness {harness_id} runtime")
    _require_relative_files(repo_root, data.get("policies", []), f"harness {harness_id} policies")
    _require_relative_files(repo_root, data.get("agents", []), f"harness {harness_id} agents")

    declared_agents = {Path(p).stem for p in data["agents"]}
    stages = data.get("workflow", {}).get("stages", [])
    if not stages:
        raise ValidationError(f"{manifest_path}: workflow.stages must be non-empty")
    for stage in stages:
        if stage.get("agent") not in declared_agents:
            raise ValidationError(
                f"{manifest_path}: stage '{stage.get('id')}' references undeclared agent "
                f"'{stage.get('agent')}'"
            )

    return data


def discover_packs(repo_root: Path) -> list[str]:
    specs_dir = repo_root / "specifications"
    if not specs_dir.is_dir():
        return []
    return sorted(p.parent.name for p in specs_dir.glob("*/pack.yaml"))


def validate_pack(repo_root: Path, pack_id: str) -> dict[str, Any]:
    pack_path = repo_root / "specifications" / pack_id / "pack.yaml"
    data = load_yaml(pack_path)

    if data.get("pack_id") != pack_id:
        raise ValidationError(f"{pack_path}: pack_id must equal '{pack_id}'")

    spec_files = data.get("specification_files", [])
    scenario_files = data.get("scenario_files", [])
    _require_relative_files(repo_root, spec_files, f"pack {pack_id} specification_files")
    _require_relative_files(repo_root, scenario_files, f"pack {pack_id} scenario_files")

    manifest_path = repo_root / "scenarios" / pack_id / "manifest.yaml"
    manifest = load_yaml(manifest_path)
    scenarios = manifest.get("scenarios", [])
    if not scenarios:
        raise ValidationError(f"{manifest_path}: scenarios must be non-empty")

    for entry in scenarios:
        scen_file = repo_root / entry["file"]
        scen_data = load_yaml(scen_file)
        scen_type = scen_data.get("type")
        baseline = scen_data.get("baseline", {})
        if scen_type in {"change", "defect"}:
            if baseline.get("source") != "frozen-reference-snapshot":
                raise ValidationError(
                    f"{scen_file}: {scen_type} scenario must use frozen-reference-snapshot"
                )
            if baseline.get("uses_scenario_1_output") is not False:
                raise ValidationError(
                    f"{scen_file}: {scen_type} scenario must set uses_scenario_1_output: false"
                )

    return data


def validate_all(repo_root: Path) -> dict[str, Any]:
    harnesses = {hid: validate_harness(repo_root, hid) for hid in HARNESS_IDS}
    manifests: dict[str, dict[str, Any]] = {}
    for hid in HARNESS_IDS:
        manifest, policy, _, _ = load_harness_manifest_and_policy(repo_root, hid)
        manifests[hid] = {"manifest": manifest, "policy": policy}
    pack_ids = discover_packs(repo_root)
    if not pack_ids:
        raise ValidationError("No application packs found under specifications/*/pack.yaml")
    packs = {pid: validate_pack(repo_root, pid) for pid in pack_ids}
    return {"harnesses": harnesses, "manifests": manifests, "packs": packs}


def _validate_rel_posix_path(rel_path: Any, context: str) -> str:
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise ValidationError(f"{context}: expected non-empty relative path string")
    if "\\" in rel_path or rel_path.startswith("/") or ".." in Path(rel_path).parts:
        raise ValidationError(f"{context}: invalid repository-relative path '{rel_path}'")
    return rel_path


def load_manifest(manifest_path: Path, repo_root: Path | None = None) -> dict[str, Any]:
    """Load and validate a shared-contract harness manifest (harnesses/{id}/manifest.yaml)."""
    data = load_yaml(manifest_path)
    required = ("id", "version", "mode", "agents", "stages", "approval_policy")
    missing = [key for key in required if key not in data]
    if missing:
        raise ValidationError(f"{manifest_path}: missing required keys: {', '.join(missing)}")

    hid = data["id"]
    if not isinstance(hid, str) or not hid.strip():
        raise ValidationError(f"{manifest_path}: id must be a non-empty string")
    if not isinstance(data["version"], str) or not data["version"].strip():
        raise ValidationError(f"{manifest_path}: version must be a non-empty string")
    if data["mode"] not in VALID_HARNESS_MODES:
        raise ValidationError(
            f"{manifest_path}: mode must be one of {VALID_HARNESS_MODES}, got '{data['mode']}'"
        )

    agents = data["agents"]
    if not isinstance(agents, list):
        raise ValidationError(f"{manifest_path}: agents must be a list of relative paths")
    for rel in agents:
        clean = _validate_rel_posix_path(rel, f"{manifest_path} agents")
        if repo_root is not None and not (repo_root / clean).is_file():
            raise ValidationError(f"{manifest_path}: agent profile not found: {clean}")

    stages = data["stages"]
    if (
        not isinstance(stages, list)
        or not stages
        or not all(isinstance(s, str) and s for s in stages)
    ):
        raise ValidationError(f"{manifest_path}: stages must be a non-empty list of stage IDs")
    if len(set(stages)) != len(stages):
        raise ValidationError(f"{manifest_path}: stages must not contain duplicates")
    if stages[-1] != "release":
        raise ValidationError(f"{manifest_path}: final stage must be 'release'")

    policy_rel = _validate_rel_posix_path(
        data["approval_policy"], f"{manifest_path} approval_policy"
    )
    if repo_root is not None and not (repo_root / policy_rel).is_file():
        raise ValidationError(f"{manifest_path}: approval_policy not found: {policy_rel}")

    return data


def load_approval_policy(policy_path: Path) -> dict[str, Any]:
    """Load and validate an approval policy YAML."""
    data = load_yaml(policy_path)
    required = ("mode", "mandatory_stages", "risk_triggers")
    missing = [key for key in required if key not in data]
    if missing:
        raise ValidationError(f"{policy_path}: missing required keys: {', '.join(missing)}")

    if data["mode"] not in VALID_POLICY_MODES:
        raise ValidationError(
            f"{policy_path}: mode must be one of {VALID_POLICY_MODES}, got '{data['mode']}'"
        )

    mandatory = data["mandatory_stages"]
    if not isinstance(mandatory, list) or not all(isinstance(s, str) and s for s in mandatory):
        raise ValidationError(f"{policy_path}: mandatory_stages must be a list of stage IDs")
    if "release" not in mandatory:
        raise ValidationError(f"{policy_path}: 'release' must be in mandatory_stages")

    triggers = data["risk_triggers"]
    if not isinstance(triggers, list) or not all(isinstance(t, str) and t for t in triggers):
        raise ValidationError(f"{policy_path}: risk_triggers must be a list of trigger identifiers")

    if data.get("allow_self_approval") is True:
        raise ValidationError(f"{policy_path}: allow_self_approval cannot be true")

    return data


def load_harness_manifest_and_policy(
    repo_root: Path, harness_id: str
) -> tuple[dict[str, Any], dict[str, Any], Path, Path]:
    """Load manifest.yaml and its referenced approval_policy for a harness."""
    manifest_path = repo_root / "harnesses" / harness_id / "manifest.yaml"
    manifest = load_manifest(manifest_path, repo_root=repo_root)
    if manifest["id"] != harness_id:
        raise ValidationError(f"{manifest_path}: id must equal '{harness_id}'")
    policy_path = repo_root / manifest["approval_policy"]
    policy = load_approval_policy(policy_path)
    return manifest, policy, manifest_path, policy_path
