# Phase 1B live probe history

C4's opt-in `serve --build --monitor` still runs one worker in A1. The worker sends each completed IPv4/IPv6 ICMP, TCP 8080 and TCP 8081 probe over its existing anonymous pipe. The management-side collector retains every accepted result, including successes, failures, timeouts, unknowns and invalid responses. C4 remains the network writer. The collector and reader have no network endpoints or recovery apply calls.

## Observation schema

Each pipe frame is one ASCII JSON object and newline, at most **1,024 bytes** including the newline.

| Fields | Contract |
|---|---|
| `probe`, `source`, `tenant`, `destination`, `family`, `address`, `port` | Fixed Phase 1A identity and numeric destination. ICMP has a null port. |
| `lab_generation`, `worker_generation` | Lowercase 32-character hexadecimal IDs belonging to the current lab and worker. |
| `sequence` | One-based global worker sequence. Probe order is IPv4 ICMP, IPv4 8080, IPv4 8081, then the same three IPv6 probes. |
| `probe_sequence` | One-based sequence within each recurring probe. It is verified as `(sequence - 1) // 6 + 1` alongside the probe's position in the round. IPv4 8080 has global sequences 2, 8, 14 and per-probe sequences 1, 2, 3. Neither number is reset at retention boundaries. |
| `started_unix_ns`, `completed_unix_ns` | Unix wall clock in integer nanoseconds sampled immediately before and after the individual probe. |
| `started_monotonic_ns`, `completed_monotonic_ns`, `duration_ns` | Local monotonic timestamps and their difference in integer nanoseconds. Duration includes execution and response processing for that probe. It excludes other probes, the round pause and collector time. |
| `outcome`, `rtt_ms`, `identity`, `connected` | Outcomes are `success`, `failed`, `timeout`, `unknown`, `invalid`, `unexpected_identity` or `infrastructure_failure`. Route/network errors such as `ENETUNREACH` are infrastructure failures. ICMP records RTT when successful and has a null handshake state. TCP records whether a handshake completed. The verified A2 identity, recognized wrong B2 identity, or null follows the Phase 1A contract. |

The worker, collector and reader use the same Linux monotonic time namespace and wall clock. The reader should run on the same lab system. Records require ordered start and completion timestamps, exact monotonic duration, and completion before the reader's clock sample. The clocks' elapsed readings must agree within **250 ms** across a probe, adjacent records, and the read. Larger discontinuities, backwards wall timestamps and future timestamps invalidate the stream or read. A successful ICMP RTT is a network measurement, while duration measures the entire probe operation. Converted recovery timestamps use Unix seconds.

## Retention, publication and reading

The collector keeps **96 observations** in one global ring, equivalent to 16 full six-probe rounds when the ring is full. The two-second round pause means the ring covers more than 30 seconds even if probes complete immediately. The Phase 1A live cadence was about six seconds per round, so 96 entries cover about 96 seconds at that cadence. This leaves headroom around the existing 15-second recovery freshness window and 20-second display expiry. The record and file bounds cap memory and I/O regardless of run length.

The same private `status.json` is atomically replaced via a mode-0600 temporary file in its existing private directory. A reader sees one complete revision. The existing Phase 1A top-level fields remain, including `status`, `reason`, generation and process identities, return codes, `last_sequence`, `expires_monotonic_ns` and the six-entry `observations` view. New fields are:

| Field | Contract |
|---|---|
| `schema_version` | Integer `2`. |
| `history.valid` | True only while running with all six probe identities represented. |
| `history.capacity` | Integer `96`. |
| `history.first_sequence` | First retained global sequence, or null when there is no published history. The inclusive end is top-level `last_sequence`. |
| `history.evicted_through_sequence` | Number of observations evicted from the beginning of this generation. Zero before the first eviction. The first retained sequence is this number plus one. |
| `history.entries` | Globally ordered original observation objects. Starting can contain a partial first round. Failed and stopped snapshots have empty history and latest views and no expiry. |

