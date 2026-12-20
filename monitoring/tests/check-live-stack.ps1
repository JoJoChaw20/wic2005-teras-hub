param([string]$Image = 'teras-c5-live:phase1c-check', [int]$Port = 33307)

# Run from the repository root. The isolated deployment uses synthetic fixtures.
$ErrorActionPreference = 'Stop'
$run = [guid]::NewGuid().ToString('N').Substring(0, 10)
$project = "teras-c5-offline-$run"
$fixture = "$project-fixture"
$secretDirectory = New-Item -ItemType Directory -Path ".cache/$project" -Force
$secret = Join-Path $secretDirectory.FullName 'grafana-password'
$environmentNames = @('C5_LIVE_VOLUME', 'C5_LIVE_IMAGE', 'C5_LIVE_GRAFANA_PORT',
                      'C5_GRAFANA_PASSWORD_FILE', 'C5_GRAFANA_ADMIN_USER')
$previousEnvironment = @{}
foreach ($name in $environmentNames) {
    $previousEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
$compose = @('compose', '-p', $project, '-f', 'monitoring/docker-compose.live.yml')
$volumeCreated = $false
$fixtureStarted = $false
$composeStarted = $false

function Wait-For([string]$Description, [scriptblock]$Condition, [int]$Seconds = 100) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        if (& $Condition) { Write-Output "PASS $Description"; return }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw "Timed out waiting for $Description"
}

function Find-Notification([string]$State) {
    $ErrorActionPreference = 'Continue'
    $lines = docker @compose exec -T notifications sh -c 'test ! -f /tmp/alerts.jsonl || cat /tmp/alerts.jsonl' 2>$null
    return [bool]($lines | Select-String -SimpleMatch "webhook_$State")
}

function Active-Alert([string]$Title) {
    $ErrorActionPreference = 'Stop'
    $alerts = Invoke-RestMethod "$grafana/api/alertmanager/grafana/api/v2/alerts" -Headers $headers -TimeoutSec 5
    return @($alerts | Where-Object {
        $_.labels.alertname -eq $Title -and $_.status.state -in @('active', 'firing')
    }).Count -gt 0
}

try {
    $acl = Get-Acl -LiteralPath $secretDirectory.FullName
    $acl.SetAccessRuleProtection($true, $false)
    $owner = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $rule = New-Object System.Security.AccessControl.FileSystemAccessRule($owner,'FullControl',
        'ContainerInherit,ObjectInherit','None','Allow')
    $acl.SetAccessRule($rule)
    Set-Acl -LiteralPath $secretDirectory.FullName -AclObject $acl
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $password = [Convert]::ToBase64String($bytes)
    Set-Content -LiteralPath $secret -Value $password -NoNewline -Encoding ascii
    $env:C5_LIVE_VOLUME = "$project-observations"
    $env:C5_LIVE_IMAGE = $Image
    $env:C5_LIVE_GRAFANA_PORT = "$Port"
    $env:C5_GRAFANA_PASSWORD_FILE = $secret
    $env:C5_GRAFANA_ADMIN_USER = 'teras-admin'
    $basic = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("teras-admin:$password"))
    $headers = @{ Authorization = "Basic $basic" }
    $grafana = "http://127.0.0.1:$Port"

    docker build --no-cache -f monitoring/exporter/Dockerfile.live -t $Image .
    if ($LASTEXITCODE -ne 0) { throw 'Could not build the current live exporter image' }
    docker @compose pull prometheus grafana
    if ($LASTEXITCODE -ne 0) { throw 'Could not pull the pinned Prometheus/Grafana test images' }
    docker volume create $env:C5_LIVE_VOLUME | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not create test volume' }
    $volumeCreated = $true
    docker @compose config --quiet
    if ($LASTEXITCODE -ne 0) { throw 'Invalid live Compose configuration' }
    $composeStarted = $true
    docker @compose up -d --no-build --pull never
    if ($LASTEXITCODE -ne 0) { throw 'Could not start offline component stack' }

    Wait-For 'Grafana authenticated dashboard provisioning' {
        try {
            $script:dashboard = (Invoke-RestMethod "$grafana/api/dashboards/uid/teras-c5-live" -Headers $headers -TimeoutSec 3).dashboard
            return $dashboard.panels.Count -eq 13
        } catch { return $false }
    }
    $rules = Invoke-RestMethod "$grafana/api/v1/provisioning/alert-rules" -Headers $headers -TimeoutSec 5
    if (@($rules | Where-Object { $_.uid -like 'teras-live-*' -or $_.uid -like 'teras-research-*' }).Count -ne 8) {
        throw 'Expected eight provisioned Grafana rules'
    }

    function Query([string]$Expression) {
        $escaped = [uri]::EscapeDataString($Expression)
        $queried = Invoke-RestMethod "$grafana/api/datasources/proxy/uid/teras-prometheus/api/v1/query?query=$escaped" -Headers $headers -TimeoutSec 5
        if ($queried.status -ne 'success') { throw "PromQL query failed: $Expression" }
        return $queried.data.result
    }

    Wait-For 'scrape is up while collector is unavailable' {
        try {
            return (Query 'up{job="teras-live"}').value[1] -eq '1' -and
                   (Query 'teras_live_collector_up').value[1] -eq '0'
        } catch { return $false }
    }
    Wait-For 'Grafana firing notification reached the local receiver' { Find-Notification firing }

    $publish = @'
