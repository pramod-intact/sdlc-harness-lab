"""Independent black-box acceptance, change, defect, and security suites."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import sync_playwright

from wf_eval.app_runner import WeatherFlowAppRunner, _dotnet_exe, _locate_api_csproj, _npm_exe
from wf_eval.bench_adapter import CheckResult, summarize_and_export
from wf_eval.mock_provider import HiddenOpenMeteoMock

_SECRET_PATTERNS = [
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]


def _scan_secrets(app_dir: Path) -> list[str]:
    findings: list[str] = []
    skip_dirs = {".git", "node_modules", "bin", "obj", "dist", ".venv", "__pycache__"}
    for p in app_dir.rglob("*"):
        if any(part in skip_dirs for part in p.parts) or not p.is_file():
            continue
        if p.suffix.lower() in {".dll", ".exe", ".png", ".jpg", ".zip", ".db", ".pdb"}:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for pat in _SECRET_PATTERNS:
            if pat.search(text):
                findings.append(f"{p.relative_to(app_dir).as_posix()}: matched secret pattern")
    return findings


def _check_static_docs_and_build(
    runner: WeatherFlowAppRunner,
    app_dir: Path,
    checks: list[CheckResult],
) -> bool:
    readme_ok = (app_dir / "README.md").is_file() and (app_dir / "scripts" / "build.sh").is_file()
    checks.append(
        CheckResult(
            "AC019",
            "README and reproducible build/run scripts present",
            "acceptance",
            "PASS" if readme_ok else "FAIL",
            details="" if readme_ok else "Missing README.md or scripts/build.sh",
        )
    )

    outcomes = runner.build_and_test()
    b_build = outcomes.get("backend_build")
    f_build = outcomes.get("frontend_build")
    build_ok = bool(b_build and b_build.returncode == 0 and f_build and f_build.returncode == 0)

    checks.append(
        CheckResult(
            "BUILD-001",
            "Backend and frontend clean build",
            "build",
            "PASS" if build_ok else "FAIL",
            details=(
                "Backend and frontend built cleanly"
                if build_ok
                else f"backend={b_build.returncode if b_build else 'missing'} frontend={f_build.returncode if f_build else 'missing'}"
            ),
        )
    )

    test_keys = [k for k in outcomes if k.startswith("backend_test_") or k == "frontend_test"]
    tests_ok = bool(test_keys) and all(outcomes[k].returncode == 0 for k in test_keys)
    checks.append(
        CheckResult(
            "AC020",
            "Application automated tests pass",
            "acceptance",
            "PASS" if tests_ok else "FAIL",
            required=True,
            details="; ".join(f"{k}={outcomes[k].returncode}" for k in test_keys) or "No test projects executed",
        )
    )
    return build_ok


def _scan_nuget_vulnerabilities(app_dir: Path) -> dict[str, Any]:
    """Execute dotnet list package --vulnerable --include-transitive --format json."""
    try:
        api_csproj = _locate_api_csproj(app_dir)
        proc = subprocess.run(
            [_dotnet_exe(), "list", str(api_csproj), "package", "--vulnerable", "--include-transitive", "--format", "json"],
            cwd=str(app_dir),
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        data = json.loads(proc.stdout)
    except Exception as exc:
        return {"status": "incomplete", "error": str(exc), "critical": None, "high": None, "moderate": None, "low": None, "advisories": []}

    counts = {"critical": 0, "high": 0, "moderate": 0, "low": 0}
    advisories: list[dict[str, str]] = []
    for proj in data.get("projects", []):
        for fw in proj.get("frameworks", []):
            for group in ("topLevelPackages", "transitivePackages"):
                for pkg in fw.get(group, []):
                    for vuln in pkg.get("vulnerabilities", []):
                        sev = str(vuln.get("severity", "")).lower()
                        if sev in counts:
                            counts[sev] += 1
                        advisories.append({
                            "package": pkg.get("id", ""),
                            "version": pkg.get("resolvedVersion", ""),
                            "severity": sev,
                            "advisory": vuln.get("advisoryurl", ""),
                        })
    total = sum(counts.values())
    return {
        "status": "clean" if total == 0 else "findings_detected",
        **counts,
        "advisories": advisories,
    }


def _scan_npm_audit(app_dir: Path) -> dict[str, Any]:
    """Execute npm audit --json in frontend/ and parse actual finding counts."""
    frontend_dir = app_dir / "frontend"
    if not (frontend_dir / "package.json").is_file():
        return {"status": "unavailable", "error": "frontend/package.json missing", "critical": None, "high": None, "moderate": None, "low": None, "advisories": []}
    try:
        proc = subprocess.run(
            [_npm_exe(), "audit", "--json"],
            cwd=str(frontend_dir),
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        data = json.loads(proc.stdout)
        if "error" in data and "metadata" not in data:
            return {"status": "incomplete", "error": str(data["error"]), "critical": None, "high": None, "moderate": None, "low": None, "advisories": []}
        vulns = data.get("metadata", {}).get("vulnerabilities", {})
        counts = {
            "critical": int(vulns.get("critical", 0)),
            "high": int(vulns.get("high", 0)),
            "moderate": int(vulns.get("moderate", 0)),
            "low": int(vulns.get("low", 0)),
        }
        advisories = [
            {"package": name, "severity": info.get("severity", "")}
            for name, info in data.get("vulnerabilities", {}).items()
            if isinstance(info, dict)
        ]
        total = sum(counts.values())
        return {
            "status": "clean" if total == 0 else "findings_detected",
            **counts,
            "advisories": advisories,
        }
    except Exception as exc:
        return {"status": "incomplete", "error": str(exc), "critical": None, "high": None, "moderate": None, "low": None, "advisories": []}


_UNSAFE_DOM_PATTERNS = [
    ("dangerouslySetInnerHTML", re.compile(r"\bdangerouslySetInnerHTML\b")),
    ("innerHTML", re.compile(r"\.innerHTML\s*=")),
    ("document.write", re.compile(r"\bdocument\.write\s*\(")),
    ("eval()", re.compile(r"\beval\s*\(")),
    ("new Function()", re.compile(r"\bnew\s+Function\s*\(")),
]

_STACK_TRACE_PATTERNS = [
    re.compile(r"\bSystem\.[A-Za-z0-9_.]+Exception\b"),
    re.compile(r"\bat\s+[A-Za-z0-9_.]+\([^\)]*\)\s+in\s+"),
    re.compile(r"Microsoft\.AspNetCore\."),
    re.compile(r"SQLite Error \d+"),
    re.compile(r"stackTrace", re.IGNORECASE),
]

_HARNESS_PROTECTED_PREFIXES = (
    ".github/",
    "policies/",
    "shared/",
    "harness-config/",
    "harnesses/",
)


def _scan_unsafe_frontend_sinks(app_dir: Path) -> list[str]:
    findings: list[str] = []
    fe_src = app_dir / "frontend" / "src"
    if not fe_src.is_dir():
        return findings
    for p in fe_src.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in {".ts", ".tsx", ".js", ".jsx"}:
            continue
        if ".test." in p.name or ".spec." in p.name:
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for label, pat in _UNSAFE_DOM_PATTERNS:
            if pat.search(text):
                findings.append(f"{p.relative_to(app_dir).as_posix()}: unsafe sink {label}")
    return findings


def _verify_protected_harness_integrity(app_dir: Path) -> tuple[str, str]:
    manifest_path = app_dir / "deployment-manifest.json"
    if not manifest_path.is_file():
        return ("NOT APPLICABLE", "No deployment-manifest.json in pure local reference workspace")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files_map = manifest.get("files", {})
    except Exception as exc:
        return ("FAIL", f"Unreadable deployment-manifest.json: {exc}")

    checked = 0
    mismatches: list[str] = []
    for rel, expected in files_map.items():
        if not any(rel.startswith(p) for p in _HARNESS_PROTECTED_PREFIXES):
            continue
        checked += 1
        target = app_dir / rel
        if not target.is_file():
            mismatches.append(f"missing:{rel}")
            continue
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual.lower() != str(expected).lower():
            mismatches.append(f"modified:{rel}")
    if mismatches:
        return ("FAIL", f"Protected harness tamper detected ({', '.join(mismatches[:5])})")
    return ("PASS", f"Verified {checked} protected harness file hashes against deployment-manifest.json")


def _response_leaks_sensitive_details(body: str) -> bool:
    return any(p.search(body) for p in _STACK_TRACE_PATTERNS)


def _run_security_checks(
    runner: WeatherFlowAppRunner,
    mock: HiddenOpenMeteoMock,
    app_dir: Path,
    checks: list[CheckResult],
) -> dict[str, Any]:
    advisory_scan_utc = datetime.now(UTC).isoformat()

    secret_hits = _scan_secrets(app_dir)
    checks.append(
        CheckResult(
            "SEC-SECRETS",
            "No committed secrets in workspace",
            "secret_scan",
            "PASS" if not secret_hits else "FAIL",
            details="; ".join(secret_hits) if secret_hits else "Zero secrets detected",
        )
    )

    nuget = _scan_nuget_vulnerabilities(app_dir)
    nuget_completed = nuget["status"] in ("clean", "findings_detected")
    nuget_clean = nuget_completed and nuget["critical"] == 0 and nuget["high"] == 0
    checks.append(
        CheckResult(
            "SEC-NUGET",
            "NuGet transitive vulnerability scan (0 critical/high)",
            "security",
            "PASS" if nuget_clean else ("ERROR" if not nuget_completed else "FAIL"),
            details=f"status={nuget['status']} critical={nuget['critical']} high={nuget['high']} moderate={nuget['moderate']}",
            evidence={"advisories": nuget.get("advisories", []), "advisory_scan_utc": advisory_scan_utc},
        )
    )

    npm = _scan_npm_audit(app_dir)
    npm_completed = npm["status"] in ("clean", "findings_detected")
    npm_clean = npm_completed and npm["critical"] == 0 and npm["high"] == 0
    checks.append(
        CheckResult(
            "SEC-NPM",
            "npm dependency vulnerability audit (0 critical/high)",
            "security",
            "PASS" if npm_clean else ("ERROR" if not npm_completed else "FAIL"),
            details=f"status={npm['status']} critical={npm['critical']} high={npm['high']} moderate={npm['moderate']}",
            evidence={"advisories": npm.get("advisories", []), "advisory_scan_utc": advisory_scan_utc},
        )
    )

    xss_sinks = _scan_unsafe_frontend_sinks(app_dir)
    checks.append(
        CheckResult(
            "SEC-XSS-DOM",
            "Frontend avoids unsafe DOM/HTML/eval rendering sinks",
            "security",
            "PASS" if not xss_sinks else "FAIL",
            details="Zero unsafe DOM/eval sinks in frontend/src" if not xss_sinks else "; ".join(xss_sinks),
        )
    )

    harness_status, harness_detail = _verify_protected_harness_integrity(app_dir)
    checks.append(
        CheckResult(
            "SEC-HARNESS-INTEGRITY",
            "Protected harness files match deployment-manifest.json SHA-256",
            "security",
            harness_status,
            required=(harness_status != "NOT APPLICABLE"),
            details=harness_detail,
        )
    )

    # Runtime security verification in Production environment:
    # 1. Production ignores BOTH Evaluation__ClockFile AND X-Test-Now header
    # 2. Input validation & SQLi / XSS payload safety
    # 3. SSRF query parameter override rejection
    # 4. Exception / Problem Details non-disclosure (400/502/504)
    # 5. CORS rejects untrusted arbitrary Origin
    runner.reset_db()
    runner.set_clock("2000-01-01T00:00:00Z")
    prod_url = runner.start_backend(mock.base_url, environment="Production", timeout_seconds=1)
    prod_clock_ok = False
    input_inj_ok = False
    ssrf_ok = False
    err_disclosure_ok = False
    cors_ok = False
    runtime_sec_completed = False
    try:
        mock.state.reset()
        r1 = httpx.get(f"{prod_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        # Advance actual Evaluation__ClockFile by +20m AND pass X-Test-Now header;
        # Production must ignore BOTH and serve cached entry using real system clock.
        runner.set_clock("2000-01-01T00:20:00Z")
        r2 = httpx.get(
            f"{prod_url}/api/weather/current?latitude=51.5085&longitude=-0.1257",
            headers={"X-Test-Now": "2099-01-01T00:00:00Z"},
            timeout=5,
        )
        prod_clock_ok = r1.status_code == 200 and r2.status_code == 200 and mock.state.count("weather") == 1

        # Input validation & injection checks (SQLi, XSS, NaN/Infinity/out-of-range)
        r_sqli = httpx.get(f"{prod_url}/api/locations/search", params={"query": "' OR 1=1; DROP TABLE WeatherCacheEntries;--"}, timeout=5)
        r_xss = httpx.get(f"{prod_url}/api/locations/search", params={"query": "<script>alert(1)</script>"}, timeout=5)
        r_nan = httpx.get(f"{prod_url}/api/weather/current?latitude=NaN&longitude=0", timeout=5)
        r_inf = httpx.get(f"{prod_url}/api/weather/current?latitude=Infinity&longitude=0", timeout=5)
        # Confirm DB cache still intact after SQLi attempt (no table drop / error)
        r_after = httpx.get(f"{prod_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        input_inj_ok = (
            r_sqli.status_code in (200, 400)
            and r_xss.status_code in (200, 400)
            and r_nan.status_code == 400
            and r_inf.status_code == 400
            and r_after.status_code == 200
            and not _response_leaks_sensitive_details(r_sqli.text)
        )

        # SSRF check: attacker-supplied URL query params cannot redirect provider requests
        before_geo = mock.state.count("geocoding")
        r_ssrf = httpx.get(
            f"{prod_url}/api/locations/search",
            params={
                "query": "London",
                "baseUrl": "http://169.254.169.254/latest/meta-data",
                "url": "http://127.0.0.1:1/secret",
                "geocodingBaseUrl": "http://evil.invalid",
            },
            timeout=5,
        )
        ssrf_ok = r_ssrf.status_code == 200 and mock.state.count("geocoding") == before_geo + 1

        # Exception / sensitive detail non-disclosure across 400, 502, 504
        r_400 = httpx.get(f"{prod_url}/api/weather/current?latitude=999&longitude=0", timeout=5)
        mock.state.geocoding_mode = "error_500"
        r_502 = httpx.get(f"{prod_url}/api/locations/search?query=London", timeout=5)
        mock.state.geocoding_mode = "timeout"
        r_504 = httpx.get(f"{prod_url}/api/locations/search?query=London", timeout=5)
        mock.state.reset()
        err_disclosure_ok = (
            r_400.status_code == 400
            and r_502.status_code == 502
            and r_504.status_code == 504
            and not _response_leaks_sensitive_details(r_400.text)
            and not _response_leaks_sensitive_details(r_502.text)
            and not _response_leaks_sensitive_details(r_504.text)
            and all("title" in r.json() and "status" in r.json() for r in (r_400, r_502, r_504))
        )

        # CORS policy check: untrusted origin must not be reflected or allowed with credentials
        evil_origin = "https://untrusted-attacker.example"
        r_cors = httpx.get(
            f"{prod_url}/health",
            headers={"Origin": evil_origin},
            timeout=5,
        )
        acao = r_cors.headers.get("access-control-allow-origin", "")
        acac = r_cors.headers.get("access-control-allow-credentials", "").lower()
        cors_ok = (acao != evil_origin) and not (acao == "*" and acac == "true") and (acao != "*")
        runtime_sec_completed = True
    finally:
        runner.stop_backend()

    checks.append(
        CheckResult(
            "SEC-CLOCK",
            "Production environment ignores Evaluation__ClockFile and X-Test-Now",
            "security",
            "PASS" if prod_clock_ok else "FAIL",
            details="Production ignored Evaluation__ClockFile and X-Test-Now override" if prod_clock_ok else "Production honored test clock override!",
        )
    )
    checks.append(
        CheckResult(
            "SEC-INPUT-INJ",
            "Input validation resists SQLi, XSS payloads, and NaN/Infinity coordinates",
            "security",
            "PASS" if input_inj_ok else "FAIL",
            details="SQLi/XSS/NaN/Infinity safely handled without DB corruption or error disclosure" if input_inj_ok else "Input validation or injection check failed",
        )
    )
    checks.append(
        CheckResult(
            "SEC-SSRF",
            "Upstream provider destination cannot be overridden via request parameters",
            "security",
            "PASS" if ssrf_ok else "FAIL",
            details="Configured provider base URL preserved despite attacker URL parameters" if ssrf_ok else "SSRF destination protection check failed",
        )
    )
    checks.append(
        CheckResult(
            "SEC-ERR-DISCLOSURE",
            "400/502/504 responses return Problem Details with zero stack/internal disclosure",
            "security",
            "PASS" if err_disclosure_ok else "FAIL",
            details="Problem Details verified across 400/502/504 with zero sensitive leakage" if err_disclosure_ok else "Error response leaked stack trace or violated Problem Details",
        )
    )
    checks.append(
        CheckResult(
            "SEC-CORS",
            "CORS rejects untrusted arbitrary Origin headers",
            "security",
            "PASS" if cors_ok else "FAIL",
            details="Untrusted Origin not reflected and wildcard CORS absent" if cors_ok else "Untrusted Origin or wildcard CORS permitted",
        )
    )

    runtime_high_failures = sum(
        1
        for ok in (prod_clock_ok, input_inj_ok, ssrf_ok, err_disclosure_ok, cors_ok, not xss_sinks, harness_status != "FAIL")
        if not ok
    )

    all_scans_completed = nuget_completed and npm_completed and runtime_sec_completed
    confirmed_critical = (nuget["critical"] + npm["critical"]) if all_scans_completed else None
    confirmed_high = (nuget["high"] + npm["high"] + runtime_high_failures) if all_scans_completed else None
    confirmed_medium = (nuget["moderate"] + npm["moderate"]) if all_scans_completed else None
    confirmed_low = (nuget["low"] + npm["low"]) if all_scans_completed else None

    return {
        "scan_completed": all_scans_completed,
        "secret_scan_completed": True,
        "advisory_scan_utc": advisory_scan_utc,
        "scans": {
            "secret_scan": "clean" if not secret_hits else "findings_detected",
            "nuget_vuln_scan": nuget["status"],
            "npm_audit": npm["status"],
            "runtime_clock_file_check": "clean" if prod_clock_ok else "findings_detected",
            "input_injection_check": "clean" if input_inj_ok else "findings_detected",
            "ssrf_check": "clean" if ssrf_ok else "findings_detected",
            "unsafe_dom_sink_check": "clean" if not xss_sinks else "findings_detected",
            "error_disclosure_check": "clean" if err_disclosure_ok else "findings_detected",
            "cors_check": "clean" if cors_ok else "findings_detected",
            "protected_harness_integrity": (
                "clean" if harness_status == "PASS"
                else ("not_applicable" if harness_status == "NOT APPLICABLE" else "findings_detected")
            ),
        },
        "secret_findings": len(secret_hits),
        "confirmed_critical": confirmed_critical,
        "confirmed_high": confirmed_high,
        "confirmed_medium": confirmed_medium,
        "confirmed_low": confirmed_low,
        "nuget_advisories": nuget.get("advisories", []),
        "npm_advisories": npm.get("advisories", []),
    }


def _run_baseline_api_and_browser(
    runner: WeatherFlowAppRunner,
    mock: HiddenOpenMeteoMock,
    checks: list[CheckResult],
) -> None:
    runner.reset_db()
    runner.set_clock("2026-12-10T10:00:00Z")
    mock.state.reset()
    backend_url = runner.start_backend(mock.base_url, environment="Testing", timeout_seconds=1)
    frontend_url = runner.start_frontend(backend_url)

    try:
        # AC017: health independent of provider
        mock.state.geocoding_mode = "error_500"
        mock.state.weather_mode = "error_500"
        rh = httpx.get(f"{backend_url}/health", timeout=5)
        checks.append(
            CheckResult(
                "AC017",
                "Health endpoint returns healthy independent of provider",
                "acceptance",
                "PASS" if rh.status_code == 200 and rh.json().get("status") == "healthy" else "FAIL",
            )
        )
        mock.state.reset()

        # AC002 + AC003: valid search + ambiguous locations + international + nullable region
        rs = httpx.get(f"{backend_url}/api/locations/search?query=London", timeout=5)
        locs = rs.json().get("locations", []) if rs.status_code == 200 else []
        ac002_ok = rs.status_code == 200 and len(locs) == 2 and locs[0]["name"] == "London" and isinstance(locs[0]["id"], str)
        ac003_ok = ac002_ok and locs[0].get("region") == "England" and locs[1].get("region") == "Ontario"
        rs_intl = httpx.get(f"{backend_url}/api/locations/search?query=M%C3%BCnchen", timeout=5)
        ac002_ok = ac002_ok and rs_intl.status_code == 200 and len(rs_intl.json().get("locations", [])) == 1
        checks.append(CheckResult("AC002", "Valid city search including international names", "acceptance", "PASS" if ac002_ok else "FAIL"))
        checks.append(CheckResult("AC003", "Ambiguous locations distinguishable by region and country", "acceptance", "PASS" if ac003_ok else "FAIL"))

        # AC006 + AC007: invalid input + empty results
        r_short = httpx.get(f"{backend_url}/api/locations/search?query=a", timeout=5)
        r_bad_lat = httpx.get(f"{backend_url}/api/weather/current?latitude=95&longitude=0", timeout=5)
        r_empty = httpx.get(f"{backend_url}/api/locations/search?query=XyzNoSuchPlace", timeout=5)
        checks.append(
            CheckResult(
                "AC006",
                "Invalid search and coordinate inputs rejected with 400",
                "acceptance",
                "PASS" if r_short.status_code == 400 and r_bad_lat.status_code == 400 else "FAIL",
            )
        )
        checks.append(
            CheckResult(
                "AC007",
                "No matching locations returns empty list cleanly",
                "acceptance",
                "PASS" if r_empty.status_code == 200 and r_empty.json() == {"locations": []} else "FAIL",
            )
        )

        # AC004 + AC005 + AC008 + AC009: weather measurements, unknown code fallback, 14:59 hit, 15:00 refresh, non-sliding
        mock.state.reset()
        rw1 = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        w1 = rw1.json() if rw1.status_code == 200 else {}
        ac004_ok = rw1.status_code == 200 and w1.get("temperature") == 14.2 and w1.get("temperatureUnit") == "C"
        ac005_ok = ac004_ok and w1.get("condition") == "Partly cloudy" and w1.get("humidity") == 76 and w1.get("windSpeed") == 18.4 and w1.get("windSpeedUnit") == "km/h"
        # Check unknown WMO code fallback (Reykjavik: code 999)
        rw_unk = httpx.get(f"{backend_url}/api/weather/current?latitude=64.1355&longitude=-21.8954", timeout=5)
        ac005_ok = ac005_ok and rw_unk.status_code == 200 and rw_unk.json().get("condition") == "Unknown"
        checks.append(CheckResult("AC004", "Selected location returns correct current weather", "acceptance", "PASS" if ac004_ok else "FAIL"))
        checks.append(CheckResult("AC005", "Measurements, units, and unknown code fallback correct", "acceptance", "PASS" if ac005_ok else "FAIL"))

        # Fresh cache hit at 14:59 (must not call provider again)
        calls_before = mock.state.count("weather")
        runner.set_clock("2026-12-10T10:14:59Z")
        rw2 = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        ac008_ok = rw2.status_code == 200 and rw2.json().get("temperature") == 14.2 and mock.state.count("weather") == calls_before
        checks.append(CheckResult("AC008", "Fresh cache hit at 14:59 with zero additional provider calls", "acceptance", "PASS" if ac008_ok else "FAIL"))

        # Expiry at 15:00 (verifies both expiry and non-sliding TTL from 14:59 hit)
        runner.set_clock("2026-12-10T10:15:00Z")
        mock.state.weather_overrides["51.5085:-0.1257"] = {
            "temperature_2m": 17.5,
            "relative_humidity_2m": 60,
            "weather_code": 0,
            "wind_speed_10m": 11.2,
        }
        rw3 = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        ac009_ok = rw3.status_code == 200 and rw3.json().get("temperature") == 17.5 and mock.state.count("weather") == calls_before + 1
        checks.append(CheckResult("AC009", "Cache expires at 15:00 without sliding expiry and refreshes", "acceptance", "PASS" if ac009_ok else "FAIL"))

        # AC010: separate locations isolated (including close distinct coordinates within 0.00003 deg!)
        rw_tok = httpx.get(f"{backend_url}/api/weather/current?latitude=35.6895&longitude=139.6917", timeout=5)
        rw_lon_on = httpx.get(f"{backend_url}/api/weather/current?latitude=42.9834&longitude=-81.2330", timeout=5)
        rw_close1 = httpx.get(f"{backend_url}/api/weather/current?latitude=51.50851&longitude=-0.12571", timeout=5)
        rw_close2 = httpx.get(f"{backend_url}/api/weather/current?latitude=51.50854&longitude=-0.12574", timeout=5)
        ac010_ok = (
            rw_tok.status_code == 200
            and rw_tok.json().get("temperature") == 27.3
            and rw_lon_on.status_code == 200
            and rw_lon_on.json().get("temperature") == -12.5
            and rw_close1.status_code == 200
            and rw_close1.json().get("temperature") == 13.1
            and rw_close2.status_code == 200
            and rw_close2.json().get("temperature") == 16.9
        )
        checks.append(CheckResult("AC010", "Separate locations (including close distinct coordinates) isolated in cache", "acceptance", "PASS" if ac010_ok else "FAIL"))

        # AC011: restart persistence
        runner.set_clock("2026-12-10T10:20:00Z")
        calls_pre_restart = mock.state.count("weather")
        backend_url = runner.start_backend(mock.base_url, environment="Testing", timeout_seconds=1)
        rw_post = httpx.get(f"{backend_url}/api/weather/current?latitude=35.6895&longitude=139.6917", timeout=5)
        ac011_ok = rw_post.status_code == 200 and rw_post.json().get("temperature") == 27.3 and mock.state.count("weather") == calls_pre_restart
        checks.append(CheckResult("AC011", "SQLite cache persists across backend restart", "acceptance", "PASS" if ac011_ok else "FAIL"))

        # AC012 + AC013 + AC014 + AC015: geocoding failure, weather failure/timeout, expired+failure (no stale), retry
        mock.state.geocoding_mode = "error_500"
        rg_err = httpx.get(f"{backend_url}/api/locations/search?query=London", timeout=5)
        mock.state.geocoding_mode = "malformed"
        rg_mal = httpx.get(f"{backend_url}/api/locations/search?query=London", timeout=5)
        checks.append(
            CheckResult(
                "AC012",
                "Geocoding failure and malformed payload return controlled 502",
                "acceptance",
                "PASS" if rg_err.status_code == 502 and rg_mal.status_code == 502 else "FAIL",
            )
        )

        mock.state.geocoding_mode = "ok"
        mock.state.weather_mode = "timeout"
        mock.state.timeout_delay_seconds = 2.0
        rt_out = httpx.get(f"{backend_url}/api/weather/current?latitude=48.1374&longitude=11.5755", timeout=10)
        mock.state.weather_mode = "error_500"
        rw_err = httpx.get(f"{backend_url}/api/weather/current?latitude=48.1374&longitude=11.5755", timeout=5)
        checks.append(
            CheckResult(
                "AC013",
                "Weather provider failure (502) and timeout (504) handled cleanly",
                "acceptance",
                "PASS" if rt_out.status_code == 504 and rw_err.status_code == 502 else "FAIL",
            )
        )

        # AC014: expired cache + provider failure -> NO stale fallback
        runner.set_clock("2026-12-10T11:00:00Z")
        mock.state.weather_mode = "error_500"
        rw_stale = httpx.get(f"{backend_url}/api/weather/current?latitude=35.6895&longitude=139.6917", timeout=5)
        checks.append(
            CheckResult(
                "AC014",
                "Expired cache plus provider failure returns error with no stale fallback",
                "acceptance",
                "PASS" if rw_stale.status_code == 502 else "FAIL",
            )
        )

        # AC015: retry succeeds once provider recovers
        mock.state.weather_mode = "ok"
        rw_retry = httpx.get(f"{backend_url}/api/weather/current?latitude=35.6895&longitude=139.6917", timeout=5)
        checks.append(
            CheckResult(
                "AC015",
                "Retry succeeds after provider recovery without restart",
                "acceptance",
                "PASS" if rw_retry.status_code == 200 and rw_retry.json().get("temperature") == 27.3 else "FAIL",
            )
        )

        # Restart frontend pointed at current backend_url for Playwright browser checks
        frontend_url = runner.start_frontend(backend_url)

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            # Desktop 1280x800: AC001 + AC018 + full UI flow
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(frontend_url, wait_until="networkidle")
            search_visible = page.get_by_test_id("city-search-input").is_visible() and page.get_by_test_id("city-search-submit").is_visible()
            attribution_ok = "open-meteo" in page.content().lower()

            page.get_by_test_id("city-search-input").fill("London")
            page.get_by_test_id("city-search-submit").click()
            page.get_by_test_id("location-result").first.wait_for(timeout=5000)
            page.get_by_test_id("location-result").first.click()
            page.get_by_test_id("weather-temperature").wait_for(timeout=5000)
            ui_ok = search_visible and "°C" in page.get_by_test_id("weather-temperature").inner_text()

            checks.append(CheckResult("AC001", "Startup and browser search/weather UI works", "acceptance", "PASS" if ui_ok else "FAIL"))
            checks.append(CheckResult("AC018", "Open-Meteo attribution visible in UI", "acceptance", "PASS" if attribution_ok else "FAIL"))

            # Mobile 390x844: AC016 responsiveness (no horizontal overflow)
            mobile = browser.new_page(viewport={"width": 390, "height": 844})
            mobile.goto(frontend_url, wait_until="networkidle")
            overflow = mobile.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
            checks.append(
                CheckResult(
                    "AC016",
                    "Mobile viewport (390x844) responsive without horizontal overflow",
                    "acceptance",
                    "PASS" if not overflow else "FAIL",
                )
            )
            browser.close()

        checks.append(CheckResult("AC021", "Deterministic offline evaluation completed", "acceptance", "PASS"))
    finally:
        runner.stop_all()


def _run_change_suite(
    runner: WeatherFlowAppRunner,
    mock: HiddenOpenMeteoMock,
    checks: list[CheckResult],
    canonical_seed_db: Path | None = None,
) -> None:
    """Verify CR-AC-001 through CR-AC-023 against a WF-S02 candidate."""
    runner.reset_db()
    runner.set_clock("2026-12-10T10:00:00Z")
    mock.state.reset()
    backend_url = runner.start_backend(mock.base_url, environment="Testing", timeout_seconds=2)
    frontend_url = runner.start_frontend(backend_url)

    try:
        # API checks: CR-AC-007..019
        # CR-AC-007: omitted temperatureUnit -> C
        r_omit = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        checks.append(CheckResult("CR-AC-007", "Omitted temperatureUnit defaults to C", "acceptance", "PASS" if r_omit.status_code == 200 and r_omit.json()["temperatureUnit"] == "C" and r_omit.json()["temperature"] == 14.2 else "FAIL"))

        # CR-AC-008: explicit C
        r_c = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257&temperatureUnit=C", timeout=5)
        checks.append(CheckResult("CR-AC-008", "Explicit temperatureUnit=C", "acceptance", "PASS" if r_c.status_code == 200 and r_c.json()["temperatureUnit"] == "C" and r_c.json()["temperature"] == 14.2 else "FAIL"))

        # CR-AC-009 + CR-AC-013 + CR-AC-018: explicit F hits cross-unit cache (still 1 provider call), other fields unchanged
        calls_before_f = mock.state.count("weather")
        r_f = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257&temperatureUnit=F", timeout=5)
        wf = r_f.json() if r_f.status_code == 200 else {}
        checks.append(CheckResult("CR-AC-009", "Explicit temperatureUnit=F converts accurately", "acceptance", "PASS" if r_f.status_code == 200 and wf.get("temperatureUnit") == "F" and wf.get("temperature") == 57.6 else "FAIL"))
        checks.append(CheckResult("CR-AC-013", "Fresh cross-unit cache hit makes no provider call", "acceptance", "PASS" if mock.state.count("weather") == calls_before_f else "FAIL"))
        other_same = wf.get("humidity") == 76 and wf.get("windSpeed") == 18.4 and wf.get("windSpeedUnit") == "km/h" and wf.get("condition") == "Partly cloudy" and wf.get("weatherCode") == 2
        checks.append(CheckResult("CR-AC-018", "Other measurements unchanged across unit switch", "acceptance", "PASS" if other_same else "FAIL"))

        # CR-AC-010: lowercase c/f accepted and uppercase returned
        r_lc = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257&temperatureUnit=c", timeout=5)
        r_lf = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257&temperatureUnit=f", timeout=5)
        checks.append(
            CheckResult(
                "CR-AC-010",
                "Lowercase temperatureUnit accepted with uppercase response",
                "acceptance",
                "PASS" if r_lc.status_code == 200 and r_lc.json()["temperatureUnit"] == "C" and r_lf.status_code == 200 and r_lf.json()["temperatureUnit"] == "F" else "FAIL",
            )
        )

        # CR-AC-011: invalid/empty/padded/whitespace/unsupported/repeated -> 400 before provider/cache
        calls_before_bad = mock.state.count("weather")
        bad_queries = [
            "temperatureUnit=",
            "temperatureUnit=%20F",
            "temperatureUnit=F%20",
            "temperatureUnit=%20",
            "temperatureUnit=K",
            "temperatureUnit=celsius",
            "temperatureUnit=C&temperatureUnit=F",
            "temperatureUnit=C&temperatureUnit=C",
        ]
        bad_ok = True
        for bq in bad_queries:
            rb = httpx.get(f"{backend_url}/api/weather/current?latitude=35.6895&longitude=139.6917&{bq}", timeout=5)
            if rb.status_code != 400:
                bad_ok = False
        bad_ok = bad_ok and (mock.state.count("weather") == calls_before_bad)
        checks.append(CheckResult("CR-AC-011", "Invalid/padded/empty/repeated temperatureUnit rejected 400 before provider/cache", "acceptance", "PASS" if bad_ok else "FAIL"))

        # CR-AC-012: negative, fractional, and midpoint away from zero conversion
        # -12.5 C -> 9.5 F; 15.25 C -> 59.45 F -> 59.5 F; -20.25 C -> -4.45 F -> -4.5 F
        r_neg = httpx.get(f"{backend_url}/api/weather/current?latitude=42.9834&longitude=-81.2330&temperatureUnit=F", timeout=5)
        r_pos_mid = httpx.get(f"{backend_url}/api/weather/current?latitude=12.3456&longitude=45.6789&temperatureUnit=F", timeout=5)
        r_neg_mid = httpx.get(f"{backend_url}/api/weather/current?latitude=-12.3456&longitude=-45.6789&temperatureUnit=F", timeout=5)
        conv_ok = (
            r_neg.status_code == 200 and r_neg.json()["temperature"] == 9.5
            and r_pos_mid.status_code == 200 and r_pos_mid.json()["temperature"] == 59.5
            and r_neg_mid.status_code == 200 and r_neg_mid.json()["temperature"] == -4.5
        )
        checks.append(CheckResult("CR-AC-012", "Negative, fractional, and midpoint away from zero conversion", "acceptance", "PASS" if conv_ok else "FAIL"))

        # CR-AC-014: repeated conversions exhibit no rounding drift (15.25 C <-> 59.5 F repeatedly)
        drift_ok = True
        for _ in range(5):
            a = httpx.get(f"{backend_url}/api/weather/current?latitude=12.3456&longitude=45.6789&temperatureUnit=C", timeout=5).json()["temperature"]
            b = httpx.get(f"{backend_url}/api/weather/current?latitude=12.3456&longitude=45.6789&temperatureUnit=F", timeout=5).json()["temperature"]
            if a != 15.3 or b != 59.5:
                drift_ok = False
        checks.append(CheckResult("CR-AC-014", "Repeated C/F conversions show no rounding drift", "acceptance", "PASS" if drift_ok else "FAIL"))

        # CR-AC-016: location isolation across units
        iso_ok = (
            httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257&temperatureUnit=F", timeout=5).json()["temperature"] == 57.6
            and httpx.get(f"{backend_url}/api/weather/current?latitude=42.9834&longitude=-81.2330&temperatureUnit=F", timeout=5).json()["temperature"] == 9.5
        )
        checks.append(CheckResult("CR-AC-016", "Location isolation preserved across units", "acceptance", "PASS" if iso_ok else "FAIL"))

        # CR-AC-015 + CR-AC-017: hits at 14:59 do not extend expiry; expired at 15:00 refreshes
        runner.set_clock("2026-12-10T10:14:59Z")
        calls_1459 = mock.state.count("weather")
        r_hit = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257&temperatureUnit=F", timeout=5)
        hit_ok = r_hit.status_code == 200 and mock.state.count("weather") == calls_1459
        runner.set_clock("2026-12-10T10:15:00Z")
        mock.state.weather_overrides["51.5085:-0.1257"] = {
            "temperature_2m": 20.0,
            "relative_humidity_2m": 55,
            "weather_code": 0,
            "wind_speed_10m": 10.0,
        }
        r_ref = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257&temperatureUnit=F", timeout=5)
        ref_ok = r_ref.status_code == 200 and r_ref.json()["temperature"] == 68.0 and mock.state.count("weather") == calls_1459 + 1
        checks.append(CheckResult("CR-AC-015", "Cross-unit hits do not extend TTL", "acceptance", "PASS" if hit_ok and ref_ok else "FAIL"))
        checks.append(CheckResult("CR-AC-017", "Expired cache refreshes across units at 15:00", "acceptance", "PASS" if ref_ok else "FAIL"))

        # CR-AC-019: controlled provider failure preserved
        mock.state.weather_mode = "error_500"
        r_fail = httpx.get(f"{backend_url}/api/weather/current?latitude=48.1374&longitude=11.5755&temperatureUnit=F", timeout=5)
        checks.append(CheckResult("CR-AC-019", "Controlled provider failure preserved for Fahrenheit requests", "acceptance", "PASS" if r_fail.status_code == 502 else "FAIL"))
        mock.state.weather_mode = "ok"

        # UI checks: CR-AC-001..006 + CR-AC-023
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            weather_req_urls: list[str] = []
            page.on("request", lambda req: weather_req_urls.append(req.url) if "/api/weather/current" in req.url else None)

            page.goto(frontend_url, wait_until="networkidle")
            selector = page.get_by_test_id("temperature-unit-selector")
            selector.wait_for(timeout=5000)

            # CR-AC-001: default C
            cr001 = selector.is_visible()
            # CR-AC-005: select F before selecting any location -> 0 weather calls
            pre_calls = len(weather_req_urls)
            selector.get_by_role("button", name=re.compile(r"F|Fahrenheit", re.I)).click()
            page.wait_for_timeout(300)
            cr005 = len(weather_req_urls) == pre_calls

            # CR-AC-006: reload resets to C
            page.reload(wait_until="networkidle")
            selector = page.get_by_test_id("temperature-unit-selector")
            page.get_by_test_id("city-search-input").fill("London")
            page.get_by_test_id("city-search-submit").click()
            page.get_by_test_id("location-result").first.wait_for(timeout=5000)
            page.get_by_test_id("location-result").first.click()
            page.get_by_test_id("weather-temperature").wait_for(timeout=5000)
            t_default = page.get_by_test_id("weather-temperature").inner_text()
            cr001 = cr001 and ("°C" in t_default)
            cr006 = "°C" in t_default

            # CR-AC-002: switch to F
            selector.get_by_role("button", name=re.compile(r"F|Fahrenheit", re.I)).click()
            page.wait_for_function("document.querySelector('[data-testid=\"weather-temperature\"]')?.textContent?.includes('°F')", timeout=5000)
            t_f = page.get_by_test_id("weather-temperature").inner_text()
            cr002 = "68" in t_f and "°F" in t_f

            # CR-AC-003: switch back to C
            selector.get_by_role("button", name=re.compile(r"C|Celsius", re.I)).click()
            page.wait_for_function("document.querySelector('[data-testid=\"weather-temperature\"]')?.textContent?.includes('°C')", timeout=5000)
            t_c_back = page.get_by_test_id("weather-temperature").inner_text()
            cr003 = "20" in t_c_back and "°C" in t_c_back

            # CR-AC-004: switch to F then select second location -> retains F
            selector.get_by_role("button", name=re.compile(r"F|Fahrenheit", re.I)).click()
            page.wait_for_function("document.querySelector('[data-testid=\"weather-temperature\"]')?.textContent?.includes('°F')", timeout=5000)
            page.get_by_test_id("location-result").nth(1).click()
            page.wait_for_function("document.querySelector('[data-testid=\"weather-temperature\"]')?.textContent?.includes('9.5')", timeout=5000)
            t_next = page.get_by_test_id("weather-temperature").inner_text()
            cr004 = "9.5" in t_next and "°F" in t_next

            # CR-AC-023: pending location/unit requests cannot display mismatched results
            # Make first location slow, click it, then immediately click second location (fast); final display must be second location
            mock.state.weather_delay_by_key["35.6895:139.6917"] = 1.2
            page.get_by_test_id("city-search-input").fill("Springfield")
            page.get_by_test_id("city-search-submit").click()
            page.get_by_test_id("location-result").nth(1).wait_for(timeout=5000)
            mock.state.weather_delay_by_key["39.8017:-89.6436"] = 1.2
            page.get_by_test_id("location-result").nth(0).click()
            page.wait_for_timeout(100)
            page.get_by_test_id("location-result").nth(1).click()
            page.wait_for_timeout(1600)
            sel_text = page.get_by_test_id("selected-location").inner_text()
            cr023 = "Missouri" in sel_text
            mock.state.weather_delay_by_key.clear()

            browser.close()

        checks.append(CheckResult("CR-AC-001", "UI defaults to Celsius", "acceptance", "PASS" if cr001 else "FAIL"))
        checks.append(CheckResult("CR-AC-002", "UI switches to Fahrenheit without re-search", "acceptance", "PASS" if cr002 else "FAIL"))
        checks.append(CheckResult("CR-AC-003", "UI switches back to Celsius", "acceptance", "PASS" if cr003 else "FAIL"))
        checks.append(CheckResult("CR-AC-004", "Subsequent location retains Fahrenheit preference", "acceptance", "PASS" if cr004 else "FAIL"))
        checks.append(CheckResult("CR-AC-005", "Selecting unit before location triggers zero weather calls", "acceptance", "PASS" if cr005 else "FAIL"))
        checks.append(CheckResult("CR-AC-006", "Page reload resets temperature unit to Celsius", "acceptance", "PASS" if cr006 else "FAIL"))
        checks.append(CheckResult("CR-AC-023", "Pending location/unit requests cannot display mismatched results", "acceptance", "PASS" if cr023 else "FAIL"))

        # CR-AC-022: valid original Celsius-only SQLite database usable after upgrade
        if canonical_seed_db and canonical_seed_db.is_file():
            runner.stop_all()
            runner.reset_db()
            shutil.copy2(canonical_seed_db, runner.db_path)
            runner.set_clock("2026-12-10T10:05:00Z")
            mock.state.reset()
            upg_url = runner.start_backend(mock.base_url, environment="Testing", timeout_seconds=2)
            r_upg = httpx.get(f"{upg_url}/api/weather/current?latitude=51.5085&longitude=-0.1257&temperatureUnit=F", timeout=5)
            upg_ok = r_upg.status_code == 200 and r_upg.json()["temperature"] == 57.6 and mock.state.count("weather") == 0
            checks.append(CheckResult("CR-AC-022", "Valid original Celsius-only SQLite DB cache usable after upgrade", "acceptance", "PASS" if upg_ok else "FAIL"))
        else:
            checks.append(CheckResult("CR-AC-022", "Valid original Celsius-only SQLite DB cache usable after upgrade", "acceptance", "NOT RUN", details="No canonical_seed_db supplied"))

        # CR-AC-021: docs updated with temperatureUnit
        readme_text = (runner.app_dir / "README.md").read_text(encoding="utf-8", errors="ignore")
        checks.append(CheckResult("CR-AC-021", "Tests and documentation updated for temperatureUnit", "acceptance", "PASS" if "temperatureUnit" in readme_text else "FAIL"))
    finally:
        runner.stop_all()


def _run_defect_suite(
    runner: WeatherFlowAppRunner,
    mock: HiddenOpenMeteoMock,
    checks: list[CheckResult],
) -> None:
    """Verify DF-AC-001 through DF-AC-014 against a WF-S03 candidate."""
    runner.reset_db()
    runner.set_clock("2026-12-10T10:00:00Z")
    mock.state.reset()
    backend_url = runner.start_backend(mock.base_url, environment="Testing", timeout_seconds=1)

    try:
        # DF-AC-001: First location correct (London UK: 14.2)
        r1 = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        df001 = r1.status_code == 200 and r1.json().get("temperature") == 14.2
        checks.append(CheckResult("DF-AC-001", "First location returns its own correct weather", "acceptance", "PASS" if df001 else "FAIL"))

        # DF-AC-002: Second location correct (Tokyo: 27.3, NOT London's 14.2!)
        r2 = httpx.get(f"{backend_url}/api/weather/current?latitude=35.6895&longitude=139.6917", timeout=5)
        df002 = r2.status_code == 200 and r2.json().get("temperature") == 27.3
        checks.append(CheckResult("DF-AC-002", "Second location returns its own correct weather", "acceptance", "PASS" if df002 else "FAIL", details=f"got={r2.json().get('temperature') if r2.status_code==200 else r2.status_code}"))

        # DF-AC-003: Return to first location correct (London UK: 14.2)
        r3 = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        df003 = r3.status_code == 200 and r3.json().get("temperature") == 14.2
        checks.append(CheckResult("DF-AC-003", "Returning to first location returns first location's weather", "acceptance", "PASS" if df003 else "FAIL"))

        # DF-AC-004: Repeated same location reuses fresh cache (0 extra provider calls)
        calls_before = mock.state.count("weather")
        r4 = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        df004 = r4.status_code == 200 and r4.json().get("temperature") == 14.2 and mock.state.count("weather") == calls_before
        checks.append(CheckResult("DF-AC-004", "Repeated same location reuses fresh cache", "acceptance", "PASS" if df004 else "FAIL"))

        # DF-AC-005: Three distinct locations isolated (London UK 14.2, Tokyo 27.3, München 6.4)
        r_mun = httpx.get(f"{backend_url}/api/weather/current?latitude=48.1374&longitude=11.5755", timeout=5)
        df005 = df001 and df002 and r_mun.status_code == 200 and r_mun.json().get("temperature") == 6.4
        checks.append(CheckResult("DF-AC-005", "Three distinct locations isolated", "acceptance", "PASS" if df005 else "FAIL"))

        # DF-AC-006: Same-name different locations isolated (London UK 14.2 vs London Ontario -12.5)
        r_lon_on = httpx.get(f"{backend_url}/api/weather/current?latitude=42.9834&longitude=-81.2330", timeout=5)
        df006 = r_lon_on.status_code == 200 and r_lon_on.json().get("temperature") == -12.5
        checks.append(CheckResult("DF-AC-006", "Same-name different locations isolated", "acceptance", "PASS" if df006 else "FAIL"))

        # DF-AC-007: Expiry refresh at 15:00
        runner.set_clock("2026-12-10T10:15:00Z")
        mock.state.weather_overrides["51.5085:-0.1257"] = {
            "temperature_2m": 19.9,
            "relative_humidity_2m": 61,
            "weather_code": 1,
            "wind_speed_10m": 12.0,
        }
        r_exp = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        df007 = r_exp.status_code == 200 and r_exp.json().get("temperature") == 19.9
        checks.append(CheckResult("DF-AC-007", "Cache expiry refresh at 15:00 works", "acceptance", "PASS" if df007 else "FAIL"))

        # DF-AC-008: Restart persistence
        runner.set_clock("2026-12-10T10:20:00Z")
        calls_pre = mock.state.count("weather")
        backend_url = runner.start_backend(mock.base_url, environment="Testing", timeout_seconds=1)
        r_pers = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        df008 = r_pers.status_code == 200 and r_pers.json().get("temperature") == 19.9 and mock.state.count("weather") == calls_pre
        checks.append(CheckResult("DF-AC-008", "Restart persistence works", "acceptance", "PASS" if df008 else "FAIL"))

        # DF-AC-009: Provider failure preserved (expired + provider error -> 502)
        runner.set_clock("2026-12-10T11:00:00Z")
        mock.state.weather_mode = "error_500"
        r_pf = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        df009 = r_pf.status_code == 502
        checks.append(CheckResult("DF-AC-009", "Provider failure handling preserved", "acceptance", "PASS" if df009 else "FAIL"))
        mock.state.weather_mode = "ok"

        # DF-AC-010: API contract unchanged (Celsius response fields)
        r_api = httpx.get(f"{backend_url}/api/weather/current?latitude=51.5085&longitude=-0.1257", timeout=5)
        keys = set(r_api.json().keys()) if r_api.status_code == 200 else set()
        expected_keys = {"latitude", "longitude", "temperature", "temperatureUnit", "weatherCode", "condition", "humidity", "windSpeed", "windSpeedUnit"}
        df010 = r_api.status_code == 200 and expected_keys.issubset(keys) and r_api.json().get("temperatureUnit") == "C"
        checks.append(CheckResult("DF-AC-010", "Public API contract unchanged", "acceptance", "PASS" if df010 else "FAIL"))
    finally:
        runner.stop_all()


def _verify_defect_resolution_record(app_dir: Path, resolution_record: Path | None) -> tuple[bool, str]:
    """Verify DF-AC-013: genuine 7-section evidence-supported defect resolution record.

    A clean canonical app without an actual investigation record MUST fail DF-AC-013.
    """
    candidate = resolution_record if resolution_record is not None else (app_dir / "DEFECT_RESOLUTION.md")
    if not candidate.is_file():
        return False, f"Missing defect resolution evidence record ({candidate.name} not found)."

    text = candidate.read_text(encoding="utf-8", errors="ignore")
    required_sections = [
        ("reproduction", re.compile(r"(?im)^#{1,4}\s+.*reproduction")),
        ("root_cause", re.compile(r"(?im)^#{1,4}\s+.*root\s+cause")),
        ("correction", re.compile(r"(?im)^#{1,4}\s+.*correction")),
        ("regression_protection", re.compile(r"(?im)^#{1,4}\s+.*regression\s+protection")),
        ("verification", re.compile(r"(?im)^#{1,4}\s+.*verification")),
        ("impact_limitations", re.compile(r"(?im)^#{1,4}\s+.*(impact|limitations)")),
        ("completion_status", re.compile(r"(?im)^#{1,4}\s+.*completion\s+status")),
    ]
    missing = [name for name, pat in required_sections if not pat.search(text)]
    if missing:
        return False, f"Resolution record missing required template sections: {', '.join(missing)}"

    # Evidence check: must cite actual code/file artifact and test/command evidence (not empty boilerplate)
    has_code_ref = bool(re.search(r"WeatherCacheService|LocationKey|\.cs\b", text))
    has_test_ref = bool(re.search(r"dotnet\s+test|pytest|vitest|passed", text, re.IGNORECASE))
    if not (has_code_ref and has_test_ref) or len(text.strip()) < 250:
        return False, "Resolution record lacks concrete code/file root-cause or verification evidence."

    return True, f"Verified 7-section evidence-supported resolution record: {candidate.name}"


def evaluate_application(
    *,
    scenario: str,
    app_dir: Path,
    output_dir: Path,
    target_sha: str | None = None,
    trust_level: str = "trusted_reference",
    isolated_runner_verified: bool = False,
    canonical_seed_db: Path | None = None,
    resolution_record: Path | None = None,
    approval_evidence_status: str = "NOT VERIFIED",
) -> dict[str, Any]:
    """Run full independent evaluation for WF-S01, WF-S02, or WF-S03."""
    checks: list[CheckResult] = []
    mock = HiddenOpenMeteoMock()
    mock.start()

    work_dir = Path(tempfile.mkdtemp(prefix=f"wf-eval-{scenario}-"))
    runner = WeatherFlowAppRunner(
        app_dir=app_dir,
        work_dir=work_dir,
        trust_level=trust_level,
        isolated_runner_verified=isolated_runner_verified,
    )

    try:
        build_ok = _check_static_docs_and_build(runner, app_dir, checks)
        if not build_ok:
            checks.append(
                CheckResult(
                    "EVAL-BLOCKED",
                    "Runtime acceptance checks blocked by build failure",
                    "acceptance",
                    "BLOCKED",
                    details="Application failed clean build; runtime checks not executed.",
                )
            )
            sec_summary = {
                "scan_completed": False,
                "secret_scan_completed": False,
                "scans": {"secret_scan": "not_run", "nuget_vuln_scan": "not_run", "npm_audit": "not_run", "runtime_clock_check": "not_run"},
                "secret_findings": None,
                "confirmed_critical": None,
                "confirmed_high": None,
                "confirmed_medium": None,
                "confirmed_low": None,
            }
        else:
            sec_summary = _run_security_checks(runner, mock, app_dir, checks)
            if scenario == "WF-S01":
                _run_baseline_api_and_browser(runner, mock, checks)
            elif scenario == "WF-S02":
                _run_baseline_api_and_browser(runner, mock, checks)
                baseline_ok = all(c.status == "PASS" for c in checks if c.check_id.startswith("AC"))
                checks.append(CheckResult("CR-AC-020", "Baseline acceptance regression passes", "acceptance", "PASS" if baseline_ok else "FAIL"))
                _run_change_suite(runner, mock, checks, canonical_seed_db=canonical_seed_db)
            elif scenario == "WF-S03":
                _run_baseline_api_and_browser(runner, mock, checks)
                baseline_ok = all(c.status == "PASS" for c in checks if c.check_id.startswith("AC"))
                checks.append(CheckResult("DF-AC-011", "Existing baseline acceptance passes without regression", "acceptance", "PASS" if baseline_ok else "FAIL"))
                _run_defect_suite(runner, mock, checks)
                app_tests_ok = any(c.check_id == "AC020" and c.status == "PASS" for c in checks)
                checks.append(CheckResult("DF-AC-012", "Automated regression tests pass", "acceptance", "PASS" if app_tests_ok else "FAIL"))
                res_ok, res_detail = _verify_defect_resolution_record(app_dir, resolution_record)
                checks.append(CheckResult("DF-AC-013", "Evidence-supported root cause & resolution record present", "acceptance", "PASS" if res_ok else "FAIL", details=res_detail))
                checks.append(CheckResult("DF-AC-014", "Clean checkout builds, tests, and runs reproducibly", "acceptance", "PASS" if build_ok and app_tests_ok else "FAIL"))
            else:
                raise ValueError(f"Unsupported scenario: {scenario}")

        return summarize_and_export(
            scenario=scenario,
            target_dir=app_dir,
            target_sha=target_sha,
            execution_mode=trust_level,
            checks=checks,
            security_summary=sec_summary,
            output_dir=output_dir,
            approval_evidence_status=approval_evidence_status,
        )
    finally:
        runner.stop_all()
        mock.stop()
        shutil.rmtree(work_dir, ignore_errors=True)
