"""Challenge registry, slug verification, and Rustfinity download management."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SITEMAP_SLUG_PATTERN = re.compile(
    r"https://www\.rustfinity\.com/practice/rust/challenges/([^/]+)/description"
)


@dataclass(frozen=True)
class Challenge:
    """Represents a single Rustfinity challenge entry."""

    number: int
    id: str
    module: str
    title: str
    slug: str
    dir_name: str


class ChallengeManager:
    """Loads challenge definitions, downloads challenges, and inspects files."""

    def __init__(
        self,
        project_root: Path,
        challenges_config_path: Path,
        challenges_dir: Path,
        rustfinity_bin: str = "rustfinity",
    ) -> None:
        self.project_root = Path(project_root)
        self.challenges_config_path = Path(challenges_config_path)
        self.challenges_dir = Path(challenges_dir)
        self.challenges_dir.mkdir(parents=True, exist_ok=True)
        self.rustfinity_bin = rustfinity_bin

    def load_challenges(self) -> list[Challenge]:
        """Load and validate the ordered list of 76 challenges."""
        raw = json.loads(self.challenges_config_path.read_text(encoding="utf-8"))
        entries = raw.get("challenges", [])
        if not isinstance(entries, list) or not entries:
            raise ValueError(f"No challenges found in {self.challenges_config_path}")

        challenges: list[Challenge] = []
        seen_numbers: set[int] = set()
        seen_slugs: set[str] = set()

        for item in entries:
            slug = str(item["slug"]).strip()
            if not SLUG_PATTERN.match(slug):
                raise ValueError(f"Invalid challenge slug: {slug!r}")
            number = int(item["number"])
            if number in seen_numbers:
                raise ValueError(f"Duplicate challenge number: {number}")
            if slug in seen_slugs:
                raise ValueError(f"Duplicate challenge slug: {slug}")
            seen_numbers.add(number)
            seen_slugs.add(slug)

            challenges.append(
                Challenge(
                    number=number,
                    id=str(item["id"]),
                    module=str(item["module"]),
                    title=str(item["title"]),
                    slug=slug,
                    dir_name=str(item["dir_name"]),
                )
            )

        challenges.sort(key=lambda c: c.number)
        return challenges

    def verify_slugs_against_sitemap(
        self,
        challenges: list[Challenge],
        sitemap_url: str = "https://www.rustfinity.com/sitemap.xml",
        timeout_seconds: int = 20,
    ) -> tuple[bool, list[str]]:
        """Verify all configured slugs exist in the live Rustfinity sitemap."""
        req = urllib.request.Request(
            sitemap_url,
            headers={"User-Agent": "Rustfinity-AutoSolver/1.0"},
        )
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            xml_text = resp.read().decode("utf-8", errors="replace")

        live_slugs = set(SITEMAP_SLUG_PATTERN.findall(xml_text))
        missing = [c.slug for c in challenges if c.slug not in live_slugs]
        return (len(missing) == 0, missing)

    def get_challenge_dir(self, challenge: Challenge) -> Path:
        """Return the local directory path for a challenge."""
        return self.challenges_dir / challenge.dir_name

    def is_downloaded(self, challenge: Challenge) -> bool:
        """Check whether required challenge files already exist locally."""
        cdir = self.get_challenge_dir(challenge)
        required = [
            cdir / "Cargo.toml",
            cdir / "description.md",
            cdir / "tests" / "tests.rs",
        ]
        has_src = (cdir / "src" / "lib.rs").exists() or (cdir / "src" / "main.rs").exists()
        return has_src and all(path.is_file() for path in required)

    def download_challenge(
        self,
        challenge: Challenge,
        timeout_seconds: int = 60,
    ) -> tuple[bool, Path, str]:
        """
        Download a challenge via `rustfinity get challenge <slug>` into
        challenges/<dir_name>. Never overwrites an already valid downloaded
        challenge unless incomplete.
        """
        target_dir = self.get_challenge_dir(challenge)
        if self.is_downloaded(challenge):
            return True, target_dir, "Challenge already downloaded locally."

        if not SLUG_PATTERN.match(challenge.slug):
            return False, target_dir, f"Unsafe or invalid slug: {challenge.slug}"

        # Stage download in a temporary directory inside challenges/ so `rustfinity get`
        # creates `<slug>/` cleanly without colliding with numbered folder names.
        with tempfile.TemporaryDirectory(
            prefix=f".staging-{challenge.id}-",
            dir=self.challenges_dir,
        ) as staging_root:
            staging_path = Path(staging_root)
            cmd = [self.rustfinity_bin, "get", "challenge", challenge.slug]
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=staging_path,
                    capture_output=True,
                    text=True,
                    timeout=timeout_seconds,
                    check=False,
                    shell=False,
                )
            except subprocess.TimeoutExpired:
                return False, target_dir, f"Timed out running {' '.join(cmd)}"
            except FileNotFoundError:
                return False, target_dir, f"CLI binary not found: {self.rustfinity_bin}"

            combined_output = "\n".join(
                part for part in (proc.stdout.strip(), proc.stderr.strip()) if part
            )
            downloaded_dir = staging_path / challenge.slug
            if proc.returncode != 0 or not downloaded_dir.is_dir():
                return (
                    False,
                    target_dir,
                    f"Download failed (exit={proc.returncode}): {combined_output}",
                )

            if "Challenge does not exist" in combined_output:
                return False, target_dir, combined_output

            valid, validation_msg = self._validate_challenge_dir(downloaded_dir)
            if not valid:
                return False, target_dir, validation_msg

            if target_dir.exists():
                shutil.rmtree(target_dir)
            shutil.move(str(downloaded_dir), str(target_dir))

        return True, target_dir, combined_output or "Challenge downloaded."

    def _validate_challenge_dir(self, challenge_dir: Path) -> tuple[bool, str]:
        """Ensure downloaded challenge contains valid starter files."""
        required_files = [
            challenge_dir / "Cargo.toml",
            challenge_dir / "description.md",
            challenge_dir / "tests" / "tests.rs",
        ]
        for path in required_files:
            if not path.is_file():
                return False, f"Missing expected challenge file: {path.name}"
            content = path.read_text(encoding="utf-8", errors="replace")
            if "404: Not Found" in content:
                return False, f"Downloaded file contains 404 error: {path.name}"

        if not (
            (challenge_dir / "src" / "lib.rs").is_file()
            or (challenge_dir / "src" / "main.rs").is_file()
        ):
            return False, "Missing starter source file (src/lib.rs or src/main.rs)."

        return True, "Valid challenge directory."

    def compute_test_checksums(self, challenge: Challenge) -> dict[str, str]:
        """Compute SHA-256 checksums for all files under tests/."""
        cdir = self.get_challenge_dir(challenge)
        tests_dir = cdir / "tests"
        checksums: dict[str, str] = {}
        if not tests_dir.is_dir():
            return checksums

        for path in sorted(tests_dir.rglob("*")):
            if path.is_file():
                rel = path.relative_to(cdir).as_posix()
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                checksums[rel] = digest
        return checksums

    def verify_test_integrity(
        self,
        challenge: Challenge,
        expected_checksums: dict[str, str],
    ) -> tuple[bool, str]:
        """Verify supplied test files have not been modified or deleted."""
        if not expected_checksums:
            return True, "No baseline checksums recorded."

        current = self.compute_test_checksums(challenge)
        if current != expected_checksums:
            return (
                False,
                "Supplied test files were modified or deleted compared to baseline.",
            )
        return True, "Supplied tests intact."

    def inspect_challenge(self, challenge: Challenge) -> dict[str, Any]:
        """Read challenge metadata and source/test files for prompt construction."""
        cdir = self.get_challenge_dir(challenge)
        info: dict[str, Any] = {
            "path": str(cdir),
            "cargo_toml": "",
            "description": "",
            "source_files": {},
            "test_files": {},
        }

        cargo_path = cdir / "Cargo.toml"
        if cargo_path.is_file():
            info["cargo_toml"] = cargo_path.read_text(encoding="utf-8", errors="replace")

        desc_path = cdir / "description.md"
        if desc_path.is_file():
            info["description"] = desc_path.read_text(encoding="utf-8", errors="replace")

        for folder_name, key in (("src", "source_files"), ("tests", "test_files")):
            folder = cdir / folder_name
            if folder.is_dir():
                for path in sorted(folder.rglob("*.rs")):
                    rel = path.relative_to(cdir).as_posix()
                    info[key][rel] = path.read_text(encoding="utf-8", errors="replace")

        return info
