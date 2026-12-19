param([string]$Scenario)
$e = 'evidence/c5/phase1c-live-run-01'
$template = (Get-Content -LiteralPath "$e/environment.ps1" -Raw).Replace('accept01-6e3c97', 'synthetic-6e3c97').Replace("'3300'", "'3301'")
. ([scriptblock]::Create($template))
$env:C5_LIVE_IMAGE = 'teras-c5-live:phase1c-accept01-6e3c97'
$fixture = "$project-fixture"
docker volume create $env:C5_LIVE_VOLUME
if ($LASTEXITCODE) { throw 'Synthetic volume creation failed' }
try {
    docker run -d --name $fixture --network none --cap-drop ALL --security-opt no-new-privileges --user 0:0 --group-add 65534 --pull never -v "${PWD}:/lab:ro" -v "${env:C5_LIVE_VOLUME}:/monitor" --entrypoint python $env:C5_LIVE_IMAGE -B "/lab/$e/fixture-writer.py"
    if ($LASTEXITCODE) { throw 'Synthetic writer failed to start' }
    docker @compose up -d --no-build --pull never
    if ($LASTEXITCODE) { throw 'Synthetic monitoring startup failed' }
    docker run --rm --network none --cap-drop ALL --user 0:0 --group-add 65534 --pull never -e PYTHONPATH=/lab/monitoring/exporter -v "${PWD}:/lab:ro" -w /lab --entrypoint python $env:C5_LIVE_IMAGE -B -m unittest discover -s monitoring/tests -p 'test_live_exporter.py' -v
    if ($LASTEXITCODE) { throw 'Targeted exporter regression failed' }
    if ($Scenario) { python -B "$e/synthetic.py" $Scenario }
    else { python -B "$e/synthetic.py" }
    if ($LASTEXITCODE) { throw 'Synthetic Grafana acceptance failed' }
}
finally {
    docker logs $fixture
    docker rm -f $fixture
    docker @compose down --volumes
    docker volume rm $env:C5_LIVE_VOLUME
    Remove-Item -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE
    Remove-Item -LiteralPath $secretDir.FullName
}
