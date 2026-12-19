# Phase 1B controlled live history acceptance, run 01

**PASS. Recommend Phase 1B sign-off.** Two dedicated C4 labs started on their first attempt. The live collector retained and published a full 96-record history, evicted only the oldest records, and rejected a lagged cursor. Recovery projection, process failures, generation rollover, state preservation and shutdown passed. The first run of the projection assertion exposed a floating-point comparison error in the evidence driver. Its raw failure is preserved, and the corrected check passed without any application change.

## Preflight and commands

Branch `feature/c5-c6-integration`, HEAD and remote `main` at `fefa765332776575df027e4abccd550153c9d708`. The Phase 1A and Phase 1B changes were already in the working tree. All 59 historical evidence hashes matched the implementation preflight and remained unchanged. Docker Desktop Engine 28.0.1 ran on WSL2 kernel 5.15.167.4, with 16 CPUs and about 5.63 GiB RAM. No containers were running at preflight. The live images used the existing Dockerfiles and pinned FRR and OVS versions. [Git baseline](preflight-git.txt) · [Docker and remote preflight](preflight-docker-and-remote.txt) · [Image builds](build.txt)

The preflight source review confirmed the Phase 1A lifecycle corrections, preservation of the global sequence, strict validation of the per-probe sequence before projection, atomic publication of latest and history together, bounded collector and reader input, and unchanged recovery safeguards. The collector uses its existing anonymous pipe and private snapshot. The application added no network path. Recovery remains simulation-only.

The [PowerShell harness](commands.ps1) extracts the bootstrap from the Phase 1A guide and implements the Phase 1B procedure with an [evidence driver](check.py) for sampling and recording. It starts each lab with a private PID namespace, `--network none`, no published ports, no Docker socket, and a read-only checkout. Credentials are isolated inside each container. Raw outputs are saved in the corresponding evidence files.

```powershell
$out = 'evidence/c5/phase1b-live-run-01'
& ./$out/build.ps1
& ./$out/commands.ps1 -Action Start -Instance worker
& ./$out/commands.ps1 -Action Check -Instance worker
& ./$out/offline.ps1
foreach ($step in 'Complete','WorkerFailure','RestartWorker','Stop') {
    & ./$out/commands.ps1 -Action $step -Instance worker
}
foreach ($step in 'Start','ListenerFailure','Stop') {
    & ./$out/commands.ps1 -Action $step -Instance listener
}
docker image rm teras-c3:phase1b-live-run-01 teras-c2:phase1b-live-run-01
```

The offline run used the cached `teras-c6-verification:latest` image with network disabled, all capabilities dropped and the checkout read-only. It ran `python3 -B -m unittest discover -s monitoring/tests -p 'test_live_*.py' -v` and `python3 -B -m unittest discover -s recovery/tests -p 'test*.py' -v`. [Targeted offline commands](offline.ps1) · [Test results](offline-targeted.txt)

## Acceptance matrix

