"""Deterministic risk evaluation and security blocker checks for SDLC workflows."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from controller.config import DEFAULT_RISK_TRIGGERS

KNOWN_RISK_TRIGGERS = frozenset(DEFAULT_RISK_TRIGGERS)
BLOCKING_SECURITY_SEVERITIES = frozenset({"high", "critical"})

# Stack-agnostic deterministic path/content heuristics mapped to stable risk triggers.
_PATH_TRIGGER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("authentication", re.compile(r"(^|/)(auth|authn|login|oauth|oidc|jwt|session)[^/]*$", re.I)),
    ("authorization", re.compile(r"(^|/)(authz|rbac|acl|permission|policy|role)[^/]*$", re.I)),
    (
        "api_contract",
        re.compile(r"(^|/)(openapi|swagger|api[-_]?contract|schema\.graphql|proto)", re.I),
    ),
    (
        "external_endpoint",
        re.compile(r"(^|/)(webhook|external|client|gateway|outbound)[^/]*$", re.I),
    ),
    (
        "dependency",
        re.compile(
            r"(^|/)(pyproject\.toml|uv\.lock|requirements[^/]*\.txt|package(-lock)?\.json|"
            r"pnpm-lock\.yaml|yarn\.lock|go\.mod|go\.sum|cargo\.toml|cargo\.lock|"
            r"pom\.xml|build\.gradle(\.kts)?|gemfile(\.lock)?|packages\.lock\.json)$",
            re.I,
        ),
    ),
    ("schema_change", re.compile(r"(^|/)(migrations?|schema|ddl)/", re.I)),
    ("destructive_migration", re.compile(r"(^|/)migrations?/.*(drop|truncate|delete|purge)", re.I)),
    (
        "data_integrity",
        re.compile(r"(^|/)(transaction|consistency|integrity|ledger|reconcil)", re.I),
    ),
    ("cache_correctness", re.compile(r"(^|/)(cache|ttl|invalidat|memoiz)", re.I)),
)

_CONTENT_TRIGGER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "destructive_migration",
        re.compile(r"\b(DROP\s+TABLE|DROP\s+COLUMN|TRUNCATE\s+TABLE)\b", re.I),
    ),
    ("schema_change", re.compile(r"\b(ALTER\s+TABLE|CREATE\s+TABLE)\b", re.I)),
    (
        "external_endpoint",
        re.compile(r"https?://(?!localhost\b|127\.0\.0\.1\b|0\.0\.0\.0\b)", re.I),
    ),
)


def detect_deterministic_risks(
    files_changed: list[str],
    workspace_dir: Path | None = None,
) -> list[str]:
    """Run stack-agnostic deterministic checks on changed files and their contents."""
    found: set[str] = set()
    for raw_path in files_changed:
        norm = raw_path.replace("\\", "/")
        for trigger, pattern in _PATH_TRIGGER_PATTERNS:
            if pattern.search(norm):
                found.add(trigger)

        if workspace_dir is not None:
            candidate = workspace_dir / norm
            if candidate.is_file() and candidate.stat().st_size <= 512_000:
                try:
                    text = candidate.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for trigger, pattern in _CONTENT_TRIGGER_PATTERNS:
                    if pattern.search(text):
                        found.add(trigger)

    return sorted(found)


def extract_agent_risk_reports(handoff: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Extract normalized known triggers and unknown/unclassified risks from an agent handoff.

    Any unrecognized risk trigger or free-form open_risk entry is classified as ``unknown_risk``
    so risk-based policies fail closed and require operator approval.
    """
    known: set[str] = set()
    unknown: list[str] = []

    raw_triggers = handoff.get("risk_triggers", [])
    if isinstance(raw_triggers, list):
        for item in raw_triggers:
            token = str(item).strip().lower()
            if not token:
                continue
            if token in KNOWN_RISK_TRIGGERS:
                known.add(token)
            else:
                unknown.append(token)
                known.add("unknown_risk")

    open_risks = handoff.get("open_risks", [])
    if isinstance(open_risks, list):
        for entry in open_risks:
            if isinstance(entry, dict):
                raw_id = str(entry.get("trigger") or entry.get("id") or "").strip().lower()
                if raw_id in KNOWN_RISK_TRIGGERS:
                    known.add(raw_id)
                else:
                    label = raw_id or str(entry.get("description") or "unspecified").strip()
                    unknown.append(label)
                    known.add("unknown_risk")
            else:
                token = str(entry).strip().lower()
                if not token:
                    continue
                if token in KNOWN_RISK_TRIGGERS:
                    known.add(token)
                else:
                    unknown.append(token)
                    known.add("unknown_risk")

    return sorted(known), unknown


def extract_blocking_security_findings(handoff: dict[str, Any]) -> list[dict[str, str]]:
    """Return any high or critical security findings declared in a handoff."""
    blockers: list[dict[str, str]] = []
    findings = handoff.get("security_findings", [])
    if not isinstance(findings, list):
        return blockers

    for item in findings:
        if isinstance(item, dict):
            severity = str(item.get("severity", "")).strip().lower()
            if severity in BLOCKING_SECURITY_SEVERITIES:
                blockers.append(
                    {
                        "id": str(item.get("id", "unspecified")),
                        "severity": severity,
                        "summary": str(item.get("summary", item.get("description", ""))),
                    }
                )
        elif isinstance(item, str):
            lower = item.lower()
            for sev in ("critical", "high"):
                if sev in lower:
                    blockers.append({"id": "unspecified", "severity": sev, "summary": item})
                    break
    return blockers


def evaluate_stage_approval(
    *,
    stage: str,
    policy: dict[str, Any],
    handoff: dict[str, Any],
    workspace_dir: Path | None = None,
) -> dict[str, Any]:
    """Combine policy rules, deterministic checks, and agent risk reports."""
    mode = policy["mode"]
    mandatory_stages = set(policy.get("mandatory_stages", []))
    configured_triggers = set(policy.get("risk_triggers", []))

    files_changed = handoff.get("files_changed", [])
    deterministic = detect_deterministic_risks(
        files_changed if isinstance(files_changed, list) else [],
        workspace_dir=workspace_dir,
    )
    agent_triggers, unknown_reports = extract_agent_risk_reports(handoff)
    combined = sorted(set(deterministic) | set(agent_triggers))

    matched_triggers: list[str] = []
    reasons: list[str] = []
    requires_approval = False

    if stage in mandatory_stages:
        requires_approval = True
        reasons.append(f"stage '{stage}' is mandatory under policy '{mode}'")

    if mode == "risk_based":
        matched = sorted(set(combined) & configured_triggers)
        if "unknown_risk" in combined and "unknown_risk" not in matched:
            # Fail closed: unknown risk ALWAYS requires approval under risk-based policy.
            matched.append("unknown_risk")
        matched_triggers = sorted(set(matched))
        if matched_triggers:
            requires_approval = True
            reasons.append(f"risk triggers fired: {', '.join(matched_triggers)}")

    security_blockers = extract_blocking_security_findings(handoff)
    if security_blockers:
        reasons.append(
            f"blocking security findings present ({len(security_blockers)} high/critical)"
        )

    return {
        "policy_mode": mode,
        "deterministic_triggers": deterministic,
        "agent_triggers": agent_triggers,
        "unknown_risk_reports": unknown_reports,
        "combined_triggers": combined,
        "matched_triggers": matched_triggers,
        "requires_approval": requires_approval,
        "security_blockers": security_blockers,
        "reasons": reasons,
    }