`monitoring.live_history.read_history(path, lab_generation=..., worker_generation=..., after_sequence=...)` validates the private file, schema, exact retained range, every record and the final entry for every probe against the latest view. The size limit is **108,544 bytes** including the publication envelope. Missing, oversized, inaccessible, malformed, inconsistent, expired or wrong-generation snapshots raise `HistoryError`. The caller must pin the IDs of the current verified lab and worker and use their current management-side path. Re-read that file for every eligibility decision so a terminal revision supersedes any previously read data. A successful read returns the whole retained suffix. To consume only new entries, pass the last fully processed global sequence for that generation and select later rows from the returned suffix. A cursor below `evicted_through_sequence` raises a reader-lag error. A reader that missed the retention window must clear any accumulated streak before establishing a new cursor.

Normal ring eviction only removes the oldest record and advances the boundary. A discontinuity on the pipe, duplicate, reordering, malformed frame or pipe backpressure causes the collector to publish invalid history and tear down its owned processes. A worker or listener exit also clears the history. If terminal publication fails, the collector attempts removal and the last published revision still has its original fixed expiry. Shutdown removes the lab directory. A new collector requires sequence 1 and cannot resume a partial stream. There is no durability across shutdown or restart.

### Recovery evidence handoff

`tcp_history(snapshot, settings)` projects only validated A1→A2 IPv4 TCP 8080 rows to the existing `TcpObservation(sequence, at, status)` tuple. It passes through the actual per-probe sequence and completion time. Verified A2 success maps to 1. A failed or timed-out connection without a handshake maps to 0. Unknown, infrastructure failure, invalid response, identity mismatch and a timeout after handshake map to −1. The projection refuses stale latest TCP data and rejects a truncated suffix if the oldest retained observation is still within either clock's recovery freshness window.

`failure_tail()` retains its existing checks for consecutive numbers, increasing completion times, exact agreement with the latest TCP observation, age under 15 seconds and spacing of at least two seconds. `FailureStreak` still counts distinct observations under its existing polling rules. Readers must start a new streak for new lab or worker IDs. A complete `FAIL, FAIL, SUCCESS, FAIL, FAIL` history leaves a two-failure tail even if a slow reader never caught the successful latest snapshot. This history reader and projection provide evidence only. Recovery, policy readback, live change authorization and Prometheus/Grafana publication are outside this phase.

## Offline tests

```sh
python3 -B -m unittest discover -s monitoring/tests -p 'test_live_*.py' -v
python3 -B -m unittest discover -s recovery/tests -v
```

The tests inject synthetic observations, clock jumps, malformed files and pipe failures offline. Lifecycle tests use disposable real subprocesses. They leave the C4 lab and network configuration untouched.

## Proposed targeted live acceptance

Run only after approval. Use a Windows PowerShell session with Docker Desktop in Linux container mode. The commands use a new disposable privileged lab, private PID and network namespaces, no published ports, no Docker socket, and a read-only checkout. Image builds may pull Ubuntu packages. Allow 30–90 seconds for each lab startup and up to five minutes for the retention check. The only deliberate failures are SIGTERM to verified owned monitoring processes.

### Build and start

```powershell
$run = [guid]::NewGuid().ToString('N').Substring(0, 10)
$lab = "teras-phase1b-$run"
$c2 = "teras-c2:phase1b-$run"
$image = "teras-c3:phase1b-$run"
docker build -f topology/Dockerfile -t $c2 topology
if ($LASTEXITCODE -ne 0) { throw 'C2 image build failed' }
docker build -f comparison/Dockerfile --build-arg "C2_IMAGE=$c2" -t $image comparison
if ($LASTEXITCODE -ne 0) { throw 'C3 image build failed' }
$guide = Get-Content -Raw -Encoding UTF8 monitoring/LIVE_PHASE_1A.md
$match = [regex]::Match($guide, '(?ms)^\$boot = @''\r?\n(.*?)\r?\n''@\r?$')
if (-not $match.Success) { throw 'C4 bootstrap missing from guide' }
$boot = $match.Groups[1].Value
docker run -d --init --name $lab --label "org.teras-hub.acceptance=$lab" --privileged --network none --pull=never `
  -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 $image -B -c $boot
