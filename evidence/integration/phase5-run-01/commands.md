# Phase 5 verification commands

Run from the repository root in Windows PowerShell. Docker volumes, containers, and build tags here belong to the dedicated Phase 5 run.

## Git and history

```powershell
git status --short --branch
git diff --cached --check
git rev-parse HEAD
git ls-remote --heads origin
git fetch --no-tags origin
git for-each-ref --format='%(refname:short) %(objectname)' refs/remotes/origin
git log --oneline fefa765..HEAD
git diff --exit-code HEAD -- evidence
foreach ($line in Get-Content 'evidence/c6/phase2a-live-run-01/historical-before.sha256') {
    $pair = $line -split ' ', 2
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $pair[1]).Hash -ne $pair[0]) {
        throw "Historical SHA mismatch $($pair[1])"
    }
}
```

The branch comparison runs `git rev-list --left-right --count "HEAD...<remote-ref>"` for each remote tracking ref. A zero on the right means that branch has no commit absent from the integration branch.

## Offline and archive verification

```powershell
$e = 'evidence/integration/phase5-run-01'
docker run --rm --pull never --network none --cap-drop ALL -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 teras-c6-verification:latest -B evidence/c5-c6/phase2bc-run-01/offline.py
docker run --rm --pull never --network none --cap-drop ALL --user 0:0 --group-add 65534 -e PYTHONPATH=/lab:/lab/monitoring/exporter -v "${PWD}:/lab:ro" -w /lab --entrypoint python teras-c5-live:phase1c-check -B -m unittest discover -s monitoring/tests -p 'test*exporter.py' -v
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 check config /etc/prometheus/live.yml
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 test rules live-rules.test.yml
docker build -f topology/Dockerfile -t teras-c2:phase5-126fabc topology
docker build -f comparison/Dockerfile --build-arg C2_IMAGE=teras-c2:phase5-126fabc -t teras-c3:phase5-126fabc comparison
$archive = @('run','--rm','--pull','never','--network','none','--cap-drop','ALL','-v',"${PWD}:/lab:ro",'-w','/lab','--entrypoint','python3','teras-c3:phase5-126fabc','-B')
docker @archive -m comparison.evidence evidence/c3/run-04/c3
docker @archive tests/check_c2_evidence.py evidence/c3/run-04/c2
```

## Integrated lab

```powershell
powershell.exe -NoProfile -File "$e/live.ps1" *>&1 | Tee-Object "$e/live-transcript.txt"
powershell.exe -NoProfile -File "$e/live.ps1" -MonitoringOnly *>&1 | Tee-Object "$e/monitor-retest-transcript.txt"
docker image rm teras-c5-live:phase5-126fabc teras-c3:phase5-126fabc teras-c2:phase5-126fabc
```

The [launcher](live.ps1) contains the exact isolation, monitoring, authenticated provisioning, and cleanup commands. The [startup check](bootstrap.py) records one owned spine outage and its restoration using the existing C2 route waiter. The [lab checks](check.py) use approved fixture intents and a no-op apply. The stale intent check changes only its private fixture file. C5 executes without the guarded writer opt-in.

The first launcher precheck used Docker's expected “no such resource” stderr under Windows PowerShell's stop-on-error setting. It stopped before creating resources. The corrected launcher checks inventory lists first. [Original precheck](live-preflight-retry.txt)

## Recommended staging

```powershell
git add -- recovery/PHASE_3_RUNBOOK.md evidence/integration/phase5-run-01/
git diff --cached --check
git diff --cached --name-status
```
