# Phase 4 acceptance

The branch and remote feature ref matched `078ada83c6de47a32e5980094ce96776abc12cc8` at preflight. Remote `main` was `fefa765332776575df027e4abccd550153c9d708`. [Preflight](baseline.txt)

## Offline verification

**224 unique Python tests passed across the Linux regression and targeted retests.** The coverage comprises 9 C2, 18 C3, 39 C4, 24 monitor, 13 history, 3 live configuration, 70 recovery, 22 security and 26 exporter checks. C1 passed strict YANG validation, one valid intent, 37 invalid intent cases and four fingerprint checks. Prometheus passed configuration validation, six recording-rule definitions and four rule scenarios. The full regression exercised the existing simulator, security and protected contract. The targeted checks added scheduler idempotency and reconciliation, deadline handling, control and history freshness, and cache invalidation on failed readback. [Initial Linux regression](offline-core.txt) · [Remaining suites](offline-remainder.txt) · [C4 retest](c4-timing-retest.txt) · [Monitor](parallel-monitor-retest.txt) · [History](parallel-history-retest.txt) · [Recovery](threshold-window-retest.txt) · [Final safety retest](cache-invalidation-retest.txt) · [Exporter](parallel-exporter-retest.txt)

## Controlled live verification

| Check | Result | Evidence |
|---|---|---|
| Dedicated bootstrap, healthy dual stack, A2 and B2 identities, expected 8081 denial and A2-local controls | PASS | [Baseline and probe records](live-results.txt) |
| Healthy, disabled, malformed-mode and manual-change paths, invalid C5 credential | PASS | [Fault-run baseline and refusals](live-results.txt), [zero-fault refusal run](refusals-live-results.txt), [acceptance assertions](live_check.py) |
| Missing and stale snapshots and owned worker exit | PASS | [Zero-fault refusal run](refusals-live-results.txt) |
| Exact independent fault and managed drift | PASS | One deliberate deletion in the successful dedicated lab. Only `l1/flows/br-policy` differed. C4 classified the state as exactly the missing IPv4 forward rule 10. [Fault readback](live-results.txt) |
| Automatic first successful restoration | PASS | One protected operation reached `verified` with one C4 restoration write. Startup recorded 125 writes, and the counter ended at 126. The operator no-op wrote zero changes. [Operation and counters](live-results.txt) |
| Fresh verification and isolation | PASS | All 17 pre-operation controls and all 17 new post-operation controls passed. Exact rule 10, rule 11, IPv6 policy and all managed resource digests matched the healthy baseline. A1 reached A2 on both families, B1 reached B2 on both overlapping addresses, and the expected denial and BMS route checks passed. [Verified operation](live-results.txt) |
| Correlation, locked admission and durable audit | PASS | One successful request, one verified record, and one C4 write in the successful lab. Lost replies and destructive journal faults used controlled offline fixtures. [Audit](audit.jsonl) |
| Measured timing | PASS | Fault to verified recovery 26.323 s. Protected API receipt to completed verification 5.499 s. [Timeline and raw timestamps](timing.json) |
| Grafana and alert definitions | PASS | The authenticated loopback smoke proved provisioning of the existing 10-panel dashboard and six alert rules. It used a separate empty volume. [Smoke output](grafana-smoke.txt) |
| Exhaustive tenant-isolation reacceptance, continuous out-of-band attestation and additional live fault types | NOT RUN | Phase 4 is scoped to the approved rule and the listed checks. |

## Corrections and retests

- The first Windows invocation exposed platform and permissions differences in the Linux-oriented suite. The Linux checkout is the verification environment. The initial Linux run then found a standard worker argument incompatibility. Standard-mode arguments were restored and its lifecycle suite passed. [Windows excerpt](targeted-recovery.txt) · [Initial Linux output](offline-core.txt)
- The first live fault selector refused the OVS display form before a write. It now normalizes table-zero display and compares fixed fields before the exact deletion. The first faulted retest found a bounded-read error. OVS status 2 represents a valid flow difference, and the bounded driver now distinguishes it from errors. Earlier faulted labs produced zero C4 recovery writes. [First live transcript](initial-live-transcript.txt) · [Bounded-read failure](preflight-live-transcript.txt) · [OVS exit-status reproduction](ovs-diff-status.txt)
- Later retests refused stale reset candidates, controls that were near expiration, and candidate histories that aged out between durable admission and dispatch. C4 collects the protected controls during the streak and requires freshness through dispatch. Guarded monitoring overlaps the two denial probes with original timestamps and full timeouts. The locked freshness check uses the most recent complete threshold-sized streak. It must still contain three distinct eligible failures when dispatched. [Control-expiry refusal](controls-freshness-live-transcript.txt) · [Dispatch-expiry refusal](dispatch-freshness-live-transcript.txt) · [Streak-window refusal](parallel-live-transcript.txt) · [Final successful run](live-transcript.txt)
- After the successful single-fault run, failed or ambiguous managed readback was made to clear C4's cached controls explicitly. The targeted test and final no-fault run exercise that fail-closed path without injecting another fault. [Targeted test](cache-invalidation-retest.txt) · [Final refusal transcript](refusals-transcript.txt)
- The first Grafana smoke loaded the dashboard and miscounted the alert list through the PowerShell pipeline. Its retest decoded the alert response before checking all six rules. [Initial smoke](initial-grafana-smoke.txt) · [Successful smoke](grafana-smoke.txt)

[Per-run fault, operation and write counts](attempts.json) · [Verification commands and exact staging](commands.md) · [Cleanup](cleanup.txt) · [Historical evidence](historical.txt)
