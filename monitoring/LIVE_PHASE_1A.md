# Phase 1A live namespace monitoring

Run `python3 -m automation.c4 serve --build --monitor` inside a dedicated C4 lab container. The opt-in starts after the built-in baseline has been applied and verified. C4 still owns the lab and all network configuration. A2 and B2 each serve their own identity on their explicit tenant IPv4 and IPv6 addresses on TCP 8080 and 8081. The process checks the readiness acknowledgement from every bound listener before launching the worker. A bind conflict fails startup and stops the listeners already started by this invocation. Rebuild, demo and ordinary `serve` keep their existing lifecycle.

The C3/C4 temporary traffic fixture needs TCP 8080 and 8081 free in A2 and B2. It checks those ports before launching any fixture process and rejects a simultaneous run with the persistent listeners. Run that fixture in a separate lab without `--monitor`. Independent read-only probes can use the persistent endpoints while monitoring is active.

The worker runs in A1 through the current Mininet node’s `popen()`. It probes only the approved A2 address pair. IPv4 and IPv6 echo should succeed. C3 compiles the baseline IPv6 ICMP rules into unicast echo as well as constrained neighbor discovery. TCP 8080 should return `a2` in both families, using the separate IPv4 rules 10/11 and IPv6 rules 20/21. TCP 8081 should time out through the baseline policy. Check a working A2-local listener before attributing that symptom to policy.

## Observation and lifecycle contract

The current collector extends this Phase 1A snapshot with the [Phase 1B history schema](LIVE_PHASE_1B.md). The original observation fields and latest-observation view remain available.

The worker emits one ASCII JSON object per newline, at most 1,024 bytes including the newline. It repeats this fixed order: IPv4 ICMP, IPv4 TCP 8080, IPv4 TCP 8081, then the same three IPv6 probes. There is a two-second pause after each round. The TCP budget is two seconds total across connection, send and response. ICMP runs one numeric echo with an external two-second process budget. The HTTP response is bounded to 1,024 bytes.

| Fields | Meaning |
|---|---|
| `probe`, `source`, `tenant`, `destination`, `family`, `address`, `port` | Probe ID such as `a1-a2-v4-tcp-8080`, source `a1` in `startup`, expected endpoint `a2`, family 4 or 6, numeric destination and TCP port. ICMP uses `null` for port. |
| `outcome` | `success` for echo with parsed RTT or HTTP 200 with exact A2 identity. `failed` for no echo reply or a connection failure such as refusal. `timeout` for a deadline exceeded. `unknown` for local probe errors. `invalid` for an unusable reply. `unexpected_identity` for an HTTP 200 with a different body. |
| `rtt_ms`, `identity` | RTT for successful ICMP, otherwise `null`. Successful HTTP records `a2`. A recognized wrong endpoint records `b2` with `unexpected_identity`. Arbitrary response bodies are excluded. |
| `connected` | Whether the TCP handshake completed. A response timeout after a completed handshake is distinct from a connection timeout. ICMP uses `null`. |
| `completed_unix_ns`, `completed_monotonic_ns` | Local Unix epoch and Linux monotonic time in integer nanoseconds, recorded after each attempt completes. Use the monotonic clock on the same host for freshness. |
| `sequence`, `lab_generation`, `worker_generation` | Sequence starts at 1 and increments across all six probe IDs and all outcomes for a worker. Both generation IDs are UUIDs in lowercase hexadecimal without hyphens. A new lab and a new worker receive new identities. |

The worker’s inherited stdout pipe is the only observation transport. A nonblocking write either emits the complete frame atomically or ends the stream. When backpressure prevents a write the worker exits, and the collector invalidates the observations. The collector validates every frame in sequence, including generation, probe order, types and completion time. It bounds each read to 4 KiB, retains at most one incomplete frame, and publishes only the latest observation per probe. The snapshot is deliberately a six-entry view, with `last_sequence` identifying how far the collector processed the stream.

C4 prints the path to the collector’s `status.json` in its private temporary directory. The collector atomically replaces this file. A consumer should require `status == "running"`, the current lab and worker generations, and `time.monotonic_ns() < expires_monotonic_ns` on the same Linux host. The snapshot expires when its oldest retained sample reaches 20 seconds.

