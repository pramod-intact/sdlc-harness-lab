"""End-to-end Bash tests for scripts/validate.sh using stubbed CLI tools."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
VALIDATE_SH = REPO_ROOT / "scripts" / "validate.sh"


def _find_bash() -> str:
    for candidate in (
        shutil.which("bash"),
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    pytest.skip("bash executable not found")
    return "bash"


def _to_posix(path: Path) -> str:
    s = str(path.resolve())
    if len(s) >= 2 and s[1] == ":":
        drive = s[0].lower()
        return f"/{drive}{s[2:].replace(os.sep, '/')}"
    return s.replace(os.sep, "/")


def _init_app_repo(tmp_path: Path, harness: str) -> Path:
    repo = tmp_path / f"weatherflow-{harness.lower()}"
    repo.mkdir(parents=True)
    subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "test@example.com"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.name", "Test Operator"],
        check=True,
        capture_output=True,
    )
    mode_map = {"A": "human_led", "B": "autonomous", "C": "specialist", "D": "specialist"}
    pol_map = {"A": "final_only", "B": "final_only", "C": "stage_based", "D": "risk_based"}
    manifest = {
        "harness_id": harness,
        "harness_version": "1.0.0",
        "harness_mode": mode_map[harness],
        "policy_mode": pol_map[harness],
    }
    (repo / "deployment-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    shutil.copy2(VALIDATE_SH, repo / "validate.sh")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True
    )
    return repo


def _write_stubs(tmp_path: Path, *, mode: str = "normal") -> tuple[Path, Path, Path]:
    """Create stubbed harness-ctl, sdlc-bench, and pytest Python scripts."""
    bin_dir = tmp_path / "stubs"
    bin_dir.mkdir(parents=True, exist_ok=True)
    log_file = tmp_path / "stub_calls.log"

    bench_stub = bin_dir / "stub_bench.py"
    bench_stub.write_text(
        f"""
import json, os, sys
from pathlib import Path

LOG = Path({str(log_file)!r})
args = sys.argv[1:]
with LOG.open("a", encoding="utf-8") as f:
    f.write("BENCH " + " ".join(args) + "\\n")

cmd = args[0] if args else ""
if cmd == "init":
    print("ok")
elif cmd == "list":
    existing = os.environ.get("STUB_EXISTING_BENCH_RUN", "")
    if existing:
        print(existing)
elif cmd == "start":
    print("run-stub-001")
    print('export SDLC_BENCH_DB="/tmp/stub.db"')
elif cmd == "hooks":
    repo = args[args.index("--repo") + 1]
    hdir = Path(repo) / ".github" / "hooks"
    hdir.mkdir(parents=True, exist_ok=True)
    (hdir / "sdlc-bench.json").write_text('{{"stub": true}}\\n', encoding="utf-8")
elif cmd == "human":
    if args[1] == "start":
        print("act-001")
    else:
        print("act-001 duration_ms=1200")
elif cmd == "approval":
    if args[1] == "request":
        print("app-001")
    elif args[1] == "review":
        print("app-001 review started")
    elif args[1] == "decide":
        print("app-001 -> decided")
elif cmd == "usage":
    uf = Path(args[3])
    txt = uf.read_text(encoding="utf-8")
    if "INVALID" in txt:
        sys.exit(1)
    if "DUPLICATE" in txt:
        print("Usage file already recorded for this run; nothing changed.")
    else:
        print("Recorded usage")
elif cmd in ("finish", "github", "metrics", "score"):
    print(f"{{cmd}} ok")