if ($LASTEXITCODE -ne 0) { throw 'Dedicated lab did not launch' }
```

```powershell
function Wait-HistoryLocation([string]$previousPath = '') {
    $deadline = (Get-Date).AddSeconds(100)
    do {
        if ((docker inspect --format '{{.State.Running}}' $lab) -ne 'true') {
            docker logs $lab
            throw 'Dedicated lab exited'
        }
        $match = docker logs $lab 2>&1 | Select-String '^C5 monitoring status: (.+)$' | Select-Object -Last 1
        if ($match) {
            $path = $match.Matches[0].Groups[1].Value
            if ($path -ne $previousPath) {
                $raw = docker exec $lab cat $path 2>$null | ConvertFrom-Json
                if ($raw.status -eq 'running') {
                    return [pscustomobject]@{ path = $path; lab = $raw.lab_generation; worker = $raw.worker_generation }
                }
                if ($raw.status -eq 'failed') { throw "Monitoring startup failed: $($raw.reason)" }
            }
        }
        Start-Sleep -Milliseconds 300
    } while ((Get-Date) -lt $deadline)
    throw 'No running history snapshot'
}
$current = Wait-HistoryLocation
```

### Observe live history and force reader lag without a network fault

```powershell
$readHistory = @'
import json, sys
from monitoring.live_history import HistoryError, read_history
path, lab, worker, cursor = sys.argv[1:]
try:
    history = read_history(path, lab_generation=lab, worker_generation=worker,
                           after_sequence=int(cursor) if cursor != '-' else None)
except HistoryError as error:
    print(error)
    raise SystemExit(1)
print(json.dumps({
    'first': history.first_sequence, 'last': history.last_sequence,
    'evicted': history.evicted_through_sequence, 'count': len(history.entries),
    'latest': [dict(row) for row in history.observations],
    'new': [dict(row) for row in history.entries if cursor == '-' or row['sequence'] > int(cursor)],
}))
'@
function Read-History($location, [string]$cursor = '-') {
    $readHistory | docker exec -i $lab python3 -B - $location.path $location.lab $location.worker $cursor
}
$stateCheck = @'
import json
from pathlib import Path
from urllib.request import Request, urlopen
token = Path('/tmp/phase1a-token').read_text(encoding='ascii')
request = Request('http://127.0.0.1:8767/state', headers={'Authorization': 'Bearer ' + token})
with urlopen(request, timeout=30) as response:
    state = json.load(response)
print(json.dumps({key: state[key] for key in ('intent_fingerprint', 'observed_fingerprint', 'in_sync')}))
'@
function Read-State {
    $stateCheck | docker exec -i $lab python3 -B - | ConvertFrom-Json
}
$before = Read-State
$first = Read-History $current | ConvertFrom-Json
Start-Sleep -Seconds 14
$slower = Read-History $current "$($first.last)" | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $slower.new.Count -lt 12) { throw 'Expected at least two rounds of probe results' }
$slower | ConvertTo-Json -Depth 8
$deadline = (Get-Date).AddSeconds(270)
do {
    $tail = Read-History $current | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $tail.count -gt 96) { throw 'Invalid retained history' }
    if ($tail.evicted -gt $first.last) { break }
    Start-Sleep -Seconds 5
} while ((Get-Date) -lt $deadline)
if ($tail.evicted -le $first.last) { throw 'Retention window did not advance in time' }
$lag = Read-History $current "$($first.last)"
if ($LASTEXITCODE -eq 0 -or $lag -ne 'reader lagged behind retained history') { throw 'Missing reader lag rejection' }
$tail | Select-Object first,last,evicted,count
$after = Read-State
if (-not $before.in_sync -or -not $after.in_sync -or
    $before.intent_fingerprint -ne $after.intent_fingerprint -or
    $before.observed_fingerprint -ne $after.observed_fingerprint) { throw 'Managed fingerprints changed' }