A process exit, pipe closure, malformed frame or expiry clears the observations and publishes `failed` immediately. The collector then reaps the exited process and stops and reaps the remaining monitoring processes it owns. The terminal snapshot records `worker_returncode` and `listener_returncodes` as cleanup completes. C4 continues running after a monitoring failure. Normal shutdown publishes `stopped` and waits for the same collector to finish cleanup before removing the lab’s temporary directory. Any subsequent worker uses a new generation.

## Manual live acceptance — prepared, awaiting approval

Use Docker Desktop with Linux containers and permission to start a privileged disposable container. Mininet, veth, VXLAN, OVS and FRR require those privileges. The commands below use a unique name and image tags, the container’s own PID and network namespaces, no published ports and a read-only repository mount. They leave existing containers alone and produce no repository evidence files. Image builds can pull Ubuntu packages if the dedicated images are unavailable. Allow 30–90 seconds for a lab startup on a warm image and about five minutes for the checks and restart, plus image build time. The only deliberate failure is terminating this run’s probe worker.

### Start the lab

From the repository root in PowerShell, select an existing compatible C4 lab image or build uniquely tagged images. The build uses the repository’s existing Dockerfiles.

```powershell
$run = [guid]::NewGuid().ToString('N').Substring(0, 10)
$lab = "teras-phase1a-$run"
$c2 = "teras-c2:phase1a-$run"
$image = "teras-c3:phase1a-$run"
docker build -f topology/Dockerfile -t $c2 .
docker build -f comparison/Dockerfile --build-arg "C2_IMAGE=$c2" -t $image .
```

The bootstrap creates a disposable HTTP token inside the container. It prints neither the token nor authorization headers.

```powershell
$boot = @'
import os, secrets, stat, sys, tempfile
from pathlib import Path
token = secrets.token_urlsafe(32)
token_path = Path('/tmp/phase1a-token')
inherited_umask = os.umask(0o077)
try:
    with tempfile.NamedTemporaryFile(dir=token_path.parent, prefix='.phase1a-token-', mode='w',
                                     encoding='ascii', delete=False) as stream:
        stream.write(token)
    Path(stream.name).replace(token_path)
finally:
    os.umask(inherited_umask)
info = token_path.stat()
restored_umask = next(line.split()[1] for line in Path('/proc/self/status').read_text().splitlines()
                      if line.startswith('Umask:'))
print(f'Phase 1A bootstrap inherited_umask={inherited_umask:04o} restored_umask={restored_umask} '
      f'token_uid={info.st_uid} token_gid={info.st_gid} token_mode={stat.S_IMODE(info.st_mode):04o}', flush=True)
assert info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o600
assert int(restored_umask, 8) == inherited_umask
os.environ['TERAS_HUB_MANAGEMENT_TOKEN'] = token
os.execv(sys.executable, [sys.executable, '-B', '-m', 'automation.c4', 'serve', '--build', '--monitor'])
'@
docker run -d --init --name $lab --label "org.teras-hub.acceptance=$lab" --privileged --network none --pull=never `
  -e PYTHONDONTWRITEBYTECODE=1 -v "${PWD}:/lab:ro" -w /lab --entrypoint python3 $image -B -c $boot
docker logs --follow $lab
```

Wait for `C5 monitoring status:` and `C4 listening`. Stop following logs with Ctrl+C. The container remains running.

```powershell
function Read-MonitorPath {
    $line = docker logs $lab 2>&1 | Select-String '^C5 monitoring status: (.+)$' | Select-Object -Last 1
    if (-not $line) { throw 'Monitoring startup line missing' }
    $line.Matches[0].Groups[1].Value
}
function Read-Monitor {
    docker exec $lab cat (Read-MonitorPath) | ConvertFrom-Json
}
$stateCode = @'
import json
from pathlib import Path
from urllib.request import Request, urlopen
token = Path('/tmp/phase1a-token').read_text(encoding='ascii')
req = Request('http://127.0.0.1:8767/state', headers={'Authorization': 'Bearer ' + token})
with urlopen(req, timeout=30) as response:
    state = json.load(response)
