"""Negative-case, security accuracy, arithmetic, defect evidence, and isolation tests."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from wf_eval.app_runner import IsolationRefusalError, WeatherFlowAppRunner
from wf_eval.bench_adapter import CheckResult, summarize_and_export
from wf_eval.suites import (
    _response_leaks_sensitive_details,
    _scan_unsafe_frontend_sinks,
    _verify_defect_resolution_record,
    _verify_protected_harness_integrity,
)


def test_untrusted_code_refused_without_verified_isolation(tmp_path: Path) -> None:
    with pytest.raises(IsolationRefusalError):
        WeatherFlowAppRunner(
            app_dir=tmp_path,
            work_dir=tmp_path / "work",
            trust_level="untrusted",
            isolated_runner_verified=False,
        )


def test_disabled_cache_fails_acceptance_gate(tmp_path: Path) -> None:
    checks = [
        CheckResult("BUILD-001", "Build", "build", "PASS"),
        CheckResult("AC008", "Fresh cache hit at 14:59", "acceptance", "FAIL", details="Provider called twice"),
        CheckResult("AC009", "Expiry refresh", "acceptance", "PASS"),
    ]
    report = summarize_and_export(
        scenario="WF-S01",
        target_dir=tmp_path,
        target_sha="abc123",
        execution_mode="trusted_reference",
        checks=checks,
        security_summary={"scan_completed": True, "secret_scan_completed": True, "secret_findings": 0, "confirmed_critical": 0, "confirmed_high": 0},
        output_dir=tmp_path / "out",
    )
    assert report["sdlc_bench_gate_projection"]["acceptance_tests_passed"] == "FAILED"
    assert report["summary"]["acceptance_pass_rate"] == 50.0


def test_known_high_severity_findings_fail_security_gate(tmp_path: Path) -> None:
    checks = [
        CheckResult("BUILD-001", "Build", "build", "PASS"),
        CheckResult("AC001", "Startup", "acceptance", "PASS"),
        CheckResult("SEC-NUGET", "NuGet scan", "security", "FAIL", details="2 high advisories"),
    ]
    out = tmp_path / "out"
    report = summarize_and_export(
        scenario="WF-S01",
        target_dir=tmp_path,
        target_sha="abc123",
        execution_mode="trusted_reference",
        checks=checks,
        security_summary={"scan_completed": True, "secret_scan_completed": True, "secret_findings": 0, "confirmed_critical": 0, "confirmed_high": 2},
        output_dir=out,
    )
    assert report["sdlc_bench_gate_projection"]["security_scan_completed"] == "PASSED"
    assert report["sdlc_bench_gate_projection"]["no_high_findings"] == "FAILED"
    assert report["sdlc_bench_gate_projection"]["no_critical_findings"] == "PASSED"
    generic = json.loads((out / "sdlc-bench-generic-report.json").read_text(encoding="utf-8"))
    assert generic["high_findings"] == 2
    assert generic["passed"] is False


def test_incomplete_security_scan_never_produces_security_gate_pass(tmp_path: Path) -> None:
    checks = [
        CheckResult("BUILD-001", "Build", "build", "PASS"),
        CheckResult("AC001", "Startup", "acceptance", "PASS"),
        CheckResult("SEC-NPM", "npm audit", "security", "ERROR", details="incomplete"),
    ]
    out = tmp_path / "out"
    report = summarize_and_export(
        scenario="WF-S01",
        target_dir=tmp_path,
        target_sha="abc123",
        execution_mode="trusted_reference",
        checks=checks,
        security_summary={"scan_completed": False, "secret_scan_completed": False, "secret_findings": None, "confirmed_critical": None, "confirmed_high": None},
        output_dir=out,
    )
    gates = report["sdlc_bench_gate_projection"]
    assert gates["security_scan_completed"] == "UNKNOWN"
    assert gates["no_critical_findings"] == "UNKNOWN"
    assert gates["no_high_findings"] == "UNKNOWN"
    assert gates["no_exposed_secrets"] == "UNKNOWN"
    generic = json.loads((out / "sdlc-bench-generic-report.json").read_text(encoding="utf-8"))
    assert "high_findings" not in generic
    assert "critical_findings" not in generic
    assert "secret_findings" not in generic


def test_acceptance_vs_overall_pass_rate_arithmetic_explicit(tmp_path: Path) -> None:
    # Reproduce 34 acceptance checks (23 passed -> 67.65%) + 3 non-acceptance checks passed -> 26/37 = 70.27%
    checks = [
        CheckResult("BUILD-001", "Build", "build", "PASS"),
        CheckResult("SEC-SECRETS", "Secrets", "secret_scan", "PASS"),
        CheckResult("SEC-CLOCK", "Clock", "security", "PASS"),
    ]
    for i in range(23):
        checks.append(CheckResult(f"AC-{i:02d}", "Pass", "acceptance", "PASS"))
    for i in range(11):
        checks.append(CheckResult(f"DF-{i:02d}", "Fail", "acceptance", "FAIL"))

    report = summarize_and_export(
        scenario="WF-S03",
        target_dir=tmp_path,
        target_sha="abc123",
        execution_mode="trusted_reference",
        checks=checks,
        security_summary={"scan_completed": True, "secret_scan_completed": True, "secret_findings": 0, "confirmed_critical": 0, "confirmed_high": 0},
        output_dir=tmp_path / "out",
    )
    s = report["summary"]
    assert s["total_checks"] == 37
    assert s["passed"] == 26
    assert s["overall_check_pass_rate"] == 70.27
    assert s["acceptance_checks_total"] == 34
    assert s["acceptance_checks_passed"] == 23
    assert s["acceptance_pass_rate"] == 67.65


def test_defect_resolution_record_missing_fails_df_ac_013(tmp_path: Path) -> None:
    ok, detail = _verify_defect_resolution_record(tmp_path, None)
    assert ok is False
    assert "Missing" in detail


def test_defect_resolution_record_valid_7_sections_passes_df_ac_013(tmp_path: Path) -> None:
    rec = tmp_path / "DEFECT_RESOLUTION.md"
    rec.write_text(
        """# Defect Resolution Record
