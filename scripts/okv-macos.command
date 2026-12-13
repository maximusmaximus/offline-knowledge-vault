#!/usr/bin/env bash
# Double-click launcher for Offline Knowledge Vault on macOS (Apple Silicon & Intel).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
export OKV_ROOT="$ROOT"
cd "$ROOT"

echo "============================================================"
echo "  Offline Knowledge Vault - Launcher (macOS)"
echo "============================================================"

if command -v python3 >/dev/null 2>&1; then
  exec python3 "$ROOT/scripts/okv.py" serve --open "$@"
fi

echo "python3 was not found. Opening zero-install browser fallback..."
if [[ -f "$ROOT/site/index.html" ]]; then
  open "$ROOT/site/index.html"
elif [[ -f "$ROOT/index.html" ]]; then
  open "$ROOT/index.html"
else
  echo "Install Python 3.10+ (https://www.python.org or \`brew install python\`) and re-run."
fi
