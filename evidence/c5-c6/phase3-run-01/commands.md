# Phase 3 evidence commands

Run from the repository root in PowerShell. The dedicated lab test stops its own monitoring worker. The test permits only normal startup builds and one operator no-op.

```powershell
$e = 'evidence/c5-c6/phase3-run-01'
git branch --show-current
git rev-parse HEAD
git status --short --branch
git diff --cached --check
git ls-remote origin refs/heads/feature/c5-c6-integration refs/heads/main
docker ps -a --format '{{.Names}} {{.Image}} {{.Status}}'
docker image ls --format '{{.Repository}}:{{.Tag}} {{.ID}}'
docker network ls --format '{{.Name}}'
docker volume ls --format '{{.Name}}'
docker build -f topology/Dockerfile -t teras-c2:phase3-c8130b topology
docker build -f comparison/Dockerfile --build-arg C2_IMAGE=teras-c2:phase3-c8130b -t teras-c3:phase3-c8130b comparison
python -B -m unittest discover -s recovery/tests -p test_live_observer.py -v
docker run --rm --pull never --network none --cap-drop ALL -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 teras-c6-verification:latest -B evidence/c5-c6/phase2bc-run-01/offline.py
docker run --rm --pull never --network none --cap-drop ALL --user 0:0 --group-add 65534 -e PYTHONPATH=/lab:/lab/monitoring/exporter -v "${PWD}:/lab:ro" -w /lab --entrypoint python teras-c5-live:phase1c-check -B -m unittest discover -s monitoring/tests -p 'test*exporter.py' -v
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 check config /etc/prometheus/live.yml
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 test rules live-rules.test.yml
powershell.exe -NoProfile -File "$e/live.ps1" *>&1 | Tee-Object "$e/live-transcript.txt"
powershell.exe -NoProfile -File "$e/live.ps1" -ExporterOnly *>&1 | Tee-Object "$e/exporter-retest-transcript.txt"
python -B -m unittest discover -s recovery/tests -p test_live_observer.py -v
docker image rm teras-c3:phase3-c8130b teras-c2:phase3-c8130b
```

[Live harness](live.ps1) records the exact Docker flags. [Live checks](live_check.py) record the authenticated requests, namespace checks, owned worker stop, and comparison against obsolete snapshot data. There are no recovery submission calls in that checker or the tested observer. Management unavailability used an unused port within the dedicated namespace. Invalid and stale tests supplied private copies of genuine snapshots to the observer. The actual published snapshot stayed intact.

The first run completed both observation generations. Its exporter readiness check failed because Windows PowerShell passed the inline Python command through native argument parsing. The retest supplied the same loopback socket check on stdin, required evidence of listener readiness and passed the existing Phase 1 exporter checker. The standalone observer regression was rerun after tightening invalid-snapshot classification.

Verify historical files with `git diff --exit-code HEAD -- evidence` and compare the Git file list. For stored SHA-256 verification, run the following from the repository root.

```powershell
foreach ($line in Get-Content 'evidence/c6/phase2a-live-run-01/historical-before.sha256') {
    $pair = $line -split ' ', 2
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $pair[1]).Hash -ne $pair[0]) {
        throw "Historical hash mismatch on $($pair[1])"
    }
}
```

Recommended staging for the checkpoint owner.

```powershell
git add -- automation/PHASE_2BC.md automation/c4/protected_recovery.py automation/c4/recovery_store.py `
  docs/adr/ADR-005.md docs/adr/ADR-006.md monitoring/README.md monitoring/live_history.py `
  recovery/README.md recovery/PHASE_3.md recovery/PHASE_3_RUNBOOK.md recovery/journal.py `
  recovery/live_observer.py recovery/safeguards.py recovery/tests/test_live_observer.py `
  evidence/c5-c6/phase3-run-01/
git diff --cached --check
git diff --cached --name-status
```
