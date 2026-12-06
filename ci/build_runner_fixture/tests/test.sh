#!/usr/bin/env bash
set -euo pipefail
if [[ "$((6 * 7))" -ne 42 ]]; then
  echo "Ubuntu Bash test failed" >&2
  exit 1
fi
printf '%s\\n' "Ubuntu Bash test: PASS"
