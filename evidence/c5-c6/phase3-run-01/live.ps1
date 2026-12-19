param([switch]$ExporterOnly)

$e = 'evidence/c5-c6/phase3-run-01'
$lab = 'teras-phase3-c8130b-lab'
$volume = 'teras-phase3-c8130b-monitor'
$exporter = 'teras-phase3-c8130b-exporter'
$label = 'org.teras-hub.acceptance'
$owned = [System.Collections.Generic.List[string]]::new()
$hasVolume = $false
$failed = $false

function Native([string]$step) {
    if ($LASTEXITCODE) { throw "$step exited $LASTEXITCODE" }
}
function Ready {
    $limit = (Get-Date).AddSeconds(110)
    do {
        if ((docker inspect --format '{{.State.Running}}' $lab) -ne 'true') { docker logs $lab; throw 'Lab exited' }
        $raw = docker exec $lab cat /monitor/status.json 2>$null
        if ($LASTEXITCODE -eq 0) {
            $status = ($raw | ConvertFrom-Json).status
            if ($status -eq 'running') { return }
            if ($status -eq 'failed') { throw 'Monitor failed during startup' }
        }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $limit)
    throw 'Lab readiness timed out'
}
function Stop-Lab([string]$stage) {
    docker stop --timeout 30 $lab
    Native 'Stop lab'
    docker inspect --format '{{.State.Running}} {{.State.Pid}} {{.State.ExitCode}}' $lab |
        Set-Content "$e/$stage-stop.txt"
    docker cp "${lab}:/tmp/teras-phase2a/audit.jsonl" "$e/$stage-audit.jsonl"
    Native 'Capture audit'
}
try {
    foreach ($name in @($lab, $volume, $exporter)) {
        docker inspect $name 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { throw "Dedicated resource already exists $name" }
    }
    docker volume create --label "$label=$volume" $volume
    Native 'Create monitor volume'
    $hasVolume = $true
    docker run -d --init --name $lab --label "$label=$lab" --privileged --network none --pull never -e PYTHONPATH=/lab -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -v "${volume}:/monitor" -w /lab --entrypoint python3 teras-c3:phase3-c8130b -B "/lab/$e/bootstrap.py"
    Native 'Start lab'
    $owned.Add($lab)
    Ready
    docker inspect --format 'Network={{.HostConfig.NetworkMode}} Pid={{.HostConfig.PidMode}} Ports={{json .HostConfig.PortBindings}} Mounts={{json .HostConfig.Binds}}' $lab |
        Set-Content "$e/isolation.txt"
    docker exec $lab ss -lntH 'sport = :8767' | Add-Content "$e/isolation.txt"
    if (-not $ExporterOnly) {
        docker exec $lab python3 -B "/lab/$e/live_check.py" first *>&1 | Tee-Object "$e/live-first.txt"
        Native 'First-generation checks'
        Stop-Lab 'first'
        docker start $lab
        Native 'Restart lab'
        Ready
        docker exec $lab python3 -B "/lab/$e/live_check.py" restart *>&1 | Tee-Object "$e/live-restart.txt"
        Native 'Rollover checks'
    }
    docker run -d --name $exporter --label "$label=$exporter" --network none --cap-drop ALL --read-only --security-opt no-new-privileges --pull never -v "${volume}:/monitor:ro" teras-c5-live:phase1c-check
    Native 'Start exporter'
    $owned.Add($exporter)
    $metricsReady = $false
    for ($attempt = 0; $attempt -lt 25; $attempt++) {
        'import socket; socket.create_connection(("127.0.0.1", 9108), 2).close()' | docker exec -i $exporter python -B - 2>$null
        if ($LASTEXITCODE -eq 0) { $metricsReady = $true; break }
        if ((docker inspect --format '{{.State.Running}}' $exporter) -ne 'true') { break }
        Start-Sleep -Seconds 1
    }
    if (-not $metricsReady) { docker logs $exporter; throw 'Exporter metrics listener was not ready' }
    $metrics = Get-Content -Raw evidence/c6/phase2a-live-run-01/exporter-check.py | docker exec -i $exporter python -B -
    Native 'Read-only Phase 1 exporter compatibility'
    $metrics | Where-Object { $_ -match '^\{|^teras_live_(collector_up|history_valid|service_up|policy_denial)\{|^teras_probe_link_up\{' } |
        Set-Content "$e/exporter.txt"
    Stop-Lab $(if ($ExporterOnly) { 'exporter-retest' } else { 'final' })
} catch {
    $_
    $failed = $true
} finally {
    foreach ($name in $owned) {
        $labels = docker inspect --format '{{json .Config.Labels}}' $name | ConvertFrom-Json
        if ($labels.$label -ne $name) { throw "Ownership mismatch for $name" }
        if ((docker inspect --format '{{.State.Running}}' $name) -eq 'true') {
            docker stop --timeout 30 $name
            Native 'Stop owned container'
        }
        if ($name -eq $lab) { docker logs $lab *>&1 | Set-Content "$e/lab-log.txt" }
        docker rm $name
        Native 'Remove owned container'
    }
    if ($hasVolume) {
        $labels = docker volume inspect --format '{{json .Labels}}' $volume | ConvertFrom-Json
        if ($labels.$label -ne $volume) { throw 'Volume ownership mismatch' }
        docker volume rm $volume
        Native 'Remove owned volume'
    }
}
if ($failed) { exit 1 }
