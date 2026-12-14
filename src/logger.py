"""Logging utilities for Rustfinity AutoSolver."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path


class AutoSolverLogger:
    """Manages execution, success, and failure log files."""

    def __init__(self, logs_dir: Path) -> None:
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)

        self.execution_log_path = self.logs_dir / "execution.log"
        self.success_log_path = self.logs_dir / "success.log"
        self.failed_log_path = self.logs_dir / "failed.log"

        for path in (
            self.execution_log_path,
            self.success_log_path,
            self.failed_log_path,
        ):
            path.touch(exist_ok=True)

        self._logger = logging.getLogger(f"rustfinity_autosolver_{id(self)}")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False

        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
        file_handler = logging.FileHandler(self.execution_log_path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        self._logger.addHandler(file_handler)

    def info(self, message: str) -> None:
        """Write an informational message to execution.log."""
        self._logger.info(message)

    def warning(self, message: str) -> None:
        """Write a warning message to execution.log."""
        self._logger.warning(message)

    def error(self, message: str) -> None:
        """Write an error message to execution.log."""
        self._logger.error(message)

    def record_success(
        self,
        challenge_id: str,
        slug: str,
        status: str,
        duration_seconds: float,
        details: str = "",
    ) -> None:
        """Append a success entry to success.log and execution.log."""
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        line = (
            f"{timestamp} | {challenge_id} | {slug} | {status} | "
            f"{duration_seconds:.2f}s"
        )
        if details:
            line = f"{line} | {details}"
        with self.success_log_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        self.info(f"SUCCESS [{challenge_id} {slug}] status={status} {details}".strip())

    def record_failure(
        self,
        challenge_id: str,
        slug: str,
        reason: str,
        duration_seconds: float = 0.0,
    ) -> None:
        """Append a failure entry to failed.log and execution.log."""
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        sanitized_reason = " ".join(reason.strip().splitlines())[:1000]
        line = (
            f"{timestamp} | {challenge_id} | {slug} | FAILED | "
            f"{duration_seconds:.2f}s | {sanitized_reason}"
        )
        with self.failed_log_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        self.error(f"FAILED [{challenge_id} {slug}] {sanitized_reason}")
