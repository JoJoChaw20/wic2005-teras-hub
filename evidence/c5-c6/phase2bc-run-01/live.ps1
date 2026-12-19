$e = 'evidence/c5-c6/phase2bc-run-01'
$lab = 'teras-phase2bc-35c104-lab'
$volume = 'teras-phase2bc-35c104-monitor'
$exporter = 'teras-phase2bc-35c104-exporter'
$labCreated = $false
$volumeCreated = $false
$exporterCreated = $false
$failed = $false

function Require-NativeSuccess([string]$step) {
    if ($LASTEXITCODE) { throw "$step failed with exit $LASTEXITCODE" }
}
function Wait-Snapshot {
    $deadline = (Get-Date).AddSeconds(115)
    do {
        $running = docker inspect --format '{{.State.Running}}' $lab
        if ($running -ne 'true') { docker logs $lab; throw 'C4 lab exited' }
        $raw = docker exec $lab cat /monitor/status.json 2>$null
        if ($LASTEXITCODE -eq 0) {
            $snapshot = $raw | ConvertFrom-Json
            if ($snapshot.status -eq 'running') { return }
            if ($snapshot.status -eq 'failed') { throw 'monitoring failed' }
        }
        Start-Sleep 2
    } while ((Get-Date) -lt $deadline)
    throw 'C4 snapshot startup timed out'
}
function Save-Isolation([string]$stage) {
    docker inspect --format 'Network={{.HostConfig.NetworkMode}} Pid={{.HostConfig.PidMode}} Ports={{json .HostConfig.PortBindings}} Mounts={{range .Mounts}}{{.Destination}}(RW={{.RW}}) {{end}}' $lab |
        ForEach-Object { $_.TrimEnd() } |
        Set-Content -Encoding UTF8 "$e/$stage-runtime.txt"
    docker exec $lab ss -lntH 'sport = :8767' | Add-Content -Encoding UTF8 "$e/$stage-runtime.txt"
    docker exec $lab stat -c '%n %u %g %a %h' /tmp/teras-phase2a/operator /tmp/teras-phase2a/recovery |
        Add-Content -Encoding UTF8 "$e/$stage-runtime.txt"
}
function Observe-Stop([string]$stage) {
    docker exec $lab rm -f /tmp/phase1c-shutdown-observer.jsonl
    docker exec -d $lab python3 -B /lab/evidence/c5/phase1c-live-run-01/shutdown-watch.py
    Require-NativeSuccess 'Shutdown watcher'
    for($i=0; $i -lt 30; $i++){
        docker exec $lab test -s /tmp/phase1c-shutdown-observer.jsonl
        if($LASTEXITCODE -eq 0){break}
        Start-Sleep -Milliseconds 100
    }
    Require-NativeSuccess 'Shutdown watcher readiness'
    docker stop --timeout 30 $lab
    Require-NativeSuccess 'Graceful shutdown'
    docker inspect --format '{{.State.Running}} {{.State.Pid}} {{.State.ExitCode}}' $lab |
        Set-Content -Encoding UTF8 "$e/$stage-stop.txt"
    docker cp "${lab}:/tmp/phase1c-shutdown-observer.jsonl" "$e/$stage-shutdown.jsonl"
    Require-NativeSuccess 'Shutdown evidence'
    docker cp "${lab}:/tmp/teras-phase2a/audit.jsonl" "$e/$stage-audit.jsonl"
    Require-NativeSuccess 'Audit evidence'
}
function Check-Exporter([string]$stage) {
    for ($attempt = 0; $attempt -lt 25; $attempt++) {
        docker exec $exporter python -B -c 'import socket; socket.create_connection(("127.0.0.1", 9108), 2).close()' 2>$null
        if ($LASTEXITCODE -eq 0) { break }
        if ((docker inspect --format '{{.State.Running}}' $exporter) -ne 'true') {
            docker logs $exporter
            throw 'Exporter exited before the metrics listener was ready'
        }
        Start-Sleep -Seconds 1
    }
    Require-NativeSuccess 'Exporter metrics listener readiness'
    $lines=Get-Content -Raw evidence/c6/phase2a-live-run-01/exporter-check.py | docker exec -i $exporter python -B -
    Require-NativeSuccess 'Live exporter'
    $lines | Where-Object { $_ -match '^\{|^teras_live_(collector_up|history_valid)\{|^teras_probe_link_up\{|^teras_live_(service_up|policy_denial)\{' } |
        Set-Content -Encoding UTF8 "$e/$stage-exporter.txt"
}
function Assert-Owned([string]$name) {
    $labels = docker inspect --format '{{json .Config.Labels}}' $name | ConvertFrom-Json
    if ($labels.'org.teras-hub.acceptance' -ne $name) { throw "Unexpected ownership label for $name" }
}

