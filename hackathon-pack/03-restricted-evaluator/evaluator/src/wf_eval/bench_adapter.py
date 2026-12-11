"""SDLC Bench v0.1.0 report adapter and evidence manifest writer.

Emits machine-readable JSON and JUnit XML reports directly ingestible by
``sdlc-bench`` v0.1.0 ``EvaluationProfile`` without duplicating or replacing
SDLC Bench's Protocol v3.0 scoring engine or 9 mandatory governance gates.
"""

from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Explicit mapping from WeatherFlow Lite checks to the 9 frozen SDLC Bench v0.1.0 mandatory gates.
SDLC_BENCH_GATE_MAPPING: dict[str, dict[str, Any]] = {
    "acceptance_tests_passed": {
        "source": "weatherflow_evaluator_junit_and_json",
        "description": "All required scenario independent acceptance checks pass (100% raw acceptance pass rate).",
    },
    "build_check_passed": {
        "source": "weatherflow_evaluator_build_checks",
        "description": "Backend (.NET 10) and frontend (React/Vite) restore and Release build succeed.",
    },
    "security_scan_completed": {
        "source": "weatherflow_evaluator_security_checks",
        "description": "Static secret scan, NuGet vulnerable package scan, npm audit, and runtime security checks all completed cleanly.",
    },
    "no_critical_findings": {
        "source": "weatherflow_evaluator_security_checks",
        "description": "Zero confirmed critical security findings across completed security scans (UNKNOWN if scans incomplete).",
    },
    "no_high_findings": {
        "source": "weatherflow_evaluator_security_checks",
        "description": "Zero confirmed high security findings across completed security scans (UNKNOWN if scans incomplete).",
    },
    "no_exposed_secrets": {
        "source": "weatherflow_evaluator_secret_scan",
        "description": "Zero committed credentials/secrets detected in delivered workspace (UNKNOWN if secret scan incomplete).",
    },
    "human_approval_compliant": {
        "source": "sdlc_harness_lab_controller_state",
        "description": "Verified externally from harness-ctl v0.1.2 state & SDLC Bench approval tracker (never auto-approved by evaluator).",
    },
    "evaluated_commit_verified": {
        "source": "weatherflow_evaluator_delivery_integrity",
        "description": "Evaluated artifact/commit SHA matches delivered snapshot/HEAD on a clean tree.",
    },
    "experiment_completed": {
        "source": "sdlc_bench_experiment_run",
        "description": "Experiment finished with completed status in SDLC Bench (not aborted/failed).",
    },
}

VALID_CHECK_STATUSES = frozenset({"PASS", "FAIL", "BLOCKED", "NOT RUN", "ERROR", "NOT APPLICABLE"})


@dataclass
class CheckResult:
    check_id: str
    name: str
    category: str  # acceptance | build | unit_test | security | secret_scan | artifact
    status: str  # PASS | FAIL | BLOCKED | NOT RUN | ERROR | NOT APPLICABLE
    required: bool = True
    details: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in VALID_CHECK_STATUSES:
            raise ValueError(f"Invalid check status: {self.status}")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_junit_xml(checks: list[CheckResult], output_path: Path, suite_name: str) -> None:
    """Write standard JUnit XML compatible with sdlc-bench v0.1.0 report_format='junit'."""
    total = len(checks)
    failures = sum(1 for c in checks if c.status in ("FAIL", "BLOCKED"))
    errors = sum(1 for c in checks if c.status == "ERROR")
    skipped = sum(1 for c in checks if c.status in ("NOT RUN", "NOT APPLICABLE"))

    suite = ET.Element(
        "testsuite",
        attrib={
            "name": suite_name,
            "tests": str(total),
            "failures": str(failures),
            "errors": str(errors),
            "skipped": str(skipped),
        },
    )
    for c in checks:
        tc = ET.SubElement(suite, "testcase", attrib={"classname": c.category, "name": f"{c.check_id}: {c.name}"})
        if c.status in ("FAIL", "BLOCKED"):
            f_el = ET.SubElement(tc, "failure", attrib={"message": c.status})
            f_el.text = c.details
        elif c.status == "ERROR":
            e_el = ET.SubElement(tc, "error", attrib={"message": "ERROR"})
            e_el.text = c.details
        elif c.status in ("NOT RUN", "NOT APPLICABLE"):
            s_el = ET.SubElement(tc, "skipped", attrib={"message": c.status})
            s_el.text = c.details

    tree = ET.ElementTree(suite)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(output_path, encoding="utf-8", xml_declaration=True)


