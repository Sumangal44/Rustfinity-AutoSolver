"""Rustfinity CLI submission manager with explicit approval and confirmation."""

from __future__ import annotations

import base64
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .challenge_manager import Challenge
from .logger import AutoSolverLogger

MANUAL_APPROVAL = "MANUAL_APPROVAL"
AUTO_SUBMIT_AFTER_TESTS = "AUTO_SUBMIT_AFTER_TESTS"


@dataclass
class SubmissionResult:
    """Represents the verified outcome of a submission attempt."""

    status: str  # TEST_PASSED | SUBMISSION_PENDING | SUBMITTED | FAILED
    executed: bool
    confirmed_online: bool
    authenticated: bool
    submission_url: str
    output: str
    error: str = ""


class SubmissionManager:
    """Handles safe, verified submission via the official Rustfinity CLI."""

    def __init__(
        self,
        logger: AutoSolverLogger,
        settings: dict[str, Any],
        rustfinity_bin: str = "rustfinity",
    ) -> None:
        self.logger = logger
        self.rustfinity_bin = rustfinity_bin
        self.default_mode = str(settings.get("default_mode", MANUAL_APPROVAL))
        self.auto_submit = bool(settings.get("auto_submit", False))
        self.timeout_seconds = int(settings.get("command_timeout_seconds", 60))
        self.base_url = str(
            settings.get(
                "rustfinity_base_url",
                "https://www.rustfinity.com/practice/rust/challenges",
            )
        ).rstrip("/")
        self._cached_auth: tuple[bool, str] | None = None

    def check_auth_status(self, use_cache: bool = True) -> tuple[bool, str]:
        """Run `rustfinity whoami` to inspect CLI authentication state."""
        if use_cache and self._cached_auth is not None:
            return self._cached_auth
        try:
            proc = subprocess.run(
                [self.rustfinity_bin, "whoami"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
                shell=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            return False, f"Failed to check rustfinity auth: {exc}"

        output = "\n".join(
            part for part in (proc.stdout.strip(), proc.stderr.strip()) if part
        )
        lower = output.lower()
        if proc.returncode != 0 or "not logged in" in lower or not output:
            result = (
                False,
                output or "Not logged in. Run `rustfinity login` to authenticate.",
            )
        else:
            result = (True, output)
        self._cached_auth = result
        return result

    def build_submission_url(self, challenge: Challenge, source_file: Path) -> str:
        """Build the official Rustfinity browser submission URL matching `rustfinity submit`."""
        code = source_file.read_text(encoding="utf-8")
        encoded_b64 = base64.b64encode(code.encode("utf-8")).decode("ascii")
        encoded_query = urllib.parse.quote(encoded_b64, safe="")
        return f"{self.base_url}/{challenge.slug}/description?code={encoded_query}"

    def submit_challenge(
        self,
        challenge: Challenge,
        challenge_dir: Path,
        test_result: dict[str, Any],
        mode: str = MANUAL_APPROVAL,
        non_interactive: bool = False,
    ) -> SubmissionResult:
        """
        Execute `rustfinity submit` ONLY when local tests passed and never report
        unconfirmed browser submissions as `SUBMITTED`.
        """
        if (
            test_result.get("exit_code") != 0
            or test_result.get("tests") != "passed"
            or test_result.get("format") != "passed"
            or not test_result.get("tests_intact", True)
        ):
            msg = "Refusing submission: local formatting/tests did not pass cleanly."
            self.logger.error(f"[{challenge.id}-{challenge.slug}] {msg}")
            return SubmissionResult(
                status="FAILED",
                executed=False,
                confirmed_online=False,
                authenticated=False,
                submission_url="",
                output="",
                error=msg,
            )

        cargo_toml = challenge_dir / "Cargo.toml"
        lib_rs = challenge_dir / "src" / "lib.rs"
        main_rs = challenge_dir / "src" / "main.rs"
        source_file = lib_rs if lib_rs.is_file() else main_rs

        if not cargo_toml.is_file() or not source_file.is_file():
            msg = f"Invalid challenge directory for submission: {challenge_dir}"
            self.logger.error(f"[{challenge.id}-{challenge.slug}] {msg}")
            return SubmissionResult(
                status="FAILED",
                executed=False,
                confirmed_online=False,
                authenticated=False,
                submission_url="",
                output="",
                error=msg,
            )

        submission_url = self.build_submission_url(challenge, source_file)
        effective_mode = mode
        if mode == AUTO_SUBMIT_AFTER_TESTS and not self.auto_submit:
            # Explicit CLI flag `--mode auto` enables AUTO_SUBMIT_AFTER_TESTS for that run,
            # while config keeps AUTO_SUBMIT disabled by default.
            effective_mode = AUTO_SUBMIT_AFTER_TESTS

        if effective_mode == MANUAL_APPROVAL and (non_interactive or not sys.stdin.isatty()):
            self.logger.info(
                f"[{challenge.id}-{challenge.slug}] Non-interactive session in MANUAL_APPROVAL mode; "
                "marking SUBMISSION_PENDING without opening browser."
            )
            return SubmissionResult(
                status="SUBMISSION_PENDING",
                executed=False,
                confirmed_online=False,
                authenticated=False,
                submission_url=submission_url,
                output="Manual approval deferred (non-interactive mode).",
            )

        if effective_mode == MANUAL_APPROVAL:
            print("\n" + "-" * 60)
            print(f"Ready to submit: {challenge.id} - {challenge.title} ({challenge.slug})")
            print("Note: `rustfinity submit` opens the official Rustfinity challenge page")
            print("in your browser with your solution pre-filled for online verification.")
            try:
                approve = (
                    input(
                        "Action [y=open browser / a=already submitted (skip future) / N=defer]: "
                    )
                    .strip()
                    .lower()
                )
            except EOFError:
                approve = "n"

            if approve in {"a", "already", "submitted"}:
                return SubmissionResult(
                    status="SUBMITTED",
                    executed=False,
                    confirmed_online=True,
                    authenticated=False,
                    submission_url=submission_url,
                    output="Marked already submitted online by user (skipped opening).",
                )

            if approve not in {"y", "yes"}:
                return SubmissionResult(
                    status="SUBMISSION_PENDING",
                    executed=False,
                    confirmed_online=False,
                    authenticated=False,
                    submission_url=submission_url,
                    output="Submission deferred by user.",
                )

        authenticated = False

        # `rustfinity submit` uses the current directory basename as the challenge slug
        # and reads `./src/lib.rs`. Stage a temporary `<verified-slug>/src/lib.rs`
        # so the numbered directory `01-printing-hello-world` maps to `printing-hello-world`.
        with tempfile.TemporaryDirectory(prefix="rf-submit-") as temp_root:
            staged_dir = Path(temp_root) / challenge.slug
            staged_src = staged_dir / "src"
            staged_src.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_file, staged_src / "lib.rs")

            try:
                proc = subprocess.run(
                    [self.rustfinity_bin, "submit"],
                    cwd=staged_dir,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                    check=False,
                    shell=False,
                )
            except subprocess.TimeoutExpired:
                err = f"`rustfinity submit` timed out after {self.timeout_seconds}s."
                self.logger.error(f"[{challenge.id}-{challenge.slug}] {err}")
                return SubmissionResult(
                    status="SUBMISSION_PENDING",
                    executed=False,
                    confirmed_online=False,
                    authenticated=authenticated,
                    submission_url=submission_url,
                    output="",
                    error=err,
                )
            except OSError as exc:
                err = f"Failed to execute `rustfinity submit`: {exc}"
                self.logger.error(f"[{challenge.id}-{challenge.slug}] {err}")
                return SubmissionResult(
                    status="SUBMISSION_PENDING",
                    executed=False,
                    confirmed_online=False,
                    authenticated=authenticated,
                    submission_url=submission_url,
                    output="",
                    error=err,
                )

        cmd_output = "\n".join(
            part for part in (proc.stdout.strip(), proc.stderr.strip()) if part
        )

        if proc.returncode != 0:
            err = cmd_output or f"`rustfinity submit` exited with code {proc.returncode}"
            self.logger.warning(f"[{challenge.id}-{challenge.slug}] {err}")
            return SubmissionResult(
                status="SUBMISSION_PENDING",
                executed=True,
                confirmed_online=False,
                authenticated=authenticated,
                submission_url=submission_url,
                output=cmd_output,
                error=err,
            )

        # Distinguish CLI execution (opening the browser) from confirmed online acceptance.
        self.logger.info(
            f"[{challenge.id}-{challenge.slug}] Executed `rustfinity submit` "
            f"(browser submission page opened: {self.base_url}/{challenge.slug}/description)"
        )

        if effective_mode == MANUAL_APPROVAL and sys.stdin.isatty():
            print(f"\nOfficial submission page opened for `{challenge.slug}`:")
            print(f"  {self.base_url}/{challenge.slug}/description")
            if not authenticated:
                print(
                    "If prompted on rustfinity.com, sign in and click Submit in your browser."
                )
            try:
                confirmed = input(
                    "Did Rustfinity confirm online acceptance of your submission? [y/N]: "
                ).strip().lower()
            except EOFError:
                confirmed = "n"

            if confirmed in {"y", "yes"}:
                return SubmissionResult(
                    status="SUBMITTED",
                    executed=True,
                    confirmed_online=True,
                    authenticated=authenticated,
                    submission_url=submission_url,
                    output=cmd_output or "Submission opened and confirmed online by user.",
                )

        return SubmissionResult(
            status="SUBMISSION_PENDING",
            executed=True,
            confirmed_online=False,
            authenticated=authenticated,
            submission_url=submission_url,
            output=(
                cmd_output
                or "Browser submission page opened; awaiting online acceptance confirmation."
            ),
        )
