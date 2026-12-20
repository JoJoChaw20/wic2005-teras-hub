# Phase 5 integration acceptance

Baseline `126fabc684f6a8c02632fb1c0e17517c20affb80` on `feature/c5-c6-integration`. The fetched remote feature ref matches. All fetched teammate branch tips and remote `main` are ancestors of the baseline. [Compatibility and limitations](compatibility.md)

## Offline regression

**224 unique Python tests passed, zero failures and zero skips.** This covers 9 C2 model, 18 C3 compiler/comparison, 39 C4 engine/API/recovery contract, 24 live monitor, 13 history, 3 live configuration, 70 C5 recovery and 22 C6 security tests, plus 26 exporter tests. C1 strict YANG validation passed for the approved intent and rejected 37 invalid fixtures. Four canonical fingerprint checks passed. Prometheus validated the live configuration and six recording rules. Four rule scenarios passed. [Core](offline-core.txt) · [Exporter](offline-exporter.txt) · [Prometheus configuration](prometheus-config.txt) · [Rule tests](prometheus-rules.txt)

## Acceptance matrix

| Component | Requirement and method | Expected result | Actual result | Status and evidence |
|---|---|---|---|---|
| C1 | Existing offline YANG and intent tests | Approved intent passes, invalid inputs fail, canonical hashing is deterministic | 1 valid, 37 invalid, 4 fingerprint cases passed | PASS [Offline](offline-core.txt) |
| C1 | Live C4 admission on approved, two invalid and one unknown catalog IDs | Approved fingerprint matches direct C1 and protected readback. Other requests cause zero writes | All fingerprints match. Two invalid and one unknown intents refused. Counter 125 → 125 | PASS [Live](live-checks.jsonl) |
| C2 | Live C2 fabric waiter and C4 managed readback | Expected FULL adjacencies, ECMP next hops, VLANs 10/20/30 and VNIs 100/200/300 | Fabric and all three VLAN/VNI mappings matched | PASS [Fabric](fabric.json) |
| C2 | Live single-spine `s1` outage and restoration in the same C4 lab | Surviving paths and same-tenant IPv4/IPv6 service. Full fabric and initial fingerprint after restoration | 0.217 s to expected outage fabric and reachability checks, 6.377 s after re-enabling links to restored fabric and checks. Six scoped link commands, counted separately from C4 writes | PASS [Fabric](fabric.json) |
| C2 | Revalidate comprehensive archived topology evidence | Seven recorded phases and captures pass independent audit | 812 checks and 67 PCAPs passed | PASS [Archive revalidation](archived-c2.txt) |
| C3 | Live OpenFlow, positive controls, endpoint identity and BMS boundaries | A1 reaches A2, B1 reaches B2 on overlapping addresses, verified TCP 8080 and expected 8081 denial on both families, BMS paths separate | Genuine dual-stack checks and positive controls passed. BMS same-tenant reachability and representative cross-tenant route checks passed | PASS [Live](live-checks.jsonl) · [Fabric](fabric.json) |
| C3 | Validate archived OpenFlow/nftables comparison and comprehensive packet matrix offline | Both backends satisfy recorded cases. Comparison data remains intact | 10 paired trials and 2,684 archived cases passed independent validation | PASS [Archive revalidation](archived-c3.txt) |
| C3 | New full integrated packet matrix and comparison campaign | New comparison measurements | Current source retains topology and compiler; representative integrated controls and archived matrix retained | NOT RUN [Scope and comparison](compatibility.md) |
| C4 | Live readback, authenticated plan/no-op, stale and used plan refusals, stored operation history | No-op succeeds, invalid/stale/used or unauthorized requests fail before writing | Counters 125 → 125. A privately modified intent produced `stale_intent`. The reviewed harness checked used-plan refusal and operation lookup | PASS [Live](live-checks.jsonl) · [Audit](audit.jsonl) |
| C4/C5 | Protected contract live with default startup and offline durability tests | Role restrictions enforced, default-disabled refusal available by operation ID | Authenticated refusal returned `recovery_disabled` with zero writes. Offline fixtures passed correlation, durable history, halt and reconciliation | PASS [Live](live-checks.jsonl) · [Offline](offline-core.txt) |
| C5 | Live namespace monitoring and observer | Valid fresh history, correct identities, expected denial and observation-only decisions without submission | Fresh native observations, valid history, healthy observer, and both mutation flags remained false | PASS [Live](live-checks.jsonl) |
| C5 | Live Grafana provisioning and Prometheus scrape | Authenticated 10-panel dashboard, six alert rules, live history and dual-stack metrics | Dashboard and rules provisioned. Prometheus scraped native probes, history valid, IPv4/IPv6 metric families returned 1 | PASS [Grafana](grafana.txt) |
| C5 | Loopback notification contract and exporter mount restriction | The receiver records a notice. Exporter has read-only history access, and notification causes zero writes | Exporter ran with UID/GID 65534 and no C4 credential path. The real receiver accepted a synthetic resolved notification. C4 counter remained 125 → 125 | PASS [Targeted monitoring retest](grafana.txt) · [Container settings](monitoring-isolation.txt) |
| C5 | Guarded recovery success and exact scope | Single approved restoration, independent pre/post controls and operation within 20 s | Both committed Phase 4 runs rechecked. 1 restoration write and 17+17 passing checks in each run. Protected durations 5.499 s and 5.196 s | PASS [Committed Phase 4 evidence](phase4-provenance.txt) |
| C5 | New live rule-10 deletion and restoration | A separate protected recovery run | The code and approved scope were unchanged. Current live run verified default-disabled behavior | NOT RUN [Rationale](compatibility.md) |
| C6 | Auth, roles, management intent allowlists and audit | Unauthorized and spoofed origins rejected, no C4 writes, live credentials never logged | Reviewed live role and origin checks passed. Distinct root-owned mode 0600 credentials. Adopted C6 API passed real HTTP and allowlist regression in isolated offline environment | PASS [Live](live-checks.jsonl) · [Offline](offline-core.txt) |
| C6 | Live management confinement | C4 application on lab loopback, no host port or Docker socket, tenant loopbacks unavailable | Lab starts with network none, private PID and no host ports. Each of seven tenant loopbacks refused C4 | PASS [Isolation](isolation.txt) · [Live](live-checks.jsonl) |
| C6 | SSH forwarding | Remote authenticated forwarding using SSH and C6 bearer credentials | Documented command and boundary reviewed. No approved SSH endpoint was supplied | NOT RUN [SSH documentation](../../../security/README.md#remote-access-through-ssh) |

The user-facing monitoring runbook now builds the exporter and notification receiver's common image once, then starts Compose with `--no-build`. This resolves the observed shared-tag build race without changing the service configuration. [Runbook](../../../recovery/PHASE_3_RUNBOOK.md)

The live lab completed the fabric and management checks before a PowerShell quoting error interrupted the exporter shell probe. The targeted retest passed using Python sent on stdin. It used a fresh healthy lab without another spine outage, guarded recovery fault, or C4 acceptance repetition. Both labs stopped with exit code 0. The final Docker inventory matches preflight and generated credentials were removed. [First live transcript](live-transcript.txt) · [Monitoring retest](monitor-retest-transcript.txt) · [Cleanup](cleanup.txt)

## Post-Phase-5 C3 follow-up — 20 December 2026

The `NOT RUN` C3 row above records the original Phase 5 campaign. A later
current-source C3 campaign passed five alternating nftables/OpenFlow rounds,
10 trials and 2,684 independently checked packet cases. See
[run 05](../../c3/run-05/README.md). This closes the fresh C3 paired-campaign
gap; it is a C3 lab follow-up, not a rerun of the full C1–C6 Phase 5
acceptance. Saturation throughput remains unmeasured.
