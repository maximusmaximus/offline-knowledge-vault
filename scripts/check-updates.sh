#!/usr/bin/env bash
# Compare the newest published snapshot of every source with your local vault.
#   scripts/check-updates.sh                 # catalog vs publishers (no local dir)
#   scripts/check-updates.sh /mnt/vault      # also flags STALE / not downloaded items
#   scripts/check-updates.sh /mnt/vault 256  # only items in the 256 GB kit
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
args=()
[[ -n "${1:-}" ]] && args+=(--local "$1")
[[ -n "${2:-}" ]] && args+=(--tier "$2")
exec python3 "$here/okv.py" check "${args[@]}"