import time
import json
from collections import deque
from pathlib import Path
from uuid import uuid4
from monitoring.live_monitor import ObservationStream
from monitoring.live_probe import PROBES, Result, clock_sample, encode
from monitoring.live_history import SCHEMA_VERSION, publish_snapshot
from monitoring.live_share import (
    READER_GID, RESEARCH_SESSION_FILE, RESEARCH_STATUS_FILE, SESSION_FILE, STATUS_FILE, snapshot_share,
)
from monitoring.research_history import HISTORY_CAPACITY, MAX_AGE_NS, RESEARCH_PROBES, SCHEMA_VERSION as RESEARCH_SCHEMA_VERSION
from monitoring.research_probe import encode as encode_research
directory = Path('/monitor')
ids = dict(lab_generation=uuid4().hex, worker_generation=uuid4().hex)
rids = dict(lab_generation=ids['lab_generation'], worker_generation=uuid4().hex)
research_history = deque(maxlen=HISTORY_CAPACITY)
research_sequence = 0
started_at = time.monotonic()
with snapshot_share(directory):
    publish_snapshot(directory / SESSION_FILE, ids, shared_gid=READER_GID)
    publish_snapshot(directory / RESEARCH_SESSION_FILE, rids, shared_gid=READER_GID)
    stream = ObservationStream(**ids, started=clock_sample())
    while True:
        for probe in PROBES:
            start = clock_sample()
            time.sleep(.003)
            if probe.port is None:
                result = Result('success', 1.25)
            elif probe.port == 8080:
                result = Result('success', identity='a2', connected=True)
            else:
                result = Result('timeout', connected=False)
            stream.feed(encode(probe, result, stream.sequence + 1, **ids, started=start, completed=clock_sample()))
        publish_snapshot(directory / STATUS_FILE, dict(
            **ids, schema_version=SCHEMA_VERSION, status='running', reason=None, cleanup_failed=False,
            worker_pid=101, listener_pids=list(range(102, 110)), worker_returncode=None, listener_returncodes=[None] * 8,
            namespace_pids=dict(a1=81, a2=82, b1=83, b2=84), history=stream.history('running'),
            observations=list(stream.latest.values()), expires_monotonic_ns=stream.expires_ns(), last_sequence=stream.sequence,
        ), shared_gid=READER_GID)
        elapsed = time.monotonic() - started_at
        research_result = (Result('timeout', connected=False)
                           if 35 <= elapsed < 80 else Result('success', identity='b2', connected=True))
        if elapsed < 80:
            for probe in RESEARCH_PROBES:
                start = clock_sample()
                time.sleep(.003)
                research_sequence += 1
                research_history.append(json.loads(encode_research(
                    probe['family'], research_result, research_sequence, **rids,
                    started=start, completed=clock_sample())))
            latest = {row['probe']: row for row in research_history}
            publish_snapshot(directory / RESEARCH_STATUS_FILE, dict(
                schema_version=RESEARCH_SCHEMA_VERSION, status='running', reason=None,
                **rids, worker_pid=112, worker_returncode=None, last_sequence=research_sequence,
                expires_monotonic_ns=min(row['completed_monotonic_ns'] for row in latest.values()) + MAX_AGE_NS,
                history=list(research_history),
            ), shared_gid=READER_GID)
        time.sleep(2)
