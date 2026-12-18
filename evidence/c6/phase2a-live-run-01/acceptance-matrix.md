# Phase 2A controlled live security acceptance

Baseline `feature/c5-c6-integration` at `2a7eef8b10c1d9df18bee63f99585210eea10598`. Reviewed Phase 2A source was left unchanged. [Exact commands](commands.md)

**25 PASS, 0 FAIL, 0 BLOCKED, 3 NOT RUN.** Mininet printed a resource-limit warning in both generations. C4 startup, genuine probe history and exporter checks passed in both. Windows PowerShell also labeled some normal Docker stderr progress as native errors. The commands returned zero. [Second startup](second-startup.txt) · [Cleanup](cleanup.txt)

| Acceptance check | Status | Evidence |
|---|---|---|
| Feature and main refs, working tree and complete Phase 2A diff | PASS | [Git status](git-preflight.txt), [remote refs](remote.txt), [tracked](tracked-phase2a.diff) and [untracked](untracked-phase2a.diff) diffs. |
| Preflight Docker environment and resources | PASS | [Docker Desktop and inventory](docker-preflight.txt). |
| 1,424 historical files unchanged, including 1,364 previously hashed | PASS | [Before](historical-before.sha256), [after](historical-after.sha256), [preservation result](preservation.txt). |
| Privileged dedicated lab, private PID namespace, no published ports, read-only checkout | PASS | [Container inspection](first-container.txt) and [listener](first-listener.txt). |
| Valid operator and separate recovery tokens, private directory and mode 0600 root-owned files | PASS | [Startup runtime check](first-managed-before.jsonl). |
| Valid operator-only startup and recovery credential omitted | PASS | [Restarted checks](restarted.jsonl). |
| Invalid credential provisioning refused before runtime | PASS | [13 fixture results](credential-fixtures.jsonl). Cases include identical, empty, malformed, missing, insecure mode, symlink and conflicting environment/file sources. |
| Operator full state, approved plan, plan history, operation history and authenticated no-op apply | PASS | [Reviewed harness](reviewed-harness.jsonl), [HTTP statuses](endpoint-statuses.json), [state and operations](managed-comparison.json). |
| Recovery state restricted to three documented fields | PASS | [HTTP statuses](endpoint-statuses.json). |
| Recovery plan, apply, plan history and operation history denied | PASS | [HTTP statuses](endpoint-statuses.json). |
| Missing, invalid, malformed, duplicate and conflicting authorization fail closed | PASS | [HTTP statuses](endpoint-statuses.json). |
| Unsupported method, route, extra field, invalid IDs, malformed, duplicate-field and oversized JSON | PASS | [HTTP statuses](endpoint-statuses.json). |
| Role and origin spoofing refused. Trusted legacy operator origin preserved | PASS | [HTTP statuses](endpoint-statuses.json), [first audit](first-audit.jsonl). |
| Concurrent operator reads and denied recovery applies | PASS | [HTTP statuses](endpoint-statuses.json) and [comparison](managed-comparison.json). Six operator reads succeeded and six recovery applies were denied. |
| Operator plan bytes and journal unchanged across the rejection batch | PASS | [Boundary and hash measurements](endpoint-statuses.json). |
| Live mutation witness detects startup writes and reports zero additional rejected attempts or writes | PASS | [Reviewed harness](reviewed-harness.jsonl), [boundary measurements](endpoint-statuses.json), [managed comparison](managed-comparison.json). |
| Stale intent refusal, expired and used plan refusal | PASS | [HTTP statuses](endpoint-statuses.json), [restart](restarted.jsonl). Staleness came from metadata in a private draft and did not modify the active policy. |
| Device-drift `stale_plan` branch against real switches | NOT RUN | Live managed drift was outside the authorized run. The [C4 regression](c4-regression.txt) passed its stale-device test on the test driver. |
| Redacted audit and expected trusted role attribution | PASS | [First audit](first-audit-through-stop.jsonl), [second audit](second-audit-through-stop.jsonl), [audit validation](first-audit-check.jsonl). Authentication failures had null principal. Shared operator role only. |
| Tenant management and monitoring isolation | PASS | [Listener](first-listener.txt), [tenant namespace checks](tenant-management-isolation.jsonl), [exporter runtime configuration](exporter-container.txt), [exporter check](exporter-metrics.txt). |
| Representative C6 validator compatibility | PASS | [C6 regression](c6-regression.txt), including real C1 validation over loopback HTTP. |
| Phase 1 worker and listener lifecycle, shared snapshot, history and exporter metrics | PASS | [First state and generations](first-managed-before.jsonl), [read-only exporter results](exporter-metrics.txt), [operator-only restart results](exporter-after-restart.txt). |
| Stable managed fingerprints, endpoint interfaces and routes, and expected operation history | PASS | [Managed comparison](managed-comparison.json). |
| Graceful shutdown, children reaped and publication removed on both stops | PASS | [First observer](first-shutdown.jsonl), [final observer](second-shutdown.jsonl), [final shared volume](second-share-after-stop.txt). |
| Scoped cleanup and unchanged unrelated resources | PASS | [Cleanup](cleanup.txt), [Docker comparison](docker-final.txt). |
| Targeted regression rerun | PASS | [C4](c4-regression.txt), [C6](c6-regression.txt), [Phase 1 lifecycle](monitor-regression.txt) and [history](history-regression.txt). |
| Full Grafana acceptance rerun and comprehensive tenant isolation | NOT RUN | Monitoring compatibility was checked at the exporter. Comprehensive tenant isolation remains Phase 5 work. |
| Tenant policy faults, recovery mutation, Phase 2B and Phase 2C | NOT RUN | Outside this run. Live automatic recovery remained disabled. |
