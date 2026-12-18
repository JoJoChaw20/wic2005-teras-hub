# Exercise the existing Grafana deployment with an isolated empty snapshot volume.
$ErrorActionPreference = 'Stop'
$project = 'teras-phase4-smoke-' + [guid]::NewGuid().ToString('N').Substring(0, 10)
$secretDir = New-Item -ItemType Directory -Path ".cache/$project"
$secretFile = Join-Path $secretDir.FullName 'grafana-password'
$compose = @('compose','-p',$project,'-f','monitoring/docker-compose.live.yml')
$volumeCreated = $false
$composeStarted = $false
try {
    $acl = Get-Acl -LiteralPath $secretDir.FullName
    $acl.SetAccessRuleProtection($true, $false)
    $owner = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $rule = New-Object System.Security.AccessControl.FileSystemAccessRule($owner,'FullControl','ContainerInherit,ObjectInherit','None','Allow')
    $acl.SetAccessRule($rule)
    Set-Acl -LiteralPath $secretDir.FullName -AclObject $acl
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $password = [Convert]::ToBase64String($bytes)
    Set-Content -LiteralPath $secretFile -Value $password -NoNewline -Encoding ASCII
    $env:C5_GRAFANA_PASSWORD_FILE = $secretFile
    $env:C5_LIVE_VOLUME = "$project-monitor"
    $env:C5_LIVE_IMAGE = 'teras-c5-live:phase1c-check'
    $env:C5_LIVE_GRAFANA_PORT = '33308'
    $env:C5_GRAFANA_ADMIN_USER = 'teras-admin'
    $headers = @{ Authorization = 'Basic ' + [Convert]::ToBase64String(
        [Text.Encoding]::ASCII.GetBytes("teras-admin:$password")) }
    docker volume create --label "org.teras-hub.acceptance=$project" $env:C5_LIVE_VOLUME | Out-Null
    if ($LASTEXITCODE) { throw 'Smoke volume creation failed' }
    $volumeCreated = $true
    docker @compose config --quiet
    if ($LASTEXITCODE) { throw 'Compose validation failed' }
    $composeStarted = $true
    docker @compose up -d --no-build --pull never
    if ($LASTEXITCODE) { throw 'Compose startup failed' }
    $base = 'http://127.0.0.1:33308'
    $end = (Get-Date).AddSeconds(65)
    $board = $null
    do {
        try { $board = (Invoke-RestMethod "$base/api/dashboards/uid/teras-c5-live" -Headers $headers -TimeoutSec 3).dashboard }
        catch { Start-Sleep -Seconds 2 }
    } while (-not $board -and (Get-Date) -lt $end)
    if ($board.title -ne 'Teras Hub | Network Operations' -or $board.panels.Count -ne 10) { throw 'Dashboard provisioning differs from Phase 1C' }
    $end = (Get-Date).AddSeconds(30)
    do {
        $provisioned = Invoke-RestMethod "$base/api/v1/provisioning/alert-rules" -Headers $headers -TimeoutSec 5
        $rules = @($provisioned | Where-Object { $_.uid -like 'teras-live-*' })
        if ($rules.Count -eq 6) { break }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $end)
    if ($rules.Count -ne 6) { throw "Expected six provisioned alert rules, observed $($rules.Count)" }
    "PASS authenticated Grafana provisioning of $($board.panels.Count) panels and $($rules.Count) alert rules"
} finally {
    $ErrorActionPreference = 'Continue'
    if ($composeStarted) { docker @compose down --volumes }
    if ($volumeCreated) { docker volume rm $env:C5_LIVE_VOLUME }
    if (Test-Path -LiteralPath $secretFile) { Remove-Item -LiteralPath $secretFile }
    Remove-Item -LiteralPath $secretDir.FullName
}
