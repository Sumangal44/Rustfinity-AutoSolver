"""Main CLI orchestrator for Rustfinity AutoSolver."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .antigravity_agent import AntigravityAgent
from .challenge_manager import Challenge, ChallengeManager
from .logger import AutoSolverLogger
from .progress_tracker import ProgressTracker, SOLVED_STATES
from .submission_manager import (
    AUTO_SUBMIT_AFTER_TESTS,
    MANUAL_APPROVAL,
    SubmissionManager,
)
from .test_runner import TestRunner


def resolve_project_root() -> Path:
    """Return the repository root directory."""
    return Path(__file__).resolve().parent.parent


def load_settings(settings_path: Path) -> dict[str, Any]:
    """Load settings.json with validation."""
    if not settings_path.is_file():
        raise FileNotFoundError(f"Missing settings file: {settings_path}")
    return json.loads(settings_path.read_text(encoding="utf-8"))


def check_required_tools(
    agent: AntigravityAgent,
    deep: bool = False,
) -> tuple[bool, list[str]]:
    """Verify rustc, cargo, rustfinity, agy, and python3 are available."""
    messages: list[str] = []
    all_ok = True

    messages.append(f"python3: {sys.version.split()[0]}")

    for tool, args in (
        ("rustc", ["--version"]),
        ("cargo", ["--version"]),
    ):
        binary = shutil.which(tool)
        if not binary:
            all_ok = False
            messages.append(f"{tool}: NOT FOUND")
            continue
        try:
            proc = subprocess.run(
                [binary, *args],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                shell=False,
            )
            if proc.returncode == 0:
                messages.append(f"{tool}: {proc.stdout.strip()}")
            else:
                all_ok = False
                err = (proc.stderr or proc.stdout).strip()
                messages.append(f"{tool}: ERROR ({err})")
        except (subprocess.TimeoutExpired, OSError) as exc:
            all_ok = False
            messages.append(f"{tool}: ERROR ({exc})")

    rf_bin = shutil.which("rustfinity")
    if not rf_bin:
        all_ok = False
        messages.append("rustfinity: NOT FOUND")
    elif deep:
        try:
            proc = subprocess.run(
                [rf_bin, "--version"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                shell=False,
            )
            if proc.returncode == 0:
                messages.append(f"rustfinity: {proc.stdout.strip()}")
            else:
                all_ok = False
                messages.append(
                    f"rustfinity: ERROR ({(proc.stderr or proc.stdout).strip()})"
                )
        except (subprocess.TimeoutExpired, OSError) as exc:
            all_ok = False
            messages.append(f"rustfinity: ERROR ({exc})")
    else:
        messages.append(f"rustfinity: {rf_bin} (present)")

    if deep:
        agy_ok, agy_msg = agent.check_environment()
        if agy_ok:
            messages.append(f"agy: {agy_msg}")
        else:
            messages.append(f"agy: WARNING - {agy_msg}")
            if not agent.fallback_manual_mode:
                all_ok = False
    else:
        agy_bin = agent.resolve_binary()
        if agy_bin:
            messages.append(f"agy: {agy_bin} (present)")
        else:
            messages.append("agy: WARNING - binary not found")
            if not agent.fallback_manual_mode:
                all_ok = False

    return all_ok, messages


def resolve_confirm_targets(
    challenges: list[Challenge],
    spec: str,
) -> list[Challenge]:
    """Parse a single filter, comma list, or numeric range (e.g. 01-10 or 01..10)."""
    targets: list[Challenge] = []
    seen: set[str] = set()
    for token in (part.strip() for part in spec.split(",") if part.strip()):
        matched: list[Challenge] = []
        range_sep = ".." if ".." in token else ("-" if token.replace("-", "").isdigit() and "-" in token else "")
        if range_sep:
            left, right = token.split(range_sep, 1)
            if left.strip().isdigit() and right.strip().isdigit():
                lo, hi = int(left.strip()), int(right.strip())
                matched = [c for c in challenges if lo <= c.number <= hi]
        if not matched:
            matched = select_challenges(challenges, challenge_filter=token)
        for ch in matched:
            if ch.slug not in seen:
                seen.add(ch.slug)
                targets.append(ch)
    return targets


def select_challenges(
    challenges: list[Challenge],
    challenge_filter: str | None = None,
    start: int = 1,
    end: int | None = None,
    limit: int | None = None,
) -> list[Challenge]:
    """Filter challenges while preserving their exact canonical sequence."""
    selected = challenges
    if challenge_filter:
        needle = challenge_filter.strip().lower()
        selected = [
            c
            for c in selected
            if c.id.lower() == needle
            or str(c.number) == needle
            or c.slug.lower() == needle
            or c.dir_name.lower() == needle
        ]
        if not selected:
            raise ValueError(f"No challenge matched filter: {challenge_filter!r}")
        return selected

    selected = [c for c in selected if c.number >= start]
    if end is not None:
        selected = [c for c in selected if c.number <= end]
    if limit is not None:
        selected = selected[:limit]
    return selected


def run_pipeline(args: argparse.Namespace) -> int:
    """Execute the sequential Rustfinity AutoSolver workflow."""
    root = resolve_project_root()
    settings = load_settings(root / "config" / "settings.json")
    paths_cfg = settings.get("paths", {})

    challenges_dir = root / paths_cfg.get("challenges_dir", "challenges")
    prompts_dir = root / paths_cfg.get("prompts_dir", "prompts")
    logs_dir = root / paths_cfg.get("logs_dir", "logs")
    progress_file = root / paths_cfg.get("progress_file", "reports/progress.json")
    final_report_file = root / paths_cfg.get("final_report_file", "reports/final-report.md")
    challenges_config_path = root / "config" / "challenges.json"

    if args.track:
        track_slug = args.track.strip().lower()
        challenges_config_path = root / "config" / f"track-{track_slug}.json"
        challenges_dir = challenges_dir / f"track-{track_slug}"
        progress_file = progress_file.parent / f"progress-{track_slug}.json"
        final_report_file = final_report_file.parent / f"final-report-{track_slug}.md"

    if args.challenges_config:
        challenges_config_path = Path(args.challenges_config)
        if not challenges_config_path.is_absolute():
            challenges_config_path = root / challenges_config_path

    logger = AutoSolverLogger(logs_dir)
    challenge_mgr = ChallengeManager(
        project_root=root,
        challenges_config_path=challenges_config_path,
        challenges_dir=challenges_dir,
    )
    challenges = challenge_mgr.load_challenges()
    tracker = ProgressTracker(progress_file, final_report_file, challenges)

    testing_cfg = dict(settings.get("testing", {}))
    shared_target_rel = testing_cfg.get("shared_target_dir")
    shared_target_dir = (
        (root / str(shared_target_rel)) if shared_target_rel else None
    )

    agent = AntigravityAgent(
        prompts_dir,
        logger,
        settings.get("agent", {}),
        cargo_target_dir=shared_target_dir,
    )
    test_runner = TestRunner(
        challenge_mgr,
        logger,
        testing_cfg,
        cargo_target_dir=shared_target_dir,
    )
    submission_mgr = SubmissionManager(logger, settings.get("submission", {}))

    if args.status:
        print(tracker.render_dashboard())
        return 0

    if args.report_only:
        report_path = tracker.generate_final_report()
        print(f"Final report written to: {report_path}")
        return 0

    if args.confirm_submitted:
        targets = resolve_confirm_targets(challenges, args.confirm_submitted)
        confirmed_names: list[str] = []
        for target in targets:
            entry = tracker.get_entry(target.slug)
            if entry["status"] not in {"TEST_PASSED", "SUBMISSION_PENDING", "SUBMITTED"}:
                print(
                    f"Cannot confirm submission for {target.id}-{target.slug}: "
                    f"current status is {entry['status']} (must pass tests first)."
                )
                return 1
            tracker.update_challenge(
                target.slug,
                "SUBMITTED",
                submission_status="confirmed",
                confirmed_online=True,
            )
            logger.record_success(
                target.id,
                target.slug,
                "SUBMITTED",
                float(entry.get("duration_seconds", 0.0)),
                "Confirmed online by user via --confirm-submitted",
            )
            confirmed_names.append(f"{target.id}-{target.slug}")
        tracker.generate_final_report()
        print(f"Confirmed online submission ({len(confirmed_names)}): {', '.join(confirmed_names)}")
        return 0

    if args.check_env:
        ok, tool_lines = check_required_tools(agent, deep=True)
        for line in tool_lines:
            print(line)
        return 0 if ok else 1

    if args.verify_slugs or settings.get("execution", {}).get("verify_slugs_via_sitemap", False):
        sitemap_url = settings.get("execution", {}).get(
            "sitemap_url", "https://www.rustfinity.com/sitemap.xml"
        )
        all_valid, missing = challenge_mgr.verify_slugs_against_sitemap(
            challenges, sitemap_url=sitemap_url
        )
        if not all_valid:
            msg = f"Missing slugs in Rustfinity sitemap: {missing}"
            logger.error(msg)
            print(msg, file=sys.stderr)
            return 1
        logger.info("Verified all 76 challenge slugs against Rustfinity sitemap.")

    mode = AUTO_SUBMIT_AFTER_TESTS if args.mode == "auto" else MANUAL_APPROVAL
    max_repair_attempts = int(settings.get("testing", {}).get("max_repair_attempts", 3))
    continue_on_failure = bool(
        settings.get("execution", {}).get("continue_on_failure", True)
    )

    selected = select_challenges(
        challenges,
        challenge_filter=args.challenge,
        start=args.start,
        end=args.end,
        limit=args.limit,
    )

    # First check completed challenges before running slower environment/download steps.
    already_completed: list[Challenge] = []
    pending_work: list[Challenge] = []
    for ch in selected:
        prev_status = tracker.get_entry(ch.slug)["status"]
        if prev_status in SOLVED_STATES and not args.force:
            if args.retry_submit and prev_status in {"TEST_PASSED", "SUBMISSION_PENDING"}:
                pending_work.append(ch)
            else:
                already_completed.append(ch)
        else:
            pending_work.append(ch)

    if already_completed:
        ids_preview = ", ".join(c.id for c in already_completed[:10])
        if len(already_completed) > 10:
            ids_preview += f", ... (+{len(already_completed) - 10} more)"
        msg = f"Skipped {len(already_completed)} already completed challenge(s): {ids_preview}"
        logger.info(msg)
        print(msg)

    if not pending_work:
        print(
            tracker.render_dashboard(
                current_challenge=None,
                agent_status="All selected challenges already completed",
                test_status="passed",
                submission_status="up to date",
            )
        )
        tracker.generate_final_report()
        return 0

    env_ok, tool_lines = check_required_tools(agent, deep=False)
    for line in tool_lines:
        logger.info(f"ENV | {line}")
    if not env_ok:
        print("Environment check failed:")
        for line in tool_lines:
            print(f"  - {line}")
        return 1

    logger.info(
        f"Starting Rustfinity AutoSolver run: pending={len(pending_work)}, "
        f"skipped_completed={len(already_completed)}, mode={mode}, "
        f"resume={args.resume}, force={args.force}"
    )

    try:
        for ch in pending_work:
            entry = tracker.get_entry(ch.slug)
            prev_status = entry["status"]

            if prev_status in SOLVED_STATES and not args.force and args.retry_submit:
                cdir = challenge_mgr.get_challenge_dir(ch)
                synthetic_test = {
                    "challenge": ch.slug,
                    "format": "passed",
                    "tests": "passed",
                    "exit_code": 0,
                    "tests_intact": True,
                }
                sub_res = submission_mgr.submit_challenge(
                    ch,
                    cdir,
                    synthetic_test,
                    mode=mode,
                    non_interactive=args.non_interactive,
                )
                sub_label = (
                    "confirmed"
                    if sub_res.confirmed_online
                    else ("browser_opened" if sub_res.executed else "pending")
                )
                tracker.update_challenge(
                    ch.slug,
                    sub_res.status,
                    submission_status=sub_label,
                    submission_url=sub_res.submission_url,
                    confirmed_online=sub_res.confirmed_online,
                    error=sub_res.error,
                )
                print(
                    tracker.render_dashboard(
                        current_challenge=ch,
                        agent_status="Skipped solve (already passed tests)",
                        test_status="passed",
                        submission_status=f"{sub_res.status} ({sub_label})",
                    )
                )
                continue

            challenge_start = time.monotonic()

            # STEP 2: Download challenge
            print(
                tracker.render_dashboard(
                    current_challenge=ch,
                    agent_status="Downloading challenge",
                    test_status="Pending",
                    submission_status="Pending",
                )
            )
            dl_ok, cdir, dl_msg = challenge_mgr.download_challenge(ch)
            if not dl_ok:
                elapsed = time.monotonic() - challenge_start
                tracker.update_challenge(
                    ch.slug,
                    "FAILED",
                    downloaded=False,
                    duration_seconds=round(elapsed, 2),
                    error=dl_msg,
                )
                tracker.add_execution_time(elapsed)
                logger.record_failure(ch.id, ch.slug, dl_msg, elapsed)
                if not continue_on_failure:
                    break
                continue

            checksums = entry.get("test_checksums") or challenge_mgr.compute_test_checksums(ch)
            tracker.update_challenge(
                ch.slug,
                "DOWNLOADED",
                downloaded=True,
                test_checksums=checksums,
                error="",
            )

            # STEP 3 & 4: AI Solve + Cargo Testing + Up to max_repair_attempts
            passed = False
            last_test_result: dict[str, Any] = {}
            repair_errors = ""
            attempts_used = 0

            for attempt in range(1, max_repair_attempts + 1):
                attempts_used = attempt
                tracker.update_challenge(ch.slug, "SOLVING", attempts=attempt)
                print(
                    tracker.render_dashboard(
                        current_challenge=ch,
                        agent_status=f"Running Antigravity (attempt {attempt}/{max_repair_attempts})",
                        test_status="Pending",
                        submission_status="Pending",
                    )
                )

                challenge_info = challenge_mgr.inspect_challenge(ch)
                agent_res = agent.solve_challenge(
                    challenge=ch,
                    challenge_dir=cdir,
                    challenge_info=challenge_info,
                    repair_errors=repair_errors,
                    attempt=attempt,
                )

                if not agent_res.success and agent_res.mode_used == "manual":
                    # User explicitly skipped or aborted manual fallback.
                    elapsed = time.monotonic() - challenge_start
                    tracker.update_challenge(
                        ch.slug,
                        "FAILED" if "abort" in agent_res.error.lower() else "SKIPPED",
                        attempts=attempt,
                        duration_seconds=round(elapsed, 2),
                        error=agent_res.error,
                    )
                    tracker.add_execution_time(elapsed)
                    logger.record_failure(ch.id, ch.slug, agent_res.error, elapsed)
                    break

                tracker.update_challenge(ch.slug, "TESTING", attempts=attempt)
                print(
                    tracker.render_dashboard(
                        current_challenge=ch,
                        agent_status=f"Completed ({agent_res.mode_used})" if agent_res.success else f"Agent error: {agent_res.error}",
                        test_status="Running cargo fmt & cargo test",
                        submission_status="Pending",
                    )
                )

                last_test_result = test_runner.run_checks(ch, baseline_test_checksums=checksums)
                if last_test_result["exit_code"] == 0:
                    passed = True
                    break

                # If supplied tests were tampered with, stop immediately without submitting.
                if not last_test_result.get("tests_intact", True):
                    repair_errors = last_test_result["compiler_errors"]
                    break

                repair_errors = last_test_result.get("compiler_errors") or agent_res.error

            elapsed = time.monotonic() - challenge_start
            tracker.add_execution_time(elapsed)

            if not passed:
                err_reason = (
                    last_test_result.get("compiler_errors")
                    or repair_errors
                    or "Failed tests after maximum repair attempts."
                )
                tracker.update_challenge(
                    ch.slug,
                    "FAILED",
                    attempts=attempts_used,
                    duration_seconds=round(elapsed, 2),
                    format_status=last_test_result.get("format", "failed"),
                    test_status=last_test_result.get("tests", "failed"),
                    submission_status="blocked",
                    error=err_reason,
                )
                logger.record_failure(ch.id, ch.slug, err_reason, elapsed)
                print(
                    tracker.render_dashboard(
                        current_challenge=ch,
                        agent_status="Failed",
                        test_status="failed",
                        submission_status="Blocked (tests failed)",
                    )
                )
                if not continue_on_failure:
                    break
                continue

            # Tests passed!
            tracker.update_challenge(
                ch.slug,
                "TEST_PASSED",
                attempts=attempts_used,
                duration_seconds=round(elapsed, 2),
                format_status=last_test_result.get("format", "passed"),
                test_status="passed",
                error="",
            )

            # STEP 5: Submission
            sub_res = submission_mgr.submit_challenge(
                challenge=ch,
                challenge_dir=cdir,
                test_result=last_test_result,
                mode=mode,
                non_interactive=args.non_interactive,
            )
            sub_label = (
                "confirmed"
                if sub_res.confirmed_online
                else ("browser_opened" if sub_res.executed else "pending")
            )
            tracker.update_challenge(
                ch.slug,
                sub_res.status,
                submission_status=sub_label,
                submission_url=sub_res.submission_url,
                confirmed_online=sub_res.confirmed_online,
                error=sub_res.error,
            )
            logger.record_success(
                ch.id,
                ch.slug,
                sub_res.status,
                elapsed,
                f"attempts={attempts_used} submission={sub_label}",
            )
            print(
                tracker.render_dashboard(
                    current_challenge=ch,
                    agent_status="Done",
                    test_status="passed",
                    submission_status=f"{sub_res.status} ({sub_label})",
                )
            )

    except KeyboardInterrupt:
        logger.warning("Interrupted by user (Ctrl+C). Saving progress safely.")
        tracker.save()
        tracker.generate_final_report()
        print("\nInterrupted! Progress saved atomically. Run with --resume to continue.")
        return 130

    report_path = tracker.generate_final_report()
    logger.info(f"Run finished. Final report generated at {report_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="python3 -m src.main",
        description="Rustfinity AutoSolver – Sequential Rustfinity automation using Antigravity CLI.",
    )
    parser.add_argument(
        "--track",
        type=str,
        default=None,
        help="Optional track name (e.g. 'control-flow') to run config/track-<name>.json in isolated directories.",
    )
    parser.add_argument(
        "--challenges-config",
        type=str,
        default=None,
        help="Optional path to a custom challenges JSON file.",
    )
    parser.add_argument(
        "--mode",
        choices=("manual", "auto"),
        default="manual",
        help="Submission mode: 'manual' (MANUAL_APPROVAL, default) or 'auto' (AUTO_SUBMIT_AFTER_TESTS).",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume from last saved progress in reports/progress.json.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Print the current progress dashboard and exit.",
    )
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="Check required tools (rustc, cargo, rustfinity, agy, python3) and exit.",
    )
    parser.add_argument(
        "--verify-slugs",
        action="store_true",
        help="Verify all 76 challenge slugs against Rustfinity sitemap.xml before running.",
    )
    parser.add_argument(
        "--challenge",
        type=str,
        default=None,
        help="Run a single challenge by number (e.g. 01), slug (printing-hello-world), or dir_name.",
    )
    parser.add_argument(
        "--start",
        type=int,
        default=1,
        help="First challenge number to process (default: 1).",
    )
    parser.add_argument(
        "--end",
        type=int,
        default=None,
        help="Last challenge number to process (inclusive).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of challenges to process in this run.",
    )
    parser.add_argument(
        "--confirm-submitted",
        type=str,
        default=None,
        help="Mark a test-passed / pending challenge as SUBMITTED after confirming online acceptance.",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Regenerate reports/final-report.md from saved progress and exit.",
    )
    parser.add_argument(
        "--retry-submit",
        action="store_true",
        help="Re-run submission step for TEST_PASSED / SUBMISSION_PENDING challenges without re-solving.",
    )
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="Do not prompt on stdin during manual submission approval; mark SUBMISSION_PENDING and continue.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-run even if challenge is already SUBMITTED or TEST_PASSED.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_pipeline(args)


if __name__ == "__main__":
    raise SystemExit(main())
