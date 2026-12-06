#!/usr/bin/env bash
set -euo pipefail
if ! command -v llama >/dev/null 2>&1; then
  echo "llama.cpp was not found. Install the current llama.cpp release first." >&2
  exit 1
fi
repo="$(printenv UNFOLD_QWEN4_REPO || printf '%s' 'unsloth/Qwen4-35B-A3B-GGUF')"
quant="$(printenv UNFOLD_QWEN4_QUANT || printf '%s' 'UD-Q4_K_M')"
echo "Starting local Qwen4. Model: $repo ; quant: $quant"
echo "UD-Q4_K_M first download is approximately 35.2 GB."
exec llama serve -hf "$repo:$quant" --host 127.0.0.1 --port 8081 --alias unfold-qwen4 --ctx-size 8192 --no-webui
