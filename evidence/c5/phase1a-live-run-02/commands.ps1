param(
    [Parameter(Mandatory)]
    [ValidateSet('Start','Check','WorkerFailure','RestartWorker','ListenerFailure','FixtureRejection','Stop','Compatibility')]
    [string]$Action,
    [string]$Image = 'teras-c3:phase1a-live-run-02',
    [ValidateSet('worker','listener')][string]$Instance = 'worker'
)
$ErrorActionPreference = 'Continue'
$out = 'evidence/c5/phase1a-live-run-02'
$lab = "teras-phase1a-live-run-02-$Instance"
$defaultLab = 'teras-phase1a-live-run-02-default'
$guide = Get-Content -Raw -Encoding UTF8 monitoring/LIVE_PHASE_1A.md
$match = [regex]::Match($guide, '(?ms)^\$boot = @''\r?\n(.*?)\r?\n''@\r?$')
if (-not $match.Success) { throw 'Documented bootstrap not found' }
$bootstrap = $match.Groups[1].Value
$bootstrap | Set-Content -Encoding UTF8 "$out/documented-bootstrap.txt"
function Save-StartupLogs {
    docker logs $lab 2>&1 | Tee-Object -FilePath "$out/startup-$Instance.txt" | Out-Host
}
function Wait-Lab([string]$Name, [string]$PreviousPath = '') {
    $limit = (Get-Date).AddSeconds(100)
    do {
        $lines = docker logs $Name 2>&1
        $stage = $lines | Select-String '^C4 listening' | Select-Object -Last 1
        $marker = $lines | Select-String '^C5 monitoring status: (.+)$' | Select-Object -Last 1
        $alive = docker inspect --format '{{.State.Running}}' $Name
        if ($alive -ne 'true') { $lines | Out-Host; throw 'Dedicated lab exited during startup' }
        if ($Name -eq $defaultLab -and $stage -and -not $marker) { return }
        if ($stage -and $marker) {
            $path = $marker.Matches[0].Groups[1].Value
            if ($path -ne $PreviousPath) { return $path }
        }
        Start-Sleep -Milliseconds 300
    } while ((Get-Date) -lt $limit)
    $lines | Out-Host
    throw 'Dedicated lab did not start within 100 seconds'
}
function Start-Lab([string]$Name) {
    $existing = docker ps -a --filter "name=^/$Name$" --format '{{.Names}}'
    if ($existing -contains $Name) { throw "Container name already exists: $Name" }
    $boot = $bootstrap
    if ($Name -eq $defaultLab) { $boot = $boot.Replace(", '--monitor'", '') }
    docker run -d --init --name $Name --label "org.teras-hub.acceptance=$Name" --privileged --network none --pull=never -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 $Image -B -c $boot
    if ($LASTEXITCODE -ne 0) { throw 'docker run failed' }
    docker inspect --format 'Name={{.Name}} Privileged={{.HostConfig.Privileged}} Network={{.HostConfig.NetworkMode}} PidMode={{.HostConfig.PidMode}} Mounts={{range .Mounts}}{{.Destination}}(RW={{.RW}}) {{end}}' $Name
}
function Invoke-Check([string]$Mode, [string]$Name = $lab) {
    docker exec -e PYTHONPATH=/lab $Name python3 -B "/lab/$out/check.py" $Mode
    if ($LASTEXITCODE -ne 0) { throw "Acceptance check failed: $Mode" }
}
function Assert-Owned([string]$Name) {
    $labels = docker inspect --format '{{json .Config.Labels}}' $Name | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $labels.'org.teras-hub.acceptance' -ne $Name) {
        throw "Container is outside this run: $Name"
    }
}
function Stop-Lab([string]$Name) {
    Assert-Owned $Name
    if ((docker inspect --format '{{.State.Running}}' $Name) -eq 'true') {
        docker top $Name -eo pid,ppid,comm
        $oldPath = docker logs $Name 2>&1 | Select-String '^C5 monitoring status: (.+)$' | Select-Object -Last 1
        if ($oldPath) {
            docker exec -d -e PYTHONPATH=/lab $Name python3 -B "/lab/$out/check.py" watch_shutdown
            for ($i = 0; $i -lt 40; $i++) {
                docker exec $Name test -s /tmp/phase1a-shutdown.jsonl
                if ($LASTEXITCODE -eq 0) { break }
                Start-Sleep -Milliseconds 50
            }
            if ($LASTEXITCODE -ne 0) { Write-Output 'Shutdown watcher did not start' }
        }
        docker stop --time 30 $Name
        if ($LASTEXITCODE -ne 0) { throw "Container did not stop: $Name" }
        docker cp "${Name}:/tmp/teras-c4/audit.jsonl" "$out/$Name-audit.jsonl"
        if ($oldPath) {
            docker cp "${Name}:/tmp/phase1a-shutdown.jsonl" "$out/$Name-shutdown-observer.jsonl"
            $path = $oldPath.Matches[0].Groups[1].Value
            $copyResult = docker cp "${Name}:$path" "$out/unexpected-final-status.json" 2>&1
            if ($LASTEXITCODE -eq 0) { Write-Output 'FAIL Monitor status survived normal stop' }
            else { Write-Output "Final snapshot copy failed after stop: $copyResult" }
        }
    }
    docker inspect --format 'Running={{.State.Running}} PID={{.State.Pid}} Exit={{.State.ExitCode}} OOM={{.State.OOMKilled}}' $Name
    docker logs $Name
    docker rm $Name
    if ($LASTEXITCODE -ne 0) { throw "Container was not removed: $Name" }
}
try {
    switch ($Action) {
        'Start' {
            Start-Lab $lab
            try {
                $path = Wait-Lab $lab
                Write-Output "Monitor status file $path"
                docker exec $lab uname -sr
                docker exec $lab dpkg-query -W mininet openvswitch-switch frr iproute2 iputils-ping curl nftables libyang2-tools
                Invoke-Check startup
            } finally { Save-StartupLogs }
        }
        'Check' { Invoke-Check normal }
        'WorkerFailure' { Invoke-Check worker }
        'ListenerFailure' { Invoke-Check listener }
        'FixtureRejection' { Invoke-Check fixture_rejection }
        'RestartWorker' {
            Assert-Owned $lab
            $old = Wait-Lab $lab
            $previous = docker exec $lab cat $old | ConvertFrom-Json
            docker restart --time 30 $lab
            if ($LASTEXITCODE -ne 0) { throw 'Dedicated lab restart failed' }
            $new = Wait-Lab $lab $old
            Write-Output "Old path $old"
            Write-Output "New path $new"
            docker exec $lab test '!' -e $old
            if ($LASTEXITCODE -ne 0) { throw 'Old monitor snapshot survived restart' }
            Invoke-Check restart
            $current = docker exec $lab cat $new | ConvertFrom-Json
            if ($current.lab_generation -eq $previous.lab_generation -or
                $current.worker_generation -eq $previous.worker_generation) { throw 'Generation ID reused' }
            [pscustomobject]@{
                previousLab = $previous.lab_generation
                previousWorker = $previous.worker_generation
                currentLab = $current.lab_generation
                currentWorker = $current.worker_generation
            } | ConvertTo-Json -Compress
        }
        'Stop' { Stop-Lab $lab }
        'Compatibility' {
            Start-Lab $defaultLab
            try {
                Wait-Lab $defaultLab
                Invoke-Check default $defaultLab
            } finally { Stop-Lab $defaultLab }
        }
    }
} catch {
    Write-Output "ERROR $($_.Exception.Message)"
    exit 1
}

