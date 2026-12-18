# Phase 2B and 2C verification commands

Run from the repository root in PowerShell.

## Baseline

```powershell
git branch --show-current
git rev-parse HEAD
git status --short --branch
git diff --cached --check
git ls-remote origin refs/heads/feature/c5-c6-integration refs/heads/main
docker version
docker ps -a --format '{{.Names}} {{.Image}} {{.Status}}'
docker image ls --format '{{.Repository}}:{{.Tag}} {{.ID}}'
docker network ls --format '{{.Name}}'
docker volume ls --format '{{.Name}}'
```

## Offline regression

```powershell
$e = 'evidence/c5-c6/phase2bc-run-01'
docker run --rm --pull never --network none --cap-drop ALL -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 teras-c6-verification:latest -B "$e/offline.py"
docker run --rm --pull never --network none --cap-drop ALL --user 0:0 --group-add 65534 -e PYTHONPATH=/lab:/lab/monitoring/exporter -v "${PWD}:/lab:ro" -w /lab --entrypoint python teras-c5-live:phase1c-check -B -m unittest discover -s monitoring/tests -p 'test*exporter.py' -v
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 check config /etc/prometheus/live.yml
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 test rules live-rules.test.yml
```

The initial targeted check used the same `teras-c6-verification:latest` invocation with `-B -m unittest discover -s tests -p test_c4_protected_recovery.py -v` in place of `-B "$e/offline.py"`.

## Controlled acceptance

```powershell
docker build -f topology/Dockerfile -t teras-c2:phase2bc-35c104 topology
docker build -f comparison/Dockerfile --build-arg C2_IMAGE=teras-c2:phase2bc-35c104 -t teras-c3:phase2bc-35c104 comparison
powershell.exe -NoProfile -File "$e/live.ps1" *>&1 | Tee-Object -FilePath "$e/live-transcript.txt"
```

The [lab driver](live.ps1) contains the exact container flags, API check, stop watcher, and per-container cleanup. The first low-level exporter check reached its port before the listener was ready. The rerun added a readiness gate and removed revision tickets from saved output. All runtime checks completed in the rerun. Windows PowerShell then stripped the literal quotes from the Docker volume-label template. Cleanup was completed separately using the revised JSON label lookup below. The original failures are recorded in the [first transcript excerpt](initial-live-transcript.txt) and the [rerun transcript](live-transcript.txt).

```powershell
$volume = 'teras-phase2bc-35c104-monitor'
$labels = docker volume inspect --format '{{json .Labels}}' $volume | ConvertFrom-Json
if ($LASTEXITCODE -or $labels.'org.teras-hub.acceptance' -ne $volume) { throw 'Unexpected volume ownership' }
$attached = @(docker ps -aq --filter "volume=$volume")
if ($LASTEXITCODE -or $attached.Count) { throw 'Volume has a container attached' }
docker volume rm $volume
docker image rm teras-c3:phase2bc-35c104 teras-c2:phase2bc-35c104
```

## Historical evidence and staging review

```powershell
$prior = 'evidence/c6/phase2a-live-run-01/historical-before.sha256'
foreach ($line in Get-Content $prior) {
    $pair = $line -split ' ', 2
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $pair[1]).Hash -ne $pair[0]) { throw "Historical hash mismatch on $($pair[1])" }
}
git diff --exit-code HEAD -- evidence
git ls-files -- evidence
git ls-files --others --exclude-standard -- evidence
git diff --check
git diff --cached --check
git status --short --untracked-files=all
```

Proposed staging command for the checkpoint owner.

```powershell
git add -- automation/PHASE_2BC.md automation/README.md `
  automation/c4/__main__.py automation/c4/driver.py automation/c4/engine.py `
  automation/c4/protected_recovery.py automation/c4/recovery_store.py `
  automation/c4/runtime.py automation/c4/service.py `
  docs/adr/ADR-005.md docs/adr/ADR-006.md `
  recovery/README.md recovery/c4_adapter.py recovery/config/protected-modes.json `
  recovery/models.py recovery/verifier.py `
  tests/test_c4_engine.py tests/test_c4_protected_recovery.py `
  evidence/c5-c6/phase2bc-run-01/
git diff --cached --check
git diff --cached --name-status
```
