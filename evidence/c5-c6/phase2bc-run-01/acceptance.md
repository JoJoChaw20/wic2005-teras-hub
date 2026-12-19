# Phase 2B and 2C acceptance

18 December 2026, Asia/Kuala_Lumpur. The feature branch and remote feature ref matched `b6c34df4317e4be6eb0a5861bac06da5ba381891` at preflight. Remote `main` was `fefa765332776575df027e4abccd550153c9d708`.

## Offline regression

| Suite | Result |
|---|---|
| C1 | Strict YANG validation, 1 valid intent, 37 invalid intents and 4 fingerprint checks passed |
| C2, C3, C4 | 9, 18 and 39 Python tests passed |
| Monitoring | 24 live monitor, 12 history, 3 configuration and 26 exporter tests passed |
| C5 and C6 | 47 recovery and 22 security tests passed |
| Prometheus | Configuration and 6 rules passed validation. Four rule scenarios passed |

**200 Python tests passed, zero failures and zero skips.** The 10 new C4 tests cover exact fixture scope, altered rule 10 or 11, IPv6 and unrelated changes, stale and unstable readback, unsafe modes, audit and journal failures, writer contention, deadline, failed verification, interrupted operations, duplicate IDs, and lookup after a lost HTTP response. The fixture performed the one permitted managed write and required both configuration and traffic proof to report verified success. [Core regression](offline-core.txt) · [Exporter](offline-exporter.txt) · [Prometheus rules](prometheus-tests.txt) · [Targeted run](targeted-initial.txt)

## Controlled live matrix

| Check | Outcome | Recorded evidence |
|---|---|---|
| Dedicated bootstrap and restart | PASS | Two distinct lab generations each performed 125 expected startup write attempts. [First generation](live-first.txt) · [Restart](live-restart.txt) |
| Operator plans and applies | PASS | The existing harness completed an authenticated no-op apply with zero managed writes. [Operator log](operator-no-op.txt) |
| Recovery authorization | PASS | No credential returned 401. Operator use of protected routes and C5 use of general writes returned 403. [API log](live-first.txt) |
| Input and narrow operation scope | PASS | Oversized input, unsupported operation and origin spoof were refused. [API log](live-first.txt) |
| Healthy, disabled refusal | PASS | Genuine state was in sync. The request returned `rejected/recovery_disabled`. [API log](live-first.txt) |
| Durability and correlation | PASS | Same request returned the same refusal. Changed content triggered conflict. Authorized lookup survived restart. Operator lookup remained forbidden. [First generation](live-first.txt) · [Restart](live-restart.txt) |
| Zero writes and state invariants | PASS | The counter was 125 before and after the no-op and again 125 before and after the protected request series. Plan and operation content around protected requests, both fingerprints, and all four endpoints’ interfaces, addresses and routes matched expected values. Restart added its expected startup operation and produced zero further managed writes during lookup. [First generation](live-first.txt) · [Restart](live-restart.txt) |
| Phase 1 probe and exporter compatibility | PASS | Fresh dual-stack observations showed A2 identity on TCP 8080, expected TCP 8081 denial and ICMP reachability. Exporter reported collector, history, link, service and denial values of 1 in both generations. [First exporter check](first-exporter.txt) · [Restart exporter check](restart-exporter.txt) |
| Management and credential isolation | PASS | The dedicated lab used private PID and no Docker networking or published ports, with the repository read-only and management bound to `127.0.0.1:8767`. Credentials were root-owned mode 0600. The exporter ran as UID/GID 65534 with a read-only monitor mount, no credential path and no C4 listener in its namespace. [Runtime](first-runtime.txt) · [Exporter runtime](exporter-runtime.txt) · [Audit](first-audit.jsonl) |
| Graceful stop and scoped Docker cleanup | PASS | Both stops returned exit 0, with zero owned PIDs and the publication removed. The labeled volume was removed separately after correcting a PowerShell template quoting error. Preflight and final unrelated inventories matched. [First stop](first-shutdown.jsonl) · [Final stop](final-shutdown.jsonl) · [Cleanup](cleanup.txt) |
| Live rule deletion, live restoration and destructive fault tests | NOT RUN | Successful restoration, stale verification, lost response with mutation, and journal failures were exercised only with controlled fixtures. Live fault and recovery testing requires Phase 4 authorization. |
| Observation-only scheduler using revision-bound live history | NOT RUN | Current Phase 1 history is fresh and generation-bound with revision attestation false. Phase 3 supplies the observation-only integration. |
| Full Grafana/browser and exhaustive tenant-isolation reacceptance | NOT RUN | Phase 1 compatibility was verified through genuine observations and the read-only exporter. The dashboard, alert definitions and tenant policies were unchanged. |

The first live attempt passed API checks before it reached an exporter port that was still starting. A listener readiness gate resolved the harness failure. Live automatic recovery remained disabled in both attempts. No tenant fault or live recovery apply occurred. [Commands](commands.md)
