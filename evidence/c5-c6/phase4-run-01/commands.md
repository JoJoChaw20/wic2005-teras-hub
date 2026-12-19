# Phase 4 verification commands

Run from the repository root in PowerShell. The automated lab is isolated, and each fresh live run uses at most one exact approved fault attempt.

```powershell
$e = 'evidence/c5-c6/phase4-run-01'
git branch --show-current
git rev-parse HEAD
git status --short --branch
git diff --cached --check
git ls-remote origin refs/heads/feature/c5-c6-integration refs/heads/main
docker ps -a --format '{{.Names}} {{.Image}} {{.Status}}'
docker image ls --format '{{.Repository}}:{{.Tag}} {{.ID}}'
docker network ls --format '{{.Name}}'
docker volume ls --format '{{.Name}}'
docker build -f topology/Dockerfile -t teras-c2:phase4-849b7a topology
docker build -f comparison/Dockerfile --build-arg C2_IMAGE=teras-c2:phase4-849b7a -t teras-c3:phase4-849b7a comparison
docker run --rm --pull never --network none --cap-drop ALL -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 teras-c6-verification:latest -B evidence/c5-c6/phase2bc-run-01/offline.py
```

The first Linux regression reached the live monitor suite and found a lifecycle fixture incompatibility. The standard worker arguments were restored. The remaining suites and targeted corrections used these same container restrictions.

```powershell
$base = @('run','--rm','--pull','never','--network','none','--cap-drop','ALL','-e','PYTHONDONTWRITEBYTECODE=1','-v',"${PWD}:/lab:ro",'-w','/lab','--entrypoint','python3','teras-c6-verification:latest','-B','-m','unittest','discover')
docker @base -s monitoring/tests -p 'test_live_monitor.py' -v
docker @base -s monitoring/tests -p 'test_live_history.py' -v
docker @base -s monitoring/tests -p 'test_live_config.py' -v
docker @base -s recovery/tests -p 'test*.py' -v
docker @base -s security/tests -p 'test*.py' -v
docker @base -s tests -p 'test_c4_*.py' -v
docker @base -s recovery/tests -p 'test_guarded.py' -v
docker run --rm --pull never --network none --cap-drop ALL --user 0:0 --group-add 65534 -e PYTHONPATH=/lab:/lab/monitoring/exporter -v "${PWD}:/lab:ro" -w /lab --entrypoint python teras-c5-live:phase1c-check -B -m unittest discover -s monitoring/tests -p 'test*exporter.py' -v
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 check config /etc/prometheus/live.yml
docker run --rm --pull never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 test rules live-rules.test.yml
powershell.exe -NoProfile -File "$e/live.ps1" *>&1 | Tee-Object "$e/live-transcript.txt"
powershell.exe -NoProfile -File "$e/live.ps1" -RefusalsOnly *>&1 | Tee-Object "$e/refusals-transcript.txt"
powershell.exe -NoProfile -File "$e/grafana-smoke.ps1" *>&1 | Tee-Object "$e/grafana-smoke.txt"
python -B "$e/measure.py"
docker image rm teras-c3:phase4-849b7a teras-c2:phase4-849b7a
```

The [live harness](live.ps1) specifies the Docker isolation flags. The [acceptance assertions](live_check.py) measure the actual managed-write counter and compare all managed resource digests. The [fault helper](fault_rule10.py) accepts no flow argument.

Recommended staging for the checkpoint owner.

```powershell
git add -- automation/README.md automation/PHASE_2BC.md automation/validate.py `
  automation/c4/__main__.py automation/c4/deadline.py automation/c4/driver.py `
  automation/c4/engine.py automation/c4/guarded_recovery.py automation/c4/protected_recovery.py `
  automation/c4/service.py automation/c4/substrate.py docs/adr/ADR-005.md docs/adr/ADR-006.md `
  monitoring/README.md monitoring/live_history.py monitoring/live_monitor.py monitoring/live_probe.py `
  monitoring/recovery_controls.py monitoring/tests/test_live_history.py `
  recovery/README.md recovery/PHASE_4.md recovery/PHASE_4_RUNBOOK.md recovery/guarded.py `
  recovery/live_observer.py recovery/tests/test_guarded.py recovery/tests/test_live_observer.py `
  evidence/c5-c6/phase4-run-01/
git diff --cached --check
git diff --cached --name-status
```
