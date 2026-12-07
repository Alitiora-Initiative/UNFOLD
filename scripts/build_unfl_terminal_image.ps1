$ErrorActionPreference = "Stop"
$RepositoryRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepositoryRoot

try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw "Docker Desktop or Docker Engine is required. Install Docker and enable Linux containers first."
    }

    Write-Host "Building UNFL Terminal Ubuntu image..." -ForegroundColor Cyan
    docker build --pull -f Dockerfile.unfl-terminal -t unfl-terminal:1 .
    if ($LASTEXITCODE -ne 0) { throw "Docker failed to build unfl-terminal:1." }

    Write-Host "Verifying the included toolchains and offline Anchor client cache..." -ForegroundColor Cyan
    docker run --rm --pull=never --network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges --pids-limit=128 --memory=2g --memory-swap=2g --cpus=2 --ulimit nofile=512:512 --tmpfs /tmp:rw,noexec,nosuid,nodev,size=256m --tmpfs /home/unfl:rw,nosuid,nodev,size=512m,uid=1000,gid=1000 unfl-terminal:1 -lc "bash --version >/dev/null && python3 --version && node --version && tsc --version && go version && rustc --version && cargo --version && dotnet --version && gcc --version && g++ --version && forge --version && solc --version && anchor --version && solana --version"
    if ($LASTEXITCODE -ne 0) { throw "UNFL Terminal toolchain smoke test failed." }

    Write-Host "UNFL Terminal image unfl-terminal:1 is ready." -ForegroundColor Green
}
finally {
    Pop-Location
}
