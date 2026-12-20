# Post-Curveball guarded C4/C5 live acceptance

**Passed 20 December 2026** using the maintained
[`scripts/check-integration.ps1`](../../../scripts/check-integration.ps1)
and the current worktree. The lab was isolated with `--network none`, a
read-only source mount and a dedicated monitor volume. The monitored startup
and research streams were real C4 observations. Automatic recovery was
explicitly disabled before the acceptance and enabled only for the guarded
positive test.

## Results

- Baseline role, no-op, authentication, A1/A2/B1 controls and tenant-isolation
  checks passed. Managed fingerprints matched the accepted baseline.
- With the exact rule-10 fault plus a B2-only TCP 8080 outage, the observer
  returned `research_service_not_healthy`. It submitted no mutation, executed
  no operation, left the managed write count at **125**, and left no protected
  operation in the ledger.
- After restoring research health, the exact approved rule-10 repair completed
  and verified with **one** write. The final count was **126** and exactly one
  protected operation was recorded.
- The monitor-worker-loss check refused further mutation. The lab exited with
  code 0; its dedicated container and monitor volume were removed.

The run also validates the final admission recheck: the C4 gate now checks
fresh research health again after durable admission and immediately before it
proceeds toward execution. A focused regression covers a Down/Unknown change
at that point.

## Files

- `provenance.json`: revision, image identity, runner hash and worktree state.
- `guarded-live.jsonl`: decisions, exact fault scope, write counts and operation
  verification.
- `roles.jsonl`, `audit.jsonl`: role checks and redacted audit events.
- `research-diagnostics.txt`: research observations captured during shutdown.
- `isolation.txt`, `stop.txt`, `lab-log.txt`: lab isolation and cleanup receipt.

The companion [Grafana acceptance](../../curveball/run-11-live-grafana/README.md)
verifies the live exporter, Prometheus queries and Down/Unknown alert state.
