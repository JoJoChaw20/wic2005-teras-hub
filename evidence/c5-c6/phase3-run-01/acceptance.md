# Phase 3 acceptance

18 December 2026, Asia/Kuala Lumpur. Branch `feature/c5-c6-integration` and remote feature tip matched `64ce90362c73e4746f81d836405e969b08e4acaf`. Remote `main` was `fefa765332776575df027e4abccd550153c9d708`. [Git baseline](baseline.txt)

## Offline

**211 Python tests passed, zero failures or skips.** The regression included 9 C2, 18 C3, 39 C4, 24 live monitor, 12 history, 3 live configuration, 58 recovery, 22 security and 26 exporter tests. The C1 regression passed strict YANG validation, one valid intent, 37 invalid intents and four fingerprint checks. Prometheus passed configuration validation, six rule definitions and four rule scenarios. [Core regression](offline-core.txt) · [Exporter](offline-exporter.txt) · [Prometheus configuration](prometheus-check.txt) · [Prometheus rules](prometheus-tests.txt)

The 11 observer tests used controlled histories and simulated readback windows for three consecutive eligible failures, scope exclusion, transitions across revisions, unchanged fingerprints with a managed write, expiry, gaps, wrong identity, inconclusive TCP, expected denial, infrastructure failure, generation mismatch, mode/halt/cooldown/attempt-limit refusals, unavailable authentication, duplicate samples, and the GET-only interface. The controlled evidence provider reached `hypothetically_eligible`. With that provider omitted, the same sequence reached `verification_evidence_unavailable`.

## Controlled live

| Check | Result | Evidence |
|---|---|---|
| Genuine A1 dual-stack observations reach C5 and match protected readback | PASS | [First generation](live-first.txt), [fresh generation](live-restart.txt) |
| Healthy lab and expected TCP 8081 denial produce zero eligible failures | PASS | [Dual-stack decisions](live-first.txt) |
| Managed fingerprints and interfaces, addresses and routes for all four endpoints remain stable | PASS | [First generation](live-first.txt), [restart comparison](live-restart.txt) |
| Owned worker termination makes observation unavailable | PASS | [Worker refusal](live-first.txt) |
| Missing, invalid and stale evidence fail closed | PASS | [Private snapshot controls](live-first.txt) |
| Management unavailability fails closed | PASS | [Unused loopback port control](live-first.txt) |
| Restart restores monitoring and rejects obsolete generation | PASS | [Rollover](live-restart.txt) |
| Repeated polling preserves sequence identity and emits one healthy decision | PASS | [Live deduplication](live-first.txt), [offline failure sequence](offline-core.txt) |
| Observer submits no mutation request and C4 mutation remains disabled | PASS | [First audit](first-audit.jsonl), [restart check and before/after ledger](live-restart.txt) |
| Actual managed counters and protected journal | PASS | 125 managed write attempts at each normal startup and no additional attempts. One empty operator apply. Zero protected operations in both generations. [First generation](live-first.txt), [restart](live-restart.txt) |
| Credential, capability, management and Phase 1 exporter isolation | PASS | [Lab isolation](isolation.txt), [exporter proof](exporter.txt) |
| Live rule deletion, tenant policy modification, writers and successful restoration | NOT RUN | These remain outside Phase 3. Hypothetical eligibility used controlled non-live fixtures. |
| Full browser or alert reacceptance | NOT RUN | The existing panel and alert definitions are unchanged. Automated acceptance checked genuine history and exporter metrics. The manual runbook includes optional Grafana startup. |

The observer is structurally read-only and the independent C4 live write gate remained disabled. No recovery mutation request, live tenant policy fault or successful recovery apply occurred.

The original live run passed both observer generations before a PowerShell quoting error in the exporter readiness command. The targeted exporter retest passed with the readiness script sent on stdin. A separate 11-test observer retest passed after distinguishing a structurally invalid snapshot from a missing snapshot. [Original transcript](live-transcript.txt) · [Exporter retest](exporter-retest-transcript.txt) · [Observer retest](observer-retest.txt)

[Cleanup](cleanup.txt) · [Historical evidence verification](historical.txt) · [Exact commands and staging](commands.md)
