param([switch]$LabOnly)
$e = 'evidence/c5/phase1c-live-run-01'
if ($LabOnly) {
    $project = 'teras-phase1c-accept01-6e3c97'
    $lab = "$project-lab"
    $env:C5_LIVE_VOLUME = "$project-observations"
    $c2 = 'teras-c2:phase1c-accept01-6e3c97'
    $c3 = 'teras-c3:phase1c-accept01-6e3c97'
} else {
    . "$e/environment.ps1"
}
$labels = docker inspect --format '{{json .Config.Labels}}' $lab | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Dedicated lab inspection failed' }
$owned = $labels.'org.teras-hub.acceptance'
if ($owned -ne $lab) { throw 'Wrong lab container' }
if ($owned -eq $lab) {
    if ((docker inspect --format '{{.State.Running}}' $lab) -eq 'true') {
        docker exec -e PYTHONPATH=/lab $lab python3 -B "/lab/$e/lab-check.py" state | Set-Content -Encoding UTF8 "$e/live-final-managed-state.json"
        docker exec -d $lab python3 -B "/lab/$e/shutdown-watch.py"
        for ($i = 0; $i -lt 25; $i++) {
            docker exec $lab test -s /tmp/phase1c-shutdown-observer.jsonl
            if ($LASTEXITCODE -eq 0) { break }
            Start-Sleep -Milliseconds 100
        }
        docker stop --timeout 30 $lab
        if ($LASTEXITCODE) { throw 'Owned lab stop failed' }
    }
    docker inspect --format '{{.State.Running}} {{.State.Pid}} {{.State.ExitCode}}' $lab | Set-Content -Encoding UTF8 "$e/lab-after-stop.txt"
    docker logs $lab *>&1 | Set-Content -Encoding UTF8 "$e/lab-final-logs.txt"
    docker cp "${lab}:/tmp/phase1c-shutdown-observer.jsonl" "$e/shutdown-observer.jsonl"
    docker cp "${lab}:/tmp/teras-c4/audit.jsonl" "$e/live-c4-audit.jsonl"
    docker rm $lab
}
if ($LabOnly) {
    docker run --rm --pull never --network none --cap-drop ALL --user 65534:65534 -v "${env:C5_LIVE_VOLUME}:/monitor:ro" --entrypoint ls python:3.12-trixie -la /monitor *>&1 | Set-Content -Encoding UTF8 "$e/share-after-stop.txt"
} else {
    docker @compose logs --no-color *>&1 | Set-Content -Encoding UTF8 "$e/monitoring-final-logs.txt"
    docker @compose exec -T exporter ls -la /monitor *>&1 | Set-Content -Encoding UTF8 "$e/share-after-stop.txt"
    docker @compose down --volumes
}
docker volume rm $env:C5_LIVE_VOLUME
$images = @($c3, $c2)
if (-not $LabOnly) { $images += $env:C5_LIVE_IMAGE }
foreach ($tag in $images) {
    docker image inspect --format '{{.Id}}' $tag 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { docker image rm $tag }
}
if (-not $LabOnly) {
    Remove-Item -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE
    Remove-Item -LiteralPath $secretDir.FullName
}
'Containers:'
docker ps -a --format '{{.Names}} {{.Image}}'
'Networks:'
docker network ls --format '{{.Name}}'
'Volumes:'
docker volume ls --format '{{.Name}}'
'Images:'
docker image ls --format '{{.Repository}}:{{.Tag}} {{.ID}}'