| Case | Status | Observed |
|---|---|---|
| A. Startup and genuine history | **PASS** | Both monitored labs started on the first attempt. The root-owned token was mode `0600`, and C4 inherited the restored `0022` umask. All eight listeners bound to the explicit A2/B2 addresses. The worker shared A1's namespace, which differed from the management namespace. C4 readback was in sync, and the reader accepted schema v2 and the current lab and worker IDs. [Startup](start-worker-command.txt) |
| B. Continuity and projection | **PASS on recheck** | The reader validated the expected six-probe order and consecutive global records at every sampled revision, and unchanged records across overlapping revisions. Latest observations matched the final row for each probe. Start of stream mapped IPv4 8080 global `2, 8, 14` to per-probe `1, 2, 3`. At a later full window global `86, 92, …, 176` mapped to `15, 16, …, 30`, all verified A2 successes with status 1 and an empty failure tail. [Raw history](normal-history.txt) · [Projection recheck](Complete-worker.txt) |
| C. Timing and freshness | **PASS** | Raw start and completion timestamps and exact monotonic duration were recorded for each probe. Full-capacity round start intervals were 6.017–6.035 s. Oldest latest age was 5.62 s in the completion snapshot, while the oldest retained record was 96.00 s old. The maximum sampled wall/monotonic disagreement was 7.212 ms. No clock-threshold invalidation occurred during healthy sampling. The 15 s recovery window limits evidence, the 20 s display expiry limits the current snapshot, and older records remain diagnostic. [Raw timing](normal-history.txt) · [Completion timing](Complete-worker.txt) |
| D. Slow reader | **PASS** | A 14 s pause advanced cursor 6 to 20. History returned 14 observations, including sequences 7–14 that the latest-only view would have missed. The synthetic `FAIL, FAIL, SUCCESS, FAIL, FAIL` case retained a tail of two. [Live slow-reader evidence](normal-history.txt) · [Synthetic regression](offline-targeted.txt) |
| E. Bounded retention and lag | **PASS** | A full valid snapshot contained 96 records, sequences 13–108, with `evicted_through_sequence=12`, 52,980 bytes and a 94.413 s retained span. A later valid snapshot held 81–176, evicted through 80, used 53,094 bytes and retained 94.412 s. Both were accepted within the 108,544-byte limit. Cursor 6 was rejected as lagged, while cursor 170 returned precisely 171–176. No unexpected gap or overwrite of retained observations was observed. [Retention output](normal-history.txt) · [Cursor results](Complete-worker.txt) |
| F. Invalid and incomplete evidence | **PASS** | 36 live-monitor/history and 47 recovery tests passed. The tests cover missing, duplicate and out-of-order observations, incorrect per-probe sequence, mixed generations, stale current evidence, invalid timestamps and clock steps, unknown outcomes, post-handshake timeouts, latest/history disagreement, and malformed, oversized or unavailable snapshots. No system clock changed. [Targeted tests](offline-targeted.txt) |
| G. Worker and listener failure | **PASS** | The worker cleared history and latest observations in the first 27.0 ms sample, and its PID was absent by that sample. The listener in a fresh lab was reaped by 59.7 ms, and invalidation was observed by 66.6 ms. Both terminal files had empty history and latest views with no expiry, and the reader rejected them. Both tests collected exit codes, reaped the remaining owned processes, preserved C4 and Zebra, and observed no automatic worker restart or added operation. [Worker failure](WorkerFailure-worker.txt) · [Listener failure](ListenerFailure-listener.txt) |
| H. Generation rollover | **PASS** | A normal restart assigned new lab and worker IDs, removed the old status path and published a fresh stream beginning at sequence 1. The reader rejected both the archived old snapshot under new IDs and the new snapshot under old IDs. [Restart and cross-generation rejection](RestartWorker-worker.txt) |
| I. Managed network state | **PASS** | Initial and final readback fingerprints matched, including after restart. Endpoint interfaces and routes were unchanged, with only `lo`, `eth0`, and directly connected tenant routes in the inspected endpoint namespaces. The normal run retained one baseline operation. Neither failure added an operation. [Before and after](Complete-worker.txt) |
| J. Shutdown and cleanup | **PASS** | Normal shutdown published `stopped` with no failure reason and empty history, reaped all nine owned processes, and reduced the C4 task list to its main task before removing the snapshot. Both containers exited 0 and were removed. Only run-specific image tags were removed. Unrelated image, network and volume inventories matched preflight. [Shutdown observer](teras-phase1b-live-run-01-worker-shutdown-observer.jsonl) · [Docker cleanup](cleanup-docker.txt) · [Final verification](final-verification.txt) |

### Full-capacity duration sample

| Probe | Minimum | Maximum |
|---|---:|---:|
| IPv4 ICMP | 3.442 ms | 10.868 ms |
| IPv4 TCP 8080 | 1.059 ms | 4.802 ms |
| IPv4 TCP 8081 | 2,000.282 ms | 2,003.327 ms |
| IPv6 ICMP | 2.275 ms | 11.144 ms |
| IPv6 TCP 8080 | 1.498 ms | 7.264 ms |
| IPv6 TCP 8081 | 2,002.212 ms | 2,004.554 ms |

These are direct monotonic start-to-completion durations, not intervals between probes. In the first full-capacity sample 80 retained observations were older than 15 s and 77 older than 20 s. The current view remained fresh. The timing and freshness tests therefore demonstrated that a longer diagnostic retention span can coexist with shorter eligibility and display windows.

### Managed fingerprints

| Readback | Before and after |
|---|---|
| Intent SHA-256 | `ab9c0a022b4dc2a80cc1d29ce3da66a1ef09beb1a7c7c888c48b728c324e84a3` |
| Observed SHA-256 | `5cbb108a538fd393fde86d94ef321b6c391a1443be34c7bb74e76b34c3242420` |

### Preserved failure and limitations

The first `Check` captured the full ring and then failed an exact float comparison in the evidence driver. The original assertion was `item.at == entry["completed_unix_ns"] / NS`, where `NS` was an integer. The application divides by the float `1e9`. At the live Unix timestamp, the results could differ by one float unit, measured at 238.419 ns. The evidence driver now allows that conversion precision, and `Complete` checked the same live generation, the current full ring, both cursor cases, and the original baseline. No application source was changed. [Initial failure and full live snapshot](normal-history.txt) · [Measured comparison](projection-oracle-diagnosis.txt) · [Completed recheck](Complete-worker.txt)

No live network faults, clock changes, recovery applies or Phase 1C deployment were performed. Long-term durability is outside scope. No commits, pushes, merges or rebases were performed. Live automatic recovery remains disabled.
