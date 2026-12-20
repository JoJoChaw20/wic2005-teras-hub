param(
    [string]$Image = 'teras-c3:dev',
    [int]$TimeoutSeconds = 150
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$run = [guid]::NewGuid().ToString('N').Substring(0, 8)
$project = "teras-curveball-auto-$run"
$lab = "$project-lab"
$volume = "$project-observations"
$grafanaImage = "teras-c5-live:curveball-$run"
$table = "teras_cb_$run"
$evidenceRoot = Join-Path $repo 'evidence\curveball\run-12-automated'
$secretDirectory = Join-Path $repo ".cache\$project"
$secret = Join-Path $secretDirectory 'grafana-password'
$label = 'org.teras-hub.acceptance'
$compose = @('compose', '-p', $project, '-f', 'monitoring/docker-compose.live.yml')
$environmentNames = @(
    'C5_LIVE_VOLUME', 'C5_LIVE_IMAGE', 'C5_LIVE_PROJECT',
    'C5_LIVE_GRAFANA_PORT', 'C5_GRAFANA_PASSWORD_FILE', 'C5_GRAFANA_ADMIN_USER'
)
$previousEnvironment = @{}
$ownedLab = $false
$ownedVolume = $false
$composeMayExist = $false
$removeGrafanaImage = $false
$faultInstalled = $false
$failure = $null
$cleanupErrors = [System.Collections.Generic.List[string]]::new()
if (-not (Test-Path -LiteralPath $evidenceRoot)) {
    New-Item -ItemType Directory -Path $evidenceRoot | Out-Null
}
$attempt = @(Get-ChildItem -LiteralPath $evidenceRoot -Directory -Filter 'attempt-*').Count + 1
$evidence = Join-Path $evidenceRoot ('attempt-{0:D2}' -f $attempt)
if (Test-Path -LiteralPath $evidence) {
    throw "Refusing to overwrite existing attempt evidence: $evidence"
}
New-Item -ItemType Directory -Path $evidence | Out-Null
$eventsPath = Join-Path $evidence 'events.jsonl'
$queriesPath = Join-Path $evidence 'queries.jsonl'
$logPath = Join-Path $evidence 'runner.log'
New-Item -ItemType Directory -Path $secretDirectory | Out-Null

foreach ($name in $environmentNames) {
    $previousEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

function Write-Log([string]$Text) {
    Add-Content -LiteralPath $logPath -Value $Text -Encoding utf8
}

function Add-Event([string]$Stage, [hashtable]$Details = @{}) {
    $event = [ordered]@{
        timestamp_utc = [DateTimeOffset]::UtcNow.ToString('o')
        stage = $Stage
    }
    foreach ($key in $Details.Keys) { $event[$key] = $Details[$key] }
    Add-Content -LiteralPath $eventsPath -Value ($event | ConvertTo-Json -Compress -Depth 12) -Encoding utf8
}

function Invoke-Logged([string]$Command, [string[]]$Arguments) {
    Write-Log ("`n> {0} {1}" -f $Command, ($Arguments -join ' '))
    $output = & $Command @Arguments 2>&1
    $exitCode = $LASTEXITCODE
    foreach ($line in $output) { Write-Log ([string]$line) }
    Write-Log "exit_code=$exitCode"
    if ($exitCode -ne 0) { throw "$Command failed with exit code $exitCode" }
    return $output
}

function Query-Prometheus([string]$Expression, [string]$Stage) {
    $escaped = [uri]::EscapeDataString($Expression)
    $response = Invoke-RestMethod "$grafana/api/datasources/proxy/uid/teras-prometheus/api/v1/query?query=$escaped" `
        -Headers $headers -TimeoutSec 8
    if ($response.status -ne 'success') { throw "Prometheus query failed: $Expression" }
    $result = @($response.data.result)
    $row = [ordered]@{
        timestamp_utc = [DateTimeOffset]::UtcNow.ToString('o')
        stage = $Stage
        expression = $Expression
        result = $result
    }
    Add-Content -LiteralPath $queriesPath -Value ($row | ConvertTo-Json -Compress -Depth 16) -Encoding utf8
    return $result
}

function Test-ExpectedResearchState([string]$Expected, [string]$Stage) {
    $health = @(Query-Prometheus 'teras_research_service_health{tenant="research"}' $Stage)
    $services = @(Query-Prometheus 'teras_research_service_up{tenant="research",port="8080"}' $Stage)
    $expectedValue = @{ Up = '1'; Down = '0'; Unknown = '-1' }[$Expected]
    if ($health.Count -ne 1 -or $health[0].value[1] -ne $expectedValue) { return $false }
    if ($services.Count -ne 2 -or @($services | Where-Object { $_.value[1] -ne $expectedValue }).Count) {
        return $false
    }
    $families = @($services | ForEach-Object { $_.metric.family } | Sort-Object -Unique)
    if (($families -join ',') -ne 'ipv4,ipv6') {
        return $false
    }
    if ($Expected -eq 'Up') {
        $identity = @(Query-Prometheus 'teras_research_endpoint_identity{tenant="research",port="8080"}' $Stage)
        if ($identity.Count -ne 2 -or @($identity | Where-Object { $_.value[1] -ne '1' }).Count) {
            return $false
        }
    }
    if ($Expected -eq 'Unknown') {
        $collector = @(Query-Prometheus 'teras_research_collector_up{environment="live"}' $Stage)
        $stale = @(Query-Prometheus 'teras_research_observation_stale{tenant="research",port="8080"}' $Stage)
        if ($collector.Count -ne 1 -or $collector[0].value[1] -ne '-1' -or
            $stale.Count -ne 2 -or @($stale | Where-Object { $_.value[1] -ne '1' }).Count) {
            return $false
        }
    }
    return $true
}

function Wait-ResearchState([string]$Expected, [string]$Stage) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        if (Test-ExpectedResearchState $Expected $Stage) {
            Add-Event "$($Stage)_observed" @{ state = $Expected; ipv4_ipv6 = 'both'; timeout_seconds = $TimeoutSeconds }
            return
        }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw "Timed out waiting for research $Expected over both address families"
}

function Test-ActiveAlert([string]$AlertName, [string]$Stage) {
    $alerts = @(Invoke-RestMethod "$grafana/api/alertmanager/grafana/api/v2/alerts" `
        -Headers $headers -TimeoutSec 8)
    $active = @($alerts | Where-Object {
        $_.labels.alertname -eq $AlertName -and $_.status.state -in @('active', 'firing')
    })
    Add-Content -LiteralPath $queriesPath -Value (
        [ordered]@{
            timestamp_utc = [DateTimeOffset]::UtcNow.ToString('o')
            stage = $Stage
            alert = $AlertName
            active = ($active.Count -gt 0)
            states = @($active | ForEach-Object { $_.status.state })
        } | ConvertTo-Json -Compress -Depth 8
    ) -Encoding utf8
    return $active.Count -gt 0
}

function Wait-ActiveAlert([string]$AlertName, [string]$Stage) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        if (Test-ActiveAlert $AlertName $Stage) {
            Add-Event "$($Stage)_alert_observed" @{ alert = $AlertName }
            return
        }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw "Timed out waiting for active Grafana alert: $AlertName"
}

