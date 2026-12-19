# Phase 1C live monitoring deployment

## Baseline and architecture

The existing standalone Compose deployment runs its active exporter and demo target on a shared Docker network. Prometheus scrapes `exporter:9108` every 5 s with a 3 s timeout. It had no alert rules or explicit evaluation interval. Its provisioned dashboard queries RTT, batch packet loss, ICMP reachability, TCP reachability, result staleness, and Prometheus `up`. Its Grafana and Prometheus host ports are loopback-bound, and the demo dashboard allows anonymous Viewer access. The recovery simulator has a loopback webhook that records only `firing` or `resolved` in JSON Lines. Its recovery executor remains simulation-only.

Phase 1C reuses the exporter HTTP server, dependency pins, Prometheus and Grafana images, datasource and dashboard provisioning provider, and the notification-only webhook. It adds an explicit `--live-directory` exporter mode and a separate Compose deployment and dashboard. The standalone commands and dashboard still use their existing probes and metrics.

```text
A1 worker → anonymous pipe → C4-owned collector → dedicated Docker volume
                                                       ↓ read-only mount
                                                live exporter → Prometheus → Grafana
                                                                                 ↓
                                                                        loopback webhook
```

C4 runs with `--network none` and remains the sole writer of lab networking. The exporter performs no tenant probes. It reads one atomic schema-v2 `status.json` from a dedicated named volume. The collector adds a separate small `session.json` containing the current lab and worker generations. The exporter reads the session before and after it reads the status and validates the whole snapshot against those IDs. C4 holds a writer lock for the volume's lifetime. It clears the previous session before a build and removes the status and session on orderly shutdown. If C4 is abruptly stopped, the last snapshot retains its original monotonic expiry.

The volume directory is root-owned with group **65534**, mode `0750`. The two JSON files are root-owned with group **65534**, mode `0640`, and written by atomic replacement. The exporter runs as **65534:65534** and mounts the volume **read-only**. Mount the directory so readers see replaced files. Use a distinct volume for each C4 instance. Its only contents are snapshot and session data and a writer lock. The token, C4 audit and operations stay in the lab container. The exporter and C4 containers share the Docker Desktop VM's wall and monotonic clocks. The Phase 1B validator rejects a clock disagreement or a wrong-generation, inaccessible, malformed, stale or oversized snapshot. The existing private Phase 1A/B path remains the default when `--monitor-share` is omitted.

