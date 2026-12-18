param([switch]$MonitoringOnly)

$ErrorActionPreference = 'Stop'
$e = 'evidence/integration/phase5-run-01'
$project = 'teras-phase5-126fabc'
$lab = "$project-lab"
$volume = "$project-monitor"
$secretDir = ".cache/$project"
$compose = @('compose','-p',$project,'-f','monitoring/docker-compose.live.yml')
$labOwned = $false
$volumeOwned = $false
$composeOwned = $false
$secretOwned = $false
$prefix = if ($MonitoringOnly) { 'monitor-retest-' } else { '' }
$env:C5_LIVE_VOLUME = $volume
$env:C5_LIVE_IMAGE = 'teras-c5-live:phase5-126fabc'
$env:C5_LIVE_GRAFANA_PORT = '33309'
$env:C5_GRAFANA_ADMIN_USER = 'teras-admin'

function Success([string]$step) {
    if ($LASTEXITCODE) { throw "$step failed with exit $LASTEXITCODE" }
}
function Wait-Result([string]$description, [scriptblock]$check, [int]$seconds) {
    $end = (Get-Date).AddSeconds($seconds)
    do {
        try { if (& $check) { "PASS $description"; return } } catch {}
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $end)
    throw "Timed out waiting for $description"
}

try {
    foreach ($name in @($lab,$volume)) {
        $containers = @(docker ps -a --format '{{.Names}}')
        $volumes = @(docker volume ls --format '{{.Name}}')
        if ($name -in $containers -or $name -in $volumes) { throw "Resource already exists $name" }
    }
    $existing = @(docker ps -aq --filter "label=com.docker.compose.project=$project")
    if ($existing.Count -or (Test-Path -LiteralPath $secretDir)) { throw 'Phase 5 project is not empty' }
    docker volume create --label "org.teras-hub.acceptance=$volume" $volume
    Success 'Dedicated monitor volume'
    $volumeOwned = $true
    $bootstrap = if ($MonitoringOnly) { '/lab/evidence/c5-c6/phase3-run-01/bootstrap.py' } else { "/lab/$e/bootstrap.py" }
    docker run -d --init --name $lab --label "org.teras-hub.acceptance=$lab" --privileged --network none --pull never -e PYTHONPATH=/lab -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -v "${volume}:/monitor" -w /lab --entrypoint python3 teras-c3:phase5-126fabc -B $bootstrap
    Success 'Dedicated C4 lab'
    $labOwned = $true
    if (-not $MonitoringOnly) {
        docker build -f monitoring/exporter/Dockerfile.live -t $env:C5_LIVE_IMAGE .
        Success 'Single monitoring image build'
    }
    Wait-Result 'genuine monitor and restored underlay readiness' {
        $line = docker exec $lab cat /monitor/status.json 2>$null
        $LASTEXITCODE -eq 0 -and ($line | ConvertFrom-Json).status -eq 'running'
    } 130
    if (-not $MonitoringOnly) {
        docker exec $lab cat /tmp/teras-phase5/fabric.json | Set-Content "$e/fabric.json"
        Success 'Fabric evidence'
        docker inspect --format 'Network={{.HostConfig.NetworkMode}} Pid={{.HostConfig.PidMode}} Ports={{json .HostConfig.PortBindings}} Mounts={{json .HostConfig.Binds}}' $lab | Set-Content "$e/isolation.txt"
        docker exec $lab ss -lntH 'sport = :8767' | Add-Content "$e/isolation.txt"
        docker exec $lab python3 -B "/lab/$e/check.py" | Tee-Object "$e/live-checks.jsonl"
        Success 'C1 to C6 lab checks'
    }

    $directory = New-Item -ItemType Directory -Path $secretDir
    $secretOwned = $true
    $acl = Get-Acl -LiteralPath $directory.FullName
    $acl.SetAccessRuleProtection($true, $false)
    $owner = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $rule = New-Object System.Security.AccessControl.FileSystemAccessRule($owner,'FullControl','ContainerInherit,ObjectInherit','None','Allow')
    $acl.SetAccessRule($rule)
    Set-Acl -LiteralPath $directory.FullName -AclObject $acl
    $env:C5_GRAFANA_PASSWORD_FILE = Join-Path $directory.FullName 'grafana-password'
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $password = [Convert]::ToBase64String($bytes)
    Set-Content -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE -Value $password -NoNewline -Encoding ASCII
    $headers = @{ Authorization = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("teras-admin:$password")) }
    docker @compose config --quiet
    Success 'Compose configuration'
    $composeOwned = $true
    docker @compose up -d --no-build --pull never
    Success 'Compose startup'
    $base = 'http://127.0.0.1:33309'
    Wait-Result 'authenticated dashboard and six provisioned alert rules' {
        $board = (Invoke-RestMethod "$base/api/dashboards/uid/teras-c5-live" -Headers $headers -TimeoutSec 4).dashboard
        $alerts = Invoke-RestMethod "$base/api/v1/provisioning/alert-rules" -Headers $headers -TimeoutSec 4
        $board.title -eq 'Teras Hub | Network Operations' -and $board.panels.Count -eq 10 -and
            @($alerts | Where-Object {$_.uid -like 'teras-live-*'}).Count -eq 6
    } 75 | Set-Content "$e/grafana.txt"
    function Query([string]$expression) {
        $query = [Uri]::EscapeDataString($expression)
        (Invoke-RestMethod "$base/api/datasources/proxy/uid/teras-prometheus/api/v1/query?query=$query" -Headers $headers -TimeoutSec 4).data.result
    }
    Wait-Result 'genuine Phase 1 snapshot scraped through Prometheus' {
        (Query 'up{job="teras-live"}').value[1] -eq '1' -and (Query 'teras_live_history_valid').value[1] -eq '1'
    } 45 | Add-Content "$e/grafana.txt"
    foreach ($metric in @('teras_probe_link_up','teras_live_service_up','teras_live_policy_denial')) {
        $points = @(Query $metric)
        if ($points.Count -ne 2 -or @($points | Where-Object {$_.value[1] -ne '1'}).Count) { throw "Unhealthy values for $metric" }
        "$metric IPv4=1 IPv6=1" | Add-Content "$e/grafana.txt"
    }
    @'
