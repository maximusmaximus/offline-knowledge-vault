#!/usr/bin/env bash
# Disk-usage planner.  scripts/plan.sh 1000 [disk_gb]
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
tier="${1:?usage: plan.sh <64|256|1000|4000> [disk_gb]}"
if [[ -n "${2:-}" ]]; then exec python3 "$here/okv.py" plan --tier "$tier" --disk-gb "$2" -v; fi
exec python3 "$here/okv.py" plan --tier "$tier" -v
