# One command: build the lab images and rebuild the whole network from the intent through C4.
# Usage (repository root, Docker Desktop in Linux-container mode): powershell -File scripts/rebuild.ps1
$ErrorActionPreference = 'Stop'
docker build -q -f topology/Dockerfile -t teras-c2:clean topology
if ($LASTEXITCODE -ne 0) { throw 'C2 image build failed' }
docker build -q -f comparison/Dockerfile -t teras-c3:dev comparison
if ($LASTEXITCODE -ne 0) { throw 'C3 image build failed' }
$out = Join-Path $PWD ('.cache/c4-rebuild-' + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path $out | Out-Null
docker run --rm --network none --privileged -v "${PWD}:/lab:ro" -v "${out}:/evidence" teras-c3:dev python3 -m automation.c4 rebuild --evidence /evidence/rebuild 2>&1 | Tee-Object -FilePath "$out/run.txt"
if ($LASTEXITCODE -ne 0) { throw "Rebuild failed; inspect $out" }
Write-Host "Evidence: $out"
