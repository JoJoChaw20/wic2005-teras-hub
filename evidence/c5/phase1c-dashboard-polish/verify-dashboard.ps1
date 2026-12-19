param([switch]$DemoOnly)
$e='evidence/c5/phase1c-dashboard-polish'
if ($DemoOnly) {
    python -B "$e/verify-dashboard.py" demo
    exit $LASTEXITCODE
}
$template=(Get-Content -Raw evidence/c5/phase1c-live-run-01/environment.ps1).Replace('accept01-6e3c97','polish-90d2e1').Replace("'3300'","'33309'")
. ([scriptblock]::Create($template))
$env:C5_LIVE_IMAGE='teras-c5-live:phase1c-check'
$fixture="$project-fixture"
$vol=$false
$writer=$false
$started=$false
$failed=$false
try {
    docker @compose config --quiet
    if ($LASTEXITCODE) { throw 'Compose configuration failed' }
    docker volume create $env:C5_LIVE_VOLUME
    if ($LASTEXITCODE) { throw 'Volume creation failed' }
    $vol=$true
    docker run -d --pull never --name $fixture --network none --user 0:0 --group-add 65534 --cap-drop ALL --security-opt no-new-privileges -v "${PWD}:/lab:ro" -v "${env:C5_LIVE_VOLUME}:/monitor" --entrypoint python $env:C5_LIVE_IMAGE -B /lab/evidence/c5/phase1c-live-run-02/write-fixture.py
    if ($LASTEXITCODE) { throw 'Fixture startup failed' }
    $writer=$true
    $started=$true
    docker @compose up -d --no-build --pull never
    if ($LASTEXITCODE) { throw 'Stack startup failed' }
    python -B "$e/verify-dashboard.py" synthetic
    if ($LASTEXITCODE) { throw 'Browser verification failed' }
} catch {
    $_
    $failed=$true
} finally {
    if ($started) { docker @compose down --volumes }
    if ($writer) { docker logs $fixture; docker rm -f $fixture }
    if ($vol) { docker volume rm $env:C5_LIVE_VOLUME }
    if (Test-Path $env:C5_GRAFANA_PASSWORD_FILE) { Remove-Item -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE }
    if (Test-Path $secretDir.FullName) { Remove-Item -LiteralPath $secretDir.FullName }
}
if ($failed) { exit 1 }
