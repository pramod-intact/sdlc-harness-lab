"""Lightweight wall-clock calibration timer for WP-07 Codespace rehearsal.

Explicitly tags every measurement with ``measurement_class`` so local/simulated
timings, Codespace calibration timings, and formal experiment timings are never conflated.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SESSION_CAP_SECONDS = 3600.0
PROVISIONAL_BUDGETS = {"WF-S01": 2100.0, "WF-S02": 600.0, "WF-S03": 420.0, "TRANSITIONS_CONTINGENCY": 480.0}
VALID_CLASSES = ("SIMULATED_LOCAL", "LOCAL_BUILD", "CALIBRATION_CODESPACE", "FORMAL_EXPERIMENT")
VALID_PHASES = (
    "dependency_restore",
    "copilot_startup",
    "approval_wait",
    "scenario_execution",
    "transition",
    "evidence_preservation",
    "cleanup",
)


def _load(path: Path) -> dict[str, Any]:
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"schema_version": "1.0", "events": []}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Record structured calibration phase timings.")
    p.add_argument("--log-file", required=True, type=Path)
    sub = p.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--flow", required=True, choices=("A", "B", "C", "D"))
    p_init.add_argument("--measurement-class", required=True, choices=VALID_CLASSES)
    p_init.add_argument("--operator", required=True)

    p_rec = sub.add_parser("record")
    p_rec.add_argument("--scenario", required=True)
    p_rec.add_argument("--phase", required=True, choices=VALID_PHASES)
    p_rec.add_argument("--seconds", required=True, type=float)
    p_rec.add_argument("--note", default="")

    sub.add_parser("summary")

    args = p.parse_args(argv)
    if args.cmd == "init":
        data = {
            "schema_version": "1.0",
            "flow": args.flow,
            "measurement_class": args.measurement_class,
            "operator": args.operator,
            "started_at_utc": datetime.now(UTC).isoformat(),
            "session_cap_seconds": SESSION_CAP_SECONDS,
            "provisional_budgets_seconds": PROVISIONAL_BUDGETS,
            "events": [],
        }
        args.log_file.parent.mkdir(parents=True, exist_ok=True)
        args.log_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"Initialized calibration timer: {args.log_file}")
        return 0

    data = _load(args.log_file)
    if args.cmd == "record":
        data["events"].append({
            "recorded_at_utc": datetime.now(UTC).isoformat(),
            "scenario": args.scenario,
            "phase": args.phase,
            "seconds": round(args.seconds, 3),
            "note": args.note,
        })
        args.log_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"Recorded {args.scenario}/{args.phase}: {args.seconds:.3f}s")
        return 0

    by_phase: dict[str, float] = {}
    by_scenario: dict[str, float] = {}
    total = 0.0
    for ev in data.get("events", []):
        sec = float(ev["seconds"])
        total += sec
        by_phase[ev["phase"]] = round(by_phase.get(ev["phase"], 0.0) + sec, 3)
        by_scenario[ev["scenario"]] = round(by_scenario.get(ev["scenario"], 0.0) + sec, 3)

    out = {
        "flow": data.get("flow"),
        "measurement_class": data.get("measurement_class"),
        "total_live_seconds": round(total, 3),
        "within_60m_cap": total <= SESSION_CAP_SECONDS,
        "remaining_seconds": round(SESSION_CAP_SECONDS - total, 3),
        "by_phase_seconds": by_phase,
        "by_scenario_seconds": by_scenario,
    }
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
