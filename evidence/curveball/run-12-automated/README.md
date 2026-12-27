# Automated C4-to-Grafana acceptance (run 12)

**Result:** Pass, three times (`attempt-01`, `attempt-02` and `attempt-03`).

Run the combined acceptance from the repository root with:

```powershell
pwsh -NoProfile -File scripts\run-curveball-acceptance.ps1
```

The runner created a dedicated C4 observation volume, a `--network none` lab
with a read-only repository mount, a uniquely named Compose project and a
temporary generated Grafana password file. Automatic recovery was disabled.
No password value is stored in this evidence.

## Attempts

- The runner polls for C4 readiness. The first successful output is
  in [`attempt-01`](attempt-01/). It finished at
  `2026-12-20T03:21:38.8765695Z` with result **PASS** and no cleanup errors.
- A second run of the corrected runner is in [`attempt-02`](attempt-02/). It
  finished at `2026-12-20T03:50:46.5232721Z` with result **PASS** and no
  cleanup errors.
- A third run on revision `91a6cc7` (final `main`, including the C4 service
  inventory check) is in [`attempt-03`](attempt-03/). It finished at
  `2026-12-27T17:12:17.7029384Z` with result **PASS** and no cleanup errors.

## Successful attempt results

| Stage | Actual observation |
|---|---|
| Healthy baseline | Both research address families reported Up and the expected B2 identity. |
| B2-only fault | A TCP 8080 drop was installed in B2's network namespace only. Both family metrics reported Down at `2026-12-20T03:19:35.1089103Z`, about 8.2 seconds after injection. |
| Down alert | Grafana's `Research service down` alert was observed active at `2026-12-20T03:20:20.4875470Z`, about 53.6 seconds after injection. |
| Fault removal | The temporary nftables table was removed. Both families returned to Up with the expected B2 identity. |
| Missing observations | Only the research probe worker was stopped. Both family metrics became Unknown, the collector became unavailable, and both stale metrics became 1. |
| Unknown alert | Grafana's `Research observations unknown or stale` alert was observed active at `2026-12-20T03:21:18.2598852Z`, about 52.8 seconds after stopping the worker. |
| Cleanup | The lab stopped with exit code 0. No project containers, project volumes, temporary password directory or generated exporter image remained. |

The second successful run independently observed both families Down at
`2026-12-20T03:48:46.9877026Z`, about 10.2 seconds after fault injection. Its
Down alert was active at `2026-12-20T03:49:29.5440111Z`, about 52.8 seconds
after injection. Both families returned Up at `2026-12-20T03:49:37.8640610Z`.
After stopping only the research worker, they became Unknown at
`2026-12-20T03:49:42.2532595Z`; the Unknown alert was active at
`2026-12-20T03:50:28.9034804Z`. Cleanup completed with no resources remaining.

The third successful run observed both families Down at
`2026-12-27T17:10:32.4150455Z`, 10.3 seconds after fault injection. Its Down
alert was active at `2026-12-27T17:11:08.9029608Z`, 46.8 seconds after
injection. Both families returned Up at `2026-12-27T17:11:13.2006460Z`, 4.1
seconds after the fault was removed. After stopping only the research worker,
they became Unknown at `2026-12-27T17:11:17.6735327Z`; the Unknown alert was
active at `2026-12-27T17:11:58.1334000Z`, 44.6 seconds after the worker
stopped. Cleanup completed with no resources remaining.

The timestamps for service-state detection and alert observation are separate.
The alert observation time is when the alert API reported an active alert; it
is not a notification-delivery measurement.

## Evidence files

- `attempt-01/provenance.json`: revision, image identity, script hash, project
  and recovery setting.
- `attempt-01/commands.txt`, `runner.log` and `deployment-output.txt`: runner
  command, actual Docker/Compose output and deployment result.
- `attempt-01/events.jsonl`: actual UTC transition and alert-observation times.
- `attempt-01/queries.jsonl`: Prometheus values and alert API results.
- `attempt-01/fault-table.txt`: the exact B2-only nftables fault.
- `attempt-01/lab-isolation.txt`, `lab-stop.txt` and `result.json`: isolation,
  shutdown status and final result.
- `attempt-02/provenance.json`, `events.jsonl`, `queries.jsonl`,
  `fault-table.txt`, `result.json` and `runner.log`: second successful run
  measurements and cleanup output.
- `attempt-03/`: the same file set as `attempt-01` for the third run.

The three successful full runs demonstrate repeatability in the isolated lab
configuration.
