$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskName 'HomeCCTV' -ErrorAction Stop
if ($task.State -eq 'Running') {
    Write-Host 'HomeCCTV is already running.'
    exit 0
}
Start-ScheduledTask -TaskName 'HomeCCTV'
Write-Host 'Requested HomeCCTV start. Check windows\status.ps1 for health.'