function Test-LabReady {
    $probe = "import json,pathlib,sys; p=pathlib.Path('/monitor/status.json'); r=pathlib.Path('/monitor/research-status.json'); sys.exit(10) if not p.is_file() or not r.is_file() else None; a=json.loads(p.read_text()); b=json.loads(r.read_text()); sys.exit(11) if a.get('status')!='running' or b.get('status')!='running' else print('ready')"
    $output = & docker exec $lab python3 -c $probe 2>&1
    $exitCode = $LASTEXITCODE
    foreach ($line in $output) { Write-Log ([string]$line) }
    if ($exitCode -eq 0) { return $true }
    if ($exitCode -in @(10, 11)) { return $false }
    throw "C4 readiness probe failed with exit code $exitCode"
}

function Remove-OwnedResources {
    if ($faultInstalled -and $ownedLab) {
        try {
            $state = (Invoke-Logged docker @('exec', $lab, 'cat', '/monitor/status.json') | Out-String) |
                ConvertFrom-Json
            $b2Pid = [int]$state.namespace_pids.b2
            $namespace = "/proc/$b2Pid/ns/net"
            Invoke-Logged docker @('exec', $lab, 'nsenter', "--net=$namespace", '--',
                'nft', 'delete', 'table', 'inet', $table) | Out-Null
            Add-Event 'fault_removed_during_cleanup' @{ table = $table; b2_namespace_pid = $b2Pid }
            $script:faultInstalled = $false
        } catch {
            $cleanupErrors.Add("Fault removal failed: $($_.Exception.Message)")
        }
    }

    if ($composeMayExist) {
        try {
            Invoke-Logged pwsh @('-NoProfile', '-File', (Join-Path $PSScriptRoot 'deploy-curveball.ps1'), '-Stop') |
                Out-Null
        } catch {
            $cleanupErrors.Add("Monitoring stack shutdown failed: $($_.Exception.Message)")
        }
    }

    if ($ownedLab) {
        try {
            $labels = (Invoke-Logged docker @('inspect', '--format', '{{json .Config.Labels}}', $lab) |
                Out-String) | ConvertFrom-Json
            if ($labels.$label -ne $lab) { throw 'Lab ownership label mismatch' }
            Invoke-Logged docker @('logs', $lab) |
                Set-Content -LiteralPath (Join-Path $evidence 'lab-log.txt') -Encoding utf8
            Invoke-Logged docker @('stop', '--timeout', '32', $lab) | Out-Null
            Invoke-Logged docker @('inspect', '--format', '{{.State.Running}} {{.State.ExitCode}}', $lab) |
                Set-Content -LiteralPath (Join-Path $evidence 'lab-stop.txt') -Encoding utf8
            Invoke-Logged docker @('rm', $lab) | Out-Null
            $script:ownedLab = $false
        } catch {
            $cleanupErrors.Add("Lab cleanup failed: $($_.Exception.Message)")
        }
    }

    if ($composeMayExist) {
        $prometheusVolume = "${project}_prometheus-data"
        $volumeExists = & docker volume inspect $prometheusVolume 2>$null
        if ($LASTEXITCODE -eq 0) {
            try {
                $labels = (Invoke-Logged docker @('volume', 'inspect', '--format', '{{json .Labels}}',
                    $prometheusVolume) | Out-String) | ConvertFrom-Json
                if ($labels.'com.docker.compose.project' -ne $project) {
                    throw 'Prometheus volume ownership label mismatch'
                }
                Invoke-Logged docker @('volume', 'rm', $prometheusVolume) | Out-Null
            } catch {
                $cleanupErrors.Add("Prometheus volume cleanup failed: $($_.Exception.Message)")
            }
        }
    }

    if ($ownedVolume) {
        try {
            $labels = (Invoke-Logged docker @('volume', 'inspect', '--format', '{{json .Labels}}', $volume) |
                Out-String) | ConvertFrom-Json
            if ($labels.$label -ne $volume) { throw 'Observation volume ownership label mismatch' }
            Invoke-Logged docker @('volume', 'rm', $volume) | Out-Null
            $script:ownedVolume = $false
        } catch {
            $cleanupErrors.Add("Observation volume cleanup failed: $($_.Exception.Message)")
        }
    }

    if ($removeGrafanaImage) {
        try { Invoke-Logged docker @('image', 'rm', $grafanaImage) | Out-Null }
        catch { $cleanupErrors.Add("Exporter image cleanup failed: $($_.Exception.Message)") }
    }
    if (Test-Path -LiteralPath $secret) { Remove-Item -LiteralPath $secret -Force }
    if (Test-Path -LiteralPath $secretDirectory) {
        try { Remove-Item -LiteralPath $secretDirectory -Force }
        catch { $cleanupErrors.Add("Temporary secret directory cleanup failed: $($_.Exception.Message)") }
    }
    foreach ($name in $environmentNames) {
        [Environment]::SetEnvironmentVariable($name, $previousEnvironment[$name], 'Process')
    }
}

