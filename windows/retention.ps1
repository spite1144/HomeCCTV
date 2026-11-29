# MANUAL ONLY until explicit approval and verified CCTV-Test dry-run.
param([switch]$Execute)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$oldDryRun = $env:HOMECCTV_RETENTION_DRY_RUN
try {
    $env:HOMECCTV_RETENTION_DRY_RUN = if ($Execute) { '0' } else { '1' }
    if ($Execute) {
        Write-Warning 'LIVE RETENTION REQUESTED: camera media older than configured days will be deleted.'
        $confirmation = Read-Host 'Type DELETE to confirm'
        if ($confirmation -cne 'DELETE') { throw 'Cancelled' }
    }
    foreach ($name in @('garage', 'living')) {
        $env:HOMECCTV_CONFIG = Join-Path $root "config\config-$name.json"
        & python (Join-Path $root 'src\retention.py')
        if ($LASTEXITCODE -ne 0) {
            throw "Retention failed for $name (exit $LASTEXITCODE)"
        }
    }
}
finally {
    $env:HOMECCTV_RETENTION_DRY_RUN = $oldDryRun
}
