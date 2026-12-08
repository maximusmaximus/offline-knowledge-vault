#!/usr/bin/env bash
# Disk-usage planner.  scripts/plan.sh 2gb [disk_gb]   (kits: 2gb, 64, 256, 1tb, 4tb)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
tier="${1:?usage: plan.sh <2gb|64|256|1tb|4tb> [disk_gb]}"
if [[ -n "${2:-}" ]]; then exec python3 "$here/okv.py" plan --tier "$tier" --disk-gb "$2" -v; fi
exec python3 "$here/okv.py" plan --tier "$tier" -v
