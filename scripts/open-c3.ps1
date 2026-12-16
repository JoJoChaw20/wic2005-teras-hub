param([ValidateSet('openflow', 'nftables')][string]$Backend = 'openflow')
$ErrorActionPreference = 'Stop'
$repoDir = Split-Path $PSScriptRoot -Parent
$vmDir = Join-Path $repoDir '.cache/ubuntu-vm'
foreach ($name in @('boot.ps1', 'teras_c3_ed25519', 'known_hosts')) {
    if (-not (Test-Path -LiteralPath (Join-Path $vmDir $name))) {
        throw "Missing local VM setup file: $name. See docs/architecture/C3_UBUNTU_VM.md."
    }
}
& (Join-Path $vmDir 'boot.ps1')
if ($LASTEXITCODE -ne 0) { throw 'VM boot failed' }
$sshExe = Join-Path $env:WINDIR 'System32/OpenSSH/ssh.exe'
$sessionName = 'session-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
$remoteCommand = "mkdir -p /home/c3/lab/manual-evidence && docker run --rm -it --network none --privileged -v /home/c3/lab/project-manual:/lab:ro -v /home/c3/lab/manual-evidence:/evidence teras-c3:dev python3 -m comparison.interactive --backend $Backend --evidence /evidence/$sessionName"
Write-Host 'Connecting to Ubuntu. If it just booted, allow about a minute and rerun if SSH is not ready.'
& $sshExe -tt -p 2223 -i (Join-Path $vmDir 'teras_c3_ed25519') `
    -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=15 -o ServerAliveCountMax=3 `
    -o KexAlgorithms=curve25519-sha256 -o HostKeyAlgorithms=ssh-ed25519 `
    -o StrictHostKeyChecking=yes -o ("UserKnownHostsFile=" + (Join-Path $vmDir 'known_hosts')) `
    c3@127.0.0.1 $remoteCommand
if ($LASTEXITCODE -ne 0) { throw 'Interactive C3 session failed; inspect the terminal output.' }
