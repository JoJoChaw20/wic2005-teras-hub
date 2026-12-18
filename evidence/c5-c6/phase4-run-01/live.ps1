param([switch]$RefusalsOnly)

$e = 'evidence/c5-c6/phase4-run-01'
$lab = 'teras-phase4-849b7a-lab'
$volume = 'teras-phase4-849b7a-monitor'
$label = 'org.teras-hub.acceptance'
$ownedLab = $false
$ownedVolume = $false
$failed = $false
$prefix = if ($RefusalsOnly) { 'refusals-' } else { '' }
function Native([string]$step) {
    if ($LASTEXITCODE) { throw "$step exited $LASTEXITCODE" }
}
try {
    foreach ($name in @($lab,$volume)) {
        docker inspect $name 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { throw "Dedicated resource exists: $name" }
    }
    docker volume create --label "$label=$volume" $volume
    Native 'Create isolated volume'
    $ownedVolume = $true
    docker run -d --init --name $lab --label "$label=$lab" --privileged --network none --pull never -e PYTHONPATH=/lab -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -v "${volume}:/monitor" -w /lab --entrypoint python3 teras-c3:phase4-849b7a -B "/lab/$e/bootstrap.py"
    Native 'Start lab'
    $ownedLab = $true
    $deadline = (Get-Date).AddSeconds(120)
    $ready = $false
    do {
        if ((docker inspect --format '{{.State.Running}}' $lab) -ne 'true') { docker logs $lab; throw 'Lab exited' }
        $raw = docker exec $lab cat /monitor/status.json 2>$null
        if ($LASTEXITCODE -eq 0 -and ($raw | ConvertFrom-Json).status -eq 'running') { $ready = $true; break }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $deadline)
    if (-not $ready) { throw 'Lab readiness expired' }
    docker inspect --format 'Network={{.HostConfig.NetworkMode}} Pid={{.HostConfig.PidMode}} Ports={{json .HostConfig.PortBindings}} Mounts={{json .HostConfig.Binds}}' $lab | Set-Content "$e/${prefix}isolation.txt"
    docker exec $lab ss -lntH 'sport = :8767' | Add-Content "$e/${prefix}isolation.txt"
    $check = if ($RefusalsOnly) { 'live_refusals.py' } else { 'live_check.py' }
    docker exec $lab python3 -B "/lab/$e/$check" *>&1 | Tee-Object "$e/${prefix}live-results.txt"
    Native 'Guarded live checks'
} catch {
    $_
    $failed = $true
} finally {
    if ($ownedLab) {
        $labLabels = docker inspect --format '{{json .Config.Labels}}' $lab | ConvertFrom-Json
        if ($labLabels.$label -ne $lab) { throw 'Lab ownership mismatch' }
        if ((docker inspect --format '{{.State.Running}}' $lab) -eq 'true') {
            docker stop --timeout 32 $lab
            Native 'Graceful lab shutdown'
        }
        docker inspect --format '{{.State.Running}} {{.State.Pid}} {{.State.ExitCode}}' $lab | Set-Content "$e/${prefix}stop.txt"
        docker logs $lab *>&1 | Set-Content "$e/${prefix}lab-log.txt"
        docker cp "${lab}:/tmp/teras-phase2a/audit.jsonl" "$e/${prefix}audit.jsonl"
        docker rm $lab
        Native 'Remove isolated lab'
    }
    if ($ownedVolume) {
        $volumeLabels = docker volume inspect --format '{{json .Labels}}' $volume | ConvertFrom-Json
        if ($volumeLabels.$label -ne $volume) { throw 'Volume ownership mismatch' }
        docker volume rm $volume
        Native 'Remove isolated volume'
    }
}
if ($failed) { exit 1 }
