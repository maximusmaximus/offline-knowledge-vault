# Offline Knowledge Vault CLI wrapper for Windows PowerShell
$Root = Split-Path -Parent $PSScriptRoot
$Exe = @(
  (Join-Path $Root "dist\okv-windows-x86_64.exe"),
  (Join-Path $Root "dist\okv.exe")
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if ($Exe) {
  & $Exe @args
  exit $LASTEXITCODE
}
python (Join-Path $PSScriptRoot "okv.py") @args
exit $LASTEXITCODE
