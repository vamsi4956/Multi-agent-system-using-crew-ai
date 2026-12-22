"""Isolated Docker sandbox for executing generated code and pytest suites safely."""

from __future__ import annotations

import io
import logging
import re
import tarfile
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, Field

from agents.schemas import GeneratedFile, QAFailureItem, QAReport
from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


class SandboxError(RuntimeError):
    """Raised when sandbox execution setup or safety validation fails."""


class SandboxResult(BaseModel):
    """Outcome of executing generated tests inside the isolated Docker sandbox."""

    exit_code: int = 1
    passed: bool = False
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    total_tests: int = Field(default=0, ge=0)
    passed_count: int = Field(default=0, ge=0)
    failed_count: int = Field(default=0, ge=0)
    coverage_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    duration_seconds: float = 0.0
    failures: list[QAFailureItem] = Field(default_factory=list)
    mode: Literal["docker", "disabled"] = "docker"


def safe_resolve_relative_path(base_dir: Path, raw_path: str) -> Path:
    """Resolve a generated file path strictly inside ``base_dir`` (blocks traversal)."""
    normalized = raw_path.replace("\\", "/").strip()
    if not normalized or normalized.startswith("/") or ":" in normalized:
        raise SandboxError(f"Unsafe absolute or invalid generated file path: '{raw_path}'")

    pure = PurePosixPath(normalized)
    if any(part in ("..", "") for part in pure.parts):
        raise SandboxError(f"Path traversal detected in generated file path: '{raw_path}'")

    resolved_base = base_dir.resolve()
    target = (resolved_base / Path(*pure.parts)).resolve()
    try:
        target.relative_to(resolved_base)
    except ValueError as exc:
        raise SandboxError(f"Resolved path escapes workspace: '{raw_path}'") from exc
    return target


def materialize_files(base_dir: Path, files: Sequence[GeneratedFile]) -> list[Path]:
    """Write generated files safely into ``base_dir``."""
    base_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for item in files:
        target = safe_resolve_relative_path(base_dir, item.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item.content, encoding="utf-8")
        written.append(target)
    return written


def parse_pytest_output(stdout: str, stderr: str, exit_code: int) -> dict[str, Any]:
    """Extract test counts, coverage percentage, and structured failures from pytest output."""
    combined = f"{stdout}\n{stderr}"

    passed_match = re.search(r"(\d+)\s+passed", combined)
    failed_match = re.search(r"(\d+)\s+failed", combined)
    error_match = re.search(r"(\d+)\s+error", combined)

    passed_count = int(passed_match.group(1)) if passed_match else 0
    failed_count = (int(failed_match.group(1)) if failed_match else 0) + (
        int(error_match.group(1)) if error_match else 0
    )
    total_tests = passed_count + failed_count

    cov_match = re.search(r"TOTAL\s+\d+\s+\d+\s+(\d+(?:\.\d+)?)%", combined)
    coverage_pct = float(cov_match.group(1)) if cov_match else 0.0

    failures: list[QAFailureItem] = []
    for match in re.finditer(r"^(?:FAILED|ERROR)\s+([^\s]+)\s*-\s*(.+)$", combined, re.MULTILINE):
        test_ref = match.group(1).strip()
        message = match.group(2).strip()
        file_path, _, test_name = test_ref.partition("::")
        failures.append(
            QAFailureItem(
                test_name=test_name or test_ref,
                file_path=file_path,
                error_type="TestFailure",
                message=message,
                suggested_fix="Inspect the traceback and align implementation with acceptance criteria.",
            )
        )

    # Ensure non-zero exit without matched FAILED lines still provides feedback.
    if exit_code != 0 and not failures:
        snippet = (stderr.strip() or stdout.strip() or f"pytest exited with code {exit_code}")[-800:]
        failures.append(
            QAFailureItem(
                test_name="pytest_collection_or_runtime",
                error_type="ExecutionError",
                message=snippet,
                suggested_fix="Fix syntax errors, missing imports, or failing assertions.",
            )
        )

    return {
        "total_tests": total_tests,
        "passed_count": passed_count,
        "failed_count": failed_count,
        "coverage_pct": coverage_pct,
        "failures": failures,
    }