import os
from pathlib import Path
assert (os.getuid(), os.getgid()) == (65534, 65534)
assert os.statvfs("/monitor").f_flag & os.ST_RDONLY
assert os.access("/monitor/status.json", os.R_OK)
assert not Path("/tmp/teras-phase2a").exists()
print("Exporter runs unprivileged with read-only snapshot access and no C4 credential path")
'@ | docker @compose exec -T exporter python -B - | Add-Content "$e/grafana.txt"
    Success 'Exporter credential and snapshot isolation'
    $runtime = foreach ($service in @('exporter','prometheus','grafana','notifications')) {
        $id = docker @compose ps -q $service
        docker inspect --format '{{.Name}} privileged={{.HostConfig.Privileged}} ports={{json .HostConfig.PortBindings}} mounts={{range .Mounts}}{{.Destination}}(RW={{.RW}}) {{end}}' $id
    }
    $runtime | ForEach-Object {$_.TrimEnd()} | Set-Content "$e/monitoring-isolation.txt"
    $contact = Invoke-RestMethod "$base/api/v1/provisioning/contact-points" -Headers $headers -TimeoutSec 5
    if (@($contact | Where-Object {$_.uid -eq 'teras-live-webhook' -and $_.settings.url -eq 'http://127.0.0.1:9876/alerts'}).Count -ne 1) {
        throw 'Notification-only loopback contact point missing'
    }
    'Provisioned contact point uses the loopback notification webhook.' | Add-Content "$e/grafana.txt"
    $before = @(docker exec $lab cat /tmp/teras-phase2a/managed-write-attempts).Count
    @'
import json
from pathlib import Path
from urllib.request import Request, urlopen
request = Request("http://127.0.0.1:9876/alerts", data=b'{"status":"resolved"}',
                  headers={"Content-Type": "application/json"})
with urlopen(request, timeout=4) as response:
    assert response.status == 204
record = json.loads(Path("/tmp/alerts.jsonl").read_text().splitlines()[-1])
assert record["event"] == "alert" and record["reason"] == "webhook_resolved"
print("Synthetic resolved notification recorded by the live loopback receiver")
'@ | docker @compose exec -T notifications python -B - | Add-Content "$e/grafana.txt"
    Success 'Notification receiver'
    $after = @(docker exec $lab cat /tmp/teras-phase2a/managed-write-attempts).Count
    if ($before -ne $after) { throw 'Managed state changed during notification check' }
    "C4 managed-write counter $before to $after during notification check." | Add-Content "$e/grafana.txt"
} finally {
    $ErrorActionPreference = 'Continue'
    if ($composeOwned) { docker @compose down --volumes }
    if ($labOwned) {
        $owned = docker inspect --format '{{json .Config.Labels}}' $lab | ConvertFrom-Json
        if ($owned.'org.teras-hub.acceptance' -ne $lab) { throw 'Lab ownership mismatch' }
        docker stop --timeout 32 $lab
        Success 'Graceful C4 stop'
        docker inspect --format '{{.State.Running}} {{.State.Pid}} {{.State.ExitCode}}' $lab | Set-Content "$e/${prefix}lab-stop.txt"
        docker logs $lab *>&1 | Set-Content "$e/${prefix}lab-log.txt"
        docker cp "${lab}:/tmp/teras-phase2a/audit.jsonl" "$e/${prefix}audit.jsonl"
        docker rm $lab
        Success 'Remove dedicated lab'
    }
    if ($volumeOwned) {
        $owned = docker volume inspect --format '{{json .Labels}}' $volume | ConvertFrom-Json
        if ($owned.'org.teras-hub.acceptance' -ne $volume) { throw 'Volume ownership mismatch' }
        docker volume rm $volume
        Success 'Remove dedicated snapshot volume'
    }
    if ($secretOwned) {
        if ($env:C5_GRAFANA_PASSWORD_FILE -and (Test-Path -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE)) {
            Remove-Item -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE
        }
        Remove-Item -LiteralPath $directory.FullName
    }
}
