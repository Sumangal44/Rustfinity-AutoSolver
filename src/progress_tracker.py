"""Atomic progress persistence, terminal dashboard, and final markdown reporting."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .challenge_manager import Challenge

VALID_STATES = frozenset(
    {
        "PENDING",
        "DOWNLOADED",
        "SOLVING",
        "TESTING",
        "TEST_PASSED",
        "SUBMISSION_PENDING",
        "SUBMITTED",
        "FAILED",
        "SKIPPED",
    }
)

SOLVED_STATES = frozenset({"TEST_PASSED", "SUBMISSION_PENDING", "SUBMITTED"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ProgressTracker:
    """Persists challenge progress atomically and renders dashboards/reports."""

    def __init__(
        self,
        progress_file: Path,
        final_report_file: Path,
        challenges: list[Challenge],
    ) -> None:
        self.progress_file = Path(progress_file)
        self.final_report_file = Path(final_report_file)
        self.progress_file.parent.mkdir(parents=True, exist_ok=True)
        self.final_report_file.parent.mkdir(parents=True, exist_ok=True)
        self.challenges = challenges
        self.data = self._load_or_init()

    def _load_or_init(self) -> dict[str, Any]:
        """Load existing progress.json or initialize entries for all challenges."""
        existing_entries: dict[str, dict[str, Any]] = {}
        started_at = _utc_now()
        total_runtime = 0.0

        if self.progress_file.is_file():
            raw = json.loads(self.progress_file.read_text(encoding="utf-8"))
            started_at = raw.get("started_at", started_at)
            total_runtime = float(raw.get("total_execution_seconds", 0.0))
            for item in raw.get("challenges", []):
                existing_entries[str(item.get("slug"))] = item

        merged: list[dict[str, Any]] = []
        for ch in self.challenges:
            prev = existing_entries.get(ch.slug, {})
            status = str(prev.get("status", "PENDING"))
            if status not in VALID_STATES:
                status = "PENDING"
            merged.append(
                {
                    "number": ch.number,
                    "id": ch.id,
                    "module": ch.module,
                    "title": ch.title,
                    "slug": ch.slug,
                    "dir_name": ch.dir_name,
                    "status": status,
                    "downloaded": bool(prev.get("downloaded", False)),
                    "attempts": int(prev.get("attempts", 0)),
                    "duration_seconds": float(prev.get("duration_seconds", 0.0)),
                    "format_status": str(prev.get("format_status", "pending")),
                    "test_status": str(prev.get("test_status", "pending")),
                    "submission_status": str(prev.get("submission_status", "pending")),
                    "submission_url": str(prev.get("submission_url", "")),
                    "confirmed_online": bool(prev.get("confirmed_online", False)),
                    "error": str(prev.get("error", "")),
                    "test_checksums": dict(prev.get("test_checksums", {})),
                    "updated_at": str(prev.get("updated_at", "")),
                }
            )

        data = {
            "total_challenges": len(self.challenges),
            "started_at": started_at,
            "updated_at": _utc_now(),
            "total_execution_seconds": total_runtime,
            "challenges": merged,
        }
        self._atomic_write_json(data)
        return data

    def _atomic_write_json(self, payload: dict[str, Any]) -> None:
        """Write JSON atomically via temp file + os.replace."""
        serialized = json.dumps(payload, indent=2) + "\n"
        fd, tmp_path = tempfile.mkstemp(
            prefix=".progress-",
            suffix=".tmp",
            dir=self.progress_file.parent,
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(serialized)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self.progress_file)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise

    def save(self) -> None:
        """Persist current progress state atomically."""
        self.data["updated_at"] = _utc_now()
        self._atomic_write_json(self.data)

    def get_entry(self, slug: str) -> dict[str, Any]:
        """Return mutable progress dictionary for a challenge slug."""
        for item in self.data["challenges"]:
            if item["slug"] == slug:
                return item
        raise KeyError(f"Unknown challenge slug: {slug}")

    def update_challenge(self, slug: str, status: str, **fields: Any) -> dict[str, Any]:
        """Update status and metadata for a challenge and save atomically."""
        if status not in VALID_STATES:
            raise ValueError(f"Invalid challenge state: {status!r}")
        entry = self.get_entry(slug)
        entry["status"] = status
        entry["updated_at"] = _utc_now()
        for key, value in fields.items():
            entry[key] = value
        self.save()
        return entry

    def add_execution_time(self, seconds: float) -> None:
        """Accumulate total wall-clock execution time."""
        self.data["total_execution_seconds"] = round(
            float(self.data.get("total_execution_seconds", 0.0)) + max(0.0, seconds),
            3,
        )
        self.save()

    def summary_counts(self) -> dict[str, int]:
        """Compute exact aggregate counts across all challenges."""
        entries = self.data["challenges"]
        total = len(entries)
        downloaded = sum(1 for e in entries if e.get("downloaded"))
        test_passed = sum(1 for e in entries if e["status"] in SOLVED_STATES)
        submitted = sum(1 for e in entries if e["status"] == "SUBMITTED")
        submission_pending = sum(
            1 for e in entries if e["status"] == "SUBMISSION_PENDING"
        )
        failed = sum(1 for e in entries if e["status"] == "FAILED")
        skipped = sum(1 for e in entries if e["status"] == "SKIPPED")
        completed = test_passed
        done_or_terminal = test_passed + failed + skipped
        remaining = max(0, total - done_or_terminal)

        return {
            "total": total,
            "downloaded": downloaded,
            "completed": completed,
            "test_passed": test_passed,
            "submitted": submitted,
            "submission_pending": submission_pending,
            "failed": failed,
            "skipped": skipped,
            "remaining": remaining,
        }

    def render_dashboard(
        self,
        current_challenge: Challenge | None = None,
        agent_status: str = "Waiting",
        test_status: str = "Pending",
        submission_status: str = "Pending",
    ) -> str:
        """Render the terminal progress dashboard."""
        counts = self.summary_counts()
        current_line = (
            f"{current_challenge.id} - {current_challenge.title}"
            if current_challenge is not None
            else "None"
        )
        lines = [
            "========================================",
            "       RUSTFINITY AUTOSOLVER",
            "========================================",
            "",
            f"Total Challenges : {counts['total']}",
            f"Completed        : {counts['completed']}",
            f"Test Passed      : {counts['test_passed']}",
            f"Submitted        : {counts['submitted']}",
            f"Pending Submit   : {counts['submission_pending']}",
            f"Failed           : {counts['failed']}",
            f"Skipped          : {counts['skipped']}",
            f"Remaining        : {counts['remaining']}",
            "",
            "Current Challenge:",
            current_line,
            "",
            "Agent Status:",
            agent_status,
            "",
            "Test Status:",
            test_status,
            "",
            "Submission Status:",
            submission_status,
            "",
            "========================================",
        ]
        return "\n".join(lines)

    def generate_final_report(self) -> Path:
        """Write reports/final-report.md atomically from saved progress."""
        counts = self.summary_counts()
        entries = self.data["challenges"]
        total_seconds = float(self.data.get("total_execution_seconds", 0.0))

        lines = [
            "# Rustfinity AutoSolver – Final Report",
            "",
            f"Generated at: `{_utc_now()}`",
            "",
            "## Summary",
            "",
            f"- **Total Challenges**: {counts['total']}",
            f"- **Downloaded Challenges**: {counts['downloaded']}",
            f"- **Successfully Solved (Local Tests Passed)**: {counts['test_passed']}",
            f"- **Passed Tests**: {counts['test_passed']}",
            f"- **Confirmed Submissions (`SUBMITTED`)**: {counts['submitted']}",
            f"- **Pending Browser Confirmation (`SUBMISSION_PENDING`)**: {counts['submission_pending']}",
            f"- **Failed Challenges**: {counts['failed']}",
            f"- **Skipped Challenges**: {counts['skipped']}",
            f"- **Remaining**: {counts['remaining']}",
            f"- **Total Execution Time**: {total_seconds:.2f}s",
            "",
            "> Note: Only challenges with verified online acceptance on Rustfinity are marked `SUBMITTED`. "
            "Challenges where `rustfinity submit` opened the browser without online confirmation remain `SUBMISSION_PENDING`.",
            "",
            "## Per-Challenge Execution Details",
            "",
            "| # | Challenge | Slug | Status | Attempts | Duration (s) | Format | Tests | Submission |",
            "|---|---|---|---|---:|---:|---|---|---|",
        ]

        failed_items: list[dict[str, Any]] = []
        for item in entries:
            lines.append(
                f"| {item['id']} | {item['title']} | `{item['slug']}` | "
                f"`{item['status']}` | {item['attempts']} | {item['duration_seconds']:.2f} | "
                f"{item['format_status']} | {item['test_status']} | {item['submission_status']} |"
            )
            if item["status"] == "FAILED" or item.get("error"):
                failed_items.append(item)

        lines.extend(["", "## Errors and Reasons", ""])
        if not failed_items:
            lines.append("No errors recorded.")
        else:
            for item in failed_items:
                err = str(item.get("error", "")).strip() or "Unknown error"
                lines.append(f"- **{item['id']} - {item['title']} (`{item['slug']}`, `{item['status']}`)**: {err}")

        lines.append("")
        report_text = "\n".join(lines)

        fd, tmp_path = tempfile.mkstemp(
            prefix=".report-",
            suffix=".tmp",
            dir=self.final_report_file.parent,
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(report_text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self.final_report_file)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise

        return self.final_report_file
