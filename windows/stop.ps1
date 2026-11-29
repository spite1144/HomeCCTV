# Graceful stop via supervisor; avoids abrupt termination of active FFmpeg writes.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$logs = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$stopRequest = Join-Path $logs 'stop.request'
Set-Content -Path $stopRequest -Value 'stop' -Encoding ascii
Write-Host 'Graceful stop requested. Supervisor checks this within 1 second.'
Write-Host 'Run windows\status.ps1 to confirm stopped before powering off.'
