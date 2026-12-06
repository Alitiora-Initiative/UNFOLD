$ErrorActionPreference = "Stop"

if (-not (Test-Path "requirements-dev.txt") -or -not (Test-Path "pyproject.toml")) {
    throw "Run this script from the UNFOLD repository root."
}

python -m pip install -r requirements-dev.txt
npx --yes skills add supabase/agent-skills --all
uvx library-skills install --skill fastapi --yes
