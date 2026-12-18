# C5 Phase 1A controlled live acceptance, run 01

**Live monitoring behavior passed. Full sign-off is pending two review findings.** The documented bootstrap retains a restrictive umask and prevented the first C4 startup. Restoring the original umask after writing the private token fixed the live launch. After intentional worker termination the collector invalidated data promptly, but C4 retained the exited worker as a zombie until teardown. No application source was changed during acceptance.

## Baseline and execution

- Branch `feature/c5-c6-integration`. HEAD and live remote `main` both `fefa765332776575df027e4abccd550153c9d708`. The Phase 1A implementation was already in the working tree. [Git status and source hashes](git-and-diff.txt)
- Docker Desktop Engine 28.0.1, WSL2 kernel 5.15.167.4, 16 CPUs and approximately 5.63 GiB Docker memory. No running containers before the run. Both test Dockerfiles built with FRR 8.4.4 and OVS 3.3.9. [Docker preflight](docker-and-remote-preflight.txt) · [Build log](build.txt) · [Live package versions](start-retry-command.txt)
- The monitoring and default compatibility containers used `--init --privileged --network none`, private PID namespaces, a read-only `/lab` bind, and no host ports or Docker socket. The bootstrap generated its HTTP token in the container. Only the audit log was copied out. [Live commands](commands.ps1)
- Code review confirmed monitoring still requires an explicit opt-in and verified built-in baseline. The source starts the worker only after explicit-address listeners acknowledge readiness. It uses bounded probes, validates ordered pipe frames and invalidates the snapshot on stream failure. Ordinary C4 startup has no listeners or collector from C5. The Phase 1A change does move SIGTERM handling earlier in the default startup path and adds a runtime generation ID. C4 retains control of all managed configuration and there are no new recovery execution paths.

From the repository root, the commands executed were the image build in [build.ps1](build.ps1) and the following actions in [commands.ps1](commands.ps1). Outputs were captured to the corresponding evidence logs with PowerShell `Tee-Object`.

```powershell
$ev = 'evidence/c5/phase1a-live-run-01'
& ./$ev/build.ps1
& ./$ev/commands.ps1 -Action Start
& ./$ev/commands.ps1 -Action Stop
& ./$ev/commands.ps1 -Action Stop
& ./$ev/commands.ps1 -Action Start -StartupLog startup-retry.txt
& ./$ev/commands.ps1 -Action Check
& ./$ev/commands.ps1 -Action WorkerFailure
docker exec teras-phase1a-live-run-01 sh -c 'grep -E ''^(Name|State|Pid|PPid):'' /proc/1033/status; ps -p 1,7,1033 -o pid,ppid,stat,comm'
& ./$ev/commands.ps1 -Action RestartWorker
& ./$ev/commands.ps1 -Action ListenerFailure
& ./$ev/commands.ps1 -Action RestartListener
& ./$ev/commands.ps1 -Action Compatibility
& ./$ev/commands.ps1 -Action Stop
& ./$ev/commands.ps1 -Action Compatibility
docker image rm teras-c3:phase1a-live-run-01 teras-c2:phase1a-live-run-01
```

The initial Start used the documented `os.umask(0o077)` without restoring it. The retry restored the previous umask after writing the token. The first Stop hit Windows PowerShell quoting in the Docker label template. The second Stop used `{{json .Config.Labels}}` and verified ownership before removal. The first Compatibility attempt used `docker exec $Name python3 -B "/lab/$out/check.py" default` and could not import `comparison`. The retry added `-e PYTHONPATH=/lab` to the evidence driver. The separate default C4 startup had succeeded in both attempts. [First startup failure](startup.txt) · [First cleanup error](failed-start-cleanup.txt) · [First compatibility attempt](compatibility.txt)

## Acceptance matrix

