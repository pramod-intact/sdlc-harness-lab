"""Deterministic independent harness + application pack packager and deployer."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from controller.config import (
    EXPECTED_AGENT_COUNTS,
    ValidationError,
    load_approval_policy,
    load_manifest,
    load_yaml,
    validate_harness,
    validate_pack,
)

_FORBIDDEN_FILE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "credentials",
        re.compile(r"(^|/)(\.env(\..+)?|.*credentials.*|.*secrets?.*|.*\.(pem|key|p12))$", re.I),
    ),
    (
        "telemetry_db",
        re.compile(r"(^|/).*(\.(db|db3|duckdb)|telemetry[^/]*\.(json|log|db))$", re.I),
    ),
    ("hidden_tests", re.compile(r"(^|/).*(hidden[_-]?tests?|grader[_-]?tests?)(/|$)", re.I)),
    ("run_hooks", re.compile(r"(^|/)(\.github/workflows/|\.git/hooks/)", re.I)),
)


class PackagingError(ValidationError):
    """Raised when deployment target validation or packaging guardrails fail."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check_forbidden_path(rel_posix: str) -> None:
    norm = rel_posix.replace("\\", "/")
    for category, pattern in _FORBIDDEN_FILE_PATTERNS:
        if pattern.search(norm):
            raise PackagingError(
                f"Forbidden artifact ({category}) rejected from deployment bundle: {norm}"
            )


