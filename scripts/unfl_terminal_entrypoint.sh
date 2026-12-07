#!/usr/bin/env bash
set -euo pipefail

# Seed each local user's persistent workspace cache from the trusted image.
# The shell itself remains offline; npm may only use already-baked package tarballs.
CACHE_DIR="/workspace/.unfl/npm-cache"
mkdir -p "$CACHE_DIR"
if [[ ! -d "$CACHE_DIR/_cacache" ]]; then
  cp -R /opt/unfl-npm-cache/. "$CACHE_DIR/"
fi
export NPM_CONFIG_CACHE="$CACHE_DIR"
export NPM_CONFIG_OFFLINE=true
export npm_config_update_notifier=false
export npm_config_fund=false
export npm_config_audit=false

if [[ "${1:-}" == -* ]]; then
  set -- /usr/bin/bash "$@"
fi
exec "$@"
