"""Cargo formatting and test verification runner."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any

from .challenge_manager import Challenge, ChallengeManager
from .logger import AutoSolverLogger


class TestRunner:
    """Runs `cargo fmt` checks, test integrity checks, and `cargo test`."""

    def __init__(
        self,
        challenge_manager: ChallengeManager,
        logger: AutoSolverLogger,
        settings: dict[str, Any],
        cargo_target_dir: Path | None = None,
    ) -> None:
        self.challenge_manager = challenge_manager
        self.logger = logger
        self.cargo_timeout_seconds = int(settings.get("cargo_timeout_seconds", 180))
        self.auto_format_on_check_failure = bool(
            settings.get("auto_format_on_check_failure", True)
        )
        self.cargo_target_dir = Path(cargo_target_dir) if cargo_target_dir else None

    def run_checks(
        self,
        challenge: Challenge,
        baseline_test_checksums: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        Execute formatting check, optional auto-format, test integrity verification,
        and `cargo test`. Never reports a non-zero exit code as success.
        """
        challenge_dir = self.challenge_manager.get_challenge_dir(challenge)
        start = time.monotonic()

        if not (challenge_dir / "Cargo.toml").is_file():
            return {
                "challenge": challenge.slug,
                "format": "failed",
                "tests": "failed",
                "exit_code": 1,
                "tests_intact": False,
                "compiler_errors": f"Missing Cargo.toml in {challenge_dir}",
                "test_output": "",
                "duration_seconds": time.monotonic() - start,
            }

        # 1. Verify supplied tests were not modified or deleted.
        if baseline_test_checksums:
            intact, integrity_msg = self.challenge_manager.verify_test_integrity(
                challenge, baseline_test_checksums
            )
            if not intact:
                self.logger.error(f"[{challenge.id}-{challenge.slug}] {integrity_msg}")
                return {
                    "challenge": challenge.slug,
                    "format": "failed",
                    "tests": "failed",
                    "exit_code": 1,
                    "tests_intact": False,
                    "compiler_errors": integrity_msg,
                    "test_output": integrity_msg,
                    "duration_seconds": time.monotonic() - start,
                }

        # 2. Check formatting with `cargo fmt --check`, running `cargo fmt` if needed.
        fmt_ok, fmt_output = self._check_format(challenge_dir)
        format_status = "passed" if fmt_ok else "failed"

        # 3. Run `cargo test`.
        test_code, test_stdout, test_stderr = self._run_cargo(
            ["cargo", "test"], challenge_dir
        )
        combined_test_output = "\n".join(
            part for part in (test_stdout.strip(), test_stderr.strip()) if part
        )
        tests_status = "passed" if test_code == 0 else "failed"

        overall_exit = 0 if (test_code == 0 and fmt_ok) else (test_code or 1)
        compiler_errors = ""
        if overall_exit != 0:
            compiler_errors = self._extract_error_summary(fmt_output, combined_test_output)
            self.logger.warning(
                f"[{challenge.id}-{challenge.slug}] Checks failed "
                f"(fmt={format_status}, tests={tests_status}, exit={overall_exit})"
            )
        else:
            self.logger.info(
                f"[{challenge.id}-{challenge.slug}] Format and tests passed."
            )

        return {
            "challenge": challenge.slug,
            "format": format_status,
            "tests": tests_status,
            "exit_code": overall_exit,
            "tests_intact": True,
            "compiler_errors": compiler_errors,
            "test_output": combined_test_output,
            "duration_seconds": time.monotonic() - start,
        }

    def _check_format(self, challenge_dir: Path) -> tuple[bool, str]:
        """Run `cargo fmt --check`, optionally fixing formatting once via `cargo fmt`."""
        code, out, err = self._run_cargo(["cargo", "fmt", "--check"], challenge_dir)
        if code == 0:
            return True, ""

        if self.auto_format_on_check_failure:
            fmt_code, fmt_out, fmt_err = self._run_cargo(["cargo", "fmt"], challenge_dir)
            if fmt_code == 0:
                recheck_code, recheck_out, recheck_err = self._run_cargo(
                    ["cargo", "fmt", "--check"], challenge_dir
                )
                if recheck_code == 0:
                    return True, ""
                return False, f"{recheck_out}\n{recheck_err}".strip()
            return False, f"{fmt_out}\n{fmt_err}".strip()

        return False, f"{out}\n{err}".strip()

    def _run_cargo(self, cmd: list[str], cwd: Path) -> tuple[int, str, str]:
        """Execute a cargo command safely without a shell."""
        env = os.environ.copy()
        if self.cargo_target_dir:
            self.cargo_target_dir.mkdir(parents=True, exist_ok=True)
            env["CARGO_TARGET_DIR"] = str(self.cargo_target_dir)
        try:
            proc = subprocess.run(
                cmd,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=self.cargo_timeout_seconds,
                check=False,
                shell=False,
            )
            return proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired:
            return 124, "", f"Timed out running {' '.join(cmd)} after {self.cargo_timeout_seconds}s"
        except FileNotFoundError:
            return 127, "", "cargo binary not found."

    @staticmethod
    def _extract_error_summary(fmt_output: str, test_output: str) -> str:
        """Combine formatting and cargo test failure output concisely."""
        parts: list[str] = []
        if fmt_output.strip():
            parts.append("Formatting check failure:\n" + fmt_output.strip())
        if test_output.strip():
            parts.append("Cargo test output:\n" + test_output.strip())
        summary = "\n\n".join(parts)
        return summary[-8000:] if len(summary) > 8000 else summary