def _check_clean_target(target_dir: Path) -> None:
    if not target_dir.exists():
        return
    if not target_dir.is_dir():
        raise PackagingError(f"Target path exists and is not a directory: {target_dir}")

    if (target_dir / ".git").exists():
        proc = subprocess.run(
            ["git", "-C", str(target_dir), "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            raise PackagingError(f"Target git workspace is dirty: {target_dir}")

    non_git_entries = [p.name for p in target_dir.iterdir() if p.name != ".git"]
    if non_git_entries:
        raise PackagingError(
            f"Target directory is not clean ({len(non_git_entries)} existing item(s)): {target_dir}"
        )


def collect_pack_files(repo_root: Path, pack_id: str) -> list[str]:
    pack = validate_pack(repo_root, pack_id)
    files = sorted(set(pack["specification_files"] + pack["scenario_files"]))
    return files


def compute_pack_digest(repo_root: Path, pack_id: str) -> tuple[str, dict[str, str]]:
    files = collect_pack_files(repo_root, pack_id)
    per_file: dict[str, str] = {}
    combined = hashlib.sha256()
    for rel in files:
        file_hash = _sha256_file(repo_root / rel)
        per_file[rel] = file_hash
        combined.update(f"{rel}:{file_hash}\n".encode())
    return combined.hexdigest(), per_file


def _collect_pack_and_scenario_files(
    repo_root: Path,
    pack_id: str,
    scenario_id: str | None = None,
) -> list[str]:
    pack = validate_pack(repo_root, pack_id)
    spec_files = list(pack["specification_files"])

    if scenario_id is None:
        return sorted(set(spec_files + list(pack["scenario_files"])))

    scen_manifest_rel = f"scenarios/{pack_id}/manifest.yaml"
    scen_manifest = load_yaml(repo_root / scen_manifest_rel)
    by_id = {entry["id"]: entry["file"] for entry in scen_manifest.get("scenarios", [])}
    if scenario_id not in by_id:
        raise PackagingError(
            f"Unknown scenario '{scenario_id}' for pack '{pack_id}'. "
            f"Available: {', '.join(sorted(by_id))}"
        )
    selected_rel = by_id[scenario_id]
    return sorted(set(spec_files + [scen_manifest_rel, selected_rel]))


def _render_copilot_instructions(
    repo_root: Path,
    manifest: dict[str, Any],
    policy: dict[str, Any],
) -> bytes:
    """Render stack-independent .github/copilot-instructions.md with LF line endings."""
    stages_str = " -> ".join(manifest["stages"])
    mandatory_str = ", ".join(policy["mandatory_stages"])
    triggers = policy.get("risk_triggers", [])
    triggers_str = ", ".join(triggers) if triggers else "none"
    agent_names = [Path(rel).name.removesuffix(".agent.md") for rel in manifest["agents"]]
    agents_str = ", ".join(agent_names) if agent_names else "none (human-led)"

    lines = [
        f"# Copilot CLI Harness Instructions (Harness {manifest['id']} v{manifest['version']})",
        "",
        "## Harness Configuration",
        f"- Harness ID: `{manifest['id']}`",
        f"- Mode: `{manifest['mode']}`",
        f"- Ordered Stages: `{stages_str}`",
        f"- Custom Agents ({len(agent_names)}): `{agents_str}`",
        f"- Approval Policy Mode: `{policy['mode']}`",
        f"- Mandatory Approval Stages: `{mandatory_str}`",
        f"- Risk Triggers: `{triggers_str}`",
        "",
        "## Governance Invariants",
        "- Follow the ordered workflow stages strictly; do not skip stages.",
        "- Self-approval is prohibited. Only a human operator may approve gated stages.",
        "- High and critical security findings block release until remediated and re-verified.",
        "- Do not rely on hidden tests, credentials, or external telemetry databases.",
        "- Read the supplied application specification and selected scenario under "
        "`application-pack/` before modifying code.",
        "",
    ]

    for std_rel in ("policies/engineering-standards.md", "policies/security-standards.md"):
        std_path = repo_root / std_rel
        if std_path.is_file():
            std_text = std_path.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
            lines.append(f"<!-- Included from {std_rel} -->")
            lines.append(std_text)
            lines.append("")

    return ("\n".join(lines).rstrip() + "\n").encode("utf-8")


def _copy_relative(repo_root: Path, rel_path: str, dest_root: Path) -> None:
    src = repo_root / rel_path
    dst = dest_root / rel_path
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def package_harness(
    repo_root: Path,
    harness_id: str,
    pack_id: str,
    output_dir: Path,
) -> dict[str, Any]:
    """Legacy foundation packager preserving harness/ + application-pack/ layout."""
    harness = validate_harness(repo_root, harness_id)
    pack_sha256, pack_file_hashes = compute_pack_digest(repo_root, pack_id)

    if output_dir.exists():
        shutil.rmtree(output_dir)
    harness_dest = output_dir / "harness"
    pack_dest = output_dir / "application-pack"
    harness_dest.mkdir(parents=True, exist_ok=True)
    pack_dest.mkdir(parents=True, exist_ok=True)

    harness_dir = repo_root / "harnesses" / harness_id
    for item in sorted(harness_dir.rglob("*")):
        if item.is_file():
            rel = item.relative_to(repo_root).as_posix()
            _copy_relative(repo_root, rel, harness_dest)

    runtime = harness["runtime"]
    shared_refs = [
        runtime[k]
        for k in ("execution_contract", "prompt_template", "handoff_schema")
        if k in runtime
    ]
    for rel in sorted(set(shared_refs + harness["policies"] + harness["agents"])):
        _copy_relative(repo_root, rel, harness_dest)

    for rel in sorted(pack_file_hashes):
        _copy_relative(repo_root, rel, pack_dest)

    manifest = {
        "schema_version": "1.0",
        "harness_id": harness_id,
        "pack_id": pack_id,
        "pack_sha256": pack_sha256,
        "pack_files": pack_file_hashes,
    }
    (output_dir / "deployment-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def deploy_harness(
    *,
    repo_root: Path,
    harness_id: str,
    pack_id: str,
    target_dir: Path,
    scenario_id: str | None = None,
    dry_run: bool = False,
    manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Independently deploy a harness (A/B/C/D) and separate byte-identical application pack.

    Installs:
      - .github/copilot-instructions.md
      - .github/agents/*.agent.md (0 for A, 1 for B, 7 for C/D)
      - harness-config/manifest.yaml and approval policy YAML
      - application-pack/<spec and selected scenario files> (byte-identical across harnesses)
      - deployment-manifest.json (versions and SHA-256 checksums)
    """
    resolved_root = repo_root.resolve()
    resolved_target = target_dir.resolve()
    _check_clean_target(resolved_target)

    resolved_manifest = (
        manifest_path.resolve()
        if manifest_path is not None
        else (resolved_root / "harnesses" / harness_id / "manifest.yaml").resolve()
    )
    manifest = load_manifest(resolved_manifest, repo_root=resolved_root)
    if manifest["id"] != harness_id:
        raise PackagingError(
            f"Manifest id '{manifest['id']}' does not match requested harness '{harness_id}'"
        )

    expected_count = EXPECTED_AGENT_COUNTS.get(harness_id)
    if expected_count is not None and len(manifest["agents"]) != expected_count:
        raise PackagingError(
            f"Harness {harness_id} must declare exactly {expected_count} agent(s), "
            f"found {len(manifest['agents'])}"
        )

    policy_rel = manifest["approval_policy"]
    policy_path = (resolved_root / policy_rel).resolve()
    policy = load_approval_policy(policy_path)

    # Plan all output files: dest_rel_posix -> (source_path | None, raw_bytes | None)
    planned: dict[str, tuple[Path | None, bytes | None]] = {}

    def _add_file(dest_rel: str, src: Path | None = None, content: bytes | None = None) -> None:
        norm = dest_rel.replace("\\", "/")
        _check_forbidden_path(norm)
        if norm in planned:
            raise PackagingError(f"Conflicting destination file path: {norm}")
        if (resolved_target / norm).exists():
            raise PackagingError(f"Conflicting pre-existing file at target: {norm}")
        planned[norm] = (src, content)

    instructions_bytes = _render_copilot_instructions(resolved_root, manifest, policy)
    _add_file(".github/copilot-instructions.md", content=instructions_bytes)

    installed_agents: list[str] = []
    for agent_rel in manifest["agents"]:
        _check_forbidden_path(agent_rel)
        src_agent = resolved_root / agent_rel
        dest_agent = f".github/agents/{src_agent.name}"
        _add_file(dest_agent, src=src_agent)
        installed_agents.append(dest_agent)

    _add_file("harness-config/manifest.yaml", src=resolved_manifest)
    _add_file(f"harness-config/{policy_path.name}", src=policy_path)
    _add_file(f"harnesses/{harness_id}/manifest.yaml", src=resolved_manifest)
    _add_file(f"policies/{policy_path.name}", src=policy_path)

    for support_rel in (
        "policies/engineering-standards.md",
        "policies/security-standards.md",
        "shared/handoff-schema.yaml",
        "shared/execution-contract.yaml",
    ):
        support_src = resolved_root / support_rel
        if support_src.is_file():
            _add_file(support_rel, src=support_src)

    pack_rel_files = _collect_pack_and_scenario_files(resolved_root, pack_id, scenario_id)
    pack_hashes: dict[str, str] = {}
    pack_combined = hashlib.sha256()
    for rel in pack_rel_files:
        _check_forbidden_path(rel)
        src_pack = resolved_root / rel
        file_sha = _sha256_file(src_pack)
        pack_hashes[rel] = file_sha
        pack_combined.update(f"{rel}:{file_sha}\n".encode())
        _add_file(f"application-pack/{rel}", src=src_pack)

    file_checksums: dict[str, str] = {}
    for dest_rel in sorted(planned):
        src, raw = planned[dest_rel]
        if raw is not None:
            file_checksums[dest_rel] = _sha256_bytes(raw)
        elif src is not None:
            file_checksums[dest_rel] = _sha256_file(src)

    deployment_manifest: dict[str, Any] = {
        "schema_version": "1.0",
        "dry_run": dry_run,
        "harness_id": harness_id,
        "harness_version": manifest["version"],
        "harness_mode": manifest["mode"],
        "policy_mode": policy["mode"],
        "policy_sha256": _sha256_file(policy_path),
        "agent_count": len(installed_agents),
        "agents": sorted(installed_agents),
        "pack_id": pack_id,
        "scenario_id": scenario_id,
        "pack_sha256": pack_combined.hexdigest(),
        "pack_files": pack_hashes,
        "files": file_checksums,
    }

    if not dry_run:
        resolved_target.mkdir(parents=True, exist_ok=True)
        for dest_rel in sorted(planned):
            src, raw = planned[dest_rel]
            dst = resolved_target / dest_rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if raw is not None:
                dst.write_bytes(raw)
            elif src is not None:
                shutil.copy2(src, dst)

        manifest_bytes = (json.dumps(deployment_manifest, indent=2, sort_keys=True) + "\n").encode(
            "utf-8"
        )
        (resolved_target / "deployment-manifest.json").write_bytes(manifest_bytes)

    return deployment_manifest
