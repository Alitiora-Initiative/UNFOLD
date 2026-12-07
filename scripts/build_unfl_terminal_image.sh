#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

command -v docker >/dev/null 2>&1 || {
  echo "Docker Engine or Docker Desktop is required to build UNFL Terminal." >&2
  exit 1
}

ARCH="$(uname -m)"
if [[ "$ARCH" == "arm64" || "$ARCH" == "aarch64" ]]; then
  docker buildx build --platform linux/amd64 --load \
    -f Dockerfile.unfl-terminal -t unfl-terminal:1 .
else
  docker build --pull -f Dockerfile.unfl-terminal -t unfl-terminal:1 .
fi

docker run --rm --pull=never --network=none --read-only \
  --cap-drop=ALL --security-opt=no-new-privileges \
  --pids-limit=128 --memory=2g --memory-swap=2g --cpus=2 \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m \
  --entrypoint /usr/bin/bash unfl-terminal:1 -lc \
  'bash --version >/dev/null && python3 --version && node --version && tsc --version && go version && rustc --version && cargo --version && dotnet --version && forge --version && solc --version && anchor --version && solana --version'

echo "UNFL Terminal image unfl-terminal:1 is ready."