class DockerSandboxRunner:
    """Runs generated pytest suites exclusively inside resource-limited Docker containers."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        docker_client: Any | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._docker_client = docker_client

    @property
    def client(self) -> Any:
        """Lazily construct a Docker SDK client."""
        if self._docker_client is None:
            import docker

            self._docker_client = docker.from_env()
        return self._docker_client

    def build_container_kwargs(
        self,
        workspace_dir: Path,
        command: list[str],
        *,
        use_volume_mount: bool = False,
    ) -> dict[str, Any]:
        """Build hardened container options enforcing CPU, memory, PID, and network limits.

        By default we omit host bind-mounts and copy files via tar ``put_archive`` so
        sandbox execution works reliably from sibling containers on Windows/macOS/Linux.
        """
        nano_cpus = int(self.settings.sandbox_cpu_limit * 1_000_000_000)
        kwargs: dict[str, Any] = {
            "image": self.settings.sandbox_docker_image,
            "command": command,
            "working_dir": "/workspace",
            "network_disabled": self.settings.sandbox_network_disabled,
            "mem_limit": self.settings.sandbox_memory_limit,
            "nano_cpus": nano_cpus,
            "pids_limit": 128,
            "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges"],
            "environment": {
                "PYTHONPATH": "/workspace",
                "PYTHONDONTWRITEBYTECODE": "1",
                "HOME": "/tmp",
            },
            "detach": True,
        }
        if use_volume_mount:
            kwargs["volumes"] = {str(workspace_dir.resolve()): {"bind": "/workspace", "mode": "rw"}}
        return kwargs

    @staticmethod
    def _build_workspace_tar(workspace_dir: Path) -> bytes:
        """Archive workspace files into an in-memory tar readable/writable by uid 1000."""
        buf = io.BytesIO()
        resolved = workspace_dir.resolve()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            for path in sorted(resolved.rglob("*")):
                if not path.is_file():
                    continue
                arcname = str(path.relative_to(resolved)).replace("\\", "/")
                data = path.read_bytes()
                info = tarfile.TarInfo(name=arcname)
                info.size = len(data)
                info.mode = 0o644
                info.uid = 1000
                info.gid = 1000
                tf.addfile(info, io.BytesIO(data))
        return buf.getvalue()

    def run_pytest(
        self,
        files: Sequence[GeneratedFile],
        *,
        test_files: Sequence[GeneratedFile] = (),
        workspace_dir: Path | None = None,
    ) -> SandboxResult:
        """Materialize source + test files and execute pytest inside Docker."""
        if not self.settings.sandbox_enabled:
            return SandboxResult(
                exit_code=1,
                passed=False,
                mode="disabled",
                stderr=(
                    "Docker sandbox is disabled (SANDBOX_ENABLED=false). "
                    "Generated code is never executed directly on the host."
                ),
                failures=[
                    QAFailureItem(
                        test_name="sandbox_disabled",
                        error_type="ConfigurationError",
                        message="Enable SANDBOX_ENABLED=true with Docker to execute generated tests.",
                    )
                ],
            )

        all_files = [*files, *test_files]
        if workspace_dir is not None:
            materialize_files(workspace_dir, all_files)
            return self._execute_in_docker(workspace_dir)

        with tempfile.TemporaryDirectory(prefix="mas_sandbox_") as tmp:
            tmp_path = Path(tmp)
            materialize_files(tmp_path, all_files)
            return self._execute_in_docker(tmp_path)

    def _execute_in_docker(self, workspace_dir: Path) -> SandboxResult:
        command = [
            "pytest",
            "--tb=short",
            "-ra",
            "--cov=.",
            "--cov-report=term-missing",
        ]
        kwargs = self.build_container_kwargs(workspace_dir, command, use_volume_mount=False)
        container = None
        start = time.monotonic()
        timed_out = False
        exit_code = 1
        stdout = ""
        stderr = ""

        try:
            create_kwargs = {k: v for k, v in kwargs.items() if k != "detach"}
            container = self.client.containers.create(**create_kwargs)
            archive_bytes = self._build_workspace_tar(workspace_dir)
            container.put_archive("/workspace", archive_bytes)
            container.start()
            try:
                wait_result = container.wait(timeout=self.settings.sandbox_timeout_seconds)
                exit_code = int(wait_result.get("StatusCode", 1))
            except Exception:
                timed_out = True
                exit_code = 124
                try:
                    container.kill()
                except Exception:
                    pass

            try:
                stdout = container.logs(stdout=True, stderr=False).decode("utf-8", errors="replace")
                stderr = container.logs(stdout=False, stderr=True).decode("utf-8", errors="replace")
            except Exception:
                stdout = ""
                stderr = ""
        except Exception as exc:
            duration = round(time.monotonic() - start, 3)
            logger.error("Docker sandbox execution failed: %s", exc)
            return SandboxResult(
                exit_code=1,
                passed=False,
                stderr=str(exc),
                duration_seconds=duration,
                mode="docker",
                failures=[
                    QAFailureItem(
                        test_name="docker_sandbox_error",
                        error_type=type(exc).__name__,
                        message=str(exc),
                        suggested_fix="Ensure Docker daemon is running and sandbox image is available.",
                    )
                ],
            )
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except Exception:
                    logger.warning("Failed to remove sandbox container.")

        duration = round(time.monotonic() - start, 3)
        if timed_out:
            stderr = f"{stderr}\nSandbox execution timed out after {self.settings.sandbox_timeout_seconds}s.".strip()

        parsed = parse_pytest_output(stdout, stderr, exit_code)
        passed = (not timed_out) and exit_code == 0 and parsed["total_tests"] > 0

        return SandboxResult(
            exit_code=exit_code,
            passed=passed,
            stdout=stdout,
            stderr=stderr,
            timed_out=timed_out,
            total_tests=parsed["total_tests"],
            passed_count=parsed["passed_count"],
            failed_count=parsed["failed_count"],
            coverage_pct=parsed["coverage_pct"],
            duration_seconds=duration,
            failures=parsed["failures"],
            mode="docker",
        )

    @staticmethod
    def to_qa_report(result: SandboxResult) -> QAReport:
        """Convert a SandboxResult into the structured QAReport sent to the Developer agent."""
        logs = "\n".join(part for part in (result.stdout.strip(), result.stderr.strip()) if part)
        return QAReport(
            passed=result.passed,
            total_tests=result.total_tests,
            passed_count=result.passed_count,
            failed_count=result.failed_count,
            coverage_pct=result.coverage_pct,
            logs=logs[-8000:],
            failures=result.failures,
        )
