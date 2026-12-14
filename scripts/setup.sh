#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

echo "=== Rustfinity AutoSolver Setup ==="

# Ensure required directories exist
mkdir -p config challenges prompts logs reports scripts src tests

# Ensure ~/.local/bin is in PATH for this check
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"

check_cmd() {
    local name="$1"
    if command -v "$name" >/dev/null 2>&1; then
        echo "[OK] $name -> $(command -v "$name")"
    else
        echo "[MISSING] $name"
        return 1
    fi
}

missing=0
check_cmd rustc || missing=1
check_cmd cargo || missing=1
check_cmd rustfinity || missing=1
check_cmd agy || missing=1
check_cmd python3 || missing=1

if [ "$missing" -ne 0 ]; then
    echo ""
    echo "One or more required tools are missing."
    echo "Install missing tools before running:"
    echo "  - Rust & Cargo: https://rustup.rs"
    echo "  - Rustfinity CLI: cargo install rustfinity"
    echo "  - Antigravity CLI: curl -fsSL https://antigravity.google/cli/install.sh | bash"
    exit 1
fi

echo ""
echo "=== Tool Versions ==="
rustc --version
cargo --version
rustfinity --version
agy --version
python3 --version

echo ""
echo "=== Authentication Status ==="
agy login --status || echo "[WARN] Antigravity CLI not logged in. Run: agy login"
rustfinity whoami || echo "[WARN] Rustfinity CLI not logged in. Run: rustfinity login"

echo ""
echo "=== Running Internal Environment Check ==="
python3 -m src.main --check-env

echo ""
echo "Setup verification complete."
