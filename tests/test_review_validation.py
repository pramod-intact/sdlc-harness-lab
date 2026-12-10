"""Tests for scripts/review-validation.sh read-only evidence reviewer."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import types
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
REVIEW_SH = REPO_ROOT / "scripts" / "review-validation.sh"

# Exact SDLC Bench v0.1.0 SQLite DDL subset used by review-validation.sh
_BENCH_DDL = """
CREATE TABLE experiment_runs (
    run_id TEXT PRIMARY KEY, config_id TEXT NOT NULL, config_snapshot TEXT,
    scenario TEXT NOT NULL, repeat INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL,
    started_at TEXT NOT NULL, finished_at TEXT, repo_path TEXT, repo_url TEXT,
    start_commit TEXT, end_commit TEXT, harness_name TEXT, harness_version TEXT,
    ai_model TEXT, notes TEXT, synthetic INTEGER NOT NULL DEFAULT 0, failure_reason TEXT
);
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, schema_version TEXT NOT NULL,
    run_id TEXT NOT NULL, source TEXT, event_type TEXT NOT NULL, source_timestamp TEXT,
    received_at TEXT NOT NULL, actor_type TEXT, actor_id TEXT, agent_name TEXT,
    agent_role TEXT, session_id TEXT, parent_session_id TEXT, correlation_id TEXT,
    sdlc_stage TEXT, tool_name TEXT, duration_ms INTEGER, outcome TEXT,
    metadata TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE human_activities (
    activity_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, participant_id TEXT NOT NULL,
    category TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT,
    duration_ms INTEGER, planned INTEGER, reason TEXT
);
CREATE TABLE approvals (
    approval_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, stage TEXT,
    requesting_agent TEXT, trigger TEXT, requested_at TEXT NOT NULL,
    review_started_at TEXT, decided_at TEXT, decision TEXT, severity TEXT,
    caused_correction INTEGER, reason TEXT, notes TEXT
);
CREATE TABLE github_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, evidence_type TEXT NOT NULL,
    ref TEXT, available INTEGER NOT NULL DEFAULT 1, data TEXT NOT NULL DEFAULT '{}',
    collected_at TEXT NOT NULL
);
CREATE TABLE usage_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, source TEXT NOT NULL,
    input_tokens INTEGER, output_tokens INTEGER, total_tokens INTEGER,
    cost_usd REAL, recorded_at TEXT NOT NULL, provenance TEXT
);
CREATE TABLE ingestion_failures (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, received_at TEXT NOT NULL,
    reason TEXT NOT NULL, payload_sha256 TEXT
);
CREATE TABLE evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, profile_id TEXT NOT NULL,
    profile_version TEXT, evaluator_version TEXT NOT NULL, evaluated_commit TEXT,
    working_tree_clean INTEGER, evaluation_source TEXT, trust_status TEXT,
    repo_identity TEXT, started_at TEXT NOT NULL, finished_at TEXT,
    status TEXT NOT NULL, summary TEXT
);
CREATE TABLE evaluation_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, evaluation_id INTEGER NOT NULL,
    check_id TEXT NOT NULL, category TEXT, required INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL
);
CREATE TABLE metric_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, metric_id TEXT NOT NULL,
    value REAL, unit TEXT, availability TEXT NOT NULL, completeness TEXT,
    calculated_at TEXT NOT NULL, definition_version TEXT NOT NULL, explanation TEXT
);
CREATE TABLE score_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, profile_id TEXT NOT NULL,
    profile_version TEXT NOT NULL, total_score REAL, provisional_score REAL,
    scoring_coverage REAL NOT NULL, dimension_scores TEXT NOT NULL,
    governance_eligible INTEGER, calculated_at TEXT NOT NULL
);
CREATE TABLE governance_gates (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, profile_id TEXT NOT NULL,
    gate_id TEXT NOT NULL, required INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL, evidence_ref TEXT, reason TEXT, evaluated_at TEXT NOT NULL
);
"""


def _load_embedded_module() -> types.ModuleType:
    src = REVIEW_SH.read_text(encoding="utf-8")
    start = src.index("# --- BEGIN EMBEDDED PYTHON ---")
    end = src.index("# --- END EMBEDDED PYTHON ---")
    code = src[start:end]
    mod = types.ModuleType("review_validation_embedded")
    exec(compile(code, str(REVIEW_SH), "exec"), mod.__dict__)
    return mod


REV = _load_embedded_module()


def _make_workspace(tmp_path: Path, harness: str, *, with_calc: bool = True) -> Path:
    ws = tmp_path / f"weatherflow-{harness.lower()}"
    ws.mkdir(parents=True)
    mode = {"A": "human_led", "B": "autonomous", "C": "specialist", "D": "specialist"}[harness]
    pol = {"A": "final_only", "B": "final_only", "C": "stage_based", "D": "risk_based"}[harness]
    (ws / "deployment-manifest.json").write_text(
        json.dumps(
            {
                "harness_id": harness,
                "harness_version": "1.0.0",
                "harness_mode": mode,
                "policy_mode": pol,
            }
        ),
        encoding="utf-8",
    )
    if with_calc:
        (ws / "rehearsal").mkdir()
        (ws / "rehearsal" / "calculator.py").write_text("def add(a,b): return a+b\n")
        (ws / "rehearsal" / "test_calculator.py").write_text("def test_add(): assert True\n")
    return ws


def _make_db(tmp_path: Path) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    db = tmp_path / "sdlc_bench.db"
    conn = sqlite3.connect(db)
    conn.executescript(_BENCH_DDL)
    conn.commit()
    conn.close()
    return db


def _insert_run(
    db: Path,
    run_id: str,
    cfg: str,
    *,
    scenario: str = "calc-rehearsal",
    status: str = "completed",
    started: str = "2026-12-10T18:00:00+00:00",
    finished: str | None = "2026-12-10T18:10:00+00:00",
) -> None:
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO experiment_runs "
        "(run_id, config_id, scenario, status, started_at, finished_at, end_commit) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (run_id, cfg, scenario, status, started, finished, "abc1234def5678"),
    )
    conn.commit()
    conn.close()


def _write_usage_json(path: Path, inp: int = 100, outp: int = 50, prem: float = 1.0) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(
        {
            "totalPremiumRequestCost": prem,
            "totalApiDurationMs": 5000,
            "modelMetrics": {
                "claude-sonnet": {"usage": {"inputTokens": inp, "outputTokens": outp}}
            },
        }
    ).encode("utf-8")
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _insert_bench_usage(db: Path, run_id: str, sha: str, inp: int = 100, outp: int = 50) -> None:
    conn = sqlite3.connect(db)
    prov = json.dumps(
        {
            "file_sha256": sha,
            "models": ["claude-sonnet"],
            "premium_requests": 1.0,
            "api_duration_ms": 5000,
        }
    )
    conn.execute(
        "INSERT INTO usage_records "
        "(run_id, source, input_tokens, output_tokens, total_tokens, cost_usd, "
        "recorded_at, provenance) "
        "VALUES (?, 'copilot_usage_file', ?, ?, ?, NULL, '2026-12-10T18:05:00+00:00', ?)",
        (run_id, inp, outp, inp + outp, prov),
    )
    conn.commit()
    conn.close()


def test_flow_a_human_led_and_read_only(tmp_path: Path) -> None:
    ws = _make_workspace(tmp_path, "A")
    db = _make_db(tmp_path)
    _insert_run(db, "run-a-1", "A")
    ufile = tmp_path / "persist" / "a-usage.json"
    sha = _write_usage_json(ufile, 200, 80)
    _insert_bench_usage(db, "run-a-1", sha, 200, 80)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO human_activities VALUES "
        "('act1','run-a-1','op','development','2026-12-10T18:01:00+00:00',"
        "'2026-12-10T18:05:00+00:00',240000,1,NULL)"
    )
    conn.execute(
        "INSERT INTO approvals VALUES "
        "('app1','run-a-1','release','human','mandatory','2026-12-10T18:06:00+00:00',"
        "'2026-12-10T18:06:10+00:00','2026-12-10T18:07:00+00:00','approved',NULL,0,'ok',NULL)"
    )
    conn.execute(
        "INSERT INTO events (schema_version,run_id,event_type,received_at,session_id) "
        "VALUES ('1.0','run-a-1','session_start','2026-12-10T18:01:00+00:00','sess-1')"
    )
    conn.commit()
    conn.close()

    db_before = hashlib.sha256(db.read_bytes()).hexdigest()
    report, md_path, json_path = REV.generate_review(
        cwd=ws, db_path=str(db), persist_root=tmp_path / "persist"
    )
    assert hashlib.sha256(db.read_bytes()).hexdigest() == db_before  # strictly read-only
    assert report["identification"]["harness_id"] == "A"
    assert report["usage"]["completeness"] == "COMPLETE"
    assert report["usage"]["total_tokens"] == 280
    assert report["usage"]["monetary_cost_usd"] is None
    assert md_path.is_file() and json_path.is_file()
    assert not md_path.is_relative_to(ws)

    # Reject output_dir inside workspace
    with pytest.raises(ValueError, match="outside workspace"):
        REV.generate_review(cwd=ws, db_path=str(db), output_dir=str(ws / "bad-out"))


def test_flow_b_permission_recovery_and_duplicate_usage_dedup(tmp_path: Path) -> None:
    ws = _make_workspace(tmp_path, "B")
    db = _make_db(tmp_path)
    _insert_run(db, "run-b-1", "B")
    persist = tmp_path / "persist"
    u1 = persist / "wf-b-artifacts" / "usage" / "rel-1.json"
    sha1 = _write_usage_json(u1, 150, 60)
    # Duplicate row in bench + same file in controller -> must NOT double-count!
    _insert_bench_usage(db, "run-b-1", sha1, 150, 60)
    _insert_bench_usage(db, "run-b-1", sha1, 150, 60)

    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO human_activities VALUES "
        "('act-rec','run-b-1','op','agent_recovery','2026-12-10T18:02:00+00:00',"
        "'2026-12-10T18:03:00+00:00',60000,0,'blocked')"
    )
    conn.execute(
        "INSERT INTO approvals VALUES "
        "('app-b','run-b-1','release','autonomous-sdlc','mandatory',"
        "'2026-12-10T18:05:00+00:00','2026-12-10T18:05:05+00:00',"
        "'2026-12-10T18:05:30+00:00','approved',NULL,0,'ok',NULL)"
    )
    conn.commit()
    conn.close()

    state = {
        "run_id": "wf-b",
        "harness_id": "B",
        "workspace_dir": str(ws),
        "status": "completed",
        "policy": {"mode": "final_only", "mandatory_stages": ["release"]},
        "stages": ["release"],
        "stage_states": {
            "release": {
                "status": "completed",
                "attempt": 2,
                "handoff": {"agent_role": "autonomous-sdlc", "checks_run": ["pytest:pass"]},
                "risk_evaluation": {"requires_approval": True, "matched_triggers": []},
                "approval": {"decision": "approved", "approver_type": "human"},
            }
        },
        "usage_records": [{"stage": "release", "attempt": 1, "usage_file": str(u1)}],
        "history": [
            {
                "event": "stage_submitted",
                "stage": "release",
                "handoff_status": "blocked",
                "timestamp": "2026-12-10T18:01:00+00:00",
            },
            {
                "event": "stage_rework_requested",
                "stage": "release",
                "timestamp": "2026-12-10T18:02:30+00:00",
            },
            {
                "event": "stage_submitted",
                "stage": "release",
                "handoff_status": "completed",
                "timestamp": "2026-12-10T18:04:00+00:00",
            },
        ],
    }
    (persist / "wf-b.json").write_text(json.dumps(state), encoding="utf-8")

    report, _, _ = REV.generate_review(cwd=ws, db_path=str(db), persist_root=persist)
    assert report["usage"]["total_tokens"] == 210  # zero double-counting!
    assert report["usage"]["duplicate_usage_records"] == 1
    assert report["handoffs_and_recovery"]["blocked_stages"] == ["release"]
    assert report["handoffs_and_recovery"]["human_recovery_interventions"] == 1
    assert report["verdict"]["verdict"] == "PASS WITH OBSERVATIONS"


def test_flow_c_malformed_handoffs_v011_to_v012_upgrade_and_redaction(tmp_path: Path) -> None:
    ws = _make_workspace(tmp_path, "C")
    db = _make_db(tmp_path)
    _insert_run(db, "run-c-1", "C")
    persist = tmp_path / "persist"
    persist.mkdir(parents=True, exist_ok=True)
    out1 = persist / "out1.txt"
    out2 = persist / "out2.txt"
    out1.write_text("raw", encoding="utf-8")
    out2.write_text("raw", encoding="utf-8")

    state = {
        "run_id": "wf-c",
        "harness_id": "C",
        "workspace_dir": str(ws),
        "status": "completed",
        "task_prompt": "SECRET_TOKEN ghp_1234567890abcdefghijklmnop DO NOT LEAK",
        "policy": {"mode": "stage_based", "mandatory_stages": ["release"]},
        "stages": ["release"],
        "stage_states": {
            "release": {
                "status": "completed",
                "attempt": 1,
                "execution_attempts": 3,
                "handoff": {"agent_role": "release-coordinator", "checks_run": ["pytest:pass"]},
                "risk_evaluation": {"requires_approval": True, "matched_triggers": []},
                "approval": {"decision": "approved", "approver_type": "human"},
            }
        },
        "usage_records": [
            {
                "stage": "release",
                "attempt": 1,
                "usage_file": str(persist / "missing.json"),
                "output_file": str(out1),
            }
        ],
        "history": [
            # Historical v0.1.1 duplicate attempt1 defect
            {
                "event": "stage_handoff_malformed",
                "stage": "release",
                "attempt": 1,
                "output_file": str(out1),
                "error": "bad status ghp_1234567890abcdefghijklmnop",
            },
            {
                "event": "stage_handoff_malformed",
                "stage": "release",
                "attempt": 1,
                "output_file": str(out2),
                "error": "needs_human_approval",
            },
            # v0.1.2 automatic retry (NOT human intervention!)
            {
                "event": "stage_handoff_malformed",
                "stage": "release",
                "attempt": 3,
                "retry_number": 1,
                "output_file": str(out2),
                "error": "needs_approval",
            },
            {
                "event": "stage_submitted",
                "stage": "release",
                "handoff_status": "completed",
                "timestamp": "2026-12-10T18:08:00+00:00",
            },
        ],
    }
    (persist / "wf-c.json").write_text(json.dumps(state), encoding="utf-8")

    report, md_path, json_path = REV.generate_review(cwd=ws, db_path=str(db), persist_root=persist)
    assert report["identification"]["controller_versions"]["controller_upgrade_detected"] is True
    hr = report["handoffs_and_recovery"]
    assert hr["malformed_handoffs"] == 3
    assert hr["automatic_corrective_retries"] == 1
    assert hr["human_recovery_interventions"] == 0
    assert hr["failed_attempt_evidence_preserved"] is True
    assert report["usage"]["completeness"] == "UNAVAILABLE"
    assert report["usage"]["missing_usage_files"] == 1

    # Redaction check across terminal, Markdown, and JSON
    term = REV.render_terminal_summary(report)
    for blob in (term, md_path.read_text(encoding="utf-8"), json_path.read_text(encoding="utf-8")):
        assert "ghp_1234567890abcdefghijklmnop" not in blob
        assert "SECRET_TOKEN" not in blob


def test_flow_d_risk_investigation_multiple_runs_and_discrepancies(tmp_path: Path) -> None:
    ws = _make_workspace(tmp_path, "D")
    db = _make_db(tmp_path)
    _insert_run(
        db,
        "run-d-old",
        "D",
        started="2026-12-10T16:00:00+00:00",
        finished="2026-12-10T16:05:00+00:00",
    )
    _insert_run(
        db,
        "run-d-new",
        "D",
        started="2026-12-10T18:00:00+00:00",
        finished="2026-12-10T18:09:00+00:00",
    )

    conn = sqlite3.connect(db)
    # Only architecture recorded in bench, testing missing -> approval discrepancy!
    conn.execute(
        "INSERT INTO approvals VALUES "
        "('app-d1','run-d-new','architecture','architect','risk:unknown_risk',"
        "'2026-12-10T18:02:00+00:00','2026-12-10T18:02:10+00:00',"
        "'2026-12-10T18:03:00+00:00','approved',NULL,0,'ok',NULL)"
    )
    # Open timer + ingestion failure + unmatched tool event -> incomplete telemetry
    conn.execute(
        "INSERT INTO human_activities VALUES "
        "('act-open','run-d-new','op','review','2026-12-10T18:02:00+00:00',NULL,NULL,1,NULL)"
    )
    conn.execute(
        "INSERT INTO ingestion_failures (run_id, received_at, reason) "
        "VALUES ('run-d-new','2026-12-10T18:04:00+00:00','bad json')"
    )
    conn.execute(
        "INSERT INTO events (schema_version,run_id,event_type,received_at,tool_name) "
        "VALUES ('1.0','run-d-new','tool_start','2026-12-10T18:01:00+00:00','bash')"
    )
    conn.commit()
    conn.close()

    persist = tmp_path / "persist"
    persist.mkdir(parents=True)
    state = {
        "run_id": "wf-d",
        "harness_id": "D",
        "workspace_dir": str(ws),
        "status": "completed",
        "policy": {"mode": "risk_based", "mandatory_stages": ["release"]},
        "stages": ["requirements", "architecture", "testing", "release"],
        "stage_states": {
            "requirements": {
                "status": "completed",
                "handoff": {"agent_role": "analyst"},
                "risk_evaluation": {"requires_approval": False, "matched_triggers": []},
                "approval": None,
            },
            "architecture": {
                "status": "completed",
                "handoff": {"agent_role": "architect"},
                "risk_evaluation": {
                    "requires_approval": True,
                    "matched_triggers": ["unknown_risk"],
                    "unknown_risk_reports": ["ambiguous_rounding"],
                    "deterministic_triggers": [],
                    "agent_triggers": ["unknown_risk"],
                },
                "approval": {"decision": "approved", "approver_type": "human"},
            },
            "testing": {
                "status": "completed",
                "handoff": {"agent_role": "qa-engineer"},
                "risk_evaluation": {
                    "requires_approval": True,
                    "matched_triggers": ["dependency"],
                    "deterministic_triggers": ["dependency"],
                    "agent_triggers": [],
                    "unknown_risk_reports": [],
                },
                "approval": {"decision": "approved", "approver_type": "human"},
            },
            "release": {
                "status": "completed",
                "handoff": {"agent_role": "release-coordinator"},
                "risk_evaluation": {"requires_approval": True, "matched_triggers": []},
                "approval": {"decision": "approved", "approver_type": "human"},
            },
        },
        "usage_records": [],
        "history": [{"event": "run_initialized", "timestamp": "2026-12-10T18:00:05+00:00"}],
    }
    (persist / "wf-d.json").write_text(json.dumps(state), encoding="utf-8")

    # Default selects latest completed run-d-new
    report, _, _ = REV.generate_review(cwd=ws, db_path=str(db), persist_root=persist)
    assert report["identification"]["bench_run_id"] == "run-d-new"
    assert report["governance"]["auto_progressed_stages"] == 1
    assert report["governance"]["discrepancies"]  # testing & release missing in bench
    assert report["telemetry"]["open_human_timers"] == ["act-open"]
    assert report["telemetry"]["ingestion_failures"] == 1
    assert report["telemetry"]["unmatched_tool_events"] == 1

    inv = {f["stage"]: f for f in report["governance"]["flow_d_investigation"]}
    assert inv["architecture"]["classification"] == "unknown_risk_escalation"
    assert inv["testing"]["classification"] == "deterministic_controller_risk_detection"
    assert inv["release"]["classification"] == "other_recorded_policy_condition"

    # Explicit --run-id selects older run and must NOT bind run-d-new's controller state
    old_rep, _, _ = REV.generate_review(
        cwd=ws, run_id="run-d-old", db_path=str(db), persist_root=persist
    )
    assert old_rep["identification"]["bench_run_id"] == "run-d-old"
    assert old_rep["identification"]["controller_run_id"] == "unavailable"
    assert old_rep["governance"]["auto_progressed_stages"] is None
    assert old_rep["governance"]["risk_triggers"] is None
    old_term = REV.render_terminal_summary(old_rep)
    assert "Automatically progressed stages: unavailable" in old_term
    assert "Risk triggers: unavailable" in old_term
    assert old_rep["verdict"]["verdict"] == "INSUFFICIENT EVIDENCE"


def test_targeted_checks_correlation_recovery_flow_a_usage_and_ambiguity(tmp_path: Path) -> None:
    # 1. Equal aggregate tool_start/tool_completion without correlation_id != 0 unmatched;
    #    SDLC Bench metric_results.unmatched_tool_invocation_count takes precedence when present.
    ws = _make_workspace(tmp_path / "ws1", "A")
    db = _make_db(tmp_path / "db1")
    _insert_run(db, "run-a-corr", "A")
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO events (schema_version,run_id,event_type,received_at,tool_name) "
        "VALUES ('1.0','run-a-corr','tool_start','2026-12-10T18:01:00+00:00','bash')"
    )
    conn.execute(
        "INSERT INTO events (schema_version,run_id,event_type,received_at,tool_name) "
        "VALUES ('1.0','run-a-corr','tool_completion','2026-12-10T18:01:02+00:00','bash')"
    )
    conn.commit()
    conn.close()

    # Flow A interactive usage file under <STATE_DIR>/<RUN_ID>-artifacts/usage/release-*.json
    persist = tmp_path / "persist1"
    run_dir = persist / "wf-a-run"
    udir = run_dir / "wf-a-run-artifacts" / "usage"
    _write_usage_json(udir / "release-20261210T180500Z-1234.json", inp=300, outp=120, prem=1.0)
    a_state = {
        "run_id": "wf-a-run",
        "harness_id": "A",
        "workspace_dir": str(ws),
        "status": "completed",
        "stages": ["release"],
        "stage_states": {
            "release": {
                "status": "completed",
                "handoff": {"checks_run": ["pytest api_key=SUPERSECRET999"]},
                "approval": {
                    "decision": "approved",
                    "approver_type": "human",
                    "reason": "ok Bearer tok_secret_abc12345",
                },
            }
        },
        "usage_records": [],
        "history": [
            {
                "event": "stage_submitted",
                "stage": "release",
                "timestamp": "2026-12-10T18:05:00+00:00",
            }
        ],
    }
    (run_dir / "state.json").write_text(json.dumps(a_state), encoding="utf-8")

    rep, md_path, json_path = REV.generate_review(cwd=ws, db_path=str(db), persist_root=persist)
    assert rep["telemetry"]["unmatched_tool_events"] is None
    assert rep["usage"]["input_tokens"] == 300
    assert rep["usage"]["completeness"] == "COMPLETE"
    for blob in (
        REV.render_terminal_summary(rep),
        md_path.read_text(encoding="utf-8"),
        json_path.read_text(encoding="utf-8"),
    ):
        assert "SUPERSECRET999" not in blob
        assert "tok_secret_abc12345" not in blob

    # Now add SDLC Bench correlation-aware metric -> must be preferred
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO metric_results "
        "(run_id, metric_id, definition_version, value, availability, calculated_at) "
        "VALUES ('run-a-corr','unmatched_tool_invocation_count','1.0',0,'available',"
        "'2026-12-10T18:10:00+00:00')"
    )
    conn.commit()
    conn.close()
    rep_m, _, _ = REV.generate_review(cwd=ws, db_path=str(db), persist_root=persist)
    assert rep_m["telemetry"]["unmatched_tool_events"] == 0
    assert rep_m["telemetry"]["unmatched_tool_source"] == "sdlc_bench_metric"

    # 2. Historical recovered blocked + retry exhaustion on completed run -> PASS WITH OBSERVATIONS
    ws2 = _make_workspace(tmp_path / "ws2", "C")
    db2 = _make_db(tmp_path / "db2")
    _insert_run(db2, "run-c-rec", "C")
    p2 = tmp_path / "persist2"
    p2.mkdir()
    c_state = {
        "run_id": "wf-c-rec",
        "harness_id": "C",
        "workspace_dir": str(ws2),
        "status": "completed",
        "stages": ["implementation"],
        "stage_states": {
            "implementation": {
                "status": "completed",
                "execution_attempts": 3,
                "handoff": {"agent_role": "dev"},
                "approval": {"decision": "approved", "approver_type": "human"},
            }
        },
        "usage_records": [],
        "history": [
            {
                "event": "stage_submitted",
                "stage": "implementation",
                "handoff_status": "blocked",
                "timestamp": "2026-12-10T18:01:00+00:00",
            },
            {
                "event": "stage_handoff_malformed",
                "stage": "implementation",
                "retry_number": 2,
                "error": "bad",
                "timestamp": "2026-12-10T18:02:00+00:00",
            },
            {
                "event": "stage_submitted",
                "stage": "implementation",
                "handoff_status": "completed",
                "timestamp": "2026-12-10T18:04:00+00:00",
            },
        ],
    }
    (p2 / "wf-c-rec.json").write_text(json.dumps(c_state), encoding="utf-8")
    rep_rec, _, _ = REV.generate_review(cwd=ws2, db_path=str(db2), persist_root=p2)
    assert rep_rec["verdict"]["verdict"] == "PASS WITH OBSERVATIONS"
    assert rep_rec["handoffs_and_recovery"]["retry_exhaustion_events"] == 1

    # 3. Ambiguous controller state association (two overlapping states) -> INSUFFICIENT EVIDENCE
    (p2 / "wf-c-rec-dup.json").write_text(json.dumps(c_state), encoding="utf-8")
    rep_amb, _, _ = REV.generate_review(cwd=ws2, db_path=str(db2), persist_root=p2)
    assert rep_amb["verdict"]["verdict"] == "INSUFFICIENT EVIDENCE"
    assert rep_amb["telemetry"]["categories"]["controller_state"]["status"] == "INCONSISTENT"


def test_lowercase_sdlc_bench_config_ids_all_four_harnesses(tmp_path: Path) -> None:
    """SDLC Bench v0.1.0 stores lowercase config_id ('a','b','c','d'); both auto & explicit work."""
    db = _make_db(tmp_path / "db-lower")
    for h in ("A", "B", "C", "D"):
        _insert_run(db, f"run_{h.lower()}_001", h.lower(), scenario="calc-rehearsal")

    for h in ("A", "B", "C", "D"):
        ws = _make_workspace(tmp_path / f"ws-{h.lower()}", h)
        persist = tmp_path / f"persist-{h.lower()}"
        persist.mkdir()
        # Automatic selection must match lowercase config_id
        rep_auto, _, _ = REV.generate_review(cwd=ws, db_path=str(db), persist_root=persist)
        assert rep_auto["identification"]["bench_run_id"] == f"run_{h.lower()}_001"
        assert rep_auto["identification"]["harness_id"] == h

        # Explicit --run-id for matching harness succeeds
        rep_exp, _, _ = REV.generate_review(
            cwd=ws, run_id=f"run_{h.lower()}_001", db_path=str(db), persist_root=persist
        )
        assert rep_exp["identification"]["bench_run_id"] == f"run_{h.lower()}_001"

        # Explicit --run-id belonging to a different harness must be rejected
        other = "a" if h != "A" else "d"
        rep_wrong, _, _ = REV.generate_review(
            cwd=ws, run_id=f"run_{other}_001", db_path=str(db), persist_root=persist
        )
        assert rep_wrong["identification"]["bench_run_id"] == "unavailable"
        assert rep_wrong["verdict"]["verdict"] == "INSUFFICIENT EVIDENCE"
        notes = rep_wrong["identification"]["selection_notes"]
        assert any("belongs to harness" in n for n in notes)


def test_missing_controller_state_and_fail_verdict(tmp_path: Path) -> None:
    ws = _make_workspace(tmp_path, "C", with_calc=False)
    db = _make_db(tmp_path)
    _insert_run(db, "run-c-missing", "C", status="completed")

    # Missing controller state on specialist harness -> INSUFFICIENT EVIDENCE
    rep_insuf, _, _ = REV.generate_review(
        cwd=ws, db_path=str(db), persist_root=tmp_path / "empty-persist"
    )
    assert rep_insuf["verdict"]["verdict"] == "INSUFFICIENT EVIDENCE"

    # Failed experiment on Harness A -> FAIL
    ws_a = _make_workspace(tmp_path, "A", with_calc=False)
    _insert_run(db, "run-a-fail", "A", status="failed")
    rep_fail, _, _ = REV.generate_review(
        cwd=ws_a, run_id="run-a-fail", db_path=str(db), persist_root=tmp_path / "empty-persist"
    )
    assert rep_fail["verdict"]["verdict"] == "FAIL"
