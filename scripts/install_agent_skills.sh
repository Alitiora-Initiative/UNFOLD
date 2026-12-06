#!/usr/bin/env bash
set -euo pipefail

# Run from the repository root. These commands install upstream-maintained
# agent instructions; they do not install or vendor the FastAPI framework.
if [[ ! -f "requirements-dev.txt" || ! -f "pyproject.toml" ]]; then
  echo "Run this script from the UNFOLD repository root." >&2
  exit 2
fi

python -m pip install -r requirements-dev.txt
npx --yes skills add supabase/agent-skills --all
uvx library-skills install --skill fastapi --yes
