param(
    [string]$Image = 'teras-c3:dev',
    [string]$EvidenceDirectory
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
if (-not $EvidenceDirectory) {
    $EvidenceDirectory = Join-Path $repo ('.cache/integration-' + [guid]::NewGuid().ToString('N'))
}
$out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($EvidenceDirectory)
if (Test-Path -LiteralPath $out) {
    if (@(Get-ChildItem -Force -LiteralPath $out).Count) { throw 'Use an empty evidence directory' }
} else {
    New-Item -ItemType Directory -Path $out | Out-Null
}
$runId = [guid]::NewGuid().ToString('N').Substring(0, 12)
$lab = "teras-integration-$runId-lab"
$volume = "teras-integration-$runId-monitor"
$label = 'org.teras-hub.acceptance'
$ownedLab = $false
$ownedVolume = $false

function Success([string]$description) {
    if ($LASTEXITCODE) { throw "$description failed: $LASTEXITCODE" }
}

try {
    $containers = @(docker ps -a --format '{{.Names}}')
    Success 'Container inventory'
    $volumes = @(docker volume ls --format '{{.Name}}')
    Success 'Volume inventory'
    if ($lab -in $containers -or $volume -in $volumes) { throw 'Dedicated resource already exists' }
    $imageId = docker image inspect --format '{{.Id}}' $Image
    Success 'Lab image (build the documented C2/C3 images first)'
    @{
        started_utc = (Get-Date).ToUniversalTime().ToString('o')
        revision = (git -C $repo rev-parse HEAD)
        image = $Image
        image_id = $imageId
        runner_sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $repo 'tests/phase4_live_acceptance.py')).Hash
        working_tree = @(git -C $repo status --short)
    } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $out 'provenance.json')

    docker volume create --label "$label=$volume" $volume
    Success 'Create dedicated monitor volume'
    $ownedVolume = $true
    docker run -d --init --name $lab --label "$label=$lab" --privileged --network none --pull never -e PYTHONPATH=/lab -e PYTHONDONTWRITEBYTECODE=1 -v "${repo}:/lab:ro" -v "${volume}:/monitor" -w /lab --entrypoint python3 $Image -B /lab/evidence/c5-c6/phase4-run-01/bootstrap.py
    Success 'Start dedicated guarded C4 lab'
    $ownedLab = $true
    $ready = $false
    $until = (Get-Date).AddSeconds(120)
    do {
        if ((docker inspect --format '{{.State.Running}}' $lab) -ne 'true') { docker logs $lab; throw 'Lab exited' }
        $raw = docker exec $lab cat /monitor/status.json 2>$null
        if ($LASTEXITCODE -eq 0 -and ($raw | ConvertFrom-Json).status -eq 'running') { $ready = $true; break }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $until)
    if (-not $ready) { throw 'Lab readiness expired' }

    docker inspect --format 'Network={{.HostConfig.NetworkMode}} Pid={{.HostConfig.PidMode}} Ports={{json .HostConfig.PortBindings}}' $lab | Set-Content -LiteralPath (Join-Path $out 'isolation.txt')
    docker exec $lab python3 -B /lab/tests/phase2a_live_acceptance.py check *>&1 | Tee-Object -FilePath (Join-Path $out 'roles.jsonl')
    Success 'Live C4 role and no-op checks'
    docker exec $lab python3 -B /lab/tests/phase4_live_acceptance.py *>&1 | Tee-Object -FilePath (Join-Path $out 'guarded-live.jsonl')
    Success 'Live guarded recovery and namespace controls'
    'PASS role checks, one-write restoration, fingerprints and worker-failure refusal'
    "Evidence: $out"
} finally {
    if ($ownedLab) {
        docker exec $lab sh -c 'find /tmp -type f \( -name research-status.json -o -name research-worker.log \) -print -exec cat {} \;' *>&1 |
            Set-Content -LiteralPath (Join-Path $out 'research-diagnostics.txt')
        $labels = docker inspect --format '{{json .Config.Labels}}' $lab | ConvertFrom-Json
        if ($labels.$label -ne $lab) { throw 'Lab ownership mismatch' }
        docker stop --timeout 32 $lab | Out-Null
        Success 'Graceful lab shutdown'
        docker inspect --format '{{.State.Running}} {{.State.ExitCode}}' $lab | Set-Content -LiteralPath (Join-Path $out 'stop.txt')
        docker logs $lab *>&1 | Set-Content -LiteralPath (Join-Path $out 'lab-log.txt')
        docker cp "${lab}:/tmp/teras-phase2a/audit.jsonl" (Join-Path $out 'audit.jsonl')
        Success 'Save redacted audit'
        docker rm $lab | Out-Null
        Success 'Remove dedicated lab'
    }
    if ($ownedVolume) {
        $labels = docker volume inspect --format '{{json .Labels}}' $volume | ConvertFrom-Json
        if ($labels.$label -ne $volume) { throw 'Volume ownership mismatch' }
        docker volume rm $volume | Out-Null
        Success 'Remove dedicated monitor volume'
    }
}