'@
    $runArgs = @('run','-d','--pull=never','--name',$fixture,'--network','none','--user','0:0',
                 '--group-add','65534','--cap-drop','ALL','-v',"${PWD}:/lab:ro",
                 '-v',"${env:C5_LIVE_VOLUME}:/monitor",'-e','PYTHONPATH=/lab','-w','/lab',
                 '--entrypoint','python',$Image,'-B','-c',$publish)
    docker @runArgs | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not start synthetic fixture publisher' }
    $fixtureStarted = $true

    Wait-For 'validated synthetic history is scraped' {
        try { return (Query 'teras_live_history_valid').value[1] -eq '1' } catch { return $false }
    }
    Wait-For 'fresh research service reports Up' {
        try {
            return (Query 'teras_research_service_health{tenant="research"}').value[1] -eq '1' -and
                   (Query 'teras_research_collector_up').value[1] -eq '1'
        } catch { return $false }
    }
    docker @compose exec -T exporter sh -ec 'test $(id -u) = 65534 && test -r /monitor/status.json && test ! -w /monitor/status.json'
    if ($LASTEXITCODE -ne 0) { throw 'Exporter identity or read-only snapshot mount differs from the contract' }
    'PASS unprivileged exporter reads the snapshot through a read-only mount'
    foreach ($panel in $dashboard.panels) {
        foreach ($target in $panel.targets) {
            if (@(Query $target.expr).Count -eq 0) { throw "No samples for $($panel.title)" }
        }
    }
    $policy = @(Query 'teras_live_policy_denial{port="8081"}')
    if ($policy.Count -ne 2 -or @($policy | Where-Object { $_.value[1] -ne '1' }).Count) {
        throw 'Expected policy denial in both families'
    }
    'PASS all dashboard queries return data and both IP families show expected denial'
    Wait-For 'Grafana research Down alert from fresh HTTP failures' {
        try {
            return (Query 'teras:research_service_down').value[1] -eq '1' -and
                   (Active-Alert 'Research service down')
        } catch { return $false }
    } 100
    Wait-For 'Grafana research Unknown alert from stale observations' {
        try {
            return (Query 'teras:research_observations_unknown').value[1] -eq '1' -and
                   (Active-Alert 'Research observations unknown or stale')
        } catch { return $false }
    } 100
    Wait-For 'Grafana resolved notification reached the local receiver' { Find-Notification resolved }
    docker @compose exec -T notifications cat /tmp/alerts.jsonl
    if ($LASTEXITCODE -ne 0) { throw 'Unable to read local notification evidence' }
} finally {
    $ErrorActionPreference = 'Continue'
    if ($fixtureStarted) { docker rm -f $fixture | Out-Null }
    if ($composeStarted) { docker @compose down --volumes | Out-Null }
    if ($volumeCreated) { docker volume rm $env:C5_LIVE_VOLUME | Out-Null }
    if (Test-Path -LiteralPath $secret) { Remove-Item -LiteralPath $secret -Force }
    Remove-Item -LiteralPath $secretDirectory.FullName
    foreach ($name in $environmentNames) {
        [Environment]::SetEnvironmentVariable($name, $previousEnvironment[$name], 'Process')
    }
}
