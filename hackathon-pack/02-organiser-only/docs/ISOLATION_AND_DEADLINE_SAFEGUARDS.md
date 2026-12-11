# Isolation & Deadline Safeguards — Threat Model & Required Controls

Date: 2026-12-10 | Status: Linux/Docker controls remain **`NOT VERIFIED`** locally (must be executed on target Linux/Docker host).

## 1. Effective Permissions of Codespace `vscode` User (Why `chmod 700` Alone Is Insufficient)
Standard GitHub Codespaces (`mcr.microsoft.com/devcontainers/base:ubuntu-24.04` with `docker-in-docker:2`) normally grant the default `vscode` user:
1. **Passwordless `sudo` (`NOPASSWD: ALL`)**, and
2. **Membership in the `docker` group** (read/write access to `/var/run/docker.sock`).

**Security Consequence:** Storing organiser-only materials (inactive snapshots, hidden fixtures, canonical/enhanced/defective references, SDLC Bench DB, organiser state) anywhere inside the agent Codespace—even under `/opt/wf-organiser` with `chmod 700` owned by a separate UID `wf-organiser`—is **NOT an effective security boundary** if the agent/Copilot user (`vscode`) has `sudo` or `docker` access (`sudo cat ...` or `docker run -v /opt/wf-organiser:/x ...` trivially bypasses `chmod 700`).

### Required Isolation Architecture
- **Experiment Agent Codespace (`weatherflow-a..d`):** Contains **ONLY** the active scenario snapshot + protected harness files. Zero inactive snapshots, zero hidden fixtures, zero reference apps, zero organiser state, zero SDLC Bench DB.
- **Organiser Control Plane (External):** Inactive snapshots, `wf-transition` evidence archives, and `sdlc-bench` DB live **outside the agent Codespace** (e.g. on the organiser's work laptop or a separate organiser-only host/container pushing/extracting only the active snapshot for each scenario).
- **Independent Evaluator Runner (`03-independent-evaluator.zip`):** Runs in an organiser-controlled Linux/Docker host completely separate from all four experiment Codespaces (`untrusted-app` non-root `UID 10001`, `cap_drop: ALL`, `read_only`, `no-new-privileges`, `internal: true` zero-egress network, no Docker socket, no secrets).
- **`verify_copilot_isolation.sh`:** Runs as the actual agent OS user (`vscode`), explicitly probes `sudo -n true` and `docker` group / socket access, and **fails closed** if any organiser-private directory is co-located on a host where `vscode` has `sudo` or `docker`.

---

## 2. Authoritative Deadline Enforcement & Kernel Process Containment
- **Why `.git/hooks/pre-commit` is NOT authoritative:** An agent or user with write access to `.git/hooks` can delete or bypass (`git commit --no-verify`) a local Git hook. Therefore `.git/hooks/pre-commit` is strictly a **supplementary local guard**.
- **Authoritative Deadline Evidence Sealing (`wf-transition` v1.1):** At deadline `T_end`, the external organiser immediately terminates containment, exports the exact eligible commit via `git bundle create <external-evidence-dir>/eligible-commit.bundle HEAD` OUTSIDE the agent workspace, records `eligible_delivered_commit_sha` + `eligible_commit_bundle_sha256`, captures uncommitted diffs/untracked files separately, and seals `delivery-evidence.json` with `delivery-evidence.sha256`. Any commit made in the workspace after `T_end` cannot alter the already-exported external bundle.
- **Why `killpg` + `WF_RUN_CONTAINMENT_ID` alone can be bypassed:** A hostile or buggy descendant that calls `os.setsid()`, double-forks (reparenting to PID 1), **and** clears its environment (`env -i`) escapes both `killpg` and `/proc/<pid>/environ` sweeps.
- **Required Authoritative Linux Containment (without modifying frozen `harness-ctl v0.1.2`):**
  1. **Preferred — Kernel PID Namespace (`--docker-container-name` / `docker rm -f`):** Run the scenario execution inside a dedicated ephemeral container (`docker run --init --name wf-run-<id> ...`). At deadline, `docker rm -f` destroys the entire PID namespace in kernel space—impossible to bypass via `setsid()`, double-fork, or `env -i`.
  2. **Alternative — Linux cgroup v2 (`systemd-run --user --scope` / `cgroup.kill`):** On systemd Linux hosts with cgroup v2 delegation, killing the transient scope terminates every descendant in kernel space regardless of session/env changes.
  3. **Fallback (host-only, best-effort):** `killpg` + `/proc` tree walk + `WF_RUN_CONTAINMENT_ID` sweep (verified in `verify_linux_containment.sh` Part A, while Part B verifies kernel PID namespace termination against `env -i` + `setsid()` + double-fork).
