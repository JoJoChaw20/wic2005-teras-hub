$run = 'accept01-6e3c97'
$project = "teras-phase1c-$run"
$lab = "$project-lab"
$c2 = "teras-c2:phase1c-$run"
$c3 = "teras-c3:phase1c-$run"
$env:C5_LIVE_IMAGE = "teras-c5-live:phase1c-$run"
$env:C5_LIVE_VOLUME = "$project-observations"
$env:C5_LIVE_GRAFANA_PORT = '3300'
$env:C5_GRAFANA_ADMIN_USER = 'teras-admin'
$secretDir = New-Item -ItemType Directory -Path ".cache/$project" -Force
if (-not (Get-Acl -LiteralPath $secretDir.FullName).AreAccessRulesProtected) { icacls $secretDir.FullName /inheritance:r /grant:r "*$([Security.Principal.WindowsIdentity]::GetCurrent().User.Value):(OI)(CI)F" | Out-Null
if ($LASTEXITCODE) { throw 'Failed to secure credential directory' } }
$env:C5_GRAFANA_PASSWORD_FILE = Join-Path $secretDir.FullName 'grafana-password'
if (-not (Test-Path -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE)) {
$bytes = New-Object byte[] 32
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
[Convert]::ToBase64String($bytes) | Set-Content -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE -NoNewline -Encoding ascii
}
$compose = @('compose','-p',$project,'-f','monitoring/docker-compose.live.yml')



