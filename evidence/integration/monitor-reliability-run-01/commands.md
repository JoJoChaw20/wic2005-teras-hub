# Verification commands

Run from the repository root in PowerShell. The original Phase 4 stack already existed. Its authenticated Grafana alert history, webhook output, failed status and read-only C4 evidence were saved before cleanup. The original password stayed in its generated file until cleanup.

## Offline component regression

```powershell
$mount = "${PWD}:/lab:ro"
docker run --rm --pull never --network none --cap-drop ALL -e PYTHONDONTWRITEBYTECODE=1 -v $mount -w /lab --entrypoint sh teras-c6-verification:latest -c 'python3 -B -m unittest -v monitoring.tests.test_live_monitor monitoring.tests.test_live_history recovery.tests.test_live_observer recovery.tests.test_guarded 2>&1'
docker run --rm --pull never --network none --cap-drop ALL --user 0:0 --group-add 65534 -e PYTHONPATH=/lab:/lab/monitoring/exporter -e PYTHONDONTWRITEBYTECODE=1 -v $mount -w /lab --entrypoint sh teras-c5-live:phase3-2142705868 -c 'python -B -m unittest -v monitoring.tests.test_live_exporter 2>&1'
```

## Bounded live sampling

The new lab reused the existing dedicated Phase 4 C3 and C5 image tags. The lab had Docker networking disabled and loaded the final sources from the read-only repository mount. Only the exporter and Prometheus ran under the new Compose project. Neither service published a port. The Compose command required an existing generated Grafana password file for interpolation even though Grafana was not started.

```powershell
$project = 'teras-monitor-reliability-2142705868'
$lab = "$project-lab"
$volume = "$project-monitor"
$harness = '/lab/evidence/c5-c6/phase4-run-01'
$dir = 'evidence/integration/monitor-reliability-run-01'
docker volume create --label "org.teras-hub.acceptance=$volume" $volume
docker run -d --init --name $lab --label "org.teras-hub.acceptance=$lab" --privileged --network none --pull never -e PYTHONPATH=/lab -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -v "${volume}:/monitor" -w /lab --entrypoint python3 teras-c3:phase4-2142705868 -B "$harness/bootstrap.py"
$env:C5_LIVE_VOLUME = $volume
$env:C5_LIVE_IMAGE = 'teras-c5-live:phase3-2142705868'
$env:C5_GRAFANA_PASSWORD_FILE = (Resolve-Path '.cache/teras-phase4-2142705868/grafana-password').Path
docker compose -p $project -f monitoring/docker-compose.live.yml up -d --no-build --pull never --no-deps exporter prometheus
```

The sampler initially chose the private snapshot reader for the shared snapshot and correctly failed closed. The sampler was updated to use the shared-file ownership check. The new lab alone was restarted to load the final rejection wording before taking measurements. Admission was enabled only after the fresh collector was running and was disabled when the bounded sampler exited.

```powershell
docker restart --timeout 32 $lab
# Wait for /monitor/status.json to report running.
docker exec $lab python3 -B "$harness/demo.py" enable
docker exec -d $lab sh -c 'exec setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs --bounding-set=-all python3 -B -m recovery.guarded --enable-guarded-recovery --token-file /tmp/teras-phase3-reader/recovery --state-directory /tmp/teras-phase4-scheduler > /tmp/teras-monitor-reliability-scheduler.jsonl 2>&1'
try {
    docker exec $lab sh -c 'exec python3 -B /lab/evidence/integration/monitor-reliability-run-01/soak.py 2>&1' |
        Set-Content -Encoding utf8 "$dir/soak-samples.jsonl"
} finally {
    docker exec $lab python3 -B "$harness/demo.py" disable
    docker exec $lab cat /tmp/teras-monitor-reliability-scheduler.jsonl
}
docker exec $lab python3 -B "$harness/demo.py" operations
docker exec $lab wc -l /tmp/teras-phase2a/managed-write-attempts
```

Prometheus was queried from the exporter container over the private Compose network. For each checked family, `min_over_time(metric{job="teras-live"}[2826s])` and `count_over_time(metric{job="teras-live"}[2826s])` were evaluated at `1797667425` and recorded in `soak-prometheus-window.json`. Checked families were `up`, `teras_live_collector_up`, `teras_live_worker_up`, `teras_live_listeners_up`, `teras_live_history_valid`, `teras_live_service_up`, `teras_live_policy_denial`, `teras_live_endpoint_identity`, and `teras_probe_link_up`.

## Scoped cleanup

Before cleanup, the named containers and monitoring volumes were matched against their acceptance labels. Read-only C4 status confirmed disabled admission. Compose cleanup was scoped first to `teras-phase4-2142705868` and later to `teras-monitor-reliability-2142705868`, setting `C5_LIVE_VOLUME` and `$lab` to the corresponding project resources for each invocation.

```powershell
docker compose -p $project -f monitoring/docker-compose.live.yml down --volumes
docker stop --timeout 32 $lab
docker inspect --format '{{.State.ExitCode}}' $lab
docker rm $lab
docker volume rm $env:C5_LIVE_VOLUME
```

After both labs stopped, the reused dedicated image tags and the generated password file were removed. Resource inventories were filtered to the two run names and the three image tags.

```powershell
docker image rm 'teras-c5-live:phase3-2142705868' 'teras-c3:phase4-2142705868' 'teras-c2:phase4-2142705868'
```

## Checkpoint

```powershell
git branch --show-current
git rev-parse HEAD
git status --short --branch --untracked-files=all
git diff --check
git diff --exit-code HEAD -- evidence
```

Stage only the three monitoring files and this investigation directory after reviewing the evidence.

```powershell
git add -- monitoring/live_monitor.py monitoring/live_probe.py monitoring/tests/test_live_monitor.py `
  evidence/integration/monitor-reliability-run-01/
git diff --cached --check
git diff --cached --stat
```
