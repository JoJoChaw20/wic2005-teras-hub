# Phase 1A corrective live acceptance, run 02

**PASS. Recommend Phase 1A sign-off.** The corrected documentation started C4 and Zebra on the first attempt. A signalled worker and a signalled listener were both reaped while C4 remained active. The targeted traffic, generation rollover, shutdown and fixture compatibility checks passed. Live automatic recovery stayed disabled.

## Baseline and changes

- Branch `feature/c5-c6-integration`. HEAD and remote `main` were `fefa765332776575df027e4abccd550153c9d708`. The Phase 1A implementation and run-01 were already in the working tree. Historical evidence file hashes matched before and after. [Git baseline](preflight-git.txt) · [Docker and remote preflight](preflight-docker-and-remote.txt) · [Evidence integrity](evidence-integrity.txt)
- Run-01 left umask `077` active across the C4 exec. Zebra then could not traverse a root-owned parent created under that mask. The corrected bootstrap creates the token as a private file, replaces the token path atomically, verifies its owner and mode, and restores the inherited umask in a `finally` block. [Documented bootstrap used for live testing](documented-bootstrap.txt)
- Run-01 handled the worker’s pipe EOF by ending collection without a subsequent wait. This left the exited child attached to C4. The revised collector publishes a non-fresh terminal snapshot first and owns bounded cleanup of its worker and eight listeners. It gives an EOF worker a short opportunity to exit normally and collects the actual exit code. It sends TERM and, if needed, KILL only to owned processes. Healthy shutdown signals and joins the collector. Partial startup without a collector cleans up through the same owned-process routine. Each failure leaves C4 running.
- The temporary C3/C4 service fixture now checks both endpoints for occupied TCP 8080/8081 before launching anything. It also requires each fixture process’s own bind acknowledgement before accepting local identity checks. The supported compatibility mode is a separate lab without monitoring. Existing persistent listeners are left in place when the fixture rejects a simultaneous run.

## Commands

Run from the repository root. The [build script](build.ps1) uses the existing topology and comparison Dockerfiles. The [live harness](commands.ps1) reads the bootstrap from the current guide and passes it verbatim to the monitored containers. The default compatibility instance omits the `--monitor` argument. The [acceptance driver](check.py) contains the exact commands for readback, namespace probes, process inspection and failure timing.

```powershell
$out = 'evidence/c5/phase1a-live-run-02'
& ./$out/build.ps1
& ./$out/offline.ps1
& ./$out/commands.ps1 -Action Start -Instance worker
foreach ($step in 'Check','FixtureRejection','WorkerFailure','RestartWorker','Stop') {
    & ./$out/commands.ps1 -Action $step -Instance worker
}
foreach ($step in 'Start','ListenerFailure','Stop') {
    & ./$out/commands.ps1 -Action $step -Instance listener
}
& ./$out/commands.ps1 -Action Compatibility
docker image rm teras-c3:phase1a-live-run-02 teras-c2:phase1a-live-run-02
```

All live containers had private PID namespaces, `--network none`, a read-only checkout, isolated credentials and no published ports or Docker socket. Docker Desktop 28.0.1 reported WSL2 Linux 5.15.167.4. Live package versions include Mininet 2.3.0, FRR 8.4.4 and OVS 3.3.9. [Package and first-attempt startup output](start-worker-command.txt)

## Offline and live results

[Offline commands](offline.ps1) and raw results for the [core suites](offline-core.txt) and [exporter](offline-exporter.txt) record **155 tests passed, zero failures and zero skips**. C2 9, C3 18, C4 20, C5 exporter 18, C5 live monitoring 21, C5 simulated recovery 47 and C6 22. Also passed `pyang --strict yang/teras-hub.yang`, C1’s 38 intent fixtures and all four fingerprint checks. C1’s shell script was read with universal newlines inside the verification image. Both offline images used network isolation, dropped capabilities and a read-only checkout.

| Case | Status | Observed |
|---|---|---|
| A. First-attempt monitored startup | **PASS** | Both fresh monitored instances recorded inherited and restored umask `0022`, a root-owned `0600` token, five running Zebra daemons, C4 in sync, all eight listeners on explicit addresses, and six genuine observations from A1. [Worker startup](start-worker-command.txt) · [Listener startup](Start-listener.txt) |
| B. Worker failure and reaping | **PASS** | Worker PID 956, C4 parent PID 7. SIGTERM produced `pipe_closed` with zero observations. Invalidation and PID disappearance were separately checked and first observed in the same 9.111 ms sample. The worker’s own exit code was 0. All eight listeners were also reaped. Zebra, C4 and the endpoint namespaces remained active. The operation list and fingerprints stayed equal. [Worker failure](WorkerFailure-worker.txt) |
| C. Listener failure and reaping | **PASS** | Fresh lab, listener PID 948 and C4 parent PID 7. Invalidation and PID disappearance were first observed at 115.940 ms. The listener briefly appeared as an exited child before the collector’s poll reaped it, then disappeared while C4 was still running. Its exit status was −15. All remaining owned processes were reaped. A2-local TCP 8080 was refused after shutdown of the monitoring group. State and operation IDs stayed equal. [Listener failure](ListenerFailure-listener.txt) |
| D. Normal shutdown | **PASS** | The live shutdown observer saw `running` → `stopped` with no failure reason → zero owned PIDs with exit codes collected → snapshot absent. The monitored container exited 0. [Shutdown observer](teras-phase1a-live-run-02-worker-shutdown-observer.jsonl) · [Docker stop](Stop-worker.txt) |
| E. Traffic smoke and rollover | **PASS** | IPv4 and IPv6 A1→A2 TCP 8080 returned `a2`. A1 TCP 8081 timed out at approximately 2.003 s for both families, and A2-local 8081 returned `a2`. B1 reached `b2` at both shared addresses. The collector agreed with the independent probes. Restart removed the old snapshot, assigned both new generation IDs and produced a fresh stream starting at sequence 1. [Traffic results](Check-worker.txt) · [Rollover](RestartWorker-worker.txt) |
| F. Fixture compatibility | **PASS** | The monitored lab rejected the simultaneous temporary fixture before any spawn and preserved all persistent PIDs and the managed fingerprints. The separate default C4 lab completed the temporary fixture’s IPv4 and IPv6 readiness and A2/B2 identity checks. [Rejection](FixtureRejection-worker.txt) · [Default compatibility](compatibility-default.txt) |
| Full C4 fault demo and comprehensive packet matrix | **NOT RUN** | Outside the targeted corrective scope. |

The monotonic failure timings are observation bounds from polling, so equal invalidation and reaping samples do not imply both events happened at the same instant. In each case the snapshot with no observations was published before waiting on processes.

The normal smoke, worker failure, listener failure and default fixture comparisons kept C4 in sync. No monitoring-triggered operation was added.

| Fingerprint | Before and after |
|---|---|
| Intent SHA-256 | `ab9c0a022b4dc2a80cc1d29ce3da66a1ef09beb1a7c7c888c48b728c324e84a3` |
| Observed SHA-256 | `5cbb108a538fd393fde86d94ef321b6c391a1443be34c7bb74e76b34c3242420` |

All three dedicated containers exited normally and were removed. The two run-specific image tags were removed. No broad cleanup was used. [Docker cleanup](cleanup-docker.txt)

No OpenFlow faults, tenant configuration changes, recovery applies, commits, pushes, merges or rebases were performed. Phase 1B was not started.
