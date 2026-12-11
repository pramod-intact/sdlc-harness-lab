"""Organiser-side scenario preflight, wall-clock deadline enforcement, evidence preservation,
workspace/DB reset, verified snapshot activation, and isolation verification.

Reuses frozen ``harness-ctl`` v0.1.2 from ``sdlc-harness-lab`` without duplicating
controller logic or auto-granting human approvals. Fails closed on checksum or
evidence preservation errors.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Provisional hackathon budgets (total 60 minutes per flow, evaluation outside budget).
SESSION_CEILING_SECONDS = 60 * 60
SCENARIO_BUDGETS_SECONDS: dict[str, int] = {
    "WF-S01": 35 * 60,
    "WF-S02": 10 * 60,
    "WF-S03": 7 * 60,
}
TRANSITION_CONTINGENCY_BUDGET_SECONDS = 8 * 60
TRANSITION_TARGET_SECONDS = 120

PROTECTED_HARNESS_PREFIXES: tuple[str, ...] = (
    ".github/",
    "policies/",
    "shared/",
    "harness-config/",
    "harnesses/",
    "deployment-manifest.json",
    ".devcontainer/",
    "validate.sh",
    "review-validation.sh",
)

FORBIDDEN_WORKSPACE_FRAGMENTS: tuple[str, ...] = (
    "organiser/",
    "scoring.yaml",
    "hidden_fixtures",
    "defect.patch",
    "private-enhanced",
    "private-defect",
    "reference-snapshots.md",
    "open-items.md",
)


class TransitionError(RuntimeError):
    """Fail-closed error raised on preflight, checksum, isolation, or evidence failures."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_protected_rel(rel_posix: str) -> bool:
    return any(rel_posix == p or rel_posix.startswith(p) for p in PROTECTED_HARNESS_PREFIXES)


