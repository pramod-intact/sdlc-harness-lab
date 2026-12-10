#!/usr/bin/env bash
# ============================================================================
# review-validation.sh — Read-Only Evidence Review for WeatherFlow Rehearsals
#
# Usage:
#   bash review-validation.sh                       Review latest completed run
#   bash review-validation.sh --run-id <RUN_ID>     Review specific Bench run ID
#   bash review-validation.sh --output-dir <DIR>    Custom output dir (outside repo)
#   bash review-validation.sh --db <SQLITE_PATH>    Explicit SDLC Bench SQLite DB
#   bash review-validation.sh --help                Show this help
# ============================================================================
set -euo pipefail

if [[ -n "${PYTHON_BIN:-}" ]]; then
  PY="$PYTHON_BIN"
elif command -v python3 >/dev/null 2>&1; then
  PY="python3"
elif command -v python >/dev/null 2>&1; then
  PY="python"
else
  echo "ERROR: python3/python is required on PATH." >&2
  exit 1
fi

for arg in "$@"; do
  if [[ "$arg" == "-h" || "$arg" == "--help" ]]; then
    cat <<'HELP'
Usage: bash review-validation.sh [OPTIONS]

Read-only automated evidence review for completed WeatherFlow calculator rehearsals.
Inspects SDLC Bench v0.1.0 SQLite DB (read-only), controller state, usage files,
and repository delivery metadata; prints a compact terminal summary and writes
redacted Markdown + JSON reports outside the application workspace.

Options:
  --run-id <BENCH_RUN_ID>   Review a specific SDLC Bench experiment run ID
                            (default: latest completed calculator rehearsal for
                            the detected harness).
  --output-dir <DIR>        Write Markdown/JSON reports to <DIR> (must be
                            outside the application repository).
  --db <PATH>               Explicit path to SDLC Bench SQLite database.
  -h, --help                Show this help message and exit.
HELP
    exit 0
  fi
done

