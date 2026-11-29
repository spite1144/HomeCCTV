# Install a logon-triggered HomeCCTV task under the CURRENT Windows user.
# It uses the user's existing rclone remote; it does not alter EMBY or G:.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$configDir = Join-Path $root 'config'
$recordings = Join-Path $root 'recordings'
$logs = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $configDir, $recordings, $logs | Out-Null

foreach ($binary in @('python', 'ffmpeg', 'ffprobe', 'rclone')) {
    if (-not (Get-Command $binary -ErrorAction SilentlyContinue)) {
        throw "Missing executable: $binary (add it to PATH before installing)"
    }
}
foreach ($name in @('garage', 'living')) {
    if (-not (Test-Path (Join-Path $configDir "config-$name.json"))) {
        throw "Missing config/config-$name.json. Migrate the Termux configuration first."
    }
}
if (-not (Test-Path (Join-Path $configDir 'secrets.env'))) {
    throw "Missing local config/secrets.env. Never put credentials in GitHub."
}
$timeZone = (Get-TimeZone).Id
if ($timeZone -ne 'SE Asia Standard Time') {
    throw "Windows timezone must be 'SE Asia Standard Time', got '$timeZone'."
}

$python = (Get-Command python).Source
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $python -Argument ('-u "' + (Join-Path $root 'src\supervisor.py') + '"') -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
Register-ScheduledTask -TaskName 'HomeCCTV' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Write-Host "HomeCCTV scheduled task installed (AtLogOn; current user: $identity)."
Write-Host "No recording started. Use windows\start.ps1 after verifying config."
Write-Host 'NOTE: AtLogOn runs after user signs in, not before Windows login.'
