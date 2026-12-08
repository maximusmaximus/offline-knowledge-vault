#!/usr/bin/env bash
# Download a storage kit or specific entries, resumable, with checksum verification.
#   scripts/download.sh 256 /mnt/vault            # whole 256 GB kit
#   scripts/download.sh 2gb /mnt/vault --dry-run  # 2 GB grab-and-go kit
#   scripts/download.sh 64 /mnt/vault --dry-run   # show what would be fetched
#   scripts/download.sh ids wikipedia-en-maxi,ifixit /mnt/vault
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
if [[ "${1:-}" == "ids" ]]; then
  ids="$2"; dest="$3"; shift 3
  exec python3 "$here/okv.py" download --id "$ids" --dest "$dest" "$@"
fi
tier="${1:?usage: download.sh <2gb|64|256|1tb|4tb|ids LIST> <dest> [--dry-run] [--prune]}"; dest="${2:?dest dir}"; shift 2
exec python3 "$here/okv.py" download --tier "$tier" --dest "$dest" "$@"