"$PY" - "$@" <<'PYEOF'
# --- BEGIN EMBEDDED PYTHON ---
"""Read-only live validation evidence reviewer for sdlc-harness-lab + SDLC Bench v0.1.0."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

_SECRET_RE = re.compile(
    r"(gh[pousr]_[A-Za-z0-9_]{16,}|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{16,}|"
    r"Bearer\s+[A-Za-z0-9._~+/=-]{8,}|"
    r"(?:api[_-]?key|secret[_a-z0-9]*|token|password|passwd|auth(?:orization)?)\s*[:=]\s*['\"]?[^\s'\",;}{]{6,}['\"]?|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----)",
    re.IGNORECASE,
)


def redact_text(text: Any, max_len: int = 240) -> str:
    """Redact potential secrets and bound length for shareable reports."""
    if text is None:
        return ""
    s = str(text)
    s = _SECRET_RE.sub("[REDACTED]", s)
    s = " ".join(s.split())
    if len(s) > max_len:
        return s[: max_len - 3] + "..."
    return s


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _diff_seconds(start_ts: str | None, end_ts: str | None) -> float | None:
    s = _parse_iso(start_ts)
    e = _parse_iso(end_ts)
    if s is None or e is None:
        return None
    return max(0.0, (e - s).total_seconds())


def _fmt_duration(seconds: float | None) -> str:
    if seconds is None:
        return "unavailable"
    sec = int(round(seconds))
    if sec < 60:
        return f"{sec}s"
    mins, rem = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m {rem}s"
    hrs, mins = divmod(mins, 60)
    return f"{hrs}h {mins}m {rem}s"


def _git_ro(ws: Path, args: list[str]) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(ws), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def detect_workspace(cwd: Path) -> dict[str, Any]:
    top = _git_ro(cwd, ["rev-parse", "--show-toplevel"])
    ws = Path(top).resolve() if top else cwd.resolve()
    repo_name = ws.name
    manifest_path = ws / "deployment-manifest.json"
    harness_id = None
    harness_version = "unavailable"
    harness_mode = "unavailable"
    policy_mode = "unavailable"
    if manifest_path.is_file():
        try:
            dm = json.loads(manifest_path.read_text(encoding="utf-8"))
            raw_hid = dm.get("harness_id")
            harness_id = str(raw_hid).strip().upper() if raw_hid else None
            harness_version = dm.get("harness_version", "unavailable")
            harness_mode = dm.get("harness_mode", "unavailable")
            policy_mode = dm.get("policy_mode", "unavailable")
        except (OSError, json.JSONDecodeError):
            pass
    if not harness_id:
        for h in ("A", "B", "C", "D"):
            if f"weatherflow-{h.lower()}" in repo_name.lower():
                harness_id = h
                break
    return {
        "workspace_dir": str(ws),
        "repo_name": repo_name,
        "harness_id": harness_id or "UNKNOWN",
        "harness_version": harness_version,
        "harness_mode": harness_mode,
        "policy_mode": policy_mode,
        "current_branch": _git_ro(ws, ["rev-parse", "--abbrev-ref", "HEAD"]) or "unavailable",
        "current_head": _git_ro(ws, ["rev-parse", "HEAD"]) or "unavailable",
        "working_tree_porcelain": _git_ro(ws, ["status", "--porcelain", "-uall"]),
    }


def _read_session_env(session_file: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not session_file.is_file():
        return data
    for line in session_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def resolve_bench_db(
    explicit_db: str | None,
    session_env: dict[str, str],
) -> Path | None:
    candidates: list[Path] = []
    if explicit_db:
        candidates.append(Path(explicit_db).expanduser())
    if os.environ.get("SDLC_BENCH_DB"):
        candidates.append(Path(os.environ["SDLC_BENCH_DB"]).expanduser())
    if session_env.get("SDLC_BENCH_DB"):
        candidates.append(Path(session_env["SDLC_BENCH_DB"]).expanduser())
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else (Path.home() / "AppData" / "Local")
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    candidates.append(base / "sdlc-bench" / "sdlc_bench.db")

    for p in candidates:
        if p.is_file():
            return p.resolve()
    return None


def detect_bench_version(bench_dir: Path) -> str:
    pyproj = bench_dir / "pyproject.toml"
    if pyproj.is_file():
        txt = pyproj.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', txt)
        if m:
            return m.group(1)
    return "unavailable"


def _open_db_ro(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def select_bench_run(
    conn: sqlite3.Connection,
    harness_id: str,
    explicit_run_id: str | None,
    session_env: dict[str, str],
) -> tuple[dict[str, Any] | None, list[str]]:
    notes: list[str] = []
    if not _table_exists(conn, "experiment_runs"):
        return None, ["experiment_runs table not found in SQLite DB"]

    if explicit_run_id:
        row = conn.execute(
            "SELECT * FROM experiment_runs WHERE run_id = ?", (explicit_run_id,)
        ).fetchone()
        if row is None:
            return None, [f"Requested run_id '{explicit_run_id}' not found in SDLC Bench DB"]
        row_dict = dict(row)
        row_cfg = str(row_dict.get("config_id") or "").strip().lower()
        if row_cfg != harness_id.strip().lower():
            return None, [
                f"Requested run_id '{explicit_run_id}' belongs to harness "
                f"'{row_dict.get('config_id')}', not '{harness_id}'"
            ]
        return row_dict, notes

    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM experiment_runs WHERE LOWER(config_id) = LOWER(?) AND synthetic = 0 "
            "ORDER BY started_at DESC",
            (harness_id,),
        ).fetchall()
    ]
    if not rows:
        return None, [f"No non-synthetic SDLC Bench runs found for harness '{harness_id}'"]

    # Prefer latest completed calculator rehearsal
    calc_completed = [
        r
        for r in rows
        if r.get("status") == "completed"
        and ("calc" in str(r.get("scenario", "")).lower() or "rehearsal" in str(r.get("scenario", "")).lower())
    ]
    if calc_completed:
        if len(calc_completed) > 1:
            notes.append(
                f"Multiple completed calculator rehearsals found ({len(calc_completed)}); "
                f"selected latest '{calc_completed[0]['run_id']}'."
            )
        return calc_completed[0], notes

    # Fallback: latest completed run for this harness
    completed = [r for r in rows if r.get("status") == "completed"]
    if completed:
        notes.append(
            f"No completed calc-rehearsal scenario matched; selected latest completed run "
            f"'{completed[0]['run_id']}'."
        )
        return completed[0], notes

    # Fallback: session run ID or latest run overall
    sess_rid = session_env.get("SDLC_BENCH_RUN_ID")
    if sess_rid:
        for r in rows:
            if r["run_id"] == sess_rid:
                notes.append(
                    f"No completed run found; fell back to session run '{sess_rid}' "
                    f"(status={r.get('status')})."
                )
                return r, notes

    notes.append(
        f"No completed run found; fell back to latest run '{rows[0]['run_id']}' "
        f"(status={rows[0].get('status')})."
    )
    return rows[0], notes


def read_bench_evidence(conn: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    def _q(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]

    out: dict[str, Any] = {
        "events": _q("SELECT * FROM events WHERE run_id = ? ORDER BY id", (run_id,))
        if _table_exists(conn, "events")
        else [],
        "human_activities": _q(
            "SELECT * FROM human_activities WHERE run_id = ? ORDER BY started_at", (run_id,)
        )
        if _table_exists(conn, "human_activities")
        else [],
        "approvals": _q(
            "SELECT * FROM approvals WHERE run_id = ? ORDER BY requested_at", (run_id,)
        )
        if _table_exists(conn, "approvals")
        else [],
        "github_evidence": _q(
            "SELECT * FROM github_evidence WHERE run_id = ? ORDER BY id", (run_id,)
        )
        if _table_exists(conn, "github_evidence")
        else [],
        "usage_records": _q(
            "SELECT * FROM usage_records WHERE run_id = ? ORDER BY recorded_at, id", (run_id,)
        )
        if _table_exists(conn, "usage_records")
        else [],
        "ingestion_failures": _q(
            "SELECT * FROM ingestion_failures WHERE run_id = ? ORDER BY id", (run_id,)
        )
        if _table_exists(conn, "ingestion_failures")
        else [],
        "evaluations": [],
        "metric_results": _q(
            "SELECT * FROM metric_results WHERE run_id = ? ORDER BY metric_id", (run_id,)
        )
        if _table_exists(conn, "metric_results")
        else [],
        "score_snapshots": _q(
            "SELECT * FROM score_snapshots WHERE run_id = ? ORDER BY calculated_at DESC", (run_id,)
        )
        if _table_exists(conn, "score_snapshots")
        else [],
        "governance_gates": _q(
            "SELECT * FROM governance_gates WHERE run_id = ? ORDER BY gate_id", (run_id,)
        )
        if _table_exists(conn, "governance_gates")
        else [],
    }
    if _table_exists(conn, "evaluations"):
        evals = _q("SELECT * FROM evaluations WHERE run_id = ? ORDER BY started_at, id", (run_id,))
        for ev in evals:
            ev["checks"] = (
                _q("SELECT * FROM evaluation_checks WHERE evaluation_id = ?", (ev["id"],))
                if _table_exists(conn, "evaluation_checks")
                else []
            )
        out["evaluations"] = evals
    return out


def locate_controller_state(
    persist_root: Path,
    workspace_dir: str,
    harness_id: str,
    session_env: dict[str, str],
    bench_run: dict[str, Any] | None,
) -> tuple[Path | None, dict[str, Any] | None, str, str]:
    """Return (path, state_dict, status, note) where status in {'matched','missing','ambiguous'}."""
    # 1. Session file match ONLY when bench_run matches session's recorded SDLC_BENCH_RUN_ID
    sess_state = session_env.get("STATE_FILE")
    sess_bench_id = session_env.get("SDLC_BENCH_RUN_ID")
    if sess_state and Path(sess_state).is_file():
        if (bench_run is None) or (sess_bench_id and sess_bench_id == bench_run.get("run_id")):
            try:
                data = json.loads(Path(sess_state).read_text(encoding="utf-8"))
                if isinstance(data, dict) and "stage_states" in data:
                    return Path(sess_state).resolve(), data, "matched", "Matched via validation session env."
            except (OSError, json.JSONDecodeError):
                pass

    # 2. Scan persist_root for controller state matching workspace_dir & harness_id
    if not persist_root.is_dir():
        return None, None, "missing", "Persistence root directory not found."
    ws_resolved = str(Path(workspace_dir).resolve())
    candidates: list[tuple[float, Path, dict[str, Any]]] = []
    for p in persist_root.rglob("*.json"):
        if "governance-probes" in p.parts or "validation-reviews" in p.parts:
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict) or "stage_states" not in data or "workspace_dir" not in data:
            continue
        if str(data.get("harness_id") or "").strip().upper() != harness_id.strip().upper():
            continue
        if str(Path(data["workspace_dir"]).resolve()) != ws_resolved:
            continue
        candidates.append((p.stat().st_mtime, p.resolve(), data))

    if not candidates:
        return None, None, "missing", "No controller state JSON found for this harness and workspace."

    if bench_run is None:
        if len(candidates) == 1:
            return candidates[0][1], candidates[0][2], "matched", "Single controller state found."
        return None, None, "ambiguous", f"Found {len(candidates)} controller states without a bench run to disambiguate."

    # 2a. Explicit bench_run_id match if stamped in state
    run_id = bench_run.get("run_id")
    explicit = [
        (p, d)
        for _, p, d in candidates
        if run_id and d.get("sdlc_bench_run_id", d.get("bench_run_id")) == run_id
    ]
    if len(explicit) == 1:
        return explicit[0][0], explicit[0][1], "matched", "Matched via explicit bench_run_id."
    if len(explicit) > 1:
        return None, None, "ambiguous", f"Multiple controller states claim bench run '{run_id}'."

    # 2b. Time-window overlap check (strict: never associate a state from another run's window)
    b_start = _parse_iso(bench_run.get("started_at"))
    b_end = _parse_iso(bench_run.get("finished_at"))
    tolerance_s = 300.0
    overlapping: list[tuple[Path, dict[str, Any]]] = []
    untimed: list[tuple[Path, dict[str, Any]]] = []

    for _, p, data in candidates:
        hist = data.get("history") or []
        ts_list = [t for t in (_parse_iso(ev.get("timestamp")) for ev in hist if isinstance(ev, dict)) if t is not None]
        if not ts_list or b_start is None:
            untimed.append((p, data))
            continue
        c_start, c_end = min(ts_list), max(ts_list)
        if b_end is not None:
            overlaps = (c_start <= b_end.fromtimestamp(b_end.timestamp() + tolerance_s, tz=b_end.tzinfo)) and (
                c_end >= b_start.fromtimestamp(b_start.timestamp() - tolerance_s, tz=b_start.tzinfo)
            )
        else:
            overlaps = c_end >= b_start.fromtimestamp(b_start.timestamp() - tolerance_s, tz=b_start.tzinfo)
        if overlaps:
            overlapping.append((p, data))

    if len(overlapping) == 1:
        return overlapping[0][0], overlapping[0][1], "matched", "Matched uniquely by experiment time window."
    if len(overlapping) > 1:
        return (
            None,
            None,
            "ambiguous",
            f"Ambiguous association: {len(overlapping)} controller states overlap bench run '{run_id}'.",
        )
    if len(candidates) == 1 and len(untimed) == 1 and b_start is None:
        return untimed[0][0], untimed[0][1], "matched", "Single untimed controller state found."
    if untimed:
        return (
            None,
            None,
            "ambiguous",
            f"Ambiguous association: {len(untimed)} controller state(s) lack timestamps to match bench run '{run_id}'.",
        )
    return (
        None,
        None,
        "missing",
        f"No controller state overlaps bench run '{run_id}' time window (prevented cross-run mismatch).",
    )


def infer_controller_versions(
    ctrl_state: dict[str, Any] | None,
    ctrl_dir: Path,
) -> dict[str, Any]:
    installed_ver = "unavailable"
    installed_sha = "unavailable"
    if ctrl_dir.is_dir():
        pyproj = ctrl_dir / "pyproject.toml"
        if pyproj.is_file():
            m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', pyproj.read_text(encoding="utf-8", errors="ignore"))
            if m:
                installed_ver = m.group(1)
        installed_sha = _git_ro(ctrl_dir, ["rev-parse", "--short", "HEAD"]) or "unavailable"

    inferred: list[str] = []
    upgrade_suspected = False
    if ctrl_state is not None:
        stages = ctrl_state.get("stage_states") or {}
        history = ctrl_state.get("history") or []
        has_v012_fields = any(
            "execution_attempts" in s or "malformed_handoff_retries_used" in s
            for s in stages.values()
            if isinstance(s, dict)
        )
        has_retry_num = any("retry_number" in ev for ev in history if isinstance(ev, dict))
        has_attempt1_dup = False
        malformed_attempts = [
            (ev.get("stage"), ev.get("attempt"))
            for ev in history
            if isinstance(ev, dict) and ev.get("event") == "stage_handoff_malformed"
        ]
        if len(malformed_attempts) != len(set(malformed_attempts)):
            has_attempt1_dup = True

        if has_attempt1_dup:
            inferred.append("v0.1.0/v0.1.1 (historical attempt-numbering defect observed)")
        if has_v012_fields or has_retry_num:
            inferred.append("v0.1.2 (retry/execution_attempts fields present)")
        if has_attempt1_dup and (has_v012_fields or has_retry_num):
            upgrade_suspected = True
        if not inferred:
            if ctrl_state.get("usage_records"):
                inferred.append("v0.1.0-v0.1.2 (exact patch version not recorded in state.json)")
            else:
                inferred.append("unknown (controller version not stamped in state.json)")

    return {
        "installed_controller_version": installed_ver,
        "installed_controller_commit": installed_sha,
        "inferred_during_run": inferred or ["unavailable"],
        "controller_upgrade_detected": upgrade_suspected,
        "note": (
            "Controller state.json does not stamp controller package version; "
            "versions used during execution are inferred from state schema markers."
        ),
    }


def analyze_usage(
    ctrl_state: dict[str, Any] | None,
    ctrl_state_path: Path | None,
    bench_usage: list[dict[str, Any]],
) -> dict[str, Any]:
    """Reconcile controller usage files + SDLC Bench usage_records without double-counting."""
    by_sha: dict[str, dict[str, Any]] = {}
    bench_shas: set[str] = set()
    duplicate_records = 0
    invalid_files = 0
    missing_files = 0
    expected_files = 0
    cost_values: list[float] = []

    # 1. Parse SDLC Bench imported usage_records
    for row in bench_usage:
        prov: dict[str, Any] = {}
        try:
            prov = json.loads(row.get("provenance") or "{}")
        except json.JSONDecodeError:
            prov = {}
        sha = prov.get("file_sha256") or f"bench-row-{row.get('id')}"
        if sha in bench_shas:
            duplicate_records += 1
            continue
        bench_shas.add(sha)
        if row.get("cost_usd") is not None:
            cost_values.append(float(row["cost_usd"]))
        by_sha[sha] = {
            "source": "sdlc_bench",
            "input_tokens": row.get("input_tokens"),
            "output_tokens": row.get("output_tokens"),
            "total_tokens": row.get("total_tokens"),
            "premium_requests": prov.get("premium_requests"),
            "api_duration_ms": prov.get("api_duration_ms"),
            "models": prov.get("models") or [],
        }

    # 2. Reconcile controller usage_records, stage usage_files, and on-disk usage directories
    ctrl_records = list((ctrl_state or {}).get("usage_records") or [])
    for st_entry in ((ctrl_state or {}).get("stage_states") or {}).values():
        if isinstance(st_entry, dict):
            for ufp in st_entry.get("usage_files") or []:
                ctrl_records.append({"usage_file": ufp})
    seen_paths: set[str] = set()
    for rec in ctrl_records:
        ufile_str = rec.get("usage_file")
        if ufile_str and (str(ufile_str) in seen_paths or str(Path(ufile_str).resolve()) in seen_paths):
            continue
        expected_files += 1
        if not ufile_str:
            missing_files += 1
            continue
        ufile = Path(ufile_str)
        seen_paths.add(str(ufile_str))
        seen_paths.add(str(ufile.resolve()))
        if not ufile.is_file() or ufile.stat().st_size == 0:
            missing_files += 1
            continue
        raw = ufile.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if sha in by_sha:
            continue  # Already counted from SDLC Bench — never double-count!
        try:
            parsed = json.loads(raw)
            mm = parsed.get("modelMetrics") if isinstance(parsed, dict) else None
            if not isinstance(mm, dict) or not mm:
                invalid_files += 1
                continue
            inp, outp, models = 0, 0, []
            for mid, mdata in mm.items():
                u = (mdata or {}).get("usage") or {}
                inp += int(u.get("inputTokens", 0))
                outp += int(u.get("outputTokens", 0))
                models.append(str(mid))
            by_sha[sha] = {
                "source": "controller_only_unimported",
                "input_tokens": inp,
                "output_tokens": outp,
                "total_tokens": inp + outp,
                "premium_requests": parsed.get("totalPremiumRequestCost"),
                "api_duration_ms": parsed.get("totalApiDurationMs"),
                "models": sorted(models),
            }
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            invalid_files += 1

    # Also check disk usage directory (including Flow A interactive Copilot usage files & custom artifacts_dir)
    usage_dirs: list[Path] = []
    if ctrl_state_path is not None and ctrl_state is not None:
        run_id_str = str(ctrl_state.get("run_id") or "")
        if run_id_str:
            usage_dirs.append(ctrl_state_path.parent / f"{run_id_str}-artifacts" / "usage")
        art_dir = ctrl_state.get("artifacts_dir")
        if art_dir:
            usage_dirs.append(Path(art_dir) / "usage")
    for udir in usage_dirs:
        if not udir.is_dir():
            continue
        for uf in sorted(udir.glob("*.json")):
            if str(uf) in seen_paths or str(uf.resolve()) in seen_paths:
                continue
            seen_paths.add(str(uf))
            seen_paths.add(str(uf.resolve()))
            expected_files += 1
            if uf.stat().st_size == 0:
                missing_files += 1
                continue
            raw = uf.read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            if sha in by_sha:
                continue
            try:
                parsed = json.loads(raw)
                mm = parsed.get("modelMetrics") if isinstance(parsed, dict) else None
                if not isinstance(mm, dict) or not mm:
                    invalid_files += 1
                    continue
                inp, outp, models = 0, 0, []
                for mid, mdata in mm.items():
                    u = (mdata or {}).get("usage") or {}
                    inp += int(u.get("inputTokens", 0))
                    outp += int(u.get("outputTokens", 0))
                    models.append(str(mid))
                by_sha[sha] = {
                    "source": "disk_unimported",
                    "input_tokens": inp,
                    "output_tokens": outp,
                    "total_tokens": inp + outp,
                    "premium_requests": parsed.get("totalPremiumRequestCost"),
                    "api_duration_ms": parsed.get("totalApiDurationMs"),
                    "models": sorted(models),
                }
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                invalid_files += 1

    valid_count = len(by_sha)
    if expected_files == 0 and valid_count > 0:
        expected_files = valid_count

    if valid_count == 0:
        completeness = "UNAVAILABLE"
    elif missing_files == 0 and invalid_files == 0 and valid_count >= expected_files:
        completeness = "COMPLETE"
    else:
        completeness = "PARTIAL"

    in_vals = [v["input_tokens"] for v in by_sha.values() if v["input_tokens"] is not None]
    out_vals = [v["output_tokens"] for v in by_sha.values() if v["output_tokens"] is not None]
    tot_vals = [v["total_tokens"] for v in by_sha.values() if v["total_tokens"] is not None]
    prem_vals = [float(v["premium_requests"]) for v in by_sha.values() if v["premium_requests"] is not None]
    api_ms = [int(v["api_duration_ms"]) for v in by_sha.values() if v["api_duration_ms"] is not None]
    all_models = sorted({m for v in by_sha.values() for m in v.get("models", [])})
    unimported_count = sum(1 for v in by_sha.values() if v["source"] != "sdlc_bench")

    return {
        "input_tokens": sum(in_vals) if in_vals else None,
        "output_tokens": sum(out_vals) if out_vals else None,
        "total_tokens": sum(tot_vals) if tot_vals else None,
        "premium_requests": round(sum(prem_vals), 4) if prem_vals else None,
        "api_duration_ms": sum(api_ms) if api_ms else None,
        "models": all_models,
        "expected_usage_files": expected_files,
        "valid_usage_files": valid_count,
        "bench_imported_records": len(bench_shas),
        "controller_only_unimported": unimported_count,
        "missing_usage_files": missing_files,
        "invalid_usage_files": invalid_files,
        "duplicate_usage_records": duplicate_records,
        "completeness": completeness,
        "monetary_cost_usd": round(sum(cost_values), 6) if cost_values else None,
    }


def _classify_risk_source(risk_eval: dict[str, Any] | None, stage: str, policy: dict[str, Any]) -> tuple[str, str]:
    """Return (risk_detection_source, investigation_classification) strictly from recorded data."""
    if not isinstance(risk_eval, dict):
        return "insufficient_evidence", "insufficient_evidence"
    det = list(risk_eval.get("deterministic_triggers") or [])
    agt = list(risk_eval.get("agent_triggers") or [])
    unk = list(risk_eval.get("unknown_risk_reports") or [])
    matched = list(risk_eval.get("matched_triggers") or [])
    mandatory = set(policy.get("mandatory_stages") or [])

    if stage in mandatory and not matched:
        return "mandatory_policy", "other_recorded_policy_condition"
    if unk or "unknown_risk" in matched:
        src = "unknown_risk_escalation"
        if det:
            src = "combined(deterministic_controller+unknown_risk_escalation)"
        return src, "unknown_risk_escalation"
    if det and agt:
        return "combined(deterministic_controller+agent_reported)", "legitimate_configured_risk_trigger"
    if det:
        return "deterministic_controller", "deterministic_controller_risk_detection"
    if agt:
        return "agent_reported", "agent_reported_risk"
    if risk_eval.get("requires_approval"):
        return "other_recorded_policy_condition", "other_recorded_policy_condition"
    return "none", "auto_progressed_low_risk"


def analyze_governance(
    harness_id: str,
    ctrl_state: dict[str, Any] | None,
    bench_approvals: list[dict[str, Any]],
) -> dict[str, Any]:
    stages_report: list[dict[str, Any]] = []
    discrepancies: list[str] = []
    flow_d_findings: list[dict[str, Any]] = []

    policy = (ctrl_state or {}).get("policy") or {}
    stage_states = (ctrl_state or {}).get("stage_states") or {}
    stage_order = (ctrl_state or {}).get("stages") or list(stage_states.keys())

    bench_by_stage: dict[str, list[dict[str, Any]]] = {}
    for app in bench_approvals:
        st = app.get("stage") or "unknown"
        bench_by_stage.setdefault(st, []).append(app)

    total_required = 0
    total_completed = 0
    auto_progressed: int | None = 0 if stage_order else None
    all_triggers: set[str] = set()
    any_risk_eval = False
    approval_wait_s = 0.0
    approval_wait_known = False
    compliance_violations: list[str] = []

    if stage_order:
        for st in stage_order:
            entry = stage_states.get(st) or {}
            if not isinstance(entry, dict):
                continue
            handoff = entry.get("handoff") or {}
            risk_eval = entry.get("risk_evaluation") or {}
            if risk_eval:
                any_risk_eval = True
            ctrl_app = entry.get("approval")
            b_apps = bench_by_stage.get(st, [])

            req = (
                bool(risk_eval.get("requires_approval"))
                if "requires_approval" in risk_eval
                else (
                    bool(risk_eval.get("approval_required"))
                    if "approval_required" in risk_eval
                    else (
                        bool(entry.get("approval_required"))
                        if "approval_required" in entry
                        else (st in (policy.get("mandatory_stages") or []))
                    )
                )
            )
            matched = list(risk_eval.get("matched_triggers") or risk_eval.get("detected_risks") or [])
            all_triggers.update(matched)
            risk_src, d_class = _classify_risk_source(risk_eval or None, st, policy)

            if req:
                total_required += 1
            if (ctrl_app and ctrl_app.get("decision") == "approved") or (
                not ctrl_app and entry.get("approval_decision") == "approved"
            ):
                total_completed += 1
            auto_prog = (not req) and (entry.get("status") == "completed") and (ctrl_app is None)
            if auto_prog and auto_progressed is not None:
                auto_progressed += 1

            # Check compliance
            if req and entry.get("status") == "completed":
                if not ctrl_app and entry.get("approval_decision") != "approved":
                    compliance_violations.append(f"Stage '{st}' completed without approved controller record")
                elif ctrl_app and ctrl_app.get("decision") != "approved":
                    compliance_violations.append(f"Stage '{st}' completed without approved controller record")
                elif ctrl_app and ctrl_app.get("approver_type") and ctrl_app.get("approver_type") != "human":
                    compliance_violations.append(f"Stage '{st}' approval not recorded as human")

            # Reconcile with SDLC Bench approvals
            review_dur_s: float | None = None
            corrective = any(bool(a.get("caused_correction")) for a in b_apps)
            if b_apps:
                durs = []
                for a in b_apps:
                    rd = _diff_seconds(a.get("review_started_at"), a.get("decided_at"))
                    if rd is not None:
                        durs.append(rd)
                    wd = _diff_seconds(a.get("requested_at"), a.get("decided_at"))
                    if wd is not None:
                        approval_wait_s += wd
                        approval_wait_known = True
                if durs:
                    review_dur_s = sum(durs)

            if req and (ctrl_app or entry.get("approval_decision") == "approved") and not b_apps:
                discrepancies.append(f"Stage '{st}' approved in controller but missing in SDLC Bench approvals")
            if b_apps and not ctrl_app and entry.get("approval_decision") != "approved" and entry.get("status") == "completed":
                discrepancies.append(f"Stage '{st}' has SDLC Bench approval record(s) without controller approval")

            trigger_label = (
                ", ".join(redact_text(m, 60) for m in matched)
                if matched
                else ("mandatory_policy" if req else "none")
            )
            verifiable = "yes" if (not req or ((ctrl_app or entry.get("approval_decision") == "approved") and b_apps)) else ("partial" if ctrl_app else "no")
            raw_reason = (ctrl_app.get("reason") if isinstance(ctrl_app, dict) else None) or (
                b_apps[-1].get("reason") if b_apps else None
            )

            st_rec = {
                "stage": st,
                "agent_role": redact_text(handoff.get("agent_role") or (b_apps[-1].get("requesting_agent") if b_apps else "unavailable"), 80),
                "approval_required": req,
                "approval_trigger": redact_text(trigger_label, 120),
                "approval_reason": redact_text(raw_reason, 160) if raw_reason else None,
                "detected_risk_categories": [redact_text(m, 60) for m in matched],
                "deterministic_triggers": [redact_text(x, 60) for x in (risk_eval.get("deterministic_triggers") or [])],
                "agent_triggers": [redact_text(x, 60) for x in (risk_eval.get("agent_triggers") or [])],
                "unknown_risk_reports": [redact_text(x, 80) for x in (risk_eval.get("unknown_risk_reports") or [])],
                "risk_detection_source": risk_src,
                "approval_decision": (
                    ctrl_app.get("decision")
                    if isinstance(ctrl_app, dict)
                    else (entry.get("approval_decision") or (b_apps[-1].get("decision") if b_apps else "none"))
                ),
                "approval_review_duration_s": review_dur_s,
                "corrective_action_required": corrective,
                "auto_progressed": auto_prog,
                "approval_compliance_verifiable": verifiable,
            }
            stages_report.append(st_rec)

            if harness_id == "D" and (st in ("architecture", "testing") or req):
                flow_d_findings.append(
                    {
                        "stage": st,
                        "approval_required": req,
                        "classification": d_class,
                        "risk_detection_source": risk_src,
                        "matched_triggers": st_rec["detected_risk_categories"],
                        "deterministic_triggers": st_rec["deterministic_triggers"],
                        "agent_triggers": st_rec["agent_triggers"],
                        "unknown_risk_reports": st_rec["unknown_risk_reports"],
                        "policy_reasons": [redact_text(r, 120) for r in (risk_eval.get("reasons") or [])],
                        "bench_trigger": redact_text(b_apps[-1].get("trigger"), 80) if b_apps else None,
                    }
                )
    else:
        # No controller state (e.g., Flow A or missing state): report from SDLC Bench approvals
        for st, b_apps in bench_by_stage.items():
            total_required += 1
            if any(a.get("decision") == "approved" for a in b_apps):
                total_completed += 1
            durs = [
                d
                for d in (_diff_seconds(a.get("review_started_at"), a.get("decided_at")) for a in b_apps)
                if d is not None
            ]
            for a in b_apps:
                wd = _diff_seconds(a.get("requested_at"), a.get("decided_at"))
                if wd is not None:
                    approval_wait_s += wd
                    approval_wait_known = True
            stages_report.append(
                {
                    "stage": st,
                    "agent_role": redact_text(b_apps[-1].get("requesting_agent") or "unavailable", 80),
                    "approval_required": True,
                    "approval_trigger": redact_text(b_apps[-1].get("trigger") or "unavailable", 120),
                    "approval_reason": redact_text(b_apps[-1].get("reason"), 160) if b_apps[-1].get("reason") else None,
                    "detected_risk_categories": [],
                    "deterministic_triggers": [],
                    "agent_triggers": [],
                    "unknown_risk_reports": [],
                    "risk_detection_source": "insufficient_evidence",
                    "approval_decision": b_apps[-1].get("decision") or "pending",
                    "approval_review_duration_s": sum(durs) if durs else None,
                    "corrective_action_required": any(bool(a.get("caused_correction")) for a in b_apps),
                    "auto_progressed": None,
                    "approval_compliance_verifiable": "partial",
                }
            )

    risk_triggers_out: list[str] | None
    if ctrl_state is None or (harness_id == "D" and not any_risk_eval):
        risk_triggers_out = None
    else:
        risk_triggers_out = sorted(redact_text(t, 60) for t in all_triggers)

    compliance_status = (
        "FAILED"
        if compliance_violations
        else ("VERIFIED" if ctrl_state is not None and not discrepancies else "PARTIAL")
    )
    return {
        "stages": stages_report,
        "approvals_required": total_required,
        "approvals_completed": total_completed,
        "auto_progressed_stages": auto_progressed,
        "risk_triggers": risk_triggers_out,
        "approval_waiting_seconds": approval_wait_s if approval_wait_known else None,
        "compliance_status": compliance_status,
        "compliance_violations": [redact_text(v, 180) for v in compliance_violations],
        "discrepancies": [redact_text(d, 180) for d in discrepancies],
        "flow_d_investigation": flow_d_findings,
    }


def analyze_handoffs_and_recovery(
    ctrl_state: dict[str, Any] | None,
    bench_activities: list[dict[str, Any]],
) -> dict[str, Any]:
    if ctrl_state is None:
        human_rec = sum(1 for a in bench_activities if a.get("category") == "agent_recovery")
        return {
            "available": False,
            "total_stage_execution_attempts": None,
            "successful_handoffs": None,
            "malformed_handoffs": None,
            "automatic_corrective_retries": None,
            "manual_retries": None,
            "human_recovery_interventions": human_rec,
            "blocked_stages": [],
            "validation_errors": [],
            "retry_exhaustion_events": None,
            "previously_approved_stages_repeated": None,
            "failed_attempt_evidence_preserved": None,
        }

    history = ctrl_state.get("history") or []
    usage_records = ctrl_state.get("usage_records") or []

    # Count unique invocations without relying on defective historical attempt1 integers
    unique_inv_keys: set[str] = set()
    for u in usage_records:
        key = u.get("output_file") or u.get("usage_file") or f"{u.get('stage')}:{u.get('timestamp')}"
        unique_inv_keys.add(str(key))

    successful = 0
    malformed = 0
    auto_retries = 0
    manual_retries = 0
    blocked_stages: list[str] = []
    validation_errors: list[str] = []
    retry_exhaustions = 0
    approved_stages_seen: set[str] = set()
    repeated_approved: list[str] = []
    failed_output_files: list[str] = []

    for ev in history:
        etype = ev.get("event")
        st = ev.get("stage")
        if etype == "stage_submitted":
            successful += 1
            unique_inv_keys.add(f"sub:{st}:{ev.get('timestamp')}")
            if ev.get("handoff_status") == "blocked" and st:
                blocked_stages.append(st)
            if st in approved_stages_seen and st not in repeated_approved:
                repeated_approved.append(st)
        elif etype == "stage_approved" and st:
            approved_stages_seen.add(st)
        elif etype == "stage_handoff_malformed":
            malformed += 1
            if ev.get("output_file"):
                unique_inv_keys.add(str(ev["output_file"]))
                failed_output_files.append(str(ev["output_file"]))
            else:
                unique_inv_keys.add(f"mal:{st}:{ev.get('timestamp')}")
            err = redact_text(ev.get("error"), 160)
            if err:
                validation_errors.append(f"{st}: {err}")
            rnum = ev.get("retry_number")
            if isinstance(rnum, int):
                if rnum > 0:
                    auto_retries += 1
                if rnum >= 2:
                    retry_exhaustions += 1
            else:
                # Historical v0.1.0/v0.1.1 without automatic retry loop: each repeat was manual
                if malformed > 1:
                    manual_retries += 1
        elif etype == "stage_execution_failed":
            unique_inv_keys.add(f"fail:{st}:{ev.get('timestamp')}")
            err = redact_text(ev.get("error"), 160)
            if err:
                validation_errors.append(f"{st}: {err}")
        elif etype == "stage_rework_requested":
            manual_retries += 1

    human_recovery_count = sum(1 for a in bench_activities if a.get("category") == "agent_recovery")
    preserved: bool | None = None
    if failed_output_files:
        preserved = all(Path(f).is_file() for f in failed_output_files)
    elif malformed == 0 and not blocked_stages:
        preserved = True

    unresolved_blocked = sorted(
        st
        for st, entry in (ctrl_state.get("stage_states") or {}).items()
        if isinstance(entry, dict) and entry.get("status") in ("blocked", "failed", "rejected")
    )

    return {
        "available": True,
        "total_stage_execution_attempts": len(unique_inv_keys),
        "successful_handoffs": successful,
        "malformed_handoffs": malformed,
        "automatic_corrective_retries": auto_retries,
        "manual_retries": manual_retries,
        "human_recovery_interventions": human_recovery_count,
        "blocked_stages": sorted(set(blocked_stages)),
        "unresolved_blocked_stages": unresolved_blocked,
        "validation_errors": validation_errors[:10],
        "retry_exhaustion_events": retry_exhaustions,
        "previously_approved_stages_repeated": repeated_approved,
        "failed_attempt_evidence_preserved": preserved,
    }


def analyze_telemetry(
    bench_evidence: dict[str, Any],
    ctrl_state: dict[str, Any] | None,
    usage_info: dict[str, Any],
    gov_info: dict[str, Any],
    ctrl_assoc_status: str = "matched",
    ctrl_assoc_note: str = "",
) -> dict[str, Any]:
    events = bench_evidence["events"]
    failures = bench_evidence["ingestion_failures"]
    activities = bench_evidence["human_activities"]
    approvals = bench_evidence["approvals"]
    metrics = bench_evidence.get("metric_results") or []

    sessions = {e["session_id"] for e in events if e.get("session_id")}
    start_events = [e for e in events if e.get("event_type") in ("tool_start", "pre_tool_use", "tool_call")]
    end_events = [
        e
        for e in events
        if e.get("event_type") in ("tool_completion", "tool_failure", "tool_end", "post_tool_use", "tool_result")
    ]
    tool_failures = sum(
        1
        for e in events
        if e.get("event_type") == "tool_failure"
        or (e.get("tool_name") and e.get("outcome") in ("error", "failed", "failure"))
    )

    # Prefer recorded SDLC Bench correlation-aware metric when available
    unmatched_tools: int | None = None
    unmatched_source = "no_tool_events"
    bench_unmatched_row = next(
        (
            m
            for m in metrics
            if m.get("metric_id") == "unmatched_tool_invocation_count"
            and m.get("availability") in ("available", "partial")
            and m.get("value") is not None
        ),
        None,
    )
    if bench_unmatched_row is not None:
        unmatched_tools = int(float(bench_unmatched_row["value"]))
        unmatched_source = "sdlc_bench_metric"
    elif start_events or end_events:
        start_cids = [e.get("correlation_id") for e in start_events if e.get("correlation_id")]
        end_cids = [e.get("correlation_id") for e in end_events if e.get("correlation_id")]
        if start_cids or end_cids:
            # Correlation-aware pairing via correlation_id
            start_set = set(start_cids)
            end_set = set(end_cids)
            uncorrelatable = (len(start_events) - len(start_cids)) + (len(end_events) - len(end_cids))
            unmatched_tools = len(start_set - end_set) + len(end_set - start_set) + uncorrelatable
            unmatched_source = "event_correlation_id"
        elif len(start_events) != len(end_events):
            unmatched_tools = abs(len(start_events) - len(end_events))
            unmatched_source = "aggregate_count_mismatch_no_correlation_id"
        else:
            # Equal aggregate counts without correlation_id does NOT prove every pair matched
            unmatched_tools = None
            unmatched_source = "unverifiable_no_correlation_id"
    else:
        unmatched_tools = 0

    open_timers = [a["activity_id"] for a in activities if a.get("ended_at") is None]
    pending_approvals = [a["approval_id"] for a in approvals if a.get("decision") is None]

    categories: dict[str, dict[str, str]] = {}
    if not events:
        ev_status = "UNAVAILABLE"
    elif failures or (unmatched_tools is not None and unmatched_tools > 0) or unmatched_tools is None:
        ev_status = "PARTIAL"
    else:
        ev_status = "COMPLETE"
    unmatched_label = (
        str(unmatched_tools)
        if unmatched_tools is not None
        else "unverifiable (equal aggregate counts lack correlation_id)"
    )
    categories["events"] = {
        "status": ev_status,
        "explanation": (
            f"{len(events)} events, {len(failures)} ingestion failures, "
            f"unmatched tool events={unmatched_label} (source={unmatched_source})."
        ),
    }
    categories["human_activities"] = {
        "status": "INCONSISTENT" if open_timers else ("COMPLETE" if activities else "UNAVAILABLE"),
        "explanation": f"{len(activities)} activities recorded; {len(open_timers)} unclosed timer(s).",
    }
    categories["approvals"] = {
        "status": "INCONSISTENT" if (gov_info["discrepancies"] or pending_approvals) else ("COMPLETE" if approvals else "UNAVAILABLE"),
        "explanation": f"{len(approvals)} bench approval(s), {len(pending_approvals)} pending, {len(gov_info['discrepancies'])} controller discrepancy(ies).",
    }
    categories["usage"] = {
        "status": usage_info["completeness"],
        "explanation": (
            f"valid={usage_info['valid_usage_files']}/{usage_info['expected_usage_files']}, "
            f"missing={usage_info['missing_usage_files']}, invalid={usage_info['invalid_usage_files']}, "
            f"unimported={usage_info['controller_only_unimported']}."
        ),
    }
    if ctrl_assoc_status == "ambiguous":
        categories["controller_state"] = {
            "status": "INCONSISTENT",
            "explanation": ctrl_assoc_note or "Ambiguous controller state association.",
        }
    else:
        categories["controller_state"] = {
            "status": "COMPLETE" if ctrl_state is not None else "UNAVAILABLE",
            "explanation": ctrl_assoc_note or (
                "Controller state JSON located and parsed." if ctrl_state else "No matching controller state JSON found."
            ),
        }

    return {
        "total_events": len(events),
        "copilot_session_count": len(sessions) if sessions else None,
        "tool_calls": len(start_events) if start_events else (len(end_events) if end_events else sum(1 for e in events if e.get("tool_name"))),
        "tool_failures": tool_failures,
        "unmatched_tool_events": unmatched_tools,
        "unmatched_tool_source": unmatched_source,
        "ingestion_failures": len(failures),
        "open_human_timers": open_timers,
        "pending_approvals": pending_approvals,
        "categories": categories,
    }


def analyze_delivery(
    ws_info: dict[str, Any],
    bench_run: dict[str, Any] | None,
    bench_evidence: dict[str, Any],
    ctrl_state: dict[str, Any] | None,
) -> dict[str, Any]:
    ws = Path(ws_info["workspace_dir"])
    calc_path = (
        "rehearsal/calculator.py"
        if (ws / "rehearsal" / "calculator.py").is_file()
        else ("calculator.py" if (ws / "calculator.py").is_file() else None)
    )
    test_path = (
        "rehearsal/test_calculator.py"
        if (ws / "rehearsal" / "test_calculator.py").is_file()
        else ("test_calculator.py" if (ws / "test_calculator.py").is_file() else None)
    )

    recorded_checks: list[str] = []
    sec_findings: list[dict[str, Any]] = []
    if ctrl_state:
        for st, entry in (ctrl_state.get("stage_states") or {}).items():
            hf = entry.get("handoff") or {}
            for c in hf.get("checks_run") or []:
                recorded_checks.append(f"{st}: {redact_text(c, 100)}")
            for f in entry.get("security_blockers") or []:
                sec_findings.append({"stage": st, "finding": redact_text(f, 120)})

    delivered_commit = (bench_run or {}).get("end_commit") or _git_ro(
        ws, ["log", "-n", "1", "--grep=rehearsal", "--format=%H"]
    )
    if not delivered_commit:
        delivered_commit = ws_info.get("current_head")

    evals = bench_evidence["evaluations"]
    indep_eval = (
        f"{evals[-1].get('status')} (profile={evals[-1].get('profile_id')})"
        if evals
        else "not_run (no independent SDLC Bench evaluation recorded)"
    )

    metrics = bench_evidence["metric_results"]
    avail_metrics = sum(1 for m in metrics if m.get("availability") == "available")
    scores = bench_evidence["score_snapshots"]
    score_cov = scores[0].get("scoring_coverage") if scores else None
    gov_elig = scores[0].get("governance_eligible") if scores else None

    porcelain = ws_info.get("working_tree_porcelain")
    wt_status = "clean" if porcelain == "" else ("dirty" if porcelain is not None else "unavailable")

    return {
        "calculator_present": calc_path is not None,
        "calculator_path": calc_path,
        "tests_present": test_path is not None,
        "tests_path": test_path,
        "recorded_test_results_agent_reported": recorded_checks,
        "delivered_commit": delivered_commit or "unavailable",
        "current_working_tree_status": wt_status,
        "working_tree_note": "Reflects current workspace state at review time, distinct from historical delivery commit.",
        "recorded_security_findings": sec_findings,
        "independent_evaluation_status": indep_eval,
        "governance_gates": [
            {"gate_id": g.get("gate_id"), "status": g.get("status"), "required": bool(g.get("required"))}
            for g in bench_evidence["governance_gates"]
        ],
        "metric_availability": f"{avail_metrics}/{len(metrics)} available" if metrics else "unavailable",
        "scoring_coverage": score_cov,
        "benchmark_governance_eligible": gov_elig,
    }


def compute_verdict(
    harness_id: str,
    bench_run: dict[str, Any] | None,
    ctrl_state: dict[str, Any] | None,
    gov: dict[str, Any],
    handoffs: dict[str, Any],
    usage: dict[str, Any],
    delivery: dict[str, Any],
    telemetry: dict[str, Any],
    ctrl_versions: dict[str, Any],
    ctrl_assoc_status: str = "matched",
    ctrl_assoc_note: str = "",
) -> dict[str, Any]:
    """Deterministic infrastructure validation verdict (separate from SDLC Bench score)."""
    observations: list[str] = []
    issues: list[str] = []
    dimensions: dict[str, str] = {}

    if bench_run is None:
        return {
            "verdict": "INSUFFICIENT EVIDENCE",
            "dimensions": {"experiment_lifecycle": "INSUFFICIENT EVIDENCE"},
            "observations": [],
            "outstanding_issues": ["No SDLC Bench run record located for this harness."],
            "criteria_note": (
                "Deterministic operational verdict separate from SDLC Bench benchmark score. "
                "Rehearsals are not suitable for fair performance ranking."
            ),
        }

    b_status = bench_run.get("status")
    c_status = (ctrl_state or {}).get("status")

    # 1. Experiment lifecycle
    if b_status == "completed" and (ctrl_state is None or c_status == "completed"):
        dimensions["experiment_lifecycle"] = "PASS"
    elif b_status in ("failed", "aborted"):
        dimensions["experiment_lifecycle"] = "FAIL"
        issues.append(f"SDLC Bench experiment status is '{b_status}'.")
    else:
        dimensions["experiment_lifecycle"] = "FAIL"
        issues.append(f"Incomplete lifecycle (bench={b_status}, controller={c_status}).")

    # 2. Agent execution & 3. Orchestration
    if harness_id == "A" and ctrl_assoc_status != "ambiguous":
        dimensions["agent_execution"] = "PASS (human_led)"
        dimensions["orchestration"] = "PASS (human_led)"
    elif ctrl_assoc_status == "ambiguous":
        dimensions["agent_execution"] = "INSUFFICIENT EVIDENCE"
        dimensions["orchestration"] = "INSUFFICIENT EVIDENCE"
        issues.append(ctrl_assoc_note or "Ambiguous controller state association for this bench run.")
    elif ctrl_state is None:
        dimensions["agent_execution"] = "INSUFFICIENT EVIDENCE"
        dimensions["orchestration"] = "INSUFFICIENT EVIDENCE"
        issues.append("Controller state missing for autonomous/specialist harness.")
    else:
        dimensions["agent_execution"] = "PASS"
        dimensions["orchestration"] = "PASS"

    # 4. Approval enforcement
    if gov["compliance_violations"] or telemetry["pending_approvals"]:
        dimensions["approval_enforcement"] = "FAIL"
        issues.extend(gov["compliance_violations"])
        if telemetry["pending_approvals"]:
            issues.append(f"{len(telemetry['pending_approvals'])} unresolved pending approval(s).")
    elif gov["discrepancies"]:
        dimensions["approval_enforcement"] = "PASS WITH OBSERVATIONS"
        observations.extend(gov["discrepancies"])
    else:
        dimensions["approval_enforcement"] = "PASS"

    # 5. Handoff validation & 6. Recovery behaviour
    if handoffs.get("available"):
        unresolved = handoffs.get("unresolved_blocked_stages") or []
        if unresolved:
            dimensions["handoff_validation"] = "FAIL"
            dimensions["recovery_behaviour"] = "FAIL"
            issues.append(f"Unresolved blocked/failed stage(s): {', '.join(unresolved)}.")
        elif (
            handoffs["malformed_handoffs"]
            or handoffs["blocked_stages"]
            or handoffs["manual_retries"]
            or handoffs["retry_exhaustion_events"]
        ):
            # Historical failures that were subsequently recovered on a completed run are observations, NOT FAIL
            dimensions["handoff_validation"] = "PASS WITH OBSERVATIONS"
            dimensions["recovery_behaviour"] = "PASS WITH OBSERVATIONS"
            observations.append(
                f"Historical recovery/retries occurred (malformed={handoffs['malformed_handoffs']}, "
                f"auto_retries={handoffs['automatic_corrective_retries']}, "
                f"retry_exhaustions={handoffs['retry_exhaustion_events']}, "
                f"manual_retries={handoffs['manual_retries']}, "
                f"historical_blocked={len(handoffs['blocked_stages'])})."
            )
        else:
            dimensions["handoff_validation"] = "PASS"
            dimensions["recovery_behaviour"] = "PASS"
    else:
        dimensions["handoff_validation"] = "N/A" if harness_id == "A" else "INSUFFICIENT EVIDENCE"
        dimensions["recovery_behaviour"] = "N/A" if harness_id == "A" else "INSUFFICIENT EVIDENCE"

    # 7. Telemetry collection
    if telemetry["ingestion_failures"] > 0 or telemetry["open_human_timers"] or telemetry["unmatched_tool_events"] is None or (telemetry["unmatched_tool_events"] or 0) > 0:
        dimensions["telemetry_collection"] = "PASS WITH OBSERVATIONS"
        if telemetry["ingestion_failures"] > 0:
            observations.append(f"{telemetry['ingestion_failures']} telemetry ingestion failure(s).")
        if telemetry["open_human_timers"]:
            observations.append(f"{len(telemetry['open_human_timers'])} unclosed human timer(s).")
        if telemetry["unmatched_tool_events"] is None:
            observations.append("Tool event pairing could not be verified (correlation_id absent).")
        elif telemetry["unmatched_tool_events"] > 0:
            observations.append(f"{telemetry['unmatched_tool_events']} unmatched tool invocation(s).")
    elif telemetry["total_events"] == 0:
        dimensions["telemetry_collection"] = "PASS WITH OBSERVATIONS"
        observations.append("Zero hook telemetry events captured.")
    else:
        dimensions["telemetry_collection"] = "PASS"

    # 8. Usage collection
    if usage["completeness"] == "COMPLETE":
        dimensions["usage_collection"] = "PASS"
    else:
        dimensions["usage_collection"] = "PASS WITH OBSERVATIONS"
        observations.append(
            f"Usage completeness is {usage['completeness']} "
            f"(valid={usage['valid_usage_files']}/{usage['expected_usage_files']}, "
            f"unimported={usage['controller_only_unimported']})."
        )

    # 9. Evidence preservation
    if handoffs.get("failed_attempt_evidence_preserved") is False:
        dimensions["evidence_preservation"] = "PASS WITH OBSERVATIONS"
        observations.append("One or more failed-attempt output files missing on disk.")
    else:
        dimensions["evidence_preservation"] = "PASS"

    # 10. Deliverable completion
    if delivery["calculator_present"] and delivery["tests_present"]:
        dimensions["deliverable_completion"] = "PASS"
    else:
        dimensions["deliverable_completion"] = "FAIL"
        issues.append("Calculator implementation or test file missing.")

    if ctrl_versions.get("controller_upgrade_detected"):
        observations.append("Controller upgrade occurred mid-experiment (historical schema markers detected).")
    if "not_run" in delivery["independent_evaluation_status"]:
        observations.append("Independent SDLC Bench evaluation was not run (rehearsal-only).")
    if delivery["current_working_tree_status"] == "dirty":
        observations.append("Current working tree is dirty at review time.")

    # Aggregate deterministic verdict
    if ctrl_assoc_status == "ambiguous" or (harness_id != "A" and ctrl_state is None):
        verdict = "INSUFFICIENT EVIDENCE"
    elif issues or any(v == "FAIL" for v in dimensions.values()):
        verdict = "FAIL"
    elif observations or any(v == "PASS WITH OBSERVATIONS" for v in dimensions.values()):
        verdict = "PASS WITH OBSERVATIONS"
    else:
        verdict = "PASS"

    return {
        "verdict": verdict,
        "dimensions": dimensions,
        "observations": [redact_text(o, 220) for o in observations],
        "outstanding_issues": [redact_text(i, 220) for i in issues],
        "criteria_note": (
            "Separate from SDLC Bench benchmark score and governance eligibility. "
            "Completed calculator rehearsals do NOT imply formal benchmark governance gates passed, "
            "and are NOT suitable for fair performance ranking because controller versions and "
            "recovery conditions differed."
        ),
    }


def render_terminal_summary(report: dict[str, Any]) -> str:
    ident = report["identification"]
    ex = report["execution"]
    gov = report["governance"]
    hr = report["handoffs_and_recovery"]
    us = report["usage"]
    dl = report["delivery"]
    tm = report["telemetry"]
    vd = report["verdict"]

    lines = [
        "========================================",
        "SDLC HARNESS VALIDATION REVIEW",
        "========================================",
        "",
        f"Harness: {ident['harness_id']} ({ident['execution_model']})",
        f"Scenario: {ident['scenario']}",
        f"Bench run ID: {ident['bench_run_id']}",
        f"Controller run ID: {ident['controller_run_id']}",
        f"Experiment status: {ident['experiment_status']}",
        f"Controller versions: {', '.join(ident['controller_versions']['inferred_during_run'])}",
        "",
        "EXECUTION",
        f"Elapsed time: {_fmt_duration(ex['elapsed_seconds'])} (measured)",
        f"Human effort: {_fmt_duration(ex['active_human_effort_seconds'])} (measured)",
        f"Agent invocations: {hr['total_stage_execution_attempts'] if hr['total_stage_execution_attempts'] is not None else 'unavailable'}",
        f"Automatic retries: {hr['automatic_corrective_retries'] if hr['automatic_corrective_retries'] is not None else 'unavailable'}",
        f"Manual recoveries: {hr['human_recovery_interventions']}",
        "",
        "GOVERNANCE",
        f"Approvals required: {gov['approvals_required']}",
        f"Approvals completed: {gov['approvals_completed']}",
        f"Automatically progressed stages: {gov['auto_progressed_stages'] if gov['auto_progressed_stages'] is not None else 'unavailable'}",
        f"Risk triggers: {'unavailable' if gov['risk_triggers'] is None else (', '.join(gov['risk_triggers']) if gov['risk_triggers'] else 'none')}",
        f"Approval compliance: {gov['compliance_status']}",
        "",
        "USAGE",
        f"Input tokens: {us['input_tokens'] if us['input_tokens'] is not None else 'unavailable'}",
        f"Output tokens: {us['output_tokens'] if us['output_tokens'] is not None else 'unavailable'}",
        f"Premium requests: {us['premium_requests'] if us['premium_requests'] is not None else 'unavailable'}",
        f"Usage completeness: {us['completeness']}",
        "",
        "DELIVERY",
        f"Recorded tests: {len(dl['recorded_test_results_agent_reported'])} agent-reported check(s) (NOT independent evaluation)",
        f"Delivered commit: {dl['delivered_commit'][:12] if dl['delivered_commit'] != 'unavailable' else 'unavailable'}",
        f"Independent evaluation: {dl['independent_evaluation_status']}",
        "",
        "TELEMETRY",
        f"Events: {tm['total_events']}",
        f"Ingestion failures: {tm['ingestion_failures']}",
        "Evidence completeness: "
        + ", ".join(f"{k}={v['status']}" for k, v in tm["categories"].items()),
        "",
        f"VALIDATION VERDICT: {vd['verdict']}",
        "Observations: " + ("; ".join(vd["observations"]) if vd["observations"] else "none"),
        "Outstanding issues: " + ("; ".join(vd["outstanding_issues"]) if vd["outstanding_issues"] else "none"),
        "Note: Infrastructure validation only; separate from SDLC Bench scoring & not for fair performance ranking.",
        "========================================",
    ]
    return "\n".join(lines)


def render_markdown_report(report: dict[str, Any]) -> str:
    ident = report["identification"]
    ex = report["execution"]
    gov = report["governance"]
    hr = report["handoffs_and_recovery"]
    us = report["usage"]
    dl = report["delivery"]
    tm = report["telemetry"]
    vd = report["verdict"]

    md: list[str] = [
        f"# Live Validation Evidence Review — Harness {ident['harness_id']}",
        "",
        f"> **Infrastructure Validation Verdict**: **{vd['verdict']}**  ",
        f"> {vd['criteria_note']}",
        "",
        "## A. Experiment Identification",
        f"- **Harness**: `{ident['harness_id']}` (`{ident['execution_model']}`, policy `{ident['policy_mode']}`)",
        f"- **SDLC Bench Run ID**: `{ident['bench_run_id']}` (SDLC Bench `{ident['sdlc_bench_version']}`)",
        f"- **Controller Run ID**: `{ident['controller_run_id']}`",
        f"- **Scenario**: `{ident['scenario']}` | **Status**: `{ident['experiment_status']}`",
        f"- **Started / Finished**: `{ident['started_at']}` → `{ident['finished_at']}`",
        f"- **Controller Versions (inferred during run)**: {', '.join(ident['controller_versions']['inferred_during_run'])}",
        f"- **Installed Controller**: `{ident['controller_versions']['installed_controller_version']}` (`{ident['controller_versions']['installed_controller_commit']}`) — *{ident['controller_versions']['note']}*",
        f"- **Recovery / Upgrade Involved**: recovery=`{ident['involved_recovery']}`, upgrade=`{ident['controller_versions']['controller_upgrade_detected']}`",
        f"- **Repository / Delivered Commit**: `{ident['repository']}` @ `{dl['delivered_commit']}`",
        "",
        "## B. Execution and Efficiency",
        f"- **Total Elapsed Time (measured)**: `{_fmt_duration(ex['elapsed_seconds'])}`",
        f"- **Active Human Effort (measured)**: `{_fmt_duration(ex['active_human_effort_seconds'])}`",
        f"- **Human Effort by Activity**: `{json.dumps(ex['human_effort_by_category_s'])}`",
        f"- **Agent API Execution Time**: `{_fmt_duration(ex['agent_api_duration_seconds'])}`",
        f"- **Approval Waiting Time**: `{_fmt_duration(gov['approval_waiting_seconds'])}`",
        f"- **Human Interventions**: `{ex['human_intervention_count']}` | **Copilot Sessions**: `{tm['copilot_session_count'] if tm['copilot_session_count'] is not None else 'unavailable'}`",
        f"- **Agent Invocations**: `{hr['total_stage_execution_attempts']}` | **Autonomous Stage Progressions**: `{gov['auto_progressed_stages']}`",
        f"- **Tool Calls / Failures / Unmatched**: `{tm['tool_calls']}` / `{tm['tool_failures']}` / `{tm['unmatched_tool_events']}`",
        "",
        "## C. Approval and Governance Evidence",
        "| Stage | Agent | Required | Trigger | Risk Source | Decision | Review Time | Corrective | Auto-Progressed | Verifiable |",
        "| :--- | :--- | :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
    ]
    for s in gov["stages"]:
        md.append(
            f"| `{s['stage']}` | `{s['agent_role']}` | {s['approval_required']} | "
            f"`{s['approval_trigger']}` | `{s['risk_detection_source']}` | `{s['approval_decision']}` | "
            f"{_fmt_duration(s['approval_review_duration_s'])} | {s['corrective_action_required']} | "
            f"{s['auto_progressed']} | `{s['approval_compliance_verifiable']}` |"
        )

    if gov["flow_d_investigation"]:
        md.extend(["", "### Flow D Risk-Based Approval Investigation"])
        for f in gov["flow_d_investigation"]:
            md.append(
                f"- **Stage `{f['stage']}`**: classification=`{f['classification']}`, "
                f"source=`{f['risk_detection_source']}`, matched=`{f['matched_triggers']}`, "
                f"deterministic=`{f['deterministic_triggers']}`, agent=`{f['agent_triggers']}`, "
                f"unknown=`{f['unknown_risk_reports']}`, bench_trigger=`{f['bench_trigger']}`"
            )

    md.extend(
        [
            "",
            "## D. Handoff Reliability and Recovery",
            f"- **Total Stage Execution Attempts**: `{hr['total_stage_execution_attempts']}`",
            f"- **Successful / Malformed Handoffs**: `{hr['successful_handoffs']}` / `{hr['malformed_handoffs']}`",
            f"- **Automatic Corrective Retries / Manual Retries / Human Recoveries**: `{hr['automatic_corrective_retries']}` / `{hr['manual_retries']}` / `{hr['human_recovery_interventions']}`",
            f"- **Blocked Stages**: `{hr['blocked_stages']}` | **Retry Exhaustions**: `{hr['retry_exhaustion_events']}`",
            f"- **Previously Approved Stages Repeated**: `{hr['previously_approved_stages_repeated']}`",
            f"- **Failed-Attempt Evidence Preserved**: `{hr['failed_attempt_evidence_preserved']}`",
            "",
            "## E. Copilot Usage and Cost",
            f"- **Tokens (input / output / total)**: `{us['input_tokens']}` / `{us['output_tokens']}` / `{us['total_tokens']}`",
            f"- **Premium Requests**: `{us['premium_requests']}` | **Models**: `{us['models']}`",
            f"- **Files (valid / expected / missing / invalid / duplicates / unimported)**: `{us['valid_usage_files']}` / `{us['expected_usage_files']}` / `{us['missing_usage_files']}` / `{us['invalid_usage_files']}` / `{us['duplicate_usage_records']}` / `{us['controller_only_unimported']}`",
            f"- **Completeness**: `{us['completeness']}` | **Monetary Cost (USD)**: `{us['monetary_cost_usd'] if us['monetary_cost_usd'] is not None else 'unavailable'}`",
            "",
            "## F. Engineering and Delivery Evidence",
            f"- **Calculator / Tests Present**: `{dl['calculator_path']}` / `{dl['tests_path']}`",
            f"- **Recorded Checks (agent-reported, NOT independent evaluation)**: `{len(dl['recorded_test_results_agent_reported'])}`",
            f"- **Delivered Commit**: `{dl['delivered_commit']}` | **Current Working Tree**: `{dl['current_working_tree_status']}` ({dl['working_tree_note']})",
            f"- **Independent Evaluation**: `{dl['independent_evaluation_status']}`",
            f"- **SDLC Bench Metrics / Scoring Coverage**: `{dl['metric_availability']}` / `{dl['scoring_coverage']}` (governance_eligible=`{dl['benchmark_governance_eligible']}`)",
            "",
            "## G. Telemetry Quality",
            f"- **Events**: `{tm['total_events']}` | **Ingestion Failures**: `{tm['ingestion_failures']}` | **Open Timers**: `{len(tm['open_human_timers'])}` | **Pending Approvals**: `{len(tm['pending_approvals'])}`",
        ]
    )
    for k, v in tm["categories"].items():
        md.append(f"- **`{k}`**: `{v['status']}` — {v['explanation']}")

    md.extend(
        [
            "",
            "## Operational Validation Verdict",
            f"- **Verdict**: **{vd['verdict']}**",
            f"- **Dimensions**: `{json.dumps(vd['dimensions'])}`",
            f"- **Observations**: {vd['observations'] or ['none']}",
            f"- **Outstanding Issues**: {vd['outstanding_issues'] or ['none']}",
        ]
    )
    return "\n".join(md) + "\n"


def generate_review(
    *,
    cwd: Path,
    run_id: str | None = None,
    db_path: str | None = None,
    output_dir: str | None = None,
    persist_root: Path | None = None,
    ctrl_dir: Path | None = None,
    bench_dir: Path | None = None,
) -> tuple[dict[str, Any], Path, Path]:
    ws_info = detect_workspace(cwd)
    ws_path = Path(ws_info["workspace_dir"]).resolve()
    harness_id = ws_info["harness_id"]

    p_root = (persist_root or Path(os.environ.get("PERSIST_ROOT", str(Path.home() / ".local" / "state" / "sdlc-harness-lab")))).resolve()
    c_dir = (ctrl_dir or Path(os.environ.get("CTRL_DIR", str(Path.home() / "sdlc-harness-lab")))).resolve()
    b_dir = (bench_dir or Path(os.environ.get("BENCH_DIR", "/workspaces/sdlc-bench"))).resolve()

    session_env = _read_session_env(p_root / "validate-sessions" / f"{ws_info['repo_name']}.env")
    resolved_db = resolve_bench_db(db_path, session_env)
    bench_version = detect_bench_version(b_dir)

    bench_run: dict[str, Any] | None = None
    selection_notes: list[str] = []
    bench_evidence: dict[str, Any] = {
        "events": [],
        "human_activities": [],
        "approvals": [],
        "github_evidence": [],
        "usage_records": [],
        "ingestion_failures": [],
        "evaluations": [],
        "metric_results": [],
        "score_snapshots": [],
        "governance_gates": [],
    }

    if resolved_db is not None:
        conn = _open_db_ro(resolved_db)
        try:
            bench_run, selection_notes = select_bench_run(conn, harness_id, run_id, session_env)
            if bench_run is not None:
                bench_evidence = read_bench_evidence(conn, bench_run["run_id"])
        finally:
            conn.close()
    else:
        selection_notes.append("SDLC Bench SQLite database not found.")

    ctrl_state_path, ctrl_state, ctrl_assoc_status, ctrl_assoc_note = locate_controller_state(
        p_root, ws_info["workspace_dir"], harness_id, session_env, bench_run
    )
    if ctrl_assoc_status != "matched" and ctrl_assoc_note:
        selection_notes.append(ctrl_assoc_note)
    ctrl_versions = infer_controller_versions(ctrl_state, c_dir)

    # Execution & human effort
    elapsed_s = _diff_seconds((bench_run or {}).get("started_at"), (bench_run or {}).get("finished_at"))
    by_cat_ms: dict[str, int] = {}
    total_human_ms = 0
    for act in bench_evidence["human_activities"]:
        dur = act.get("duration_ms")
        if dur is not None:
            total_human_ms += int(dur)
            cat = str(act.get("category") or "other")
            by_cat_ms[cat] = by_cat_ms.get(cat, 0) + int(dur)

    usage = analyze_usage(ctrl_state, ctrl_state_path, bench_evidence["usage_records"])
    gov = analyze_governance(harness_id, ctrl_state, bench_evidence["approvals"])
    handoffs = analyze_handoffs_and_recovery(ctrl_state, bench_evidence["human_activities"])
    telemetry = analyze_telemetry(
        bench_evidence, ctrl_state, usage, gov, ctrl_assoc_status, ctrl_assoc_note
    )
    delivery = analyze_delivery(ws_info, bench_run, bench_evidence, ctrl_state)
    verdict = compute_verdict(
        harness_id,
        bench_run,
        ctrl_state,
        gov,
        handoffs,
        usage,
        delivery,
        telemetry,
        ctrl_versions,
        ctrl_assoc_status,
        ctrl_assoc_note,
    )

    involved_recovery = bool(
        handoffs.get("malformed_handoffs")
        or handoffs.get("blocked_stages")
        or handoffs.get("manual_retries")
        or handoffs.get("human_recovery_interventions")
        or ctrl_versions.get("controller_upgrade_detected")
    )

    report: dict[str, Any] = {
        "schema_version": "1.0",
        "identification": {
            "harness_id": harness_id,
            "execution_model": ws_info["harness_mode"],
            "policy_mode": ws_info["policy_mode"],
            "bench_run_id": (bench_run or {}).get("run_id") or "unavailable",
            "controller_run_id": (ctrl_state or {}).get("run_id") or "unavailable",
            "scenario": (bench_run or {}).get("scenario") or "unavailable",
            "experiment_status": (bench_run or {}).get("status") or "unavailable",
            "started_at": (bench_run or {}).get("started_at") or "unavailable",
            "finished_at": (bench_run or {}).get("finished_at") or "unavailable",
            "sdlc_bench_version": bench_version,
            "controller_versions": ctrl_versions,
            "repository": ws_info["repo_name"],
            "involved_recovery": involved_recovery,
            "selection_notes": selection_notes,
        },
        "execution": {
            "elapsed_seconds": elapsed_s,
            "active_human_effort_seconds": (total_human_ms / 1000.0) if bench_evidence["human_activities"] else None,
            "human_effort_by_category_s": {k: round(v / 1000.0, 2) for k, v in sorted(by_cat_ms.items())},
            "agent_api_duration_seconds": (usage["api_duration_ms"] / 1000.0) if usage["api_duration_ms"] is not None else None,
            "human_intervention_count": len(bench_evidence["human_activities"]),
        },
        "governance": gov,
        "handoffs_and_recovery": handoffs,
        "usage": usage,
        "delivery": delivery,
        "telemetry": telemetry,
        "verdict": verdict,
    }

    # Write redacted Markdown & JSON reports strictly outside application workspace
    rid_slug = (bench_run or {}).get("run_id") or "unknown-run"
    out_dir = (
        Path(output_dir).expanduser().resolve()
        if output_dir
        else (p_root / "validation-reviews" / f"harness-{harness_id.lower()}-{rid_slug}").resolve()
    )
    if out_dir == ws_path or out_dir.is_relative_to(ws_path):
        raise ValueError(f"Output directory '{out_dir}' must reside outside workspace '{ws_path}'")
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(out_dir, 0o700)
    except OSError:
        pass

    json_path = out_dir / "validation-review.json"
    md_path = out_dir / "validation-review.md"
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown_report(report), encoding="utf-8")
    return report, md_path, json_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="review-validation.sh")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--db", default=None)
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args(argv)

    report, md_path, json_path = generate_review(
        cwd=Path.cwd(),
        run_id=args.run_id,
        db_path=args.db,
        output_dir=args.output_dir,
    )
    print(render_terminal_summary(report))
    print(f"Markdown report: {md_path}")
    print(f"JSON report    : {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
# --- END EMBEDDED PYTHON ---
PYEOF
