$ErrorActionPreference = 'Stop'
Set-Location (Resolve-Path (Join-Path $PSScriptRoot '../../..'))
$demo = 'teras-phase1c-demo-4c8f12'
$lab = "$demo-lab"
$env:C5_LIVE_IMAGE = 'teras-c5-live:phase1c-demo-4c8f12'
$env:C5_LIVE_VOLUME = "$demo-observations"
$env:C5_LIVE_GRAFANA_PORT = '3300'
$env:C5_GRAFANA_ADMIN_USER = 'teras-admin'
$private = Join-Path $PWD.Path ".cache/$demo"
$env:C5_GRAFANA_PASSWORD_FILE = Join-Path $private 'grafana-password'
$compose = @('compose', '-p', $demo, '-f', 'monitoring/docker-compose.live.yml')
$labels = docker inspect --format '{{json .Config.Labels}}' $lab | ConvertFrom-Json
if ($LASTEXITCODE -or $labels.'org.teras-hub.acceptance' -ne $lab) { throw 'Demo ownership label did not match' }
docker stop --timeout 30 $lab
if ($LASTEXITCODE) { throw 'Demo lab stop failed' }
docker rm $lab
if ($LASTEXITCODE) { throw 'Demo lab removal failed' }
# Docker emits normal Compose progress on stderr in Windows PowerShell.
$ErrorActionPreference = 'Continue'
docker @compose down --volumes
if ($LASTEXITCODE) { throw 'Demo Compose cleanup failed' }
docker volume rm $env:C5_LIVE_VOLUME
if ($LASTEXITCODE) { throw 'Demo volume removal failed' }
docker image rm $env:C5_LIVE_IMAGE 'teras-c3:phase1c-demo-4c8f12' 'teras-c2:phase1c-demo-4c8f12'
if ($LASTEXITCODE) { throw 'Demo image removal failed' }
Remove-Item -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE -ErrorAction Stop
Remove-Item -LiteralPath $private -ErrorAction Stop
