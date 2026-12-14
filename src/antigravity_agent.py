"""Google Antigravity CLI integration for headless and manual Rust solving."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .challenge_manager import Challenge
from .logger import AutoSolverLogger


@dataclass
class AgentResult:
    """Structured outcome of an Antigravity agent execution."""

    success: bool
    mode_used: str
    exit_code: int
    conversation_id: str = ""
    duration_seconds: float = 0.0
    response: str = ""
    error: str = ""
    raw_stdout: str = ""
    raw_stderr: str = ""


class AntigravityAgent:
    """Launches Google Antigravity CLI (`agy`) safely to solve or repair challenges."""

    def __init__(
        self,
        prompts_dir: Path,
        logger: AutoSolverLogger,
        settings: dict[str, Any],
        cargo_target_dir: Path | None = None,
    ) -> None:
        self.prompts_dir = Path(prompts_dir)
        self.logger = logger
        self.settings = settings
        self.binary_name = str(settings.get("binary", "agy"))
        self.mode = str(settings.get("mode", "accept-edits"))
        self.effort = str(settings.get("effort", "low"))
        raw_efforts = settings.get("repair_efforts", ["low", "medium", "high"])
        self.repair_efforts = [str(x) for x in raw_efforts] if raw_efforts else [self.effort]
        self.dangerously_skip_permissions = bool(
            settings.get("dangerously_skip_permissions", True)
        )
        self.output_format = str(settings.get("output_format", "json"))
        self.timeout_seconds = int(settings.get("timeout_seconds", 300))
        self.print_timeout = str(settings.get("print_timeout", "240s"))
        self.disable_slash_commands = bool(settings.get("disable_slash_commands", True))
        self.fallback_manual_mode = bool(settings.get("fallback_manual_mode", True))
        self.cargo_target_dir = Path(cargo_target_dir) if cargo_target_dir else None

    def resolve_binary(self) -> str | None:
        """Locate the `agy` CLI executable safely."""
        found = shutil.which(self.binary_name)
        if found:
            return found
        fallback = Path.home() / ".local" / "bin" / self.binary_name
        if fallback.is_file() and os.access(fallback, os.X_OK):
            return str(fallback)
        return None

    def check_environment(self) -> tuple[bool, str]:
        """Verify `agy` is installed and authenticated for headless operation."""
        binary = self.resolve_binary()
        if not binary:
            return False, f"Antigravity CLI ({self.binary_name}) not found in PATH or ~/.local/bin."

        try:
            ver_proc = subprocess.run(
                [binary, "--version"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                shell=False,
            )
            if ver_proc.returncode != 0:
                return False, f"Failed to run {binary} --version: {ver_proc.stderr.strip()}"
            version = ver_proc.stdout.strip() or "unknown"

            auth_proc = subprocess.run(
                [binary, "login", "--status"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                shell=False,
            )
            auth_out = (auth_proc.stdout or auth_proc.stderr).strip()
            if auth_proc.returncode != 0:
                return (
                    False,
                    f"Antigravity CLI ({version}) is not authenticated: {auth_out}. "
                    "Run `agy login` first.",
                )
            return True, f"agy {version} ({auth_out})"
        except subprocess.TimeoutExpired:
            return False, "Timed out checking Antigravity CLI status."
        except OSError as exc:
            return False, f"Error invoking Antigravity CLI: {exc}"

    def build_prompt(
        self,
        challenge: Challenge,
        challenge_info: dict[str, Any],
        repair_errors: str = "",
        attempt: int = 1,
    ) -> str:
        """Build the challenge-specific solver or repair prompt."""
        master_path = self.prompts_dir / "master_prompt.md"
        solver_path = self.prompts_dir / "rust_solver.md"

        master_text = (
            master_path.read_text(encoding="utf-8").strip()
            if master_path.is_file()
            else ""
        )
        solver_text = (
            solver_path.read_text(encoding="utf-8").strip()
            if solver_path.is_file()
            else ""
        )

        sections = [
            solver_text,
            "---",
            master_text,
            "---",
            f"Challenge #{challenge.id}: {challenge.title}",
            f"Module: {challenge.module}",
            f"Verified Slug: {challenge.slug}",
            f"Working Directory: {challenge_info.get('path', '')}",
            f"Attempt: {attempt}",
            "",
            "### description.md",
            challenge_info.get("description", "").strip(),
            "",
            "### Cargo.toml",
            "```toml",
            challenge_info.get("cargo_toml", "").strip(),
            "```",
        ]

        for rel_path, content in challenge_info.get("source_files", {}).items():
            sections.extend(
                [
                    "",
                    f"### {rel_path}",
                    "```rust",
                    content.rstrip(),
                    "```",
                ]
            )

        for rel_path, content in challenge_info.get("test_files", {}).items():
            sections.extend(
                [
                    "",
                    f"### {rel_path} (DO NOT MODIFY)",
                    "```rust",
                    content.rstrip(),
                    "```",
                ]
            )

        if repair_errors.strip():
            sections.extend(
                [
                    "",
                    "### REPAIR REQUIRED (Previous attempt failed checks)",
                    "Fix the implementation in `src/` based on the exact compiler/test errors below. Do NOT modify `tests/`.",
                    "```text",
                    repair_errors.strip(),
                    "```",
                ]
            )

        return "\n".join(sections).strip() + "\n"

    def solve_challenge(
        self,
        challenge: Challenge,
        challenge_dir: Path,
        challenge_info: dict[str, Any],
        repair_errors: str = "",
        attempt: int = 1,
    ) -> AgentResult:
        """Run Antigravity CLI headlessly (or manual fallback if configured)."""
        prompt = self.build_prompt(
            challenge=challenge,
            challenge_info=challenge_info,
            repair_errors=repair_errors,
            attempt=attempt,
        )

        binary = self.resolve_binary()
        if not binary:
            msg = f"Antigravity CLI ({self.binary_name}) not found."
            self.logger.error(msg)
            if self.fallback_manual_mode:
                return self._manual_mode_fallback(challenge, challenge_dir, prompt, msg)
            return AgentResult(success=False, mode_used="headless", exit_code=127, error=msg)

        effort_idx = min(max(attempt - 1, 0), len(self.repair_efforts) - 1)
        effort = self.repair_efforts[effort_idx] if self.repair_efforts else self.effort

        cmd = [
            binary,
            "-p",
            prompt,
            "--mode",
            self.mode,
            "--effort",
            effort,
            "--output-format",
            self.output_format,
            "--print-timeout",
            self.print_timeout,
        ]
        if self.dangerously_skip_permissions:
            cmd.append("--dangerously-skip-permissions")
        if self.disable_slash_commands:
            cmd.append("--disable-slash-commands")

        env = os.environ.copy()
        if self.cargo_target_dir:
            self.cargo_target_dir.mkdir(parents=True, exist_ok=True)
            env["CARGO_TARGET_DIR"] = str(self.cargo_target_dir)

        self.logger.info(
            f"Launching Antigravity headless agent for {challenge.id}-{challenge.slug} "
            f"(attempt={attempt}, effort={effort}, cwd={challenge_dir})"
        )

        start = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                cwd=challenge_dir,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            elapsed = time.monotonic() - start
            err = f"Antigravity timed out after {self.timeout_seconds}s."
            self.logger.error(f"[{challenge.id}-{challenge.slug}] {err}")
            return AgentResult(
                success=False,
                mode_used="headless",
                exit_code=124,
                duration_seconds=elapsed,
                error=err,
                raw_stdout=(exc.stdout or "") if isinstance(exc.stdout, str) else "",
                raw_stderr=(exc.stderr or "") if isinstance(exc.stderr, str) else "",
            )
        except OSError as exc:
            elapsed = time.monotonic() - start
            err = f"Failed to execute Antigravity CLI: {exc}"
            self.logger.error(f"[{challenge.id}-{challenge.slug}] {err}")
            return AgentResult(
                success=False,
                mode_used="headless",
                exit_code=1,
                duration_seconds=elapsed,
                error=err,
            )

        elapsed = time.monotonic() - start
        stdout = proc.stdout.strip()
        stderr = proc.stderr.strip()

        if "authentication required" in stderr.lower() or "authentication required" in stdout.lower():
            err = "Antigravity CLI authentication required. Run `agy login`."
            self.logger.error(err)
            if self.fallback_manual_mode:
                return self._manual_mode_fallback(challenge, challenge_dir, prompt, err)
            return AgentResult(
                success=False,
                mode_used="headless",
                exit_code=proc.returncode or 1,
                duration_seconds=elapsed,
                error=err,
                raw_stdout=stdout,
                raw_stderr=stderr,
            )

        parsed = self._parse_json_output(stdout) if self.output_format == "json" else None
        if parsed is not None:
            status = str(parsed.get("status", "")).upper()
            conv_id = str(parsed.get("conversation_id", ""))
            response_text = str(parsed.get("response", ""))
            agent_error = str(parsed.get("error", ""))
            duration = float(parsed.get("duration_seconds") or elapsed)

            is_ok = proc.returncode == 0 and status == "SUCCESS" and not agent_error
            if not is_ok:
                err_msg = agent_error or stderr or f"Agent status={status}, exit={proc.returncode}"
                self.logger.warning(
                    f"[{challenge.id}-{challenge.slug}] Antigravity unsuccessful: {err_msg}"
                )
                return AgentResult(
                    success=False,
                    mode_used="headless",
                    exit_code=proc.returncode,
                    conversation_id=conv_id,
                    duration_seconds=duration,
                    response=response_text,
                    error=err_msg,
                    raw_stdout=stdout,
                    raw_stderr=stderr,
                )

            self.logger.info(
                f"[{challenge.id}-{challenge.slug}] Antigravity completed "
                f"(conversation_id={conv_id}, duration={duration:.2f}s)"
            )
            return AgentResult(
                success=True,
                mode_used="headless",
                exit_code=0,
                conversation_id=conv_id,
                duration_seconds=duration,
                response=response_text,
                raw_stdout=stdout,
                raw_stderr=stderr,
            )

        # Fallback for non-JSON output or malformed JSON
        if proc.returncode != 0:
            err_msg = stderr or stdout or f"agy exited with code {proc.returncode}"
            self.logger.warning(f"[{challenge.id}-{challenge.slug}] {err_msg}")
            return AgentResult(
                success=False,
                mode_used="headless",
                exit_code=proc.returncode,
                duration_seconds=elapsed,
                response=stdout,
                error=err_msg,
                raw_stdout=stdout,
                raw_stderr=stderr,
            )

        return AgentResult(
            success=True,
            mode_used="headless",
            exit_code=0,
            duration_seconds=elapsed,
            response=stdout,
            raw_stdout=stdout,
            raw_stderr=stderr,
        )

    @staticmethod
    def _parse_json_output(stdout: str) -> dict[str, Any] | None:
        """Parse JSON envelope from `agy --output-format json`."""
        if not stdout:
            return None
        try:
            data = json.loads(stdout)
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            for line in reversed(stdout.splitlines()):
                line = line.strip()
                if line.startswith("{") and line.endswith("}"):
                    try:
                        data = json.loads(line)
                        return data if isinstance(data, dict) else None
                    except json.JSONDecodeError:
                        continue
            return None

    def _manual_mode_fallback(
        self,
        challenge: Challenge,
        challenge_dir: Path,
        prompt: str,
        reason: str,
    ) -> AgentResult:
        """Allow manual solving in Antigravity IDE when headless CLI is unavailable."""
        if not sys.stdin.isatty():
            return AgentResult(
                success=False,
                mode_used="manual",
                exit_code=1,
                error=f"Headless Antigravity unavailable ({reason}) and no interactive TTY for manual fallback.",
            )

        prompt_file = challenge_dir / ".autosolver_prompt.md"
        prompt_file.write_text(prompt, encoding="utf-8")

        print("\n" + "=" * 60)
        print(f"MANUAL ANTIGRAVITY MODE: {challenge.id} - {challenge.title}")
        print(f"Reason: {reason}")
        print(f"Challenge directory: {challenge_dir}")
        print(f"Prompt saved to    : {prompt_file}")
        print("Solve the challenge in Antigravity/VS Code, then press Enter to run tests.")
        print("Type 'skip' to skip this challenge or 'abort' to stop.")
        print("=" * 60)

        try:
            choice = input("Action [Enter=continue / skip / abort]: ").strip().lower()
        except EOFError:
            return AgentResult(
                success=False,
                mode_used="manual",
                exit_code=1,
                error="Manual fallback aborted on EOF.",
            )

        if choice in {"skip", "abort"}:
            return AgentResult(
                success=False,
                mode_used="manual",
                exit_code=1,
                error=f"User chose '{choice}' in manual Antigravity mode.",
            )

        return AgentResult(
            success=True,
            mode_used="manual",
            exit_code=0,
            response="Manual Antigravity solution provided by user.",
        )
