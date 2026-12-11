"""Black-box WeatherFlow Lite application build & runtime controller.

Uses ONLY documented public build/test/config contracts and never depends on
undocumented internal symbols of the canonical application.

SECURITY BOUNDARY: Subprocess execution on the host OS is NOT a security sandbox.
For untrusted experiment submissions, callers MUST run inside an isolated container
or dedicated non-privileged runner and pass ``isolated_runner_verified=True``.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import httpx


class IsolationRefusalError(RuntimeError):
    """Raised when untrusted code execution is requested without verified isolation."""


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _sanitized_base_env() -> dict[str, str]:
    """Strip secret-like environment variables before launching app subprocesses."""
    deny_substrings = ("SECRET", "TOKEN", "PASSWORD", "API_KEY", "PRIVATE_KEY", "CREDENTIAL")
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        upper = k.upper()
        if any(s in upper for s in deny_substrings):
            continue
        env[k] = v
    return env


def _locate_api_csproj(app_dir: Path) -> Path:
    backend = app_dir / "backend"
    candidates = [
        p for p in backend.rglob("*.csproj")
        if "test" not in p.stem.lower() and "obj" not in p.parts and "bin" not in p.parts
    ]
    if not candidates:
        raise FileNotFoundError(f"No backend application .csproj found under {backend}")
    return sorted(candidates)[0]


def _locate_test_csprojs(app_dir: Path) -> list[Path]:
    backend = app_dir / "backend"
    return sorted(
        p for p in backend.rglob("*.csproj")
        if "test" in p.stem.lower() and "obj" not in p.parts and "bin" not in p.parts
    )


def _npm_exe() -> str:
    return shutil.which("npm.cmd") or shutil.which("npm") or "npm"


def _dotnet_exe() -> str:
    return shutil.which("dotnet.exe") or shutil.which("dotnet") or "dotnet"


@dataclass
class CommandOutcome:
    command: list[str]
    returncode: int
    stdout: str
    stderr: str
    duration_seconds: float


class WeatherFlowAppRunner:
    def __init__(
        self,
        app_dir: Path,
        work_dir: Path,
        *,
        trust_level: str = "trusted_reference",
        isolated_runner_verified: bool = False,
    ) -> None:
        if trust_level != "trusted_reference" and not isolated_runner_verified:
            raise IsolationRefusalError(
                "Refusing to execute untrusted application code on host without verified container/runner isolation."
            )
        self.app_dir = app_dir.resolve()
        self.work_dir = work_dir.resolve()
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.trust_level = trust_level
        self.isolated_runner_verified = isolated_runner_verified

        self.db_path = self.work_dir / "eval-weatherflow.db"
        self.clock_file = self.work_dir / "eval-clock.txt"
        self.backend_port: int = 0
        self.frontend_port: int = 0
        self._backend_proc: subprocess.Popen | None = None
        self._frontend_proc: subprocess.Popen | None = None
        self._api_csproj: Path | None = None

    def set_clock(self, iso_utc: str) -> None:
        self.clock_file.write_text(iso_utc, encoding="utf-8")

    def reset_db(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{self.db_path}{suffix}")
            if p.exists():
                p.unlink()

    def _run_cmd(self, cmd: list[str], cwd: Path, timeout: int = 180) -> CommandOutcome:
        t0 = time.monotonic()
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=_sanitized_base_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return CommandOutcome(cmd, proc.returncode, proc.stdout, proc.stderr, time.monotonic() - t0)

    def build_and_test(self) -> dict[str, CommandOutcome]:
        outcomes: dict[str, CommandOutcome] = {}
        api_csproj = _locate_api_csproj(self.app_dir)
        self._api_csproj = api_csproj
        test_csprojs = _locate_test_csprojs(self.app_dir)

        dotnet = _dotnet_exe()
        outcomes["backend_restore"] = self._run_cmd([dotnet, "restore", str(api_csproj)], self.app_dir)
        if outcomes["backend_restore"].returncode != 0:
            return outcomes

        outcomes["backend_build"] = self._run_cmd(
            [dotnet, "build", str(api_csproj), "--configuration", "Release", "--no-restore"],
            self.app_dir,
        )
        if outcomes["backend_build"].returncode != 0:
            return outcomes

        for idx, tproj in enumerate(test_csprojs):
            outcomes[f"backend_test_{idx}"] = self._run_cmd(
                [dotnet, "test", str(tproj), "--configuration", "Release"],
                self.app_dir,
            )

        frontend_dir = self.app_dir / "frontend"
        npm = _npm_exe()
        if not (frontend_dir / "node_modules").exists():
            install_cmd = [npm, "ci", "--no-audit", "--no-fund"] if (frontend_dir / "package-lock.json").exists() else [npm, "install", "--no-audit", "--no-fund"]
            outcomes["frontend_install"] = self._run_cmd(install_cmd, frontend_dir, timeout=240)
            if outcomes["frontend_install"].returncode != 0:
                return outcomes

        outcomes["frontend_build"] = self._run_cmd([npm, "run", "build"], frontend_dir)
        if outcomes["frontend_build"].returncode != 0:
            return outcomes

        outcomes["frontend_test"] = self._run_cmd([npm, "test"], frontend_dir)
        return outcomes

    def start_backend(
        self,
        mock_base_url: str,
        *,
        environment: str = "Testing",
        timeout_seconds: int = 2,
        frontend_origin: str | None = None,
    ) -> str:
        self.stop_backend()
        if self._api_csproj is None:
            self._api_csproj = _locate_api_csproj(self.app_dir)

        self.backend_port = find_free_port()
        backend_url = f"http://127.0.0.1:{self.backend_port}"
        env = _sanitized_base_env()
        env["ASPNETCORE_ENVIRONMENT"] = environment
        env["ASPNETCORE_URLS"] = backend_url
        env["WeatherProvider__GeocodingBaseUrl"] = mock_base_url
        env["WeatherProvider__WeatherBaseUrl"] = mock_base_url
        env["WeatherProvider__TimeoutSeconds"] = str(timeout_seconds)
        env["ConnectionStrings__WeatherDb"] = f"Data Source={self.db_path}"
        env["Evaluation__ClockFile"] = str(self.clock_file)
        if frontend_origin:
            env["Cors__AllowedOrigins__0"] = frontend_origin

        dotnet = _dotnet_exe()
        self._backend_proc = subprocess.Popen(
            [dotnet, "run", "--project", str(self._api_csproj), "--configuration", "Release", "--no-build"],
            cwd=str(self.app_dir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if self._backend_proc.poll() is not None:
                out, err = self._backend_proc.communicate(timeout=2)
                raise RuntimeError(f"Backend exited early ({self._backend_proc.returncode}): {out}\n{err}")
            try:
                r = httpx.get(f"{backend_url}/health", timeout=1.0)
                if r.status_code == 200:
                    return backend_url
            except httpx.HTTPError:
                pass
            time.sleep(0.25)

        self.stop_backend()
        raise TimeoutError(f"Backend failed to respond on {backend_url}/health within 25s")

    def start_frontend(self, backend_url: str) -> str:
        self.stop_frontend()
        self.frontend_port = find_free_port()
        frontend_url = f"http://127.0.0.1:{self.frontend_port}"
        env = _sanitized_base_env()
        env["FRONTEND_PORT"] = str(self.frontend_port)
        env["VITE_API_PROXY_TARGET"] = backend_url

        npm = _npm_exe()
        self._frontend_proc = subprocess.Popen(
            [npm, "run", "preview", "--", "--host", "127.0.0.1", "--port", str(self.frontend_port), "--strictPort"],
            cwd=str(self.app_dir / "frontend"),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if self._frontend_proc.poll() is not None:
                out, err = self._frontend_proc.communicate(timeout=2)
                raise RuntimeError(f"Frontend exited early ({self._frontend_proc.returncode}): {out}\n{err}")
            try:
                r = httpx.get(frontend_url, timeout=1.0)
                if r.status_code == 200:
                    return frontend_url
            except httpx.HTTPError:
                pass
            time.sleep(0.25)

        self.stop_frontend()
        raise TimeoutError(f"Frontend failed to respond on {frontend_url} within 25s")

    @staticmethod
    def _kill_process_tree(proc: subprocess.Popen | None) -> None:
        if proc is None:
            return
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                    capture_output=True,
                    check=False,
                    timeout=10,
                )
            else:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        finally:
            try:
                proc.wait(timeout=5)
            except Exception:
                pass

    def stop_backend(self) -> None:
        if self._backend_proc is not None:
            self._kill_process_tree(self._backend_proc)
            self._backend_proc = None

    def stop_frontend(self) -> None:
        if self._frontend_proc is not None:
            self._kill_process_tree(self._frontend_proc)
            self._frontend_proc = None

    def stop_all(self) -> None:
        self.stop_frontend()
        self.stop_backend()
