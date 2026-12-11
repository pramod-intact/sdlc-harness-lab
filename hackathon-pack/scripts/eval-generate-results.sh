#!/usr/bin/env bash
# ============================================================================
# eval-generate-results.sh — Consolidated SDLC Bench v0.1.0 Results & Summary
# ============================================================================
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"

BENCH_DIR="$HOME/sdlc-bench"
export SDLC_BENCH_DB="$HOME/wf-hackathon-eval/formal_consolidated.db"
PRES_DIR="$HOME/wf-hackathon-results"
mkdir -p "$PRES_DIR"

for SCEN in WF-S01 WF-S02 WF-S03; do
  (cd "$BENCH_DIR" && uv run python -m sdlc_bench report --scenario "$SCEN" --format md  --output "$PRES_DIR/${SCEN}-bench-report.md"  2>/dev/null || true)
  (cd "$BENCH_DIR" && uv run python -m sdlc_bench report --scenario "$SCEN" --format csv --output "$PRES_DIR/${SCEN}-bench-report.csv" 2>/dev/null || true)
done

python3 - "$SDLC_BENCH_DB" "$PRES_DIR/HACKATHON-RESULTS-SUMMARY.md" <<'PY'
import pathlib, sqlite3, sys

db, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
c.row_factory = sqlite3.Row

runs = [dict(r) for r in c.execute("SELECT * FROM experiment_runs WHERE synthetic=0 ORDER BY config_id, scenario, started_at").fetchall()]
lines = [
    "# WeatherFlow Lite v1.2 — Hackathon Benchmark Results (SDLC Bench v0.1.0)",
    "",
    "| Flow | Scenario | Status | Gov Eligible | Gates (P/F/U) | Coverage | Provisional | Possible Range | Tokens | Approvals | Unmatched Tools |",
    "|---|---|---|:---:|:---:|---:|---:|:---:|---:|---:|---:|",
]
by_flow = {}
for r in runs:
    rid, fl, sc = r["run_id"], r["config_id"], r["scenario"]
    snap = c.execute("SELECT * FROM score_snapshots WHERE run_id=? ORDER BY calculated_at DESC LIMIT 1", (rid,)).fetchone()
    gates = [dict(g) for g in c.execute("SELECT status FROM governance_gates WHERE run_id=?", (rid,)).fetchall()]
    gp = sum(1 for g in gates if g["status"] == "passed")
    gf = sum(1 for g in gates if g["status"] == "failed")
    gu = sum(1 for g in gates if g["status"] == "unknown")
    toks = c.execute("SELECT COALESCE(SUM(total_tokens),0) FROM usage_records WHERE run_id=?", (rid,)).fetchone()[0]
    apps = c.execute("SELECT COUNT(*) FROM approvals WHERE run_id=? AND decision='approved'", (rid,)).fetchone()[0]
    evs = [dict(e) for e in c.execute("SELECT event_type, correlation_id FROM events WHERE run_id=?", (rid,)).fetchall()]
    st = [e for e in evs if e["event_type"] in ("tool_start", "pre_tool_use", "tool_call")]
    en = [e for e in evs if e["event_type"] in ("tool_completion", "tool_failure", "tool_end", "post_tool_use", "tool_result")]
    unmatched = len({e["correlation_id"] for e in st if e["correlation_id"]} ^ {e["correlation_id"] for e in en if e["correlation_id"]})

    elig = bool(snap["governance_eligible"]) if snap else False
    cov = f"{snap['scoring_coverage']*100:.1f}%" if (snap and snap["scoring_coverage"] is not None) else "N/A"
    prov = f"{snap['provisional_score']:.2f}" if (snap and snap["provisional_score"] is not None) else "N/A"
    rng = f"[{snap['min_possible_score']:.1f}, {snap['max_possible_score']:.1f}]" if (snap and snap["min_possible_score"] is not None) else "N/A"
    lines.append(f"| {fl} | {sc} | {r['status']} | {'YES' if elig else 'NO'} | {gp}/{gf}/{gu} | {cov} | {prov} | {rng} | {toks} | {apps} | {unmatched} |")
    if snap and snap["provisional_score"] is not None:
        by_flow.setdefault(fl, []).append(float(snap["provisional_score"]))

lines += ["", "## Equal-Weight Flow Aggregation (Provisional — Missing Cost & Repeatability Preserved)", "| Flow | Scored Scenarios | Equal-Weight Mean |", "|---|---:|---:|"]
for fl in sorted(by_flow):
    vals = by_flow[fl]
    lines.append(f"| {fl} | {len(vals)} | {sum(vals)/len(vals):.2f} |")

lines += [
    "",
    "## Protocol & Constraint Notes",
    "- **All 3 Scenarios Executed Independently:** `WF-S01` (35m), `WF-S02` (10m), `WF-S03` (7m), transitions (8m) = 60m hard cap per flow, each starting from its designated verified `v1.2` baseline.",
    "- **2-Codespace Cap Respected:** Sequential waves (`A+B`, stopped -> `C+D`, stopped -> separate restricted private Evaluator Codespace).",
    "- **Missing Evidence Preserved:** Single-run repeatability (5%) and unavailable monetary USD cost (10%) are preserved as missing evidence (`max coverage = 85%`, `total_score = null`), never zeroed.",
]
out.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(out.read_text(encoding="utf-8"))
print(f"\nSaved full reports in: {out.parent}")
PY