try {
    foreach ($name in @($lab, $exporter, $volume)) {
        docker inspect $name 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { throw "Dedicated resource already exists: $name" }
    }
    docker volume create --label "org.teras-hub.acceptance=$volume" $volume | Out-Null
    Require-NativeSuccess 'Volume creation'
    $volumeCreated=$true
    docker run -d --init --name $lab --label "org.teras-hub.acceptance=$lab" --privileged --network none --pull never -e PYTHONPATH=/lab -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -v "${volume}:/monitor" -w /lab --entrypoint python3 teras-c3:phase2bc-35c104 -B "/lab/$e/bootstrap.py"
    Require-NativeSuccess 'Lab launch'
    $labCreated=$true
    Wait-Snapshot
    Save-Isolation 'first'
    docker exec $lab python3 -B /lab/tests/phase2a_live_acceptance.py check *>&1 | Tee-Object -FilePath "$e/operator-no-op.txt"
    Require-NativeSuccess 'Reviewed Phase 2A harness'
    docker exec $lab python3 -B "/lab/$e/live.py" first *>&1 | Tee-Object -FilePath "$e/live-first.txt"
    Require-NativeSuccess 'Live refusal and zero-write verification'
    docker run -d --name $exporter --label "org.teras-hub.acceptance=$exporter" --network none --cap-drop ALL --read-only --security-opt no-new-privileges --pull never -v "${volume}:/monitor:ro" teras-c5-live:phase1c-check
    Require-NativeSuccess 'Exporter launch'
    $exporterCreated=$true
    docker inspect --format 'Network={{.HostConfig.NetworkMode}} Caps={{json .HostConfig.CapDrop}} Ports={{json .HostConfig.PortBindings}} Mounts={{range .Mounts}}{{.Destination}}(RW={{.RW}}) {{end}}' $exporter |
        ForEach-Object { $_.TrimEnd() } |
        Set-Content -Encoding UTF8 "$e/exporter-runtime.txt"
    Check-Exporter 'first'
    Assert-Owned $lab
    Observe-Stop 'first'
    docker start $lab
    Require-NativeSuccess 'Lab restart'
    Wait-Snapshot
    Save-Isolation 'restart'
    docker exec $lab python3 -B "/lab/$e/live.py" restart *>&1 | Tee-Object -FilePath "$e/live-restart.txt"
    Require-NativeSuccess 'Restart and durable status verification'
    Check-Exporter 'restart'
    Observe-Stop 'final'
} catch {
    $_
    $failed=$true
} finally {
    if($labCreated){
        Assert-Owned $lab
        if((docker inspect --format '{{.State.Running}}' $lab) -eq 'true'){
            docker stop --timeout 30 $lab
            Require-NativeSuccess 'Lab stop during cleanup'
        }
        docker logs $lab *>&1 | Set-Content -Encoding UTF8 "$e/lab-log.txt"
        docker rm $lab
        Require-NativeSuccess 'Lab cleanup'
    }
    if($exporterCreated){
        Assert-Owned $exporter
        docker stop --timeout 15 $exporter
        Require-NativeSuccess 'Exporter stop'
        docker rm $exporter
        Require-NativeSuccess 'Exporter cleanup'
    }
    if($volumeCreated){
        $labels = docker volume inspect --format '{{json .Labels}}' $volume | ConvertFrom-Json
        if ($labels.'org.teras-hub.acceptance' -ne $volume) { throw 'Unexpected monitoring volume ownership' }
        docker volume rm $volume
        Require-NativeSuccess 'Volume cleanup'
    }
}
if($failed){exit 1}
