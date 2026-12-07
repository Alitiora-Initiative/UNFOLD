#!/usr/bin/env bash
set -euo pipefail

# Run on the dedicated Build & Verify worker host, never inside generated projects.
command -v docker >/dev/null 2>&1 || {
  echo "Docker CLI is required to build UNFOLD runner images." >&2
  exit 1
}

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

build() {
  local dockerfile="$1"
  local image="$2"
  echo "Building $image from $dockerfile"
  docker build --pull -f "$dockerfile" -t "$image" .
}

build Dockerfile.build-runner unfold-build-runner:1
build Dockerfile.build-runner-native unfold-build-runner-native:1
build Dockerfile.build-runner-dotnet unfold-build-runner-dotnet:1
build Dockerfile.build-runner-go unfold-build-runner-go:1
build Dockerfile.build-runner-rust unfold-build-runner-rust:1
build Dockerfile.build-runner-typescript unfold-build-runner-typescript:1
build Dockerfile.build-runner-solidity unfold-build-runner-solidity:1
build Dockerfile.build-runner-zig unfold-build-runner-zig:1

echo "All UNFOLD Build & Verify runner images were built."
