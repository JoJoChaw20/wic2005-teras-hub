param([switch]$Final)
. 'evidence/c6/phase2a-live-run-01/variables.ps1'
$labels=docker inspect --format '{{json .Config.Labels}}' $lab | ConvertFrom-Json
if ($labels.'org.teras-hub.acceptance' -ne $lab) { throw 'Lab ownership label mismatch' }
$stage=if($Final){'second'}else{'first'}
docker exec $lab rm -f /tmp/phase1c-shutdown-observer.jsonl
docker exec -d $lab python3 -B /lab/evidence/c5/phase1c-live-run-01/shutdown-watch.py
if ($LASTEXITCODE) { throw 'Shutdown observer launch failed' }
for ($i=0; $i -lt 30; $i++) {
    docker exec $lab test -s /tmp/phase1c-shutdown-observer.jsonl
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Milliseconds 100
}
if ($LASTEXITCODE) { throw 'Shutdown observer not ready' }
docker stop --timeout 30 $lab
if($LASTEXITCODE){throw 'Graceful stop failed'}
docker inspect --format '{{.State.Running}} {{.State.Pid}} {{.State.ExitCode}}' $lab | Set-Content -Encoding UTF8 "$e/$stage-after-stop.txt"
docker cp "${lab}:/tmp/phase1c-shutdown-observer.jsonl" "$e/$stage-shutdown.jsonl"
if($LASTEXITCODE){throw 'Shutdown proof capture failed'}
docker cp "${lab}:/tmp/teras-phase2a/audit.jsonl" "$e/$stage-audit-through-stop.jsonl"
if($LASTEXITCODE){throw 'Audit capture failed'}
docker exec $exporter ls -la /monitor | Set-Content -Encoding UTF8 "$e/$stage-share-after-stop.txt"
if($LASTEXITCODE){throw 'Share inspection failed'}
if(-not $Final) {
    docker start $lab
    if($LASTEXITCODE){throw 'Operator-only restart failed'}
    & "$e/checks.ps1" -Restarted
    Get-Content -Raw "$e/exporter-check.py" | docker exec -i $exporter python -B - *>&1 | Tee-Object -FilePath "$e/exporter-after-restart.txt"
    if($LASTEXITCODE){throw 'Post-restart exporter check failed'}
}