| Case | Status | Observation |
|---|---|---|
| A. Persistent startup | **FAIL**, first launch | Zebra exited before its VTY socket appeared. The documented bootstrap left umask `077` active during C4 startup, restricting root-owned FRR parent directories. Restoring the inherited umask in the test bootstrap resolved startup without changing C4. [Initial log](startup.txt) |
| A. Persistent startup | **PASS**, retry | Verified C4 baseline in sync, separate namespace inodes for A1/A2/B1/B2, A1 worker in the A1 namespace, and four explicit listeners in each of A2 and B2. Collector returned six genuine observations with the current generations. [Startup](startup-retry.txt) · [State and listener output](normal-checks.txt) |
| B. IPv4 monitoring | **PASS** | A1 echo RTT 0.746 ms. TCP 8080 gave HTTP 200 and `a2`. TCP 8081 exited curl 28 at 2.002654 s. A2-local TCP 8081 gave HTTP 200 and `a2`. The collector recorded `timeout` and `connected:false` for the A1 denial. [Live probes](normal-checks.txt) |
| C. IPv6 monitoring | **PASS** | A1 echo RTT 1.213 ms. TCP 8080 gave HTTP 200 and `a2`. TCP 8081 exited curl 28 at 2.002775 s. The A2-local listener gave HTTP 200 and `a2`. C4 readback contained IPv6 TCP 8080 rules 20 and 21 with the expected forward and reply matches. [Live probes and flow readback](normal-checks.txt) |
| D. Overlapping identity | **PASS** | A1 got `a2` and B1 got `b2` at both `10.3.1.20` and `fd00:4903:1::20`. The endpoints and listeners were in the expected namespaces, with A2 on startup and B2 on research as declared by the validated intent. Comprehensive isolation capture was **NOT RUN**. [Identity and inventory](normal-checks.txt) |
| E. Timing and freshness | **PASS**, sampled cycles | Four complete cycles with 25 consecutive sequences captured externally, 12 through 36. Oldest sampled observation peaked at 6.029 s against 20 s. Exact individual worker execution times are **BLOCKED** by the completion-only frame schema. Independent probe durations and worker completion intervals are recorded below. [Timing and raw snapshots](normal-checks.txt) |
| F. Worker failure safety | **PASS** | Owned A1 worker received SIGTERM. Snapshot failed with `pipe_closed` in 51.066 ms and had no observations or expiry. Managed state and operation IDs stayed equal. [Worker record](WorkerFailure.txt) |
| F. Prompt reaping of failed worker | **FAIL** | The additional live PID assertion revealed an exited child left as `Z`, with C4 still its parent. The EOF path can exit the collector without polling the worker again. The owned worker was absent after teardown and restart. A minimal follow-up is to reap the confirmed worker exit on the EOF path with a bounded wait that also handles a live process closing stdout. [Assertion and evidence](WorkerFailure.txt) · [Process state](worker-process-investigation.txt) |
| F. Listener failure | **PASS** | The owned A2 IPv4 8080 listener received SIGTERM. The snapshot failed with `listener_exited` in 102.932 ms and cleared all observations. The A2-local control was then refused immediately with curl 7. Managed state and the operation list stayed equal. [Listener record](ListenerFailure.txt) |
| G. Restart and generation | **PASS** | Both controlled restarts removed the prior status path. The first observations seen in each new generation started at sequence 1. All fresh observations used the new lab and worker IDs. [After worker failure](RestartWorker.txt) · [After listener failure](RestartListener.txt) |
| H. Existing C3/C4 workflow | **PASS**, default mode | Separate default C4 built and read back the baseline with no monitor snapshot. The existing C3 `services()`, `ready()` and `http()` helpers verified both tenant identities over both families and left managed state equal. Simultaneous fixture use with monitoring was **NOT RUN**. The temporary fixture’s wildcard listeners cover the same ports already bound by the persistent service, so the tested workflows use separate runtime modes. Full rebuild/demo and packet matrices were **NOT RUN**. [Default run](compatibility-retry.txt) |
| I. Network preservation | **PASS** | Intent fingerprint and observed fingerprint matched before and after, including equality of managed objects. All four checked tenant namespaces retained only `lo` and `eth0`, with no default route or gateway. The normal run had only its original baseline operation. The two failure checks added no operation. [Normal state comparison](normal-checks.txt) · [C4 service audit](teras-phase1a-live-run-01-audit.jsonl) |
| J. Shutdown and cleanup | **PASS** | Graceful stop produced exit 0, PID 0 and no retained status file. Service audit records pair each start with a stop. Both test containers and their two dedicated image tags were removed. No labeled test containers remained. Other image IDs, networks and volume names matched preflight. Build cache was retained. [Shutdown](normal-shutdown.txt) · [Docker cleanup](final-docker-cleanup.txt) |

## Timing and fingerprints

The first-to-last completion span was 4.018–4.021 s across four rounds. Consecutive first completions were 6.024–6.029 s apart, including the configured pause. Positive independent TCP exchanges took 1.57–3.30 ms by curl, while the two blocked connections took approximately 2.003 s. Worker sequence deltas record elapsed time between completions, including scheduling overhead and the configured pause at the round boundary. They do not expose exact worker start times. The 25 sequences were recovered by polling the latest-only snapshot, which does not imply durable or complete probe history.

| Before and after normal monitoring | Value |
|---|---|
| Intent SHA-256 | `ab9c0a022b4dc2a80cc1d29ce3da66a1ef09beb1a7c7c888c48b728c324e84a3` |
| Observed SHA-256 | `5cbb108a538fd393fde86d94ef321b6c391a1443be34c7bb74e76b34c3242420` |

**Recommendation:** Accept the observed data path, failure invalidation, network preservation and generation handling. Before unconditional Phase 1A sign-off, correct the documented bootstrap and address or explicitly accept the delayed worker reaping. Live automatic recovery stayed disabled. No OpenFlow faults, recovery applies, changes to existing evidence, commits, pushes, merges or rebases occurred. Phase 1B was not started.
