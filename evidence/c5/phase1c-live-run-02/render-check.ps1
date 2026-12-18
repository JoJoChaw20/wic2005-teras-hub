$e = 'evidence/c5/phase1c-live-run-02'
$template = (Get-Content evidence/c5/phase1c-live-run-01/environment.ps1 -Raw).Replace('accept01-6e3c97','grafana02-7a9b13').Replace("'3300'","'33309'")
. ([scriptblock]::Create($template))
$env:C5_LIVE_IMAGE = 'teras-c5-live:phase1c-check'
$fixture = "$project-fixture"
$vol = $false
$started = $false
$booted = $false
$failed = $false
try {
    docker @compose config --quiet
    if ($LASTEXITCODE) { throw 'Compose config failed' }
    docker volume create $env:C5_LIVE_VOLUME
    if ($LASTEXITCODE) { throw 'Volume creation failed' }
    $vol = $true
    docker run -d --pull never --name $fixture --network none --user 0:0 --group-add 65534 --cap-drop ALL --security-opt no-new-privileges -v "${PWD}:/lab:ro" -v "${env:C5_LIVE_VOLUME}:/monitor" --entrypoint python $env:C5_LIVE_IMAGE -B "/lab/$e/write-fixture.py"
    if ($LASTEXITCODE) { throw 'Fixture start failed' }
    $started = $true
    $booted = $true
    docker @compose up -d --no-build --pull never
    if ($LASTEXITCODE) { throw 'Compose start failed' }
    python -B "$e/verify-rendering.py"
    if ($LASTEXITCODE) { throw 'Browser or metric verification failed' }
} catch {
    $_
    $failed = $true
} finally {
    if ($booted) { docker @compose down --volumes }
    if ($started) { docker logs $fixture; docker rm -f $fixture }
    if ($vol) { docker volume rm $env:C5_LIVE_VOLUME }
    if (Test-Path -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE) { Remove-Item -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE }
    if (Test-Path -LiteralPath $secretDir.FullName) { Remove-Item -LiteralPath $secretDir.FullName }
}
if ($failed) { exit 1 }