elif cmd == "export":
    out = Path(args[args.index("--output") + 1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('{{"exported": true}}\\n', encoding="utf-8")
""",
        encoding="utf-8",
    )

    ctl_stub = bin_dir / "stub_ctl.py"
    ctl_stub.write_text(
        f"""
import json, os, sys
from pathlib import Path

LOG = Path({str(log_file)!r})
MODE = {mode!r}
args = sys.argv[1:]
with LOG.open("a", encoding="utf-8") as f:
    f.write("CTL " + " ".join(args) + "\\n")

cmd = args[0]

def _arg(flag):
    return args[args.index(flag) + 1]

if cmd == "run-init":
    sp = Path(_arg("--state"))
    sp.parent.mkdir(parents=True, exist_ok=True)
    h = _arg("--harness")
    ws = _arg("--workspace")
    rid = _arg("--run-id")
    stages = ["release"] if h in ("A", "B") else ["requirements", "architecture", "release"]
    state = {{
        "run_id": rid,
        "harness_id": h,
        "workspace_dir": ws,
        "stages": stages,
        "current_stage_index": 0,
        "status": "in_progress",
        "usage_records": [],
        "stage_states": {{
            s: {{"status": "pending", "attempt": 0, "handoff": None, "risk_evaluation": {{}}}}
            for s in stages
        }},
    }}
    sp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(json.dumps(state))
elif cmd == "run-status":
    sp = Path(_arg("--state"))
    print(sp.read_text(encoding="utf-8"))
elif cmd == "run-submit":
    sp = Path(_arg("--state"))
    st = _arg("--stage")
    hf = json.loads(Path(_arg("--handoff")).read_text(encoding="utf-8"))
    state = json.loads(sp.read_text(encoding="utf-8"))
    is_low_d = state["harness_id"] == "D" and st == "requirements" and not hf.get("open_risks")
    state["stage_states"][st]["handoff"] = hf
    state["stage_states"][st]["status"] = "submitted" if is_low_d else "awaiting_approval"
    state["stage_states"][st]["risk_evaluation"] = {{
        "requires_approval": not is_low_d,
        "matched_triggers": hf.get("open_risks", []),
    }}
    sp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(json.dumps(state))
elif cmd == "run-approve":
    sp = Path(_arg("--state"))
    st = _arg("--stage")
    dec = _arg("--decision")
    state = json.loads(sp.read_text(encoding="utf-8"))
    state["stage_states"][st]["status"] = "approved" if dec == "approved" else "rejected"
    sp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(json.dumps(state))
elif cmd == "run-rework":
    sp = Path(_arg("--state"))
    st = _arg("--stage")
    state = json.loads(sp.read_text(encoding="utf-8"))
    state["stage_states"][st]["status"] = "pending"
    sp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(json.dumps(state))
elif cmd == "run-advance":
    sp = Path(_arg("--state"))
    state = json.loads(sp.read_text(encoding="utf-8"))
    idx = state["current_stage_index"]
    st = state["stages"][idx]
    if state["stage_states"][st]["status"] == "awaiting_approval":
        print("Error: approval required", file=sys.stderr)
        sys.exit(1)
    state["stage_states"][st]["status"] = "completed"
    state["current_stage_index"] = idx + 1
    if state["current_stage_index"] >= len(state["stages"]):
        state["status"] = "completed"
    sp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(json.dumps(state))
elif cmd in ("run", "resume"):
    sp = Path(_arg("--state"))
    state = json.loads(sp.read_text(encoding="utf-8"))
    if MODE == "malformed":
        err_payload = {{"outcome": "failed_malformed_handoff", "stage": "release", "error": "bad"}}
        print(json.dumps(err_payload))
        sys.exit(1)
    ws = Path(state["workspace_dir"])
    (ws / "rehearsal").mkdir(exist_ok=True)
    (ws / "rehearsal" / "calculator.py").write_text("def add(a, b): return a + b\\n")
    (ws / "rehearsal" / "test_calculator.py").write_text("def test_add(): assert True\\n")

    # Write usage file unless MODE == 'missing_usage'
    udir = sp.parent / f"{{state['run_id']}}-artifacts" / "usage"
    udir.mkdir(parents=True, exist_ok=True)
    if MODE != "missing_usage":
        ufile = udir / f"u-{{state['current_stage_index']}}.json"
        ufile.write_text('{{"modelMetrics": {{}}}}', encoding="utf-8")

    while True:
        idx = state["current_stage_index"]
        if idx >= len(state["stages"]):
            state["status"] = "completed"
            sp.write_text(json.dumps(state, indent=2), encoding="utf-8")
            print(json.dumps({{"outcome": "completed"}}))
            sys.exit(0)
        st = state["stages"][idx]
        cur = state["stage_states"][st]["status"]
        if cur == "approved":
            state["stage_states"][st]["status"] = "completed"
            state["current_stage_index"] = idx + 1
            continue
        if cur == "pending":
            state["stage_states"][st]["attempt"] += 1
            state["stage_states"][st]["handoff"] = {{
                "stage": st,
                "agent_role": "autonomous-sdlc" if state["harness_id"] == "B" else "analyst",
                "status": "completed",
                "summary": f"Stub {{st}} complete",
                "files_changed": ["rehearsal/calculator.py", "rehearsal/test_calculator.py"],
                "checks_run": ["pytest:pass"],
                "open_risks": [],
            }}
            if state["harness_id"] == "D" and st in ("requirements", "architecture"):
                # Low-risk auto-advance!
                state["stage_states"][st]["status"] = "completed"
                state["current_stage_index"] = idx + 1
                continue
            state["stage_states"][st]["status"] = "awaiting_approval"
            state["stage_states"][st]["risk_evaluation"] = {{
                "requires_approval": True,
                "matched_triggers": [],
            }}
        sp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        print(json.dumps({{"outcome": "paused_for_approval", "stage": st}}))
        sys.exit(0)
""",
        encoding="utf-8",
    )

    pytest_stub = bin_dir / "stub_pytest.py"
    pytest_stub.write_text("import sys; print('1 passed'); sys.exit(0)\n", encoding="utf-8")
    return ctl_stub, bench_stub, pytest_stub


def _run_validate(
    repo: Path,
    tmp_path: Path,
    ctl_stub: Path,
    bench_stub: Path,
    pytest_stub: Path,
    *,
    args: list[str] | None = None,
    stdin_text: str = "",
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    bash = _find_bash()
    py_exe = _to_posix(Path(os.sys.executable))
    env = os.environ.copy()
    env.update(
        {
            "PERSIST_ROOT": _to_posix(tmp_path / "persist"),
            "BENCH_EXPORTS": _to_posix(tmp_path / "exports"),
            "PYTHON_BIN": py_exe,
            "HARNESS_CTL_CMD": f"{py_exe} {_to_posix(ctl_stub)}",
            "SDLC_BENCH_CMD": f"{py_exe} {_to_posix(bench_stub)}",
            "PYTEST_CMD": f"{py_exe} {_to_posix(pytest_stub)}",
            "SKIP_PREREQ_CHECK": "1",
            "SKIP_DASHBOARD": "1",
            "APPROVER_NAME": "test-human",
        }
    )
    if extra_env:
        env.update(extra_env)

    cmd = [bash, "validate.sh", *(args or [])]
    return subprocess.run(
        cmd,
        cwd=str(repo),
        env=env,
        input=stdin_text,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )


def test_validate_sh_bash_syntax() -> None:
    bash = _find_bash()
    proc = subprocess.run(
        [bash, "-n", _to_posix(VALIDATE_SH)], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr


def test_flow_a_adopts_existing_experiment_and_files(tmp_path: Path) -> None:
    repo = _init_app_repo(tmp_path, "A")
    # Simulate Flow A's already-created calculator files & hooks
    (repo / "calculator.py").write_text("def add(a, b): return a + b\n", encoding="utf-8")
    (repo / "test_calculator.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
    (repo / ".github" / "hooks").mkdir(parents=True)
    (repo / ".github" / "hooks" / "sdlc-bench.json").write_text("{}\n", encoding="utf-8")

    ctl, bench, pt = _write_stubs(tmp_path)
    # Inputs: Y (adopt existing), N (skip Copilot launch), A (approve release), Y (commit)
    proc = _run_validate(
        repo,
        tmp_path,
        ctl,
        bench,
        pt,
        stdin_text="Y\nN\nA\nY\n",
        extra_env={"STUB_EXISTING_BENCH_RUN": "run-existing-a A running calc-rehearsal no 2026"},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    log = (tmp_path / "stub_calls.log").read_text(encoding="utf-8")
    assert "BENCH start" not in log  # Did NOT create duplicate experiment
    assert "BENCH hooks generate" not in log  # Did NOT overwrite existing hooks
    assert "CTL run-submit" in log
    assert "CTL run-approve" in log
    assert "BENCH finish run-existing-a" in log
    assert "BENCH export run-existing-a" in log


def test_flow_b_autonomous_with_missing_usage(tmp_path: Path) -> None:
    repo = _init_app_repo(tmp_path, "B")
    ctl, bench, pt = _write_stubs(tmp_path, mode="missing_usage")
    # Inputs: A (approve release), Y (commit)
    proc = _run_validate(repo, tmp_path, ctl, bench, pt, stdin_text="A\nY\n")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Usage Collection: UNAVAILABLE" in proc.stdout
    assert "VALIDATION SUMMARY — Harness B" in proc.stdout


def test_flow_c_rejection_rework_pause_and_resume(tmp_path: Path) -> None:
    repo = _init_app_repo(tmp_path, "C")
    ctl, bench, pt = _write_stubs(tmp_path)
    # 1) Reject requirements with feedback, then Q (pause safely) on retry
    p1 = _run_validate(repo, tmp_path, ctl, bench, pt, stdin_text="R\nAdd edge case\nQ\n")
    assert p1.returncode == 0, p1.stdout + p1.stderr
    assert "Paused safely" in p1.stdout

    # 2) Resume -> Approve requirements, Approve architecture, Approve release, Y (commit)
    p2 = _run_validate(repo, tmp_path, ctl, bench, pt, args=["--resume"], stdin_text="A\nA\nA\nY\n")
    assert p2.returncode == 0, p2.stdout + p2.stderr
    log = (tmp_path / "stub_calls.log").read_text(encoding="utf-8")
    assert "CTL run-rework" in log
    assert "BENCH approval decide app-001 --decision rejected --correction" in log
    assert "VALIDATION SUMMARY — Harness C" in p2.stdout


def test_flow_d_governance_probe_normal_run_and_status(tmp_path: Path) -> None:
    repo = _init_app_repo(tmp_path, "D")
    ctl, bench, pt = _write_stubs(tmp_path)

    probe = _run_validate(repo, tmp_path, ctl, bench, pt, args=["--governance-probe"])
    assert probe.returncode == 0, probe.stdout + probe.stderr
    assert "[GOVERNANCE PROBE] PASS: Harness D auto-advanced low-risk stage" in probe.stdout
    assert "[GOVERNANCE PROBE] PASS: Harness D blocked high-risk" in probe.stdout

    # Normal run: requirements auto-advances, only release pauses -> A, Y
    run = _run_validate(repo, tmp_path, ctl, bench, pt, stdin_text="A\nY\n")
    assert run.returncode == 0, run.stdout + run.stderr
    assert "VALIDATION SUMMARY — Harness D" in run.stdout

    status = _run_validate(repo, tmp_path, ctl, bench, pt, args=["--status"])
    assert status.returncode == 0, status.stdout + status.stderr
    assert "FINALIZED=1" in status.stdout


def test_failure_recovery_malformed_handoff(tmp_path: Path) -> None:
    repo = _init_app_repo(tmp_path, "B")
    ctl, bench, pt = _write_stubs(tmp_path, mode="malformed")
    proc = _run_validate(repo, tmp_path, ctl, bench, pt, stdin_text="Q\n")
    assert proc.returncode == 1
    assert "failed_malformed_handoff" in proc.stdout or "failed_malformed_handoff" in proc.stderr
