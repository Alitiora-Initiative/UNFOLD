$ErrorActionPreference = "Stop"
$server = Get-Command "llama-server.exe" -ErrorAction SilentlyContinue
if (-not $server) { $server = Get-Command "llama-server" -ErrorAction SilentlyContinue }
if (-not $server) { throw "Install llama.cpp with Qwen4 support." }
$helpText = & $server.Source --help 2>&1 | Out-String
if ($helpText -notmatch "--hf-repo") { throw "Update llama.cpp: --hf-repo is required." }

$repo = $env:QWEN4_HF_REPO
if (-not $repo) { $repo = "unsloth/Qwen4-35B-A3B-GGUF" }
$quant = $env:QWEN4_QUANT
if (-not $quant) { $quant = "UD-Q4_K_M" }
$alias = $env:QWEN4_MODEL_ALIAS
if (-not $alias) { $alias = "unfold-qwen4" }
$context = $env:QWEN4_CONTEXT_SIZE
if (-not $context) { $context = "8192" }
$gpuLayers = $env:QWEN4_GPU_LAYERS
if (-not $gpuLayers) { $gpuLayers = "0" }
$effort = $env:QWEN4_REASONING_EFFORT
if (-not $effort) { $effort = "high" }

$allowed = @("UD-Q4_K_M", "UD-Q4_K_XL", "UD-Q3_K_XL", "UD-IQ3_S")
if ($quant -notin $allowed) { throw "Unsupported QWEN4_QUANT: $quant" }
Write-Host "Starting $($repo):$($quant); first start downloads both GGUF shards and the vision projector."
Write-Host "Local inference binds only to 127.0.0.1:8081."
& $server.Source --hf-repo "$($repo):$($quant)" --alias $alias --host 127.0.0.1 --port 8081 --ctx-size $context --n-gpu-layers $gpuLayers --jinja --reasoning-effort $effort
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
