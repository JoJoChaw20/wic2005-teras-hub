param([switch]$Stop)

$ErrorActionPreference = 'Stop'
$required = @('C5_LIVE_VOLUME', 'C5_GRAFANA_PASSWORD_FILE')
foreach ($name in $required) {
    if (-not [Environment]::GetEnvironmentVariable($name, 'Process')) {
        throw "Set $name before deploying the live monitoring stack"
    }
}

$project = [Environment]::GetEnvironmentVariable('C5_LIVE_PROJECT', 'Process')
if (-not $project) { $project = 'teras-curveball-live' }
$port = [Environment]::GetEnvironmentVariable('C5_LIVE_GRAFANA_PORT', 'Process')
if (-not $port) { $port = '3300' }
$admin = [Environment]::GetEnvironmentVariable('C5_GRAFANA_ADMIN_USER', 'Process')
if (-not $admin) { $admin = 'teras-admin' }
$compose = @('compose', '-p', $project, '-f', 'monitoring/docker-compose.live.yml')

if ($Stop) {
    docker @compose down
    if ($LASTEXITCODE -ne 0) { throw 'Could not stop the live monitoring stack' }
    Write-Output 'Live monitoring stopped; the external C4 observation volume was retained.'
    exit 0
}

if (-not (Test-Path -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE -PathType Leaf)) {
    throw 'C5_GRAFANA_PASSWORD_FILE must point to an existing secret file'
}
docker volume inspect $env:C5_LIVE_VOLUME *> $null
if ($LASTEXITCODE -ne 0) {
    throw 'Create the dedicated C4 observation volume and start C4 monitoring before deployment'
}

docker @compose config --quiet
if ($LASTEXITCODE -ne 0) { throw 'Invalid live monitoring Compose configuration' }
docker @compose build exporter
if ($LASTEXITCODE -ne 0) { throw 'Live exporter image build failed' }
docker @compose up -d --no-build --pull never
if ($LASTEXITCODE -ne 0) { throw 'Live monitoring stack startup failed' }

$prometheus = docker @compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
if ($LASTEXITCODE -ne 0) { throw 'Prometheus configuration validation failed' }
$rules = docker @compose exec -T prometheus promtool check rules /etc/prometheus/live-rules.yml
if ($LASTEXITCODE -ne 0) { throw 'Prometheus rule validation failed' }

$password = (Get-Content -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE -Raw).Trim()
$basic = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${admin}:$password"))
$headers = @{ Authorization = "Basic $basic" }
$base = "http://127.0.0.1:$port"
$deadline = (Get-Date).AddSeconds(90)
do {
    try {
        $dashboard = Invoke-RestMethod "$base/api/dashboards/uid/teras-c5-live" -Headers $headers -TimeoutSec 3
        if ($dashboard.dashboard.uid -eq 'teras-c5-live') {
            Write-Output 'PASS current Grafana dashboard provisioned.'
            Write-Output 'PASS Prometheus config and recording/alert rules validated.'
            Write-Output "Live stack: $project"
            exit 0
        }
    } catch {
        Start-Sleep -Seconds 2
    }
} while ((Get-Date) -lt $deadline)
throw 'Grafana did not provision the current dashboard; inspect the Compose logs'
