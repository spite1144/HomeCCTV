$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$path = Join-Path $root 'logs\status.json'
if (-not (Test-Path $path)) {
    Write-Host 'No supervisor status yet. Check task installation and logs.'
    exit 1
}
$status = Get-Content -Raw -Path $path | ConvertFrom-Json
$stamp = [DateTimeOffset]::Parse($status.updated_at)
$age = ([DateTimeOffset]::Now - $stamp).TotalSeconds
$status | Format-List
if ($age -gt 120) {
    Write-Warning "Status is stale ($([math]::Round($age)) seconds old). The supervisor may not be running."
    exit 2
}
if ($status.stopped -eq $true) {
    Write-Host 'Supervisor stopped.'
    exit 0
}
if ($status.disk_safe -eq $false) {
    Write-Warning 'Disk guard active: recording may be paused. Uploaders may still run.'
    exit 3
}
Write-Host 'Supervisor status is current.'