try {
    $imageId = (Invoke-Logged docker @('image', 'inspect', '--format', '{{.Id}}', $Image) | Out-String).Trim()
    $existingLab = & docker inspect $lab 2>$null
    if ($LASTEXITCODE -eq 0) { throw "Refusing to use pre-existing container $lab" }
    $existingVolume = & docker volume inspect $volume 2>$null
    if ($LASTEXITCODE -eq 0) { throw "Refusing to use pre-existing volume $volume" }
    $existingGrafanaImage = & docker image inspect $grafanaImage 2>$null
    if ($LASTEXITCODE -eq 0) { throw "Refusing to replace pre-existing image $grafanaImage" }

    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = [int]$listener.LocalEndpoint.Port
    $listener.Stop()

    $acl = Get-Acl -LiteralPath $secretDirectory
    $acl.SetAccessRuleProtection($true, $false)
    $owner = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
        $owner, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow'
    )
    $acl.SetAccessRule($rule)
    Set-Acl -LiteralPath $secretDirectory -AclObject $acl
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $password = [Convert]::ToBase64String($bytes)
    Set-Content -LiteralPath $secret -Value $password -NoNewline -Encoding ascii
    $env:C5_LIVE_VOLUME = $volume
    $env:C5_LIVE_IMAGE = $grafanaImage
    $env:C5_LIVE_PROJECT = $project
    $env:C5_LIVE_GRAFANA_PORT = "$port"
    $env:C5_GRAFANA_PASSWORD_FILE = $secret
    $env:C5_GRAFANA_ADMIN_USER = 'teras-admin'
    $basic = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("teras-admin:$password"))
    $headers = @{ Authorization = "Basic $basic" }
    $grafana = "http://127.0.0.1:$port"

    $commands = @"
