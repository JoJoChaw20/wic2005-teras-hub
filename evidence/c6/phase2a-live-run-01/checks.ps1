param([switch]$Restarted)
. 'evidence/c6/phase2a-live-run-01/variables.ps1'
$deadline=(Get-Date).AddSeconds(115)
do {
    if ((docker inspect --format '{{.State.Running}}' $lab) -ne 'true') { docker logs $lab; throw 'Lab exited' }
    $published=docker exec $lab cat /monitor/status.json 2>$null
    if ($LASTEXITCODE -eq 0) {
        $observation=$published | ConvertFrom-Json
        if ($observation.status -eq 'failed') { throw 'Monitoring failed' }
        if ($observation.status -eq 'running') { break }
    }
    Start-Sleep -Seconds 2
} while ((Get-Date) -lt $deadline)
if ($observation.status -ne 'running') { throw 'Live publication timed out' }
$stage=if($Restarted){'second'}else{'first'}
docker logs $lab *>&1 | Set-Content -Encoding UTF8 "$e/$stage-startup.txt"
docker exec $lab ss -lntH 'sport = :8767' | Set-Content -Encoding UTF8 "$e/$stage-listener.txt"
docker inspect --format 'Network={{.HostConfig.NetworkMode}} PidMode={{.HostConfig.PidMode}} Ports={{json .HostConfig.PortBindings}} Mounts={{range .Mounts}}{{.Destination}}(RW={{.RW}}) {{end}}' $lab | Set-Content -Encoding UTF8 "$e/$stage-container.txt"
if ($Restarted) {
    docker exec $lab python3 -B "/lab/$e/live-check.py" restarted *>&1 | Tee-Object -FilePath "$e/restarted.jsonl"
    if($LASTEXITCODE){throw 'Operator-only restart check failed'}
} else {
    docker exec $lab python3 -B "/lab/$e/live-check.py" state *>&1 | Tee-Object -FilePath "$e/first-managed-before.jsonl"
    if($LASTEXITCODE){throw 'Initial managed state check failed'}
    docker exec $lab python3 -B /lab/tests/phase2a_live_acceptance.py check *>&1 | Tee-Object -FilePath "$e/reviewed-harness.jsonl"
    if($LASTEXITCODE){throw 'Reviewed acceptance harness failed'}
    docker exec $lab python3 -B "/lab/$e/live-check.py" extended *>&1 | Tee-Object -FilePath "$e/endpoint-results.jsonl"
    if($LASTEXITCODE){throw 'Extended acceptance check failed'}
    docker exec $lab python3 -B "/lab/$e/live-check.py" state *>&1 | Tee-Object -FilePath "$e/first-managed-after.jsonl"
    if($LASTEXITCODE){throw 'Final managed state check failed'}
}
docker exec $lab python3 -B "/lab/$e/live-check.py" audit *>&1 | Tee-Object -FilePath "$e/$stage-audit-check.jsonl"
if($LASTEXITCODE){throw 'Audit check failed'}
docker cp "${lab}:/tmp/teras-phase2a/audit.jsonl" "$e/$stage-audit.jsonl"
if($LASTEXITCODE){throw 'Audit capture failed'}