```

Check that the slow read includes records between polls, that per-probe sequences are consecutive, and that the `duration_ns` values are direct per-probe measurements. Expect verified `a2` on TCP 8080 and pre-handshake timeouts on TCP 8081 for both families. A successful `Read-History` already validates both the retained sequence range and agreement with the latest view.

### Verify invalidation, rollover and cleanup

```powershell
function Stop-OwnedProbe($location, [string]$kind) {
    $labels = docker inspect --format '{{json .Config.Labels}}' $lab | ConvertFrom-Json
    if ($labels.'org.teras-hub.acceptance' -ne $lab) { throw 'Container label mismatch' }
    $raw = docker exec $lab cat $location.path | ConvertFrom-Json
    if ($raw.status -ne 'running' -or $raw.lab_generation -ne $location.lab -or
        $raw.worker_generation -ne $location.worker) { throw 'Probe stream changed' }
    if ($kind -eq 'worker') { $procId = $raw.worker_pid; $endpointPid = $raw.namespace_pids.a1 }
    else { $procId = $raw.listener_pids[0]; $endpointPid = $raw.namespace_pids.a2 }
    if ($procId -le 1) { throw 'Invalid process ID' }
    $actualNamespace = docker exec $lab readlink "/proc/$procId/ns/net"
    if ($LASTEXITCODE -ne 0 -or $actualNamespace -ne (docker exec $lab readlink "/proc/$endpointPid/ns/net")) {
        throw 'Probe process is outside the expected namespace'
    }
    docker exec $lab kill -TERM $procId
    if ($LASTEXITCODE -ne 0) { throw 'Could not signal owned process' }
    Start-Sleep -Seconds 1
    $terminal = docker exec $lab cat $location.path | ConvertFrom-Json
    if ($terminal.status -ne 'failed' -or $terminal.history.valid -or $terminal.history.entries.Count -ne 0 -or
        $terminal.observations.Count -ne 0) { throw 'Failure left fresh history' }
    $terminal | ConvertTo-Json -Depth 8
    $rejected = Read-History $location
    if ($LASTEXITCODE -eq 0 -or $rejected -ne 'monitor history unavailable') { throw 'Reader accepted invalid history' }
    docker exec $lab test '!' -e "/proc/$procId"
    if ($LASTEXITCODE -ne 0) { throw 'Owned process was not reaped' }
}
function Restart-MonitoredLab($old) {
    docker restart --timeout 30 $lab | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'Dedicated lab restart failed' }
    $new = Wait-HistoryLocation $old.path
    if ($new.lab -eq $old.lab -or $new.worker -eq $old.worker) { throw 'Generation did not roll over' }
    docker exec $lab test '!' -e $old.path
    if ($LASTEXITCODE -ne 0) { throw 'Old snapshot still exists' }
    return $new
}
Stop-OwnedProbe $current worker
$current = Restart-MonitoredLab $current
Stop-OwnedProbe $current listener
$current = Restart-MonitoredLab $current
$final = Read-State
if (-not $final.in_sync -or $final.intent_fingerprint -ne $before.intent_fingerprint -or
    $final.observed_fingerprint -ne $before.observed_fingerprint) { throw 'Managed fingerprints changed' }
$watch = @'
import json, sys, time
from pathlib import Path
path = Path(sys.argv[1])
deadline = time.monotonic() + 15
previous = None
with Path('/tmp/phase1b-shutdown.jsonl').open('w', buffering=1) as output:
    while time.monotonic() < deadline:
        try:
            report = json.loads(path.read_text(encoding='ascii'))
        except FileNotFoundError:
            report = {}
        owned = [pid for pid in [report.get('worker_pid'), *report.get('listener_pids', [])]
                 if pid is not None and Path(f'/proc/{pid}').exists()]
        state = (report.get('status'), report.get('reason'), report.get('worker_returncode'),
                 report.get('listener_returncodes'), owned)
        if state != previous:
            output.write(json.dumps(state) + '\n')
            previous = state
        time.sleep(.002)
'@
docker exec -d $lab python3 -B -c $watch $current.path
Start-Sleep -Milliseconds 500
docker exec $lab test -s /tmp/phase1b-shutdown.jsonl
if ($LASTEXITCODE -ne 0) { throw 'Shutdown observer did not start' }
docker stop --timeout 30 $lab
docker inspect --format '{{.State.Running}} {{.State.Pid}} {{.State.ExitCode}}' $lab
docker logs $lab
$shutdownLog = Join-Path ([System.IO.Path]::GetTempPath()) "teras-phase1b-$run-shutdown.jsonl"
docker cp "${lab}:/tmp/phase1b-shutdown.jsonl" $shutdownLog
Get-Content $shutdownLog
docker rm $lab
docker image rm $image $c2
```

Expect `stopped` on normal monitor shutdown and Docker state `false 0 0` after the lab exits. Use the same uniquely named container for cleanup if a test fails. Keep the commands, generations, representative data, timing and exit statuses together in a new evidence directory during the approved live run. No privileged live acceptance was performed during implementation.
