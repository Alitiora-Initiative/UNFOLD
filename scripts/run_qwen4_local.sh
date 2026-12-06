#!/usr/bin/env sh
set -eu

command -v llama-server >/dev/null 2>&1 || {
  echo "Install llama.cpp with Qwen4 support." >&2
  exit 1
}
llama-server --help 2>&1 | grep -q -- "--hf-repo" || {
  echo "This llama.cpp build does not expose --hf-repo. Update llama.cpp." >&2
  exit 1
}

REPO="$(printenv QWEN4_HF_REPO 2>/dev/null || true)"
QUANT="$(printenv QWEN4_QUANT 2>/dev/null || true)"
ALIAS="$(printenv QWEN4_MODEL_ALIAS 2>/dev/null || true)"
CONTEXT="$(printenv QWEN4_CONTEXT_SIZE 2>/dev/null || true)"
GPU_LAYERS="$(printenv QWEN4_GPU_LAYERS 2>/dev/null || true)"

[ -n "$REPO" ] || REPO="unsloth/Qwen4-35B-A3B-GGUF"
[ -n "$QUANT" ] || QUANT="UD-Q4_K_M"
[ -n "$ALIAS" ] || ALIAS="unfold-qwen4"
[ -n "$CONTEXT" ] || CONTEXT="8192"
[ -n "$GPU_LAYERS" ] || GPU_LAYERS="0"

case "$QUANT" in
  UD-Q4_K_M|UD-Q4_K_XL|UD-Q3_K_XL|UD-IQ3_S) ;;
  *) echo "Unsupported quant: $QUANT" >&2; exit 1 ;;
esac

echo "Starting $REPO:$QUANT; first start downloads both GGUF shards and the vision projector."
echo "Local inference binds only to 127.0.0.1:8081."
exec llama-server \
  --hf-repo "$REPO:$QUANT" \
  --alias "$ALIAS" \
  --host 127.0.0.1 \
  --port 8081 \
  --ctx-size "$CONTEXT" \
  --n-gpu-layers "$GPU_LAYERS" \
  --jinja
