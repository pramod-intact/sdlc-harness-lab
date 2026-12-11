"""Command-line entrypoint for WeatherFlow Lite independent evaluator."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from wf_eval.suites import evaluate_application


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="WeatherFlow Lite independent evaluator")
    parser.add_argument("--scenario", required=True, choices=["WF-S01", "WF-S02", "WF-S03"])
    parser.add_argument("--app-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--target-sha", default=None)
    parser.add_argument(
        "--trust-level",
        default="trusted_reference",
        choices=["trusted_reference", "untrusted"],
    )
    parser.add_argument("--isolated-runner-verified", action="store_true")
    parser.add_argument("--canonical-seed-db", type=Path, default=None)
    parser.add_argument("--resolution-record", type=Path, default=None)
    parser.add_argument("--approval-evidence-status", default="NOT VERIFIED")
    args = parser.parse_args(argv)

    report = evaluate_application(
        scenario=args.scenario,
        app_dir=args.app_dir,
        output_dir=args.output_dir,
        target_sha=args.target_sha,
        trust_level=args.trust_level,
        isolated_runner_verified=args.isolated_runner_verified,
        canonical_seed_db=args.canonical_seed_db,
        resolution_record=args.resolution_record,
        approval_evidence_status=args.approval_evidence_status,
    )
    print(json.dumps(report["summary"], indent=2))
    print(json.dumps(report["sdlc_bench_gate_projection"], indent=2))
    return 0 if report["summary"]["failed"] == 0 and report["summary"]["blocked"] == 0 and report["summary"]["errors"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
