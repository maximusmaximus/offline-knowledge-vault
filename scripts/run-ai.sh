#!/usr/bin/env bash
# Launch the local Offline AI harness (llama.cpp GGUF server) on Linux or macOS.
# Usage: scripts/run-ai.sh [/path/to/vault] [path/to/model.gguf] [port]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
VAULT="${1:-$ROOT}"
MODEL="${2:-}"
PORT="${3:-8089}"
OS_NAME="$(uname -s)"
ARCH_NAME="$(uname -m)"

if [[ -z "$MODEL" ]]; then
  MODEL="$(find "$VAULT/ai" "$VAULT/models" "$VAULT" -maxdepth 3 -name '*.gguf' 2>/dev/null | head -n 1 || true)"
fi
if [[ -z "$MODEL" ]]; then
  echo "No .gguf model found under $VAULT. Download one first, e.g.:"
  if [[ "$OS_NAME" == "Darwin" ]]; then
    RT_ID="llama-cpp-macos-x64"
    [[ "$ARCH_NAME" == "arm64" ]] && RT_ID="llama-cpp-macos-arm64"
    echo "  python3 scripts/okv.py download --id llm-gemma3-270m-gguf,$RT_ID --dest \"$VAULT\""
  else
    echo "  python3 scripts/okv.py download --id llm-gemma3-270m-gguf,llama-cpp-linux --dest \"$VAULT\""
  fi
  exit 1
fi

SRV=""
EXTRA_ARGS=()
if [[ "$OS_NAME" == "Darwin" ]]; then
  if [[ "$ARCH_NAME" == "arm64" ]]; then
    SRV="$(find "$VAULT/runtime/macos/llama.cpp-arm64" "$ROOT/runtime/macos/llama.cpp-arm64" "$VAULT/runtime/macos" "$ROOT/runtime/macos" -name 'llama-server' -type f 2>/dev/null | head -n 1 || true)"
    EXTRA_ARGS+=(-ngl 99)
  else
    SRV="$(find "$VAULT/runtime/macos/llama.cpp-x64" "$ROOT/runtime/macos/llama.cpp-x64" "$VAULT/runtime/macos" "$ROOT/runtime/macos" -name 'llama-server' -type f 2>/dev/null | head -n 1 || true)"
  fi
  if [[ -z "$SRV" ]]; then
    for cand in /opt/homebrew/bin/llama-server /usr/local/bin/llama-server; do
      [[ -x "$cand" ]] && SRV="$cand" && break
    done
  fi
else
  SRV="$(find "$VAULT/runtime/linux" "$ROOT/runtime/linux" -name 'llama-server' -type f 2>/dev/null | head -n 1 || true)"
fi
if [[ -z "$SRV" ]]; then
  SRV="$(command -v llama-server || true)"
fi
if [[ -z "$SRV" ]]; then
  echo "llama-server not found. Extracting bundled archive via okv..."
  exec python3 "$HERE/okv.py" ai start --vault "$VAULT" --model "$MODEL" --port "$PORT"
fi

chmod +x "$SRV" 2>/dev/null || true
if [[ "$OS_NAME" == "Darwin" ]]; then
  export DYLD_LIBRARY_PATH="$(dirname "$SRV"):${DYLD_LIBRARY_PATH:-}"
else
  export LD_LIBRARY_PATH="$(dirname "$SRV"):${LD_LIBRARY_PATH:-}"
fi
echo "Starting llama-server on http://127.0.0.1:$PORT with $MODEL"
exec "$SRV" -m "$MODEL" --host 127.0.0.1 --port "$PORT" -c 4096 "${EXTRA_ARGS[@]}"
