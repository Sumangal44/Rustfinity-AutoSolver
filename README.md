# Rustfinity AutoSolver

Sequential, resumable local automation system on macOS (Apple Silicon & Intel) that solves all **76 Rustfinity challenges** using **Google Antigravity CLI (`agy`)**, verifies formatting and Cargo tests (`cargo fmt --check`, `cargo test`), and handles submissions through the official **Rustfinity CLI (`rustfinity`)**.

## Architecture

```text
Rustfinity-AutoSolver/
├── config/
│   ├── challenges.json        # Ordered 76-challenge registry with verified slugs
│   └── settings.json          # Agent, Cargo test, and submission settings
├── challenges/                # Downloaded Rustfinity challenge crates (01..76)
├── prompts/
│   ├── master_prompt.md       # Safety & workflow rules
│   └── rust_solver.md         # Expert Rust solver prompt
├── logs/
│   ├── execution.log          # Full execution trace
│   ├── success.log            # Passed / submitted challenge log
│   └── failed.log             # Failure reasons & error summaries
├── reports/
│   ├── progress.json          # Atomic per-challenge state persistence
│   └── final-report.md        # Markdown summary & per-challenge timings
├── scripts/
│   ├── setup.sh               # Environment & authentication verification
│   ├── run.sh                 # Run in manual approval mode
│   └── resume.sh              # Resume from last saved progress
├── src/
│   ├── main.py                # CLI orchestrator & dashboard loop
│   ├── challenge_manager.py   # Registry, slug verification & challenge downloader
│   ├── antigravity_agent.py   # Headless `agy` runner & manual fallback
│   ├── test_runner.py         # `cargo fmt` + `cargo test` + test integrity verifier
│   ├── submission_manager.py  # Safe `rustfinity submit` with manual/auto modes
│   ├── progress_tracker.py    # Atomic JSON persistence, dashboard & final report
│   └── logger.py              # Execution/success/failed log writer
└── tests/
    └── test_autosolver.py     # Unit tests for AutoSolver modules
```

## macOS Installation

1. **Install Rust & Cargo** (via Homebrew or rustup):
   ```bash
   brew install rust
   # or: curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
   ```

2. **Install Rustfinity CLI**:
   ```bash
   cargo install rustfinity
   ```

3. **Install Google Antigravity CLI (`agy`)**:
   ```bash
   curl -fsSL https://antigravity.google/cli/install.sh | bash
   ```
   Ensure `~/.local/bin` and `~/.cargo/bin` are in your `PATH`.

4. **Authenticate CLIs**:
   ```bash
   agy login
   rustfinity login
   ```
   Verify authentication status:
   ```bash
   agy login --status
   rustfinity whoami
   ```

5. **Run project setup check**:
   ```bash
   cd ~/Rustfinity-AutoSolver
   bash scripts/setup.sh
   ```

## Usage

### Run in Manual Approval Mode (Default)
Prompts before opening `rustfinity submit` in your browser and asks you to confirm online acceptance before marking a challenge `SUBMITTED`:
```bash
cd ~/Rustfinity-AutoSolver
python3 -m src.main --mode manual
```

### Run in Auto-Submit-After-Tests Mode
Automatically invokes `rustfinity submit` after local tests pass (marks `SUBMISSION_PENDING` until online acceptance is confirmed, never falsely claiming `SUBMITTED`):
```bash
cd ~/Rustfinity-AutoSolver
python3 -m src.main --mode auto
```

### Resume Interrupted Progress
Skips already `SUBMITTED` challenges and resumes from the last saved state:
```bash
cd ~/Rustfinity-AutoSolver
python3 -m src.main --resume
```

### Check Progress Dashboard
```bash
cd ~/Rustfinity-AutoSolver
python3 -m src.main --status
```

### Targeted Runs & Verification Flags
- Verify all 76 slugs against `https://www.rustfinity.com/sitemap.xml`:
  ```bash
  python3 -m src.main --verify-slugs --check-env
  ```
- Run a subset (e.g., challenges 01–03) without interactive submission prompts:
  ```bash
  python3 -m src.main --mode manual --non-interactive --start 1 --end 3
  ```
- Re-run only the submission step for already-solved (`TEST_PASSED` / `SUBMISSION_PENDING`) challenges:
  ```bash
  python3 -m src.main --mode manual --retry-submit --start 1 --end 3
  ```
- Confirm online acceptance after completing browser submission:
  ```bash
  python3 -m src.main --confirm-submitted 01
  ```
- Run the Control Flow learning track (`15` challenges in isolated `challenges/track-control-flow/` and `reports/progress-control-flow.json`):
  ```bash
  python3 -m src.main --track control-flow --mode manual --non-interactive
  ```
- Run Python unit tests:
  ```bash
  python3 -m unittest discover -s tests -v
  ```

## How `rustfinity submit` Works

The official `rustfinity` CLI (`v0.4.9`) reads `./src/lib.rs`, derives the challenge slug from the current directory name, base64-encodes the solution, and opens the official Rustfinity challenge page in your browser (`https://www.rustfinity.com/practice/rust/challenges/<slug>/description?code=...`) with exit code `0`.

Because `Rustfinity-AutoSolver` stores challenges in numbered folders (such as `challenges/01-printing-hello-world`), `submission_manager.py` stages a temporary directory named `<verified-slug>/src/lib.rs` when invoking `rustfinity submit`, distinguishes opening the browser page (`SUBMISSION_PENDING`) from confirmed online acceptance (`SUBMITTED`), and never marks a challenge `SUBMITTED` without confirmation.
