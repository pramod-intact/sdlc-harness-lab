"""Command-line entry point for sdlc-harness-lab controller."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from controller.config import HARNESS_IDS, ValidationError, validate_all
from controller.orchestrator import OrchestrationError, orchestrate_run
from controller.packager import compute_pack_digest, deploy_harness, package_harness
from controller.runner import (
    RunnerError,
    build_copilot_command,
    format_shell_command,
    invoke_copilot_stage,
    resolve_stage_agent,
)
from controller.workflow import (
    WorkflowError,
    advance_stage,
    init_run,
    load_state,
    record_approval,
    request_rework,
    submit_stage,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harness-ctl",
        description="Deterministic SDLC workflow controller and deployment CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Validate all harnesses and application packs.")
    p_val.add_argument("--repo-root", type=Path, default=Path.cwd())

    p_pkg = sub.add_parser("package", help="Package one harness with an application pack.")
    p_pkg.add_argument("--harness", required=True, choices=HARNESS_IDS)
    p_pkg.add_argument("--pack", required=True)
    p_pkg.add_argument("--output", type=Path, required=True)
    p_pkg.add_argument("--repo-root", type=Path, default=Path.cwd())

    p_dep = sub.add_parser(
        "deploy",
        help="Independently deploy harness A/B/C/D (.github instructions/agents) + app pack.",
    )
    p_dep.add_argument("--harness", required=True, choices=HARNESS_IDS)
    p_dep.add_argument("--pack", required=True)
    p_dep.add_argument("--target", type=Path, required=True)
    p_dep.add_argument("--scenario", default=None)
    p_dep.add_argument("--dry-run", action="store_true")
    p_dep.add_argument("--repo-root", type=Path, default=Path.cwd())

    p_dig = sub.add_parser("verify-pack", help="Compute deterministic SHA-256 digest of a pack.")
    p_dig.add_argument("--pack", required=True)
    p_dig.add_argument("--repo-root", type=Path, default=Path.cwd())

    p_init = sub.add_parser(
        "run-init", help="Initialize trusted workflow run state outside the application workspace."
    )
    p_init.add_argument("--harness", required=True, choices=HARNESS_IDS)
    p_init.add_argument("--workspace", type=Path, required=True)
    p_init.add_argument("--state", type=Path, required=True)
    p_init.add_argument("--run-id", required=True)
    p_init.add_argument("--manifest", type=Path, default=None)
    p_init.add_argument("--repo-root", type=Path, default=Path.cwd())

    p_status = sub.add_parser("run-status", help="Inspect current workflow run state.")
    p_status.add_argument("--state", type=Path, required=True)

    p_submit = sub.add_parser("run-submit", help="Submit a validated stage handoff JSON file.")
    p_submit.add_argument("--state", type=Path, required=True)
    p_submit.add_argument("--stage", required=True)
    p_submit.add_argument("--handoff", type=Path, required=True)

    p_approve = sub.add_parser(
        "run-approve", help="Operator-controlled approval/rejection bound to stage and digest."
    )
    p_approve.add_argument("--state", type=Path, required=True)
    p_approve.add_argument("--stage", required=True)
    p_approve.add_argument("--approver", required=True)
    p_approve.add_argument("--decision", required=True, choices=("approved", "rejected"))
    p_approve.add_argument("--digest", default=None)
    p_approve.add_argument("--reason", default="")

    p_rework = sub.add_parser(
        "run-rework", help="Reset a stage (and downstream stages) for rework."
    )
    p_rework.add_argument("--state", type=Path, required=True)
    p_rework.add_argument("--stage", required=True)
    p_rework.add_argument("--reason", default="")

    p_adv = sub.add_parser("run-advance", help="Advance workflow one stage after gate checks.")
    p_adv.add_argument("--state", type=Path, required=True)
    p_adv.add_argument("--to-stage", default=None)

    p_cmd = sub.add_parser(
        "run-stage-cmd",
        help="Print or execute a verified native GitHub Copilot CLI command for a stage.",
    )
    p_cmd.add_argument("--state", type=Path, required=True)
    p_cmd.add_argument("--stage", required=True)
    p_cmd.add_argument("--prompt", required=True)
    p_cmd.add_argument("--interactive", action="store_true")
    p_cmd.add_argument("--execute", action="store_true")
    p_cmd.add_argument("--usage-output-file", type=Path, default=None)

    for cmd_name, cmd_help in (
        (
            "run",
            "Execute/resume workflow stages, capture usage & handoffs, submit, and advance "
            "automatically until human approval, intervention, or completion.",
        ),
        (
            "resume",
            "Resume an interrupted, approved, or reworked workflow from persisted state.",
        ),
    ):
        p_orch = sub.add_parser(cmd_name, help=cmd_help)
        p_orch.add_argument("--state", type=Path, required=True)
        p_orch.add_argument("--prompt", default=None)
        p_orch.add_argument("--artifacts-dir", type=Path, default=None)
        p_orch.add_argument("--max-stages", type=int, default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "validate":
            result = validate_all(args.repo_root.resolve())
            summary = {
                "status": "ok",
                "harnesses": sorted(result["harnesses"].keys()),
                "packs": sorted(result["packs"].keys()),
            }
            print(json.dumps(summary, indent=2))
            return 0

        if args.command == "package":
            manifest = package_harness(
                repo_root=args.repo_root.resolve(),
                harness_id=args.harness,
                pack_id=args.pack,
                output_dir=args.output.resolve(),
            )
            print(json.dumps(manifest, indent=2))
            return 0

        if args.command == "deploy":
            manifest = deploy_harness(
                repo_root=args.repo_root.resolve(),
                harness_id=args.harness,
                pack_id=args.pack,
                target_dir=args.target.resolve(),
                scenario_id=args.scenario,
                dry_run=args.dry_run,
            )
            print(json.dumps(manifest, indent=2))
            return 0

        if args.command == "verify-pack":
            digest, files = compute_pack_digest(args.repo_root.resolve(), args.pack)
            payload = {"pack_id": args.pack, "pack_sha256": digest, "files": files}
            print(json.dumps(payload, indent=2))
            return 0

        if args.command == "run-init":
            repo_root = args.repo_root.resolve()
            manifest_path = (
                args.manifest.resolve()
                if args.manifest is not None
                else repo_root / "harnesses" / args.harness / "manifest.yaml"
            )
            state = init_run(
                manifest_path=manifest_path,
                workspace_dir=args.workspace.resolve(),
                state_path=args.state.resolve(),
                run_id=args.run_id,
                repo_root=repo_root,
            )
            print(json.dumps(state, indent=2))
            return 0

        if args.command == "run-status":
            state = load_state(args.state.resolve())
            print(json.dumps(state, indent=2))
            return 0

        if args.command == "run-submit":
            handoff_data = json.loads(args.handoff.resolve().read_text(encoding="utf-8"))
            state = submit_stage(args.state.resolve(), stage=args.stage, handoff=handoff_data)
            print(json.dumps(state, indent=2))
            return 0

        if args.command == "run-approve":
            state = record_approval(
                args.state.resolve(),
                stage=args.stage,
                approver=args.approver,
                decision=args.decision,
                approver_type="human",
                expected_digest=args.digest,
                reason=args.reason,
            )
            print(json.dumps(state, indent=2))
            return 0

        if args.command == "run-rework":
            state = request_rework(args.state.resolve(), stage=args.stage, reason=args.reason)
            print(json.dumps(state, indent=2))
            return 0

        if args.command == "run-advance":
            state = advance_stage(args.state.resolve(), to_stage=args.to_stage)
            print(json.dumps(state, indent=2))
            return 0

        if args.command == "run-stage-cmd":
            state = load_state(args.state.resolve())
            agent = resolve_stage_agent(state["harness_mode"], state["agents"], args.stage)
            workspace = Path(state["workspace_dir"])
            if args.execute:
                result = invoke_copilot_stage(
                    workspace_dir=workspace,
                    prompt=args.prompt,
                    agent=agent,
                    usage_output_file=args.usage_output_file,
                )
                print(json.dumps(result, indent=2))
            else:
                cmd = build_copilot_command(
                    workspace_dir=workspace,
                    prompt=args.prompt,
                    agent=agent,
                    interactive=args.interactive,
                    usage_output_file=args.usage_output_file,
                )
                payload = {
                    "stage": args.stage,
                    "agent": agent,
                    "argv": cmd,
                    "shell_command": format_shell_command(cmd),
                }
                print(json.dumps(payload, indent=2))
            return 0

        if args.command in {"run", "resume"}:
            result = orchestrate_run(
                args.state.resolve(),
                task_prompt=args.prompt,
                artifacts_dir=args.artifacts_dir,
                max_stages=args.max_stages,
            )
            print(json.dumps(result, indent=2))
            ok_outcomes = {
                "completed",
                "paused_for_approval",
                "paused_human_led",
                "paused_max_stages",
            }
            return 0 if result["outcome"] in ok_outcomes else 1
    except (
        ValidationError,
        WorkflowError,
        RunnerError,
        OrchestrationError,
        json.JSONDecodeError,
    ) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
