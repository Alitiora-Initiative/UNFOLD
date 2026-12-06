$ErrorActionPreference = "Stop"
if (-not (Get-Command llama -ErrorAction SilentlyContinue)) {
    throw "llama.cpp was not found. Install it with: winget install llama.cpp"
}
$repo = $env:UNFOLD_QWEN4_REPO
if (-not $repo) { $repo = "unsloth/Qwen4-35B-A3B-GGUF" }
$quant = $env:UNFOLD_QWEN4_QUANT
if (-not $quant) { $quant = "UD-Q4_K_M" }
Write-Host "Starting local Qwen4. Model: $repo ; quant: $quant"
Write-Host "UD-Q4_K_M first download is approximately 35.2 GB."
& llama serve -hf ($repo + ":" + $quant) --host 127.0.0.1 --port 8081 --alias unfold-qwen4 --ctx-size 8192 --no-webui
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