def verify_protected_harness_files(workspace_dir: Path) -> dict[str, Any]:
    """Verify all files declared in deployment-manifest.json match their SHA-256 digests."""
    manifest_path = workspace_dir / "deployment-manifest.json"
    if not manifest_path.is_file():
        raise TransitionError(f"Missing protected deployment-manifest.json in {workspace_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files_map = manifest.get("files", {})
    if not isinstance(files_map, dict) or not files_map:
        raise TransitionError("deployment-manifest.json has no protected file checksums")

    checked = 0
    mismatches: list[str] = []
    for rel, expected_sha in files_map.items():
        if not _is_protected_rel(rel):
            continue
        fp = workspace_dir / rel
        if not fp.is_file():
            mismatches.append(f"MISSING: {rel}")
            continue
        actual_sha = sha256_file(fp)
        if actual_sha != expected_sha:
            mismatches.append(f"MODIFIED: {rel} (expected {expected_sha[:12]}, got {actual_sha[:12]})")
        checked += 1

    if mismatches:
        raise TransitionError("Protected harness integrity check FAILED: " + "; ".join(mismatches))

    return {"status": "PASS", "harness_id": manifest.get("harness_id"), "checked_files": checked}


def verify_snapshot_archive(snapshots_dir: Path, scenario: str) -> dict[str, Any]:
    """Verify snapshot archive SHA-256 against snapshots-manifest.json before activation."""
    manifest_path = snapshots_dir / "snapshots-manifest.json"
    if not manifest_path.is_file():
        raise TransitionError(f"Missing snapshots-manifest.json in {snapshots_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = manifest.get("snapshots", {}).get(scenario)
    if not isinstance(entry, dict):
        raise TransitionError(f"Scenario {scenario} not found in {manifest_path}")

    archive_path = snapshots_dir / entry["archive"]
    if not archive_path.is_file():
        raise TransitionError(f"Snapshot archive missing: {archive_path}")

    actual_sha = sha256_file(archive_path)
    if actual_sha != entry["archive_sha256"]:
        raise TransitionError(
            f"Snapshot archive SHA-256 mismatch for {scenario}: "
            f"expected {entry['archive_sha256']}, got {actual_sha}"
        )

    # Verify archive contains snapshot-manifest.json and no forbidden paths
    with zipfile.ZipFile(archive_path, "r") as zf:
        names = zf.namelist()
        if "snapshot-manifest.json" not in names:
            raise TransitionError(f"Snapshot archive {archive_path} missing internal snapshot-manifest.json")
        for n in names:
            low = n.lower()
            if any(bad in low for bad in FORBIDDEN_WORKSPACE_FRAGMENTS) or ".git/" in low:
                raise TransitionError(f"Forbidden entry '{n}' found inside snapshot archive {archive_path}")

    return {
        "status": "PASS",
        "scenario": scenario,
        "archive": str(archive_path),
        "archive_sha256": actual_sha,
        "version": manifest.get("version"),
    }


def preflight(
    *,
    workspace_dir: Path,
    snapshots_dir: Path,
    scenario: str,
    harness_ctl_exe: Path,
) -> dict[str, Any]:
    """Run fail-closed preflight verification before starting or transitioning a scenario."""
    if scenario not in SCENARIO_BUDGETS_SECONDS:
        raise TransitionError(f"Unknown scenario '{scenario}'")
    if not harness_ctl_exe.is_file():
        raise TransitionError(f"harness-ctl binary not found at {harness_ctl_exe}")

    protected = verify_protected_harness_files(workspace_dir)
    snapshot = verify_snapshot_archive(snapshots_dir, scenario)

    tools: dict[str, str] = {}
    for tool in ("git", "dotnet", "node", "npm", "uv"):
        found = shutil.which(tool)
        tools[tool] = found if found else "NOT FOUND"

    return {
        "status": "PASS",
        "checked_at_utc": datetime.now(UTC).isoformat(),
        "scenario": scenario,
        "budget_seconds": SCENARIO_BUDGETS_SECONDS[scenario],
        "harness_ctl": str(harness_ctl_exe),
        "protected_harness": protected,
        "snapshot": snapshot,
        "tools": tools,
    }


def _collect_posix_pids_from_proc(
    root_pid: int,
    containment_id: str,
    proc_root: Path = Path("/proc"),
) -> set[int]:
    """Discover all descendant AND detached/reparented POSIX PIDs matching root_pid or WF_RUN_CONTAINMENT_ID."""
    if not proc_root.is_dir():
        return set()

    parent_map: dict[int, list[int]] = {}
    tagged_pids: set[int] = set()
    marker = f"WF_RUN_CONTAINMENT_ID={containment_id}".encode("utf-8")

    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == os.getpid():
            continue
        try:
            stat_text = (entry / "stat").read_text(encoding="utf-8", errors="ignore")
            rparen = stat_text.rfind(")")
            if rparen != -1:
                fields = stat_text[rparen + 2 :].split()
                if len(fields) >= 2 and fields[1].isdigit():
                    ppid = int(fields[1])
                    parent_map.setdefault(ppid, []).append(pid)
        except OSError:
            pass
        try:
            env_bytes = (entry / "environ").read_bytes()
            if marker in env_bytes:
                tagged_pids.add(pid)
        except OSError:
            pass

    # BFS over process tree starting from root_pid AND every env-tagged PID
    # (catches setsid/setpgid children AND untagged grandchildren of tagged processes)
    found: set[int] = set(tagged_pids)
    visited: set[int] = set()
    queue = list(tagged_pids | {root_pid})
    while queue:
        cur = queue.pop()
        if cur in visited:
            continue
        visited.add(cur)
        for child in parent_map.get(cur, []):
            found.add(child)
            if child not in visited:
                queue.append(child)
    found.discard(os.getpid())
    return found


def _kill_process_tree(
    proc: subprocess.Popen,
    containment_id: str | None = None,
    docker_container_name: str | None = None,
) -> dict[str, Any]:
    """Reliably terminate process and all descendants.

    SECURITY NOTE: On Linux/POSIX, neither ``killpg`` nor an inherited env tag
    (``WF_RUN_CONTAINMENT_ID``) is sufficient on its own against a process that calls
    ``setsid()``, double-forks, AND clears its environment. Authoritative containment
    on Linux MUST use a kernel boundary:
      - Preferred: ``docker_container_name`` (ephemeral container PID namespace; ``docker kill``
        terminates every process in the namespace in kernel space regardless of setsid/env wipe)
      - Alternative: Linux cgroup v2 (``systemd-run --scope`` / ``cgroup.kill``)
      - Best-effort host fallback: ``killpg`` + ``/proc`` tree walk + env-tag sweep
    """
    extra_killed: list[int] = []
    container_killed = False
    if docker_container_name:
        res = subprocess.run(
            ["docker", "rm", "-f", docker_container_name],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        container_killed = res.returncode == 0

    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
            timeout=15,
        )
    else:
        # Layer 1: process group kill
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGTERM)
            time.sleep(0.2)
            os.killpg(pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        # Layers 2 & 3: /proc tree + WF_RUN_CONTAINMENT_ID sweep (supplementary fallback)
        if containment_id:
            for _ in range(3):
                survivors = _collect_posix_pids_from_proc(proc.pid, containment_id)
                if not survivors:
                    break
                for pid in sorted(survivors):
                    try:
                        os.kill(pid, signal.SIGKILL)
                        extra_killed.append(pid)
                    except ProcessLookupError:
                        pass
                time.sleep(0.1)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
    return {
        "root_pid": proc.pid,
        "docker_container_killed": container_killed,
        "extra_containment_pids_killed": extra_killed,
    }


def _install_post_deadline_commit_lock(workspace_dir: Path, scenario: str, run_id: str) -> Path:
    """Block any late git commits in workspace after scenario deadline until organiser resets .git."""
    hooks_dir = workspace_dir / ".git" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path = hooks_dir / "pre-commit"
    hook_path.write_text(
        "#!/bin/sh\n"
        f"echo 'POST-DEADLINE FREEZE ({scenario} / {run_id}): late commits are blocked after deadline.' >&2\n"
        "exit 1\n",
        encoding="utf-8",
    )
    try:
        hook_path.chmod(0o755)
    except OSError:
        pass
    return hook_path


def _git(workspace_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(workspace_dir), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def preserve_run_evidence(
    *,
    workspace_dir: Path,
    controller_state_path: Path,
    evidence_dir: Path,
    scenario: str,
    run_id: str,
    timed_out: bool,
    exit_code: int | None,
    elapsed_seconds: float,
    stdout_text: str,
    stderr_text: str,
    usage_output_file: Path | None = None,
) -> dict[str, Any]:
    """Fail-closed evidence capture preserving exact commit SHA, state, logs, usage, and uncommitted diff."""
    evidence_dir.mkdir(parents=True, exist_ok=True)

    head_proc = _git(workspace_dir, "rev-parse", "HEAD")
    if head_proc.returncode != 0 or not head_proc.stdout.strip():
        raise TransitionError(f"Failed to capture eligible delivered commit SHA in {workspace_dir}")
    delivered_sha = head_proc.stdout.strip()

    status_proc = _git(workspace_dir, "status", "--porcelain")
    diff_proc = _git(workspace_dir, "diff", "HEAD")
    dirty_lines = [ln for ln in status_proc.stdout.splitlines() if ln.strip()]

    (evidence_dir / "agent-stdout.log").write_text(stdout_text, encoding="utf-8")
    (evidence_dir / "agent-stderr.log").write_text(stderr_text, encoding="utf-8")
    (evidence_dir / "git-status.txt").write_text(status_proc.stdout, encoding="utf-8")
    (evidence_dir / "partial-uncommitted.patch").write_text(diff_proc.stdout, encoding="utf-8")

    # Separately archive any untracked files so partial work is preserved without altering HEAD
    untracked_dir = evidence_dir / "untracked-files"
    untracked_count = 0
    for line in dirty_lines:
        if line.startswith("?? "):
            rel = line[3:].strip().strip('"')
            src = workspace_dir / rel
            if src.is_file():
                dst = untracked_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                untracked_count += 1

    # Preserve controller state (external, never auto-approved)
    approval_status = "UNKNOWN"
    state_copy_sha = None
    if controller_state_path.is_file():
        dst_state = evidence_dir / "controller-state.json"
        shutil.copy2(controller_state_path, dst_state)
        state_copy_sha = sha256_file(dst_state)
        try:
            st = json.loads(dst_state.read_text(encoding="utf-8"))
            approvals = st.get("approvals", {})
            approval_status = "RECORDED" if approvals else "NONE_RECORDED"
        except Exception:
            approval_status = "UNREADABLE"

    # Preserve Copilot usage file if present; missing stays unavailable (never zero!)
    usage_status = "unavailable"
    if usage_output_file and usage_output_file.is_file() and usage_output_file.stat().st_size > 0:
        shutil.copy2(usage_output_file, evidence_dir / "copilot-usage.json")
        usage_status = "available"

    # Authoritative external commit capture: export exact eligible HEAD as a standalone git bundle
    # OUTSIDE the agent workspace immediately at deadline/finish so late commits in workspace can never alter it.
    bundle_path = evidence_dir / "eligible-commit.bundle"
    bundle_proc = _git(workspace_dir, "bundle", "create", str(bundle_path), "HEAD")
    bundle_sha = sha256_file(bundle_path) if (bundle_proc.returncode == 0 and bundle_path.is_file()) else None

    record = {
        "schema_version": "1.1",
        "captured_at_utc": datetime.now(UTC).isoformat(),
        "scenario": scenario,
        "run_id": run_id,
        "eligible_delivered_commit_sha": delivered_sha,
        "eligible_commit_bundle_sha256": bundle_sha,
        "working_tree_clean": len(dirty_lines) == 0,
        "uncommitted_changes_captured": len(dirty_lines) > 0,
        "untracked_files_captured": untracked_count,
        "timed_out": timed_out,
        "agent_exit_code": exit_code,
        "elapsed_seconds": round(elapsed_seconds, 3),
        "delivery_status": "timeout_frozen" if timed_out else ("completed" if exit_code == 0 else "failed"),
        "governance_approval_evidence": approval_status,
        "independent_acceptance_status": "PENDING_EXTERNAL_EVALUATION",
        "usage_evidence_status": usage_status,
        "controller_state_sha256": state_copy_sha,
        "deadline_enforcement_note": (
            "Authoritative deadline evidence is the externally sealed eligible-commit.bundle and "
            "delivery-evidence.json SHA-256 captured outside the workspace at T_end. "
            "Any local .git/hooks/pre-commit lock is a supplementary safeguard only."
        ),
    }
    record_path = evidence_dir / "delivery-evidence.json"
    record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")

    # Verify written evidence integrity and seal with SHA-256 (fail-closed)
    if not record_path.is_file() or record_path.stat().st_size == 0:
        raise TransitionError("Fail-closed: delivery-evidence.json could not be verified on disk.")
    evidence_sha = sha256_file(record_path)
    (evidence_dir / "delivery-evidence.sha256").write_text(f"{evidence_sha}  delivery-evidence.json\n", encoding="utf-8")
    record["delivery_evidence_sha256"] = evidence_sha

    return record


def run_scenario_with_deadline(
    *,
    workspace_dir: Path,
    controller_state_path: Path,
    evidence_dir: Path,
    scenario: str,
    run_id: str,
    command: list[str],
    deadline_seconds: float,
    usage_output_file: Path | None = None,
    session_deadline_epoch: float | None = None,
    lock_late_commits: bool = True,
    docker_container_name: str | None = None,
) -> dict[str, Any]:
    """Execute scenario command under strict scenario + 60-minute session wall-clock deadline."""
    effective_deadline = float(deadline_seconds)
    if session_deadline_epoch is not None:
        remaining_session = session_deadline_epoch - time.time()
        if remaining_session <= 0:
            raise TransitionError(
                f"Hard 60-minute session ceiling already reached (remaining={remaining_session:.2f}s); "
                f"refusing to start scenario {scenario}."
            )
        effective_deadline = min(effective_deadline, remaining_session)

    containment_id = str(uuid.uuid4())
    run_env = os.environ.copy()
    run_env["WF_RUN_CONTAINMENT_ID"] = containment_id

    t0 = time.monotonic()
    popen_kwargs: dict[str, Any] = {
        "cwd": str(workspace_dir),
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "env": run_env,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(command, **popen_kwargs)
    timed_out = False
    stdout_text = ""
    stderr_text = ""
    kill_summary: dict[str, Any] | None = None

    try:
        stdout_text, stderr_text = proc.communicate(timeout=effective_deadline)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_summary = _kill_process_tree(
            proc,
            containment_id=containment_id,
            docker_container_name=docker_container_name,
        )
        try:
            stdout_text, stderr_text = proc.communicate(timeout=5)
        except Exception:
            pass

    elapsed = time.monotonic() - t0
    if timed_out and lock_late_commits:
        _install_post_deadline_commit_lock(workspace_dir, scenario, run_id)

    record = preserve_run_evidence(
        workspace_dir=workspace_dir,
        controller_state_path=controller_state_path,
        evidence_dir=evidence_dir,
        scenario=scenario,
        run_id=run_id,
        timed_out=timed_out,
        exit_code=None if timed_out else proc.returncode,
        elapsed_seconds=elapsed,
        stdout_text=stdout_text,
        stderr_text=stderr_text,
        usage_output_file=usage_output_file,
    )
    record["effective_deadline_seconds"] = round(effective_deadline, 3)
    record["late_commit_lock_installed"] = bool(timed_out and lock_late_commits)
    if kill_summary is not None:
        record["containment_kill"] = kill_summary
    return record


def verify_workspace_isolation(workspace_dir: Path, active_scenario: str) -> dict[str, Any]:
    """Verify prior/future scenario files, organiser material, remotes, and prior Git history are absent."""
    violations: list[str] = []

    for f in workspace_dir.rglob("*"):
        rel = f.relative_to(workspace_dir).as_posix()
        if rel.startswith(".git/"):
            continue
        low = rel.lower()
        if any(bad in low for bad in FORBIDDEN_WORKSPACE_FRAGMENTS):
            violations.append(f"Forbidden material accessible: {rel}")
        for other in ("wf-s01", "wf-s02", "wf-s03"):
            if other != active_scenario.lower() and other in low:
                violations.append(f"Inactive scenario file accessible: {rel}")
        if f.is_file() and f.suffix.lower() in {".db", ".db-wal", ".db-shm"}:
            violations.append(f"Residual SQLite DB present: {rel}")

    # Verify Git history has exactly 1 fresh commit, 1 branch, and 0 remotes pointing to clean baseline/prior runs
    rev_count = _git(workspace_dir, "rev-list", "--count", "--all")
    if rev_count.returncode != 0 or rev_count.stdout.strip() != "1":
        violations.append(f"Git object graph must contain exactly 1 commit (got: {rev_count.stdout.strip()!r})")

    remotes = _git(workspace_dir, "remote")
    if remotes.returncode != 0 or remotes.stdout.strip() != "":
        violations.append(f"Unexpected Git remotes present: {remotes.stdout.strip()!r}")

    branches = _git(workspace_dir, "branch", "-a")
    branch_list = [b.strip() for b in branches.stdout.splitlines() if b.strip()]
    if len(branch_list) != 1:
        violations.append(f"Expected single clean Git branch, found: {branch_list}")

    # Verify snapshot-manifest.json per-file hashes match extracted workspace files
    snap_manifest_path = workspace_dir / "snapshot-manifest.json"
    if not snap_manifest_path.is_file():
        violations.append("Missing active snapshot-manifest.json")
    else:
        sm = json.loads(snap_manifest_path.read_text(encoding="utf-8"))
        if sm.get("scenario") != active_scenario:
            violations.append(f"snapshot-manifest scenario mismatch: {sm.get('scenario')} != {active_scenario}")
        for rel, expected in sm.get("files_sha256", {}).items():
            fp = workspace_dir / rel
            if not fp.is_file():
                violations.append(f"Missing snapshot file: {rel}")
            elif sha256_file(fp) != expected:
                violations.append(f"Checksum mismatch on extracted file: {rel}")

    if violations:
        raise TransitionError("Workspace isolation verification FAILED: " + "; ".join(violations))

    return {
        "status": "PASS",
        "active_scenario": active_scenario,
        "git_commit_count": 1,
        "git_remotes": [],
        "violations": [],
    }


def _rmtree_force(path: Path) -> None:
    def _onexc(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)

    shutil.rmtree(path, onexc=_onexc)


def transition_to_next_scenario(
    *,
    workspace_dir: Path,
    snapshots_dir: Path,
    next_scenario: str,
    harness_id: str,
    harness_ctl_exe: Path,
    harness_repo_root: Path,
    new_state_path: Path,
    new_run_id: str,
    dry_run: bool = False,
    session_deadline_epoch: float | None = None,
) -> dict[str, Any]:
    """Reset workspace/DB/Git cleanly, activate verified snapshot, verify isolation, init fresh harness-ctl state."""
    if session_deadline_epoch is not None and (session_deadline_epoch - time.time()) <= 0:
        raise TransitionError(
            f"Hard 60-minute session ceiling already reached; refusing transition to {next_scenario}."
        )
    t0 = time.monotonic()
    timings: dict[str, float] = {}

    # 1. Fail-closed preflight
    tp0 = time.monotonic()
    pf = preflight(
        workspace_dir=workspace_dir,
        snapshots_dir=snapshots_dir,
        scenario=next_scenario,
        harness_ctl_exe=harness_ctl_exe,
    )
    timings["preflight_s"] = round(time.monotonic() - tp0, 3)

    if dry_run:
        return {
            "status": "DRY_RUN_PASS",
            "next_scenario": next_scenario,
            "preflight": pf,
            "timings": timings,
            "total_seconds": round(time.monotonic() - t0, 3),
        }

    # 2. Reset non-protected workspace files, DBs, and .git history (preserving protected harness files!)
    tr0 = time.monotonic()
    for child in list(workspace_dir.iterdir()):
        name = child.name
        if name == ".git":
            _rmtree_force(child)
            continue
        rel = f"{name}/" if child.is_dir() else name
        if _is_protected_rel(rel) or _is_protected_rel(name):
            continue
        if child.is_dir():
            _rmtree_force(child)
        else:
            os.chmod(child, stat.S_IWRITE)
            child.unlink()
    timings["reset_workspace_s"] = round(time.monotonic() - tr0, 3)

    # 3. Activate ONLY the verified next snapshot archive
    ta0 = time.monotonic()
    archive_path = Path(pf["snapshot"]["archive"])
    with zipfile.ZipFile(archive_path, "r") as zf:
        for member in zf.infolist():
            target = (workspace_dir / member.filename).resolve()
            if not target.is_relative_to(workspace_dir.resolve()):
                raise TransitionError(f"Zip slip blocked: {member.filename}")
            if _is_protected_rel(member.filename):
                raise TransitionError(f"Snapshot attempted to overwrite protected path: {member.filename}")
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(member.filename))
    timings["activate_snapshot_s"] = round(time.monotonic() - ta0, 3)

    # 4. Initialize clean single-commit Git repository with zero prior objects or remotes
    tg0 = time.monotonic()
    for args in (
        ("init", "-b", "main"),
        ("config", "user.name", "WeatherFlow Organiser"),
        ("config", "user.email", "organiser@weatherflow.local"),
        ("add", "."),
        ("commit", "-m", f"Activate verified snapshot {next_scenario}"),
    ):
        proc = _git(workspace_dir, *args)
        if proc.returncode != 0:
            raise TransitionError(f"Git init/commit failed ({args}): {proc.stderr}")
    timings["fresh_git_init_s"] = round(time.monotonic() - tg0, 3)

    # 5. Re-verify protected harness files + full workspace/Git isolation
    ti0 = time.monotonic()
    verify_protected_harness_files(workspace_dir)
    isolation = verify_workspace_isolation(workspace_dir, next_scenario)
    timings["verify_isolation_s"] = round(time.monotonic() - ti0, 3)

    # 6. Reuse frozen harness-ctl v0.1.2 to initialize fresh external controller state
    tc0 = time.monotonic()
    new_state_path.parent.mkdir(parents=True, exist_ok=True)
    if new_state_path.exists():
        new_state_path.unlink()
    ctl_cmd = [
        str(harness_ctl_exe),
        "run-init",
        "--harness",
        harness_id,
        "--workspace",
        str(workspace_dir),
        "--state",
        str(new_state_path),
        "--run-id",
        new_run_id,
        "--repo-root",
        str(harness_repo_root),
    ]
    ctl_proc = subprocess.run(ctl_cmd, capture_output=True, text=True, check=False, timeout=30)
    if ctl_proc.returncode != 0:
        raise TransitionError(f"harness-ctl run-init failed: {ctl_proc.stderr}\n{ctl_proc.stdout}")
    timings["controller_init_s"] = round(time.monotonic() - tc0, 3)

    total_s = round(time.monotonic() - t0, 3)
    return {
        "status": "PASS",
        "next_scenario": next_scenario,
        "new_run_id": new_run_id,
        "new_state_path": str(new_state_path),
        "isolation": isolation,
        "timings": timings,
        "total_seconds": total_s,
        "within_2m_target": total_s < TRANSITION_TARGET_SECONDS,
    }