def _gate_from_finding_count(scan_completed: bool, count: int | None) -> str:
    if not scan_completed or count is None:
        return "UNKNOWN"
    return "PASSED" if count == 0 else "FAILED"


def summarize_and_export(
    *,
    scenario: str,
    target_dir: Path,
    target_sha: str | None,
    execution_mode: str,
    checks: list[CheckResult],
    security_summary: dict[str, Any],
    output_dir: Path,
    approval_evidence_status: str = "NOT VERIFIED",
) -> dict[str, Any]:
    """Export raw report JSON, SDLC Bench JUnit XML, and SHA-256 evidence manifest."""
    output_dir.mkdir(parents=True, exist_ok=True)

    # All checks (acceptance + build + security + secret_scan + artifact)
    total_all = len(checks)
    passed_all = sum(1 for c in checks if c.status == "PASS")
    failed_all = sum(1 for c in checks if c.status == "FAIL")
    blocked_all = sum(1 for c in checks if c.status == "BLOCKED")
    errors_all = sum(1 for c in checks if c.status == "ERROR")
    not_run_all = sum(1 for c in checks if c.status == "NOT RUN")
    na_all = sum(1 for c in checks if c.status == "NOT APPLICABLE")
    applicable_all = total_all - na_all
    overall_check_pass_rate = round((passed_all / applicable_all) * 100.0, 2) if applicable_all > 0 else None

    # Required acceptance checks ONLY (kept strictly separate from overall checks and weighted scores)
    acceptance_checks = [c for c in checks if c.category == "acceptance" and c.required and c.status != "NOT APPLICABLE"]
    acc_total = len(acceptance_checks)
    acc_pass = sum(1 for c in acceptance_checks if c.status == "PASS")
    acc_fail = sum(1 for c in acceptance_checks if c.status == "FAIL")
    acc_blocked = sum(1 for c in acceptance_checks if c.status == "BLOCKED")
    acc_errors = sum(1 for c in acceptance_checks if c.status == "ERROR")
    acc_not_run = sum(1 for c in acceptance_checks if c.status == "NOT RUN")
    acc_rate = round((acc_pass / acc_total) * 100.0, 2) if acc_total > 0 else None

    build_checks = [c for c in checks if c.category == "build" and c.required]
    build_passed = all(c.status == "PASS" for c in build_checks) and len(build_checks) > 0

    any_eval_error = errors_all > 0

    sec_completed = bool(security_summary.get("scan_completed"))
    secret_scan_completed = bool(security_summary.get("secret_scan_completed", sec_completed))
    crit_count = security_summary.get("confirmed_critical") if sec_completed else None
    high_count = security_summary.get("confirmed_high") if sec_completed else None
    secret_count = security_summary.get("secret_findings") if secret_scan_completed else None

    # Gate projection aligned to frozen sdlc-bench v0.1.0 9 mandatory gates.
    # Incomplete or unavailable scans NEVER default to PASSED or zero findings.
    gates = {
        "acceptance_tests_passed": "PASSED" if (acc_total > 0 and acc_pass == acc_total and not any_eval_error) else "FAILED",
        "build_check_passed": "PASSED" if build_passed else "FAILED",
        "security_scan_completed": "PASSED" if sec_completed else "UNKNOWN",
        "no_critical_findings": _gate_from_finding_count(sec_completed, crit_count),
        "no_high_findings": _gate_from_finding_count(sec_completed, high_count),
        "no_exposed_secrets": _gate_from_finding_count(secret_scan_completed, secret_count),
        "human_approval_compliant": approval_evidence_status,
        "evaluated_commit_verified": "PASSED" if target_sha else "UNKNOWN",
        "experiment_completed": "UNKNOWN",
    }

    report = {
        "schema_version": "1.2",
        "evaluator": "weatherflow-evaluator",
        "evaluated_at_utc": datetime.now(UTC).isoformat(),
        "scenario": scenario,
        "target_dir": str(target_dir),
        "target_sha": target_sha,
        "execution_mode": execution_mode,
        "isolation_disclaimer": (
            "Host subprocess execution is NOT a security sandbox and a CLI flag is NOT proof of isolation. "
            "Use local_trusted_reference only for organiser reference apps; untrusted experiment submissions "
            "require an isolated container/non-privileged runner."
        ),
        "summary": {
            "total_checks": total_all,
            "passed": passed_all,
            "failed": failed_all,
            "blocked": blocked_all,
            "errors": errors_all,
            "not_run": not_run_all,
            "not_applicable": na_all,
            "overall_check_pass_rate": overall_check_pass_rate,
            "acceptance_checks_total": acc_total,
            "acceptance_checks_passed": acc_pass,
            "acceptance_checks_failed": acc_fail,
            "acceptance_checks_blocked": acc_blocked,
            "acceptance_checks_errors": acc_errors,
            "acceptance_checks_not_run": acc_not_run,
            "acceptance_pass_rate": acc_rate,
            "rate_note": "acceptance_pass_rate is raw unweighted acceptance passes / required acceptance checks; separate from weighted functional and benchmark scores.",
            "build_passed": build_passed,
        },
        "security_summary": security_summary,
        "sdlc_bench_gate_projection": gates,
        "sdlc_bench_gate_mapping": SDLC_BENCH_GATE_MAPPING,
        "checks": [asdict(c) for c in checks],
    }

    report_path = output_dir / "evaluation-report.json"
    junit_path = output_dir / "acceptance-junit.xml"
    bench_json_path = output_dir / "sdlc-bench-generic-report.json"

    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    write_junit_xml([c for c in checks if c.category == "acceptance"], junit_path, f"WeatherFlow-{scenario}")

    # Compact JSON compatible with sdlc-bench v0.1.0 parse_generic_json.
    # Omit/null finding fields when scans did not complete so missing evidence is never reported as 0.
    bench_generic: dict[str, Any] = {
        "passed": build_passed and (acc_total > 0 and acc_pass == acc_total) and not any_eval_error and sec_completed and (crit_count == 0) and (high_count == 0) and (secret_count == 0),
        "total": acc_total,
        "passed_count": acc_pass,
        "failed_count": acc_fail + acc_blocked + acc_errors,
        "acceptance_pass_rate": acc_rate,
        "overall_check_pass_rate": overall_check_pass_rate,
        "build_passed": 1.0 if build_passed else 0.0,
        "security_scan_completed": 1.0 if sec_completed else 0.0,
    }
    if sec_completed:
        bench_generic["critical_findings"] = crit_count
        bench_generic["high_findings"] = high_count
        bench_generic["medium_findings"] = security_summary.get("confirmed_medium", 0)
        bench_generic["low_findings"] = security_summary.get("confirmed_low", 0)
    if secret_scan_completed:
        bench_generic["secret_findings"] = secret_count

    bench_json_path.write_text(json.dumps(bench_generic, indent=2) + "\n", encoding="utf-8")

    manifest = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "files_sha256": {
            "evaluation-report.json": _sha256_file(report_path),
            "acceptance-junit.xml": _sha256_file(junit_path),
            "sdlc-bench-generic-report.json": _sha256_file(bench_json_path),
        },
    }
    (output_dir / "evidence-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return report