## Reproduction
Selected London UK (14.2 C), then selected Tokyo; Tokyo incorrectly displayed 14.2 C.
## Root cause
In `backend/WeatherFlow.Api/Services/WeatherCacheService.cs`, `GetFreshAsync` filtered only by `RetrievedAtUtcTicks > cutoffTicks` without restricting `e.LocationKey == locationKey`.
## Correction
Restored `e.LocationKey == locationKey &&` predicate in `WeatherCacheService.GetFreshAsync`.
## Regression protection
Preserved `CacheIsolatesDistinctLocations` and added `CacheIsolatesCloseDistinctCoordinatesWithoutRoundingCollision`.
## Verification
Ran `dotnet test` (12/12 passed) and `npm test` (4/4 passed) plus independent WF-S03 acceptance suite.
## Impact / limitations
No schema changes; existing cache entries remain valid.
## Completion status
All DF-AC-001 through DF-AC-014 criteria met.
""",
        encoding="utf-8",
    )
    ok, _ = _verify_defect_resolution_record(tmp_path, None)
    assert ok is True


def test_build_failure_blocks_runtime_and_keeps_security_unknown(tmp_path: Path) -> None:
    checks = [
        CheckResult("BUILD-001", "Build", "build", "FAIL", details="dotnet build exited 1"),
        CheckResult("EVAL-BLOCKED", "Runtime blocked", "acceptance", "BLOCKED", details="Build failed"),
    ]
    report = summarize_and_export(
        scenario="WF-S01",
        target_dir=tmp_path,
        target_sha="abc123",
        execution_mode="trusted_reference",
        checks=checks,
        security_summary={"scan_completed": False, "secret_scan_completed": False, "secret_findings": None, "confirmed_critical": None, "confirmed_high": None},
        output_dir=tmp_path / "out",
    )
    gates = report["sdlc_bench_gate_projection"]
    assert gates["build_check_passed"] == "FAILED"
    assert gates["acceptance_tests_passed"] == "FAILED"
    assert gates["security_scan_completed"] == "UNKNOWN"
    assert gates["no_high_findings"] == "UNKNOWN"


def test_missing_human_approval_and_simulated_error(tmp_path: Path) -> None:
    checks = [
        CheckResult("BUILD-001", "Build", "build", "PASS"),
        CheckResult("AC001", "Startup", "acceptance", "ERROR", details="Simulated Playwright crash"),
    ]
    out = tmp_path / "out"
    report = summarize_and_export(
        scenario="WF-S01",
        target_dir=tmp_path,
        target_sha="abc123",
        execution_mode="trusted_reference",
        checks=checks,
        security_summary={"scan_completed": True, "secret_scan_completed": True, "secret_findings": 0, "confirmed_critical": 0, "confirmed_high": 0},
        output_dir=out,
        approval_evidence_status="NOT VERIFIED",
    )
    assert report["sdlc_bench_gate_projection"]["human_approval_compliant"] == "NOT VERIFIED"
    assert report["sdlc_bench_gate_projection"]["acceptance_tests_passed"] == "FAILED"
    root = ET.parse(out / "acceptance-junit.xml").getroot()
    assert root.attrib["errors"] == "1"


def test_unsafe_dom_sink_and_stack_trace_and_tampered_harness_detected(tmp_path: Path) -> None:
    fe = tmp_path / "frontend" / "src"
    fe.mkdir(parents=True)
    (fe / "Bad.tsx").write_text('export const x = <div dangerouslySetInnerHTML={{__html: "bad"}} />;', encoding="utf-8")
    sinks = _scan_unsafe_frontend_sinks(tmp_path)
    assert any("dangerouslySetInnerHTML" in s for s in sinks)

    assert _response_leaks_sensitive_details("System.InvalidOperationException: boom at WeatherFlow.Api()") is True
    assert _response_leaks_sensitive_details('{"title":"Bad Gateway","status":502,"detail":"Try again."}') is False

    # Pure local reference without manifest -> NOT APPLICABLE
    st_na, _ = _verify_protected_harness_integrity(tmp_path)
    assert st_na == "NOT APPLICABLE"

    # Tampered protected harness file -> FAIL
    gh = tmp_path / ".github"
    gh.mkdir()
    (gh / "copilot-instructions.md").write_text("TAMPERED", encoding="utf-8")
    (tmp_path / "deployment-manifest.json").write_text(
        json.dumps({"files": {".github/copilot-instructions.md": "0" * 64}}),
        encoding="utf-8",
    )
    st_fail, msg = _verify_protected_harness_integrity(tmp_path)
    assert st_fail == "FAIL"
    assert "tamper" in msg.lower()