Prometheus scrapes **`exporter:9108`** under job **`teras-live`**, every **5 s** with a **3 s** timeout. Recording rules evaluate every **5 s**. Exporter and Prometheus use an internal management bridge and have no host ports. Grafana joins that bridge for its datasource and a separate dashboard bridge for its loopback HTTP port. The receiver shares Grafana's network namespace and listens on **`127.0.0.1:9876/alerts`**. Grafana's only contact point is that URL. The dashboard port requires generated credentials from a mounted secret file. Only the C4 lab needs privileged mode. The four monitoring services drop all capabilities. No service mounts the Docker socket or uses host networking. [Docker Compose networking](https://docs.docker.com/compose/how-tos/networking/)

## Metrics and dashboard

All exporter metrics are gauges. Probe labels come from the fixed lab contract: `environment="live"`, `source`, `tenant`, `target`, `address`, `family`, plus `port` on TCP metrics and `probe,port` on timing metrics. The ICMP timing series uses an empty port. Collector and history metrics have only the fixed `environment` label. Prometheus adds its own `job` and `instance`. Generations, timestamps, sequences and errors never become label values.

| Metric | Values or unit |
|---|---|
| `teras_live_mode`, `teras_live_collector_up` | Mode is 1. Collector is 1 when a fresh, coherent running snapshot is available, otherwise 0. |
| `teras_live_worker_up`, `teras_live_listeners_up` | 1 in a validated running snapshot, 0 for an observed exit, −1 when unknown. |
| `teras_live_history_valid`, `teras_live_history_size`, `teras_live_history_capacity`, `teras_live_history_evicted` | Validity 1 means contiguous, 0 means invalid, −1 means unavailable. Counts measure retained entries, the 96-entry limit, and normal evictions within the current generation. Unknown counts are NaN. |
| `teras_probe_link_up`, `teras_probe_rtt_milliseconds` | Echo status 1 reachable, 0 failed or timed out, −1 unknown. RTT is milliseconds for an echo reply, otherwise NaN. A single echo does not supply a packet-loss percentage. |
| `teras_probe_tcp_up` | 1 when a handshake completed, 0 for a failed connection, −1 unknown including infrastructure failure before handshake. |
| `teras_live_service_up` | TCP 8080 only. 1 verified A2 response, 0 failed/timeout/invalid HTTP, −1 unknown or unexpected identity. |
| `teras_live_policy_denial` | TCP 8081 only. 1 pre-handshake timeout consistent with expected denial, 0 unexpected handshake, −1 inconclusive. A working A2-local 8081 listener supplies a positive control during acceptance. |
| `teras_live_endpoint_identity` | 1 verified A2, 0 unexpected identity, −1 unknown. |
| `teras_live_observation_age_seconds`, `teras_probe_result_timestamp_seconds`, `teras_probe_result_stale` | Monotonic age, Unix completion time, and stale indicator. Age and timestamp are NaN and stale is 1 when no fresh validated observation is available. |
| `up{job="teras-live"}` | Prometheus scrape status. This stays 1 while the exporter answers with unavailable collector data. |

The **Teras Hub C5 Live Monitoring** dashboard uses the `teras-prometheus` datasource and queries job `teras-live`. It shows mode and component health, scrape status, history validity and utilization, dual-stack ICMP and RTT, 8080 service, 8081 denial or unexpected availability, A2 identity, and per-probe age and freshness. Unknown status is gray, degradation is red, and expected denial is green. RTT and age graphs preserve gaps. Dashboard expressions are versioned in [the live dashboard](grafana/live-dashboards/teras-c5-live.json).

Prometheus samples may repeat one observation during several scrapes. The Phase 1B history remains the source for consecutive-observation evidence and reader-lag detection. Prometheus metrics are for display and alerting. Normal eviction, stale data, unknown identity and expected denial each have different semantics.

## Alerts and local delivery

Prometheus records six normalized signals in [live-rules.yml](prometheus/live-rules.yml). Grafana provisions matching alerts every **10 s** after **30 s** of continuous condition. Exporter unavailable includes a missing scrape target or Prometheus query failure. Collector unavailable covers stale data while the exporter responds. History invalid covers a corrupt snapshot or stream, with normal bounded eviction remaining valid. Service degradation requires a fresh failed 8080 observation. Unexpected open 8081 and a wrong A2 identity are policy alerts. Tenant alerts are gated on a working scrape and fresh collector data.

The notification policy groups by infrastructure, service and policy with a 5 s initial grouping wait, a 30 s group interval and a 4 h repeat interval. Resolutions are enabled. The local webhook stores only sanitized status and its own record metadata. There are no external recipients, C4 credentials in payloads, or alert-to-apply connections. [Grafana alert provisioning](https://grafana.com/docs/grafana/latest/alerting/set-up/provision-alerting-resources/file-provisioning/)

## Offline verification

```powershell
docker build -f monitoring/exporter/Dockerfile.live -t teras-c5-live:phase1c-check .
& ./monitoring/tests/check-live-stack.ps1 -Image teras-c5-live:phase1c-check
docker run --rm --pull=never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 check config /etc/prometheus/live.yml
docker run --rm --pull=never --network none --cap-drop ALL -v "${PWD}/monitoring/prometheus:/etc/prometheus:ro" -w /etc/prometheus --entrypoint /bin/promtool prom/prometheus:v3.5.0 test rules live-rules.test.yml
```

The component test uses a disposable synthetic snapshot writer with no network, authenticated Grafana provisioning, real Prometheus scrapes, and the local notification log. The synthetic rules cover healthy data, expected denial, eviction, missing/stale data, service degradation, unexpected allowance and wrong identity. [Prometheus rule testing](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)

## Prepared privileged live acceptance

Run this sequence from the repository root in Windows PowerShell after live acceptance is authorized. Use Docker Desktop in Linux container mode. Allow roughly 30–90 s for the lab, and up to two minutes for each alert transition. Create a clean run ID and use its own Docker volumes, images and credentials.

```powershell
$run = [guid]::NewGuid().ToString('N').Substring(0, 10)
$project = "teras-phase1c-$run"
$lab = "$project-lab"
$c2 = "teras-c2:phase1c-$run"
$c3 = "teras-c3:phase1c-$run"
$env:C5_LIVE_IMAGE = "teras-c5-live:phase1c-$run"
$env:C5_LIVE_VOLUME = "$project-observations"
$env:C5_LIVE_GRAFANA_PORT = '3300'
$env:C5_GRAFANA_ADMIN_USER = 'teras-admin'
$secretDir = New-Item -ItemType Directory -Path ".cache/$project" -Force
$acl = Get-Acl -LiteralPath $secretDir.FullName
$acl.SetAccessRuleProtection($true, $false)
$owner = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
$rule = New-Object System.Security.AccessControl.FileSystemAccessRule($owner,'FullControl',
    'ContainerInherit,ObjectInherit','None','Allow')
$acl.SetAccessRule($rule)
Set-Acl -LiteralPath $secretDir.FullName -AclObject $acl
$env:C5_GRAFANA_PASSWORD_FILE = Join-Path $secretDir.FullName 'grafana-password'
$bytes = New-Object byte[] 32
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
[Convert]::ToBase64String($bytes) | Set-Content -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE -NoNewline -Encoding ascii
$compose = @('compose','-p',$project,'-f','monitoring/docker-compose.live.yml')
docker @compose config --quiet
if ($LASTEXITCODE) { throw 'Invalid live Compose configuration' }
docker volume create $env:C5_LIVE_VOLUME
if ($LASTEXITCODE) { throw 'Could not create volume' }
docker build -f topology/Dockerfile -t $c2 topology
if ($LASTEXITCODE) { throw 'C2 image build failed' }
docker build -f comparison/Dockerfile --build-arg "C2_IMAGE=$c2" -t $c3 comparison
if ($LASTEXITCODE) { throw 'C3 image build failed' }
docker @compose build exporter
if ($LASTEXITCODE) { throw 'Live exporter build failed' }
```

Use the corrected Phase 1A bootstrap to generate the C4 token inside the lab and restore the inherited umask. Add only the dedicated share argument.

```powershell
$guide = Get-Content -Raw -Encoding UTF8 monitoring/LIVE_PHASE_1A.md
$match = [regex]::Match($guide, '(?ms)^\$boot = @''\r?\n(.*?)\r?\n''@\r?$')
if (-not $match.Success -or -not $match.Groups[1].Value.Contains("'--monitor']")) {
    throw 'Expected Phase 1A bootstrap missing'
}
$boot = $match.Groups[1].Value.Replace("'--monitor']", "'--monitor', '--monitor-share', '/monitor']")
$runArgs = @('run','-d','--init','--name',$lab,'--label',"org.teras-hub.acceptance=$lab",
             '--privileged','--network','none','--pull=never',
             '-e','PYTHONDONTWRITEBYTECODE=1','-v',"${PWD}:/lab:ro",
             '-v',"${env:C5_LIVE_VOLUME}:/monitor",'-w','/lab','--entrypoint','python3',
             $c3,'-B','-c',$boot)
docker @runArgs
if ($LASTEXITCODE) { throw 'C4 lab startup failed' }
docker logs --follow $lab
```

Stop following logs with Ctrl+C once C4 announces its listener. Wait for a running revision, check C4 state, and start the management stack. Only the shared volume connects these deployments.

```powershell
function Wait-LiveSnapshot {
    $deadline = (Get-Date).AddSeconds(110)
    do {
        if ((docker inspect --format '{{.State.Running}}' $lab) -ne 'true') { throw 'C4 lab exited' }
        $raw = docker exec $lab cat /monitor/status.json 2>$null | ConvertFrom-Json
        if ($raw.status -eq 'failed') { throw "Collector failed: $($raw.reason)" }
        if ($raw.status -eq 'running' -and $raw.history.valid) { return $raw }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw 'No running snapshot'
}
$stateCheck = @'
import json
from pathlib import Path
from urllib.request import Request, urlopen
token = Path('/tmp/phase1a-token').read_text(encoding='ascii')
request = Request('http://127.0.0.1:8767/state', headers={'Authorization': 'Bearer ' + token})
with urlopen(request, timeout=30) as response:
    state = json.load(response)
print(json.dumps(dict(
    intent=state['intent_fingerprint'], observed=state['observed_fingerprint'], in_sync=state['in_sync'],
    operations=sorted(p.name for p in Path('/tmp/teras-c4/store/operations').glob('*.json')),
)))
'@
function Read-C4State {
    $stateCheck | docker exec -i $lab python3 -B - | ConvertFrom-Json
}
$first = Wait-LiveSnapshot
$before = Read-C4State
if (-not $before.in_sync) { throw 'C4 baseline is out of sync' }
docker @compose up -d --no-build --pull never
if ($LASTEXITCODE) { throw 'Monitoring stack startup failed' }
docker @compose exec -T exporter ls -ln /monitor/session.json /monitor/status.json
```

Open the live dashboard in a browser and sign in using the generated password from the private file. Transfer the password locally without including it in an evidence transcript or screenshot. Confirm the dashboard title, values for both IP families, verified A2 identity, correct 8081 denial, age, exporter and collector health, and history utilization. Record the actual rendered dashboard and include representative metrics. Use the authenticated datasource proxy for independent checks.

```powershell
$grafana = "http://127.0.0.1:$($env:C5_LIVE_GRAFANA_PORT)"
Start-Process "$grafana/d/teras-c5-live"
$pass = Get-Content -Raw -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE
$basic = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("$($env:C5_GRAFANA_ADMIN_USER):$pass"))
$headers = @{Authorization = "Basic $basic"}
function Read-LiveMetric([string]$expression) {
    $query = [uri]::EscapeDataString($expression)
    $answer = Invoke-RestMethod "$grafana/api/datasources/proxy/uid/teras-prometheus/api/v1/query?query=$query" -Headers $headers -TimeoutSec 8
    if ($answer.status -ne 'success') { throw "Query failed: $expression" }
    $answer.data.result
}
Invoke-RestMethod "$grafana/api/dashboards/uid/teras-c5-live" -Headers $headers | ForEach-Object { $_.dashboard.title }
Read-LiveMetric 'up{job="teras-live"}'
Read-LiveMetric 'teras_live_collector_up'
Read-LiveMetric 'teras_probe_link_up{job="teras-live"}'
Read-LiveMetric 'teras_probe_rtt_milliseconds{job="teras-live"}'
Read-LiveMetric 'teras_live_service_up{port="8080"}'
Read-LiveMetric 'teras_live_policy_denial{port="8081"}'
Read-LiveMetric 'teras_live_endpoint_identity{port="8080"}'
Read-LiveMetric 'teras_live_observation_age_seconds'
Read-LiveMetric 'teras_live_history_valid'
Read-LiveMetric 'teras_live_history_size'
Read-LiveMetric 'teras_live_history_capacity'
$first.observations | Select-Object probe, sequence, completed_unix_ns, outcome, identity, connected
```

Expect scrape and collector data available, successful ICMP and verified TCP 8080, and pre-handshake timeouts shown as expected denial. Compare Prometheus completion timestamps and values against a contemporaneous C4 snapshot. Repeated timestamps across scrapes are expected. The policy degradation, unexpected open port and identity mismatch tests use the synthetic offline checks above.

### Approved lifecycle and alert checks

Confirm the notification log and Grafana rule state before and after stopping only the owned A1 worker. Keep the lab running long enough for the collector alert to go pending, fire and reach the local webhook. The scrape should stay up, observations should become unavailable, and service/policy alert signals should remain clear.

```powershell
$current = Wait-LiveSnapshot
$labels = docker inspect --format '{{json .Config.Labels}}' $lab | ConvertFrom-Json
if ($labels.'org.teras-hub.acceptance' -ne $lab) { throw 'Wrong lab container' }
$worker = $current.worker_pid
$a1 = $current.namespace_pids.a1
if ($worker -le 1 -or (docker exec $lab readlink "/proc/$worker/ns/net") -ne (docker exec $lab readlink "/proc/$a1/ns/net")) {
    throw 'Worker namespace mismatch'
}
docker exec $lab kill -TERM $worker
if ($LASTEXITCODE) { throw 'Worker signal failed' }
$deadline = (Get-Date).AddSeconds(120)
do {
    Start-Sleep -Seconds 3
    $messages = docker @compose exec -T notifications sh -c 'test ! -f /tmp/alerts.jsonl || cat /tmp/alerts.jsonl'
} until (($messages | Select-String -SimpleMatch 'webhook_firing') -or (Get-Date) -ge $deadline)
if (-not ($messages | Select-String -SimpleMatch 'webhook_firing')) { throw 'No firing notification' }
Read-LiveMetric 'up{job="teras-live"}'
Read-LiveMetric 'teras_live_collector_up'
Read-LiveMetric '{__name__=~"teras:live_.*"}'
$failed = Read-C4State
if (-not $failed.in_sync -or $failed.intent -ne $before.intent -or $failed.observed -ne $before.observed -or
    (Compare-Object $before.operations $failed.operations)) { throw 'Monitoring failure changed managed state or operations' }
docker restart --timeout 30 $lab
if ($LASTEXITCODE) { throw 'C4 lab restart failed' }
$next = Wait-LiveSnapshot
if ($next.lab_generation -eq $current.lab_generation -or $next.worker_generation -eq $current.worker_generation) {
    throw 'Generation did not roll over'
}
$deadline = (Get-Date).AddSeconds(120)
do {
    Start-Sleep -Seconds 3
    $messages = docker @compose exec -T notifications cat /tmp/alerts.jsonl
} until (($messages | Select-String -SimpleMatch 'webhook_resolved') -or (Get-Date) -ge $deadline)
if (-not ($messages | Select-String -SimpleMatch 'webhook_resolved')) { throw 'No resolved notification' }
$messages
Read-LiveMetric 'teras_live_collector_up'
Read-LiveMetric 'teras_live_history_valid'
$after = Read-C4State
if (-not $after.in_sync -or $after.intent -ne $before.intent -or $after.observed -ne $before.observed) {
    throw 'Managed fingerprint changed'
}
$after
```

In Grafana, record the collector alert's active state before restart and its return to normal after fresh data resumes. The restart itself adds the ordinary baseline build operation. Worker termination leaves the earlier operation list unchanged.

### Clean shutdown and troubleshooting

```powershell
docker stop --timeout 30 $lab
if ($LASTEXITCODE) { throw 'Lab shutdown failed' }
docker inspect --format '{{.State.Running}} {{.State.Pid}} {{.State.ExitCode}}' $lab
docker logs $lab
docker rm $lab
docker @compose down --volumes
docker volume rm $env:C5_LIVE_VOLUME
docker image rm $env:C5_LIVE_IMAGE $c3 $c2
Remove-Item -LiteralPath $env:C5_GRAFANA_PASSWORD_FILE
Remove-Item -LiteralPath $secretDir.FullName
```

Expect `false 0 0` for the stopped lab. Preserve the logs, alert states, genuine screenshots and queried values before removing test resources. Use the same run ID when cleaning up a failed test.

- **Grafana unreachable:** check the chosen loopback port and the dashboard bridge. Exporter and Prometheus have no host ports.
- **Grafana login fails:** confirm the generated secret file is readable by the mount and use the credential for this Compose project. Grafana initializes its admin password when it creates its database.
- **Scrape down:** inspect the exporter and Prometheus logs and query `up{job="teras-live"}` through Grafana. A successful scrape with collector status 0 points to the snapshot path, collector, session, age or permissions.
- **History invalid:** inspect the C4 monitor status and its last sequence. Confirm the exporter mounts the same Docker volume read-only, receives the current session and status files at mode `0640`, and runs in the same VM time namespace.
- **Notifications absent:** verify Grafana alert state, the loopback contact point and the receiver logs. The policy groups notifications and delays delivery through its pending and grouping intervals.

Phase 2 still owns operator versus recovery authorization, C4 operation admission and durable correlation, and the final live change contract. Phase 1C has no recovery execution path.