docker volume create --label "$label=$volume" $volume
docker run -d --init --name $lab --label "$label=$lab" --privileged --network none --pull never -e PYTHONPATH=/lab -e PYTHONDONTWRITEBYTECODE=1 -v "${repo}:/lab:ro" -v "${volume}:/monitor" -w /lab --entrypoint python3 $Image -B /lab/evidence/c5-c6/phase4-run-01/bootstrap.py
pwsh -NoProfile -File scripts/deploy-curveball.ps1
"@
    Set-Content -LiteralPath (Join-Path $evidence 'commands.txt') -Value $commands -Encoding utf8
    $provenance = [ordered]@{
        started_utc = [DateTimeOffset]::UtcNow.ToString('o')
        revision = (Invoke-Logged git @('-C', $repo, 'rev-parse', 'HEAD') | Out-String).Trim()
        worktree = @(Invoke-Logged git @('-C', $repo, 'status', '--short'))
        lab_image = $Image
        lab_image_id = $imageId
        project = $project
        recovery_enabled = $false
        grafana_port = $port
        acceptance_script_sha256 = (Get-FileHash -Algorithm SHA256 `
            -LiteralPath (Join-Path $PSScriptRoot 'run-curveball-acceptance.ps1')).Hash
    }
    $provenance | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $evidence 'provenance.json') -Encoding utf8

    Invoke-Logged docker @('volume', 'create', '--label', "$label=$volume", $volume) | Out-Null
    $ownedVolume = $true
    Invoke-Logged docker @('run', '-d', '--init', '--name', $lab, '--label', "$label=$lab",
        '--privileged', '--network', 'none', '--pull', 'never', '-e', 'PYTHONPATH=/lab',
        '-e', 'PYTHONDONTWRITEBYTECODE=1', '-v', "${repo}:/lab:ro", '-v', "${volume}:/monitor",
        '-w', '/lab', '--entrypoint', 'python3', $Image, '-B',
        '/lab/evidence/c5-c6/phase4-run-01/bootstrap.py') | Out-Null
    $ownedLab = $true

    $ready = $false
    $readinessDeadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        $running = (Invoke-Logged docker @('inspect', '--format', '{{.State.Running}}', $lab) |
            Out-String).Trim()
        if ($running -ne 'true') { throw 'C4 lab exited before monitor readiness' }
        if (Test-LabReady) {
            $ready = $true
            break
        }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $readinessDeadline)
    if (-not $ready) {
        Invoke-Logged docker @('logs', $lab) |
            Set-Content -LiteralPath (Join-Path $evidence 'lab-startup-failure.txt') -Encoding utf8
        throw 'C4 lab did not publish research observations in time'
    }
    Invoke-Logged docker @('inspect', '--format',
        'Network={{.HostConfig.NetworkMode}} PidMode={{.HostConfig.PidMode}}', $lab) |
        Set-Content -LiteralPath (Join-Path $evidence 'lab-isolation.txt') -Encoding utf8
    Invoke-Logged docker @('volume', 'inspect', '--format', '{{json .Labels}}', $volume) |
        Set-Content -LiteralPath (Join-Path $evidence 'observation-volume-labels.json') -Encoding utf8
    Add-Event 'lab_ready' @{ image = $Image; image_id = $imageId; recovery_enabled = $false }

    $composeMayExist = $true
    $removeGrafanaImage = $true
    Invoke-Logged pwsh @('-NoProfile', '-File', (Join-Path $PSScriptRoot 'deploy-curveball.ps1')) |
        Set-Content -LiteralPath (Join-Path $evidence 'deployment-output.txt') -Encoding utf8

    Wait-ResearchState 'Up' 'healthy'

    $labState = ((Invoke-Logged docker @('exec', $lab, 'cat', '/monitor/status.json') | Out-String) |
        ConvertFrom-Json)
    $b2Pid = [int]$labState.namespace_pids.b2
    if ($b2Pid -le 1) { throw 'C4 state did not provide a valid B2 namespace PID' }
    $namespace = "/proc/$b2Pid/ns/net"
    Invoke-Logged docker @('exec', $lab, 'nsenter', "--net=$namespace", '--',
        'nft', 'add', 'table', 'inet', $table) | Out-Null
    $faultInstalled = $true
    Invoke-Logged docker @('exec', $lab, 'nsenter', "--net=$namespace", '--',
        'nft', 'add', 'chain', 'inet', $table, 'input',
        '{ type filter hook input priority -100; policy accept; }') | Out-Null
    Invoke-Logged docker @('exec', $lab, 'nsenter', "--net=$namespace", '--',
        'nft', 'add', 'rule', 'inet', $table, 'input', 'tcp', 'dport', '8080', 'drop') | Out-Null
    $fault = Invoke-Logged docker @('exec', $lab, 'nsenter', "--net=$namespace", '--',
        'nft', 'list', 'table', 'inet', $table)
    $fault | Set-Content -LiteralPath (Join-Path $evidence 'fault-table.txt') -Encoding utf8
    Add-Event 'fault_injected' @{ table = $table; b2_namespace_pid = $b2Pid; protocol = 'tcp'; port = 8080 }
    Wait-ResearchState 'Down' 'outage'
    Wait-ActiveAlert 'Research service down' 'outage'

    Invoke-Logged docker @('exec', $lab, 'nsenter', "--net=$namespace", '--',
        'nft', 'delete', 'table', 'inet', $table) | Out-Null
    $faultInstalled = $false
    Add-Event 'fault_removed' @{ table = $table; b2_namespace_pid = $b2Pid }
    Wait-ResearchState 'Up' 'restored'

    $research = ((Invoke-Logged docker @('exec', $lab, 'cat', '/monitor/research-status.json') |
        Out-String) | ConvertFrom-Json)
    $workerPid = [int]$research.worker_pid
    if ($workerPid -le 1) { throw 'Research status did not provide a valid worker PID' }
    Invoke-Logged docker @('exec', $lab, 'kill', '-TERM', "$workerPid") | Out-Null
    Add-Event 'research_worker_stopped' @{ worker_pid = $workerPid }
    Wait-ResearchState 'Unknown' 'missing_observations'
    Wait-ActiveAlert 'Research observations unknown or stale' 'missing_observations'

    Add-Event 'acceptance_passed' @{
        checks = @('Up_ipv4_ipv6_identity', 'Down_ipv4_ipv6', 'Down_alert',
            'Up_after_fault_removal', 'Unknown_ipv4_ipv6_stale', 'Unknown_alert')
    }
    Write-Log 'PASS automated Curveball acceptance: Up, B2-only Down and alert, restored Up, research-worker-loss Unknown and alert.'
} catch {
    $failure = $_.Exception.Message
    Write-Log "FAIL $failure"
    Add-Event 'acceptance_failed' @{ error = $failure }
} finally {
    Remove-OwnedResources
    $result = [ordered]@{
        completed_utc = [DateTimeOffset]::UtcNow.ToString('o')
        result = if ($failure -or $cleanupErrors.Count) { 'FAIL' } else { 'PASS' }
        failure = $failure
        cleanup_errors = @($cleanupErrors)
    }
    $result | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $evidence 'result.json') -Encoding utf8
    if (-not $failure -and -not $cleanupErrors.Count) {
        Write-Log 'CLEANUP PASS: owned lab, volumes, Compose project, image and temporary password removed.'
    } elseif ($cleanupErrors.Count) {
        foreach ($errorText in $cleanupErrors) { Write-Log "CLEANUP ERROR $errorText" }
    }
}

if ($failure) { throw "Curveball acceptance failed; see $evidence. $failure" }
if ($cleanupErrors.Count) { throw "Curveball acceptance cleanup was incomplete; see $evidence." }
Write-Output "PASS Curveball acceptance. Evidence: $evidence"
