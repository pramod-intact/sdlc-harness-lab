"""Verified native GitHub Copilot CLI command builder and stage runner.

Never simulates successful agent execution. If the ``copilot`` binary is unavailable
or exits non-zero, execution fails explicitly and operators may use the generated
stage commands directly in Linux Codespaces.
"""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

STAGE_TO_SPECIALIST_AGENT: dict[str, str] = {
    "requirements": "analyst",
    "architecture": "architect",
    "implementation": "developer",
    "testing": "qa-engineer",
    "security_review": "security-reviewer",
    "release": "release-coordinator",
}

# Scoped non-interactive tool execution policy for autonomous/specialist runs (B/C/D).
# Strictly separate from SDLC stage approval policies (policies/approval-*.yaml).
# Operational control only, NOT a security sandbox (same-UID shell commands remain
# bounded by OS/container isolation). Deny rules always take precedence over allow rules.
DEFAULT_NONINTERACTIVE_ALLOW_TOOLS: tuple[str, ...] = (
    "read",
    "write",
    "shell",
)
DEFAULT_NONINTERACTIVE_DENY_TOOLS: tuple[str, ...] = (
    "shell(git push)",
    "shell(git reset)",
    "shell(git clean)",
    "shell(gh)",
    "shell(sudo)",
    "shell(rm)",
    "shell(curl)",
    "shell(wget)",
    "url",
)


class RunnerError(RuntimeError):
    """Raised when native Copilot CLI invocation cannot run or fails."""


def resolve_stage_agent(harness_mode: str, agents: list[str], stage: str) -> str | None:
    """Resolve the custom Copilot agent name for a harness mode and stage."""
    if harness_mode == "human_led":
        return None
    if harness_mode == "autonomous":
        return agents[0] if agents else None
    candidate = STAGE_TO_SPECIALIST_AGENT.get(stage)
    if candidate and candidate in agents:
        return candidate
    return None


def load_usage_evidence(usage_output_file: Path | None) -> dict[str, Any]:
    """Load Copilot CLI usage JSON; missing/unreadable evidence stays unavailable, never zero."""
    if usage_output_file is None or not usage_output_file.is_file():
        return {"status": "unavailable", "usage": None}
    try:
        raw = usage_output_file.read_text(encoding="utf-8").strip()
        if not raw:
            return {"status": "unavailable", "usage": None}
        parsed = json.loads(raw)
        if not isinstance(parsed, dict) or not parsed:
            return {"status": "unavailable", "usage": None}
        return {"status": "available", "usage": parsed}
    except (OSError, json.JSONDecodeError):
        return {"status": "unavailable", "usage": None}


def build_copilot_command(
    *,
    workspace_dir: Path,
    prompt: str,
    agent: str | None = None,
    interactive: bool = False,
    output_format: str = "json",
    trust_folder: bool = True,
    usage_output_file: Path | None = None,
    allow_tools: tuple[str, ...] | None = None,
    deny_tools: tuple[str, ...] | None = None,
) -> list[str]:
    """Construct a verified native ``copilot`` CLI invocation (Copilot CLI 1.0.x).

    Interactive mode (Harness A) preserves human-led permission prompts and emits no
    tool pre-approval flags. Non-interactive mode (Harnesses B/C/D) applies the
    explicit scoped allow/deny tool policy so directory creation, file writes,
    builds, linting, and tests work without granting unrestricted ``--allow-all``
    permissions.
    """
    cmd = ["copilot", "-C", str(workspace_dir)]
    if agent:
        cmd.extend(["--agent", agent])
    if usage_output_file is not None:
        cmd.extend(["--usage-output-file", str(usage_output_file)])
    if interactive:
        cmd.extend(["-i", prompt])
    else:
        if trust_folder:
            cmd.append("--trust-folder")
        effective_allow = (
            DEFAULT_NONINTERACTIVE_ALLOW_TOOLS if allow_tools is None else allow_tools
        )
        effective_deny = (
            DEFAULT_NONINTERACTIVE_DENY_TOOLS if deny_tools is None else deny_tools
        )
        for tool in effective_allow:
            cmd.extend(["--allow-tool", tool])
        for tool in effective_deny:
            cmd.extend(["--deny-tool", tool])
        cmd.extend(["--output-format", output_format, "-p", prompt])
    return cmd


def format_shell_command(cmd: list[str]) -> str:
    """Render a shell-escaped command line for operator-driven execution."""
    return " ".join(shlex.quote(part) for part in cmd)


def invoke_copilot_stage(
    *,
    workspace_dir: Path,
    prompt: str,
    agent: str | None = None,
    output_format: str = "json",
    usage_output_file: Path | None = None,
    timeout_seconds: int = 900,
) -> dict[str, Any]:
    """Execute a real native ``copilot`` CLI command; never simulates success."""
    binary = shutil.which("copilot")
    if binary is None:
        raise RunnerError(
            "Native 'copilot' CLI not found on PATH. Install GitHub Copilot CLI or run the "
            "operator-driven command manually inside Linux Codespaces."
        )

    cmd = build_copilot_command(
        workspace_dir=workspace_dir.resolve(),
        prompt=prompt,
        agent=agent,
        interactive=False,
        output_format=output_format,
        usage_output_file=usage_output_file.resolve() if usage_output_file is not None else None,
    )
    cmd[0] = binary
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )
    if proc.returncode != 0:
        raise RunnerError(
            f"Copilot CLI exited with code {proc.returncode}: "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    return {
        "command": cmd,
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "usage_evidence": load_usage_evidence(usage_output_file),
    }
