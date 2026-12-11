"""CLI for WeatherFlow Lite organiser-side transition prototype."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from wf_transition.orchestrator import (
    SCENARIO_BUDGETS_SECONDS,
    TransitionError,
    preflight,
    run_scenario_with_deadline,
    transition_to_next_scenario,
    verify_workspace_isolation,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="wf-transition",
        description="Thin organiser-side scenario transition CLI wrapping harness-ctl v0.1.2.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pf = sub.add_parser("preflight", help="Verify snapshot checksums, protected harness files, and tools.")
    p_pf.add_argument("--workspace", required=True, type=Path)
    p_pf.add_argument("--snapshots-dir", required=True, type=Path)
    p_pf.add_argument("--scenario", required=True, choices=sorted(SCENARIO_BUDGETS_SECONDS))
    p_pf.add_argument("--harness-ctl", required=True, type=Path)

    p_tr = sub.add_parser("transition", help="Reset workspace/DB/Git, activate next verified snapshot, and init harness-ctl.")
    p_tr.add_argument("--workspace", required=True, type=Path)
    p_tr.add_argument("--snapshots-dir", required=True, type=Path)
    p_tr.add_argument("--next-scenario", required=True, choices=sorted(SCENARIO_BUDGETS_SECONDS))
    p_tr.add_argument("--harness", required=True, choices=("A", "B", "C", "D"))
    p_tr.add_argument("--harness-ctl", required=True, type=Path)
    p_tr.add_argument("--harness-repo-root", required=True, type=Path)
    p_tr.add_argument("--state", required=True, type=Path)
    p_tr.add_argument("--run-id", required=True)
    p_tr.add_argument("--dry-run", action="store_true")
    p_tr.add_argument("--session-deadline-epoch", type=float, default=None)

    p_run = sub.add_parser("run-deadline", help="Execute command under strict scenario wall-clock deadline with evidence capture.")
    p_run.add_argument("--workspace", required=True, type=Path)
    p_run.add_argument("--state", required=True, type=Path)
    p_run.add_argument("--evidence-dir", required=True, type=Path)
    p_run.add_argument("--scenario", required=True, choices=sorted(SCENARIO_BUDGETS_SECONDS))
    p_run.add_argument("--run-id", required=True)
    p_run.add_argument("--deadline-seconds", required=True, type=float)
    p_run.add_argument("--session-deadline-epoch", type=float, default=None)
    p_run.add_argument("--docker-container-name", default=None)
    p_run.add_argument("--usage-output-file", type=Path, default=None)
    p_run.add_argument("command", nargs=argparse.REMAINDER)

    p_iso = sub.add_parser("verify-isolation", help="Verify active workspace has zero leaked files, remotes, or prior Git history.")
    p_iso.add_argument("--workspace", required=True, type=Path)
    p_iso.add_argument("--scenario", required=True, choices=sorted(SCENARIO_BUDGETS_SECONDS))

    args = parser.parse_args(argv)
    try:
        if args.cmd == "preflight":
            out = preflight(
                workspace_dir=args.workspace,
                snapshots_dir=args.snapshots_dir,
                scenario=args.scenario,
                harness_ctl_exe=args.harness_ctl,
            )
        elif args.cmd == "transition":
            out = transition_to_next_scenario(
                workspace_dir=args.workspace,
                snapshots_dir=args.snapshots_dir,
                next_scenario=args.next_scenario,
                harness_id=args.harness,
                harness_ctl_exe=args.harness_ctl,
                harness_repo_root=args.harness_repo_root,
                new_state_path=args.state,
                new_run_id=args.run_id,
                dry_run=args.dry_run,
                session_deadline_epoch=args.session_deadline_epoch,
            )
        elif args.cmd == "run-deadline":
            cmd = [c for c in args.command if c != "--"]
            if not cmd:
                raise TransitionError("No command supplied after --")
            out = run_scenario_with_deadline(
                workspace_dir=args.workspace,
                controller_state_path=args.state,
                evidence_dir=args.evidence_dir,
                scenario=args.scenario,
                run_id=args.run_id,
                command=cmd,
                deadline_seconds=args.deadline_seconds,
                usage_output_file=args.usage_output_file,
                session_deadline_epoch=args.session_deadline_epoch,
                docker_container_name=args.docker_container_name,
            )
        elif args.cmd == "verify-isolation":
            out = verify_workspace_isolation(args.workspace, args.scenario)
        else:
            raise TransitionError(f"Unsupported command {args.cmd}")

        print(json.dumps(out, indent=2))
        return 0
    except TransitionError as exc:
        print(json.dumps({"status": "FAIL_CLOSED", "error": str(exc)}, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
