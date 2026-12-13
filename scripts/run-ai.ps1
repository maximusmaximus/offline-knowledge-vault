<#
.SYNOPSIS
  Launch the local Offline AI harness (llama.cpp GGUF server) on Windows.
.EXAMPLE
  .\scripts\run-ai.ps1 -Vault D:\OfflineKnowledgeVault
#>
param(
  [string]$Vault = (Split-Path -Parent $PSScriptRoot),
  [string]$Model = "",
  [int]$Port = 8089,
  [int]$Context = 4096
)
$ErrorActionPreference = "Stop"

if (-not $Model) {
  $hit = Get-ChildItem -Path $Vault -Filter "*.gguf" -Recurse -Depth 3 -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($hit) { $Model = $hit.FullName }
}
if (-not $Model -or -not (Test-Path $Model)) {
  Write-Host "No .gguf model found under $Vault. Download one first, e.g.:" -ForegroundColor Yellow
  Write-Host "  python scripts\okv.py download --id llm-gemma3-270m-gguf,llama-cpp-windows --dest `"$Vault`""
  exit 1
}

$srv = Get-ChildItem -Path (Join-Path $Vault "runtime\windows") -Filter "llama-server.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $srv) {
  $cmd = Get-Command llama-server.exe -ErrorAction SilentlyContinue
  if ($cmd) { $srv = Get-Item $cmd.Source }
}
if (-not $srv) {
  Write-Host "llama-server.exe not found yet; attempting extraction/start via okv..."
  python (Join-Path $PSScriptRoot "okv.py") ai start --vault $Vault --model $Model --port $Port --ctx $Context
  exit $LASTEXITCODE
}

Write-Host "Starting llama-server on http://127.0.0.1:$Port with $Model" -ForegroundColor Cyan
& $srv.FullName -m $Model --host 127.0.0.1 --port $Port -c $Context