print(json.dumps({key: state[key] for key in ('intent_fingerprint', 'observed_fingerprint', 'in_sync')}))
'@
function Read-C4State {
    $stateCode | docker exec -i $lab python3 -B - | ConvertFrom-Json
}
$first = Read-Monitor
$before = Read-C4State
$first | ConvertTo-Json -Depth 6
$before
```

Expect `running` after the first round and `in_sync: true`. If still `starting`, read again after one round. Check the six rows for A1, startup, the expected destinations, current generation IDs, increasing sequences and current completion times.

### Verify the tenant paths and unchanged managed configuration

```powershell
$a1 = $first.namespace_pids.a1
$a2 = $first.namespace_pids.a2
$b1 = $first.namespace_pids.b1
docker exec $lab mnexec -a $a1 curl --noproxy '*' -fsS --max-time 2 http://10.3.1.20:8080/
docker exec $lab mnexec -a $a1 curl --noproxy '*' -fsS --max-time 2 http://10.3.1.20:8081/
$deny4 = $LASTEXITCODE
docker exec $lab mnexec -a $a2 curl --noproxy '*' -fsS --max-time 2 http://10.3.1.20:8081/
docker exec $lab mnexec -a $b1 curl --noproxy '*' -fsS --max-time 2 http://10.3.1.20:8080/
docker exec $lab mnexec -a $a1 ping -4 -n -c 1 -W 1 10.3.1.20
docker exec $lab mnexec -a $a1 ping -6 -n -c 1 -W 1 fd00:4903:1::20
docker exec $lab mnexec -a $a1 curl --noproxy '*' -gfsS --max-time 2 'http://[fd00:4903:1::20]:8080/'
docker exec $lab mnexec -a $a1 curl --noproxy '*' -gfsS --max-time 2 'http://[fd00:4903:1::20]:8081/'
$deny6 = $LASTEXITCODE
docker exec $lab mnexec -a $a2 curl --noproxy '*' -gfsS --max-time 2 'http://[fd00:4903:1::20]:8081/'
docker exec $lab mnexec -a $b1 curl --noproxy '*' -gfsS --max-time 2 'http://[fd00:4903:1::20]:8080/'
if ($deny4 -ne 28 -or $deny6 -ne 28) { throw 'Expected both A1 8081 probes to time out' }
$after = Read-C4State
if (-not $before.in_sync -or -not $after.in_sync -or
    $before.intent_fingerprint -ne $after.intent_fingerprint -or
    $before.observed_fingerprint -ne $after.observed_fingerprint) {
    throw 'Managed configuration changed during normal monitoring'
}
(Read-Monitor) | ConvertTo-Json -Depth 6
```

Expect A1 TCP 8080 and A2-local TCP 8081 to return `a2` for both families. B1 reaches the same numeric addresses and gets `b2` on 8080. Both pings should report an RTT. Confirm a later collector snapshot advances the sequence, shows A2 identity on 8080, and shows `timeout` with `connected: false` for A1 TCP 8081 in both families. The paired positive controls help interpret denial. A timeout by itself is only a traffic observation.

### Verify worker failure, lab restart and cleanup

```powershell
$current = Read-Monitor
$oldStatusPath = Read-MonitorPath
docker exec $lab kill -TERM $current.worker_pid
Start-Sleep -Seconds 1
$failed = Read-Monitor
if ($failed.status -ne 'failed' -or $failed.observations.Count -ne 0) {
    throw 'Failed worker left observations available'
}
docker restart --time 30 $lab
docker logs --follow $lab
```

Stop following logs after the new startup line. Repeat `Read-Monitor` until the new view is `running`. Check that its lab and worker generations differ from the first run, and every retained observation bears the new IDs. The old status path should be absent after the graceful restart.

```powershell
$restarted = Read-Monitor
if ($restarted.status -ne 'running' -or $restarted.lab_generation -eq $first.lab_generation -or
    $restarted.worker_generation -eq $first.worker_generation) { throw 'Generation rollover failed' }
if ($restarted.observations | Where-Object {
    $_.lab_generation -ne $restarted.lab_generation -or $_.worker_generation -ne $restarted.worker_generation
}) { throw 'Old observations survived the restart' }
docker exec $lab test '!' -e $oldStatusPath
if ($LASTEXITCODE -ne 0) { throw 'Old status path still exists' }
docker top $lab
docker stop --time 30 $lab
docker inspect --format '{{.State.Running}} {{.State.Pid}}' $lab
docker rm $lab
```

Before stopping, `docker top` shows the current lab’s processes. After stopping, expect `false 0` and graceful service shutdown in the container logs. If a check fails, run the same `docker stop` and `docker rm` for this uniquely named container. No host-wide Mininet cleanup is needed. The optional test images can be removed by their unique tags once the review is complete.

Phase 1B can use the sequence, generation and completion fields to retain and expose a gap-detectable history. Live automatic recovery remains disabled.
