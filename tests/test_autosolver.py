"""Unit tests for Rustfinity AutoSolver core modules."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.challenge_manager import Challenge, ChallengeManager
from src.logger import AutoSolverLogger
from src.main import resolve_confirm_targets
from src.progress_tracker import ProgressTracker
from src.submission_manager import MANUAL_APPROVAL, SubmissionManager


class AutoSolverUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parent.parent

    def test_load_all_76_challenges_in_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = ChallengeManager(
                project_root=self.root,
                challenges_config_path=self.root / "config" / "challenges.json",
                challenges_dir=Path(tmp),
            )
            challenges = mgr.load_challenges()
            self.assertEqual(len(challenges), 76)
            self.assertEqual([c.number for c in challenges], list(range(1, 77)))
            self.assertEqual(challenges[0].slug, "printing-hello-world")
            self.assertEqual(challenges[24].slug, "derive-debug-for-structs")
            self.assertEqual(challenges[75].slug, "procedural-macros")

    def test_test_integrity_detects_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ch = Challenge(
                number=1,
                id="01",
                module="Module 1",
                title="Printing Hello World",
                slug="printing-hello-world",
                dir_name="01-printing-hello-world",
            )
            cdir = tmp_path / ch.dir_name
            (cdir / "tests").mkdir(parents=True)
            test_file = cdir / "tests" / "tests.rs"
            test_file.write_text("#[test] fn ok() {}", encoding="utf-8")

            mgr = ChallengeManager(
                project_root=self.root,
                challenges_config_path=self.root / "config" / "challenges.json",
                challenges_dir=tmp_path,
            )
            baseline = mgr.compute_test_checksums(ch)
            intact, _ = mgr.verify_test_integrity(ch, baseline)
            self.assertTrue(intact)

            test_file.write_text("#[test] fn tampered() {}", encoding="utf-8")
            intact_after, msg = mgr.verify_test_integrity(ch, baseline)
            self.assertFalse(intact_after)
            self.assertIn("modified or deleted", msg)

    def test_submission_refuses_failed_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            logger = AutoSolverLogger(tmp_path / "logs")
            sub = SubmissionManager(logger, {"default_mode": MANUAL_APPROVAL, "auto_submit": False})
            ch = Challenge(
                number=1,
                id="01",
                module="Module 1",
                title="Printing Hello World",
                slug="printing-hello-world",
                dir_name="01-printing-hello-world",
            )
            cdir = tmp_path / ch.dir_name
            (cdir / "src").mkdir(parents=True)
            (cdir / "Cargo.toml").write_text("[package]\nname='x'\n", encoding="utf-8")
            (cdir / "src" / "lib.rs").write_text("pub fn f() {}", encoding="utf-8")

            res = sub.submit_challenge(
                ch,
                cdir,
                {"exit_code": 1, "tests": "failed", "format": "passed", "tests_intact": True},
                mode=MANUAL_APPROVAL,
            )
            self.assertEqual(res.status, "FAILED")
            self.assertFalse(res.executed)
            self.assertFalse(res.confirmed_online)

    def test_progress_tracker_atomic_save_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ch1 = Challenge(1, "01", "M1", "Printing Hello World", "printing-hello-world", "01-printing-hello-world")
            ch2 = Challenge(2, "02", "M1", "Declaring Variables", "declaring-variables", "02-declaring-variables")
            tracker = ProgressTracker(
                progress_file=tmp_path / "progress.json",
                final_report_file=tmp_path / "final-report.md",
                challenges=[ch1, ch2],
            )
            tracker.update_challenge(
                ch1.slug,
                "SUBMISSION_PENDING",
                downloaded=True,
                attempts=1,
                duration_seconds=3.5,
                format_status="passed",
                test_status="passed",
                submission_status="browser_opened",
            )
            counts = tracker.summary_counts()
            self.assertEqual(counts["total"], 2)
            self.assertEqual(counts["test_passed"], 1)
            self.assertEqual(counts["submitted"], 0)
            self.assertEqual(counts["submission_pending"], 1)
            self.assertEqual(counts["remaining"], 1)

            saved = json.loads((tmp_path / "progress.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["challenges"][0]["status"], "SUBMISSION_PENDING")
            report_path = tracker.generate_final_report()
            report_text = report_path.read_text(encoding="utf-8")
            self.assertIn("**Confirmed Submissions (`SUBMITTED`)**: 0", report_text)
            self.assertIn("**Pending Browser Confirmation (`SUBMISSION_PENDING`)**: 1", report_text)

    def test_submission_non_interactive_defers_without_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            logger = AutoSolverLogger(tmp_path / "logs")
            sub = SubmissionManager(logger, {"default_mode": MANUAL_APPROVAL, "auto_submit": False})
            ch = Challenge(
                number=2,
                id="02",
                module="Module 1",
                title="Declaring Variables",
                slug="declaring-variables",
                dir_name="02-declaring-variables",
            )
            cdir = tmp_path / ch.dir_name
            (cdir / "src").mkdir(parents=True)
            (cdir / "Cargo.toml").write_text("[package]\nname='x'\n", encoding="utf-8")
            (cdir / "src" / "lib.rs").write_text("pub fn f() {}", encoding="utf-8")

            res = sub.submit_challenge(
                ch,
                cdir,
                {"exit_code": 0, "tests": "passed", "format": "passed", "tests_intact": True},
                mode=MANUAL_APPROVAL,
                non_interactive=True,
            )
            self.assertEqual(res.status, "SUBMISSION_PENDING")
            self.assertFalse(res.executed)
            self.assertFalse(res.confirmed_online)
            self.assertIn("declaring-variables", res.submission_url)

    def test_resolve_confirm_targets_supports_ranges_and_lists(self) -> None:
        mgr = ChallengeManager(
            project_root=self.root,
            challenges_config_path=self.root / "config" / "challenges.json",
            challenges_dir=self.root / "challenges",
        )
        challenges = mgr.load_challenges()
        ranged = resolve_confirm_targets(challenges, "01-03")
        self.assertEqual([c.id for c in ranged], ["01", "02", "03"])
        listed = resolve_confirm_targets(challenges, "01,05,procedural-macros")
        self.assertEqual([c.id for c in listed], ["01", "05", "76"])

    def test_load_control_flow_track_15_challenges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = ChallengeManager(
                project_root=self.root,
                challenges_config_path=self.root / "config" / "track-control-flow.json",
                challenges_dir=Path(tmp),
            )
            challenges = mgr.load_challenges()
            self.assertEqual(len(challenges), 15)
            self.assertEqual(challenges[0].slug, "if-else")
            self.assertEqual(challenges[-1].slug, "maze-solver")


if __name__ == "__main__":
    unittest.main()
