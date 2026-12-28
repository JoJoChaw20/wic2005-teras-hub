# Teras Hub technical report material

## Problem and objectives

A co-working building in Cyberjaya needs to support a software start-up, a university research group and building-management systems. The two business tenants reuse the same IPv4 and IPv6 addresses. The design therefore needs to isolate tenants independently of their IP addresses, keep BMS separate, survive a representative underlay fault, and let operators validate and control changes with reproducible evidence.

## Integrated implementation

| Component | Contribution to the design |
|---|---|
| C1 | An approved YAML catalog, YANG schema, semantic preflight checks and canonical intent fingerprints reject invalid configurations before deployment. |
| C2 | Two OSPF spines and three FRR/OVS leaf VTEPs support VLAN/VXLAN overlays. Start-up and research use VLAN/VNI 10/100 and 20/200 over identical address ranges. BMS uses a distinct prefix and 30/300. |
| C3 | The same access-control intent was implemented with nftables and OpenFlow. The integrated A1 stage uses OpenFlow for explicit rule ownership and device readback. |
| C4 | The change service reads actual state, produces an ordered plan, revalidates intent and observed fingerprints under a writer lock, applies approved changes, and records results. It owns managed configuration writes. |
| C5 | Native namespace observations feed validated history, live monitoring, observation-only decisions and an opt-in recovery scheduler. |
| C6 | Loopback binding, scoped credentials and structured audit protect C4. A separate C6 service validates allowlisted intent requests. |

[Architecture and traffic paths](../architecture/ARCHITECTURE_OVERVIEW.md)

## Comparison and resilience

The final comparison ([run 05](../../evidence/c3/run-05/README.md)) used five alternating paired rounds, 10 trials and 2,684 independently checked packet cases, all passing on both backends. Median curl time was 3.70 ms (IPv4) and 3.53 ms (IPv6) for nftables, against 2.36 ms and 2.96 ms for OpenFlow. Rule install and readback took 0.168 s against 0.120 s, and admission to working service 2.471 s against 2.350 s. Ping means were similar, at 0.853 and 1.035 ms over IPv4. OpenFlow is recommended: both backends were equally correct, OpenFlow's medians were equal or lower on every measure except IPv4 ping, and its readback names each changed flow, which C4 drift detection and the rule-10 repair need. The ranges overlap and there were five trials per backend, so the speed result is a lean, not proof.

The newly executed Phase 5 live check disabled and restored one spine and verified the surviving fabric, same-tenant reachability, and the restored managed fingerprint. It confirmed availability of equal-cost next hops. No simultaneous path-distribution or throughput measurement was taken. Phase 5 exercised representative live connectivity, identity and BMS boundaries. The archived C2 and C3 matrices cover broader isolation cases. [Archived comparison](../../evidence/c3/run-04/README.md) · [Phase 5 fabric results](../../evidence/integration/phase5-run-01/fabric.json)

## C5 individual contribution material · Chaw Yen Hua

**Native monitoring.** A C4-owned collector publishes genuine A1 namespace probe results and bounded history. The dual-stack probes distinguish ICMP reachability and RTT, TCP handshake, verified A2 HTTP identity, and expected TCP 8081 denial. A denial is a distinct result from service failure, stale evidence or monitoring unavailability. Prometheus scrapes a read-only exporter. Grafana displays these observations and sends local notifications. The Grafana header is static text. Authenticated C4 status and the operation ledger are the admission and execution authorities.

**Decision safeguards.** The observation-only runtime evaluates validated history and protected readbacks and emits decisions without writes. Guarded recovery requires explicit startup and enablement on both sides, three distinct eligible failures at least two seconds apart within the 15-second freshness window, a coherent revision, passing controls, and clear maintenance, cooldown, attempt and halt checks. The C4 lock protects revalidation and the write. C4 independently checks exact missing IPv4 forward rule 10 with rule 11 intact and no unrelated managed drift. Positive controls cover the A2 listeners, and identity and isolation checks cover the approved repair scope.

**Execution and verification.** C4 durably admits the protected request before writing, restores exactly one compiled flow, and verifies configuration and new traffic evidence. The original correlation ID is used after a lost response or restart. An uncertain or failed protected outcome halts further automatic recovery. The two recorded successful runs each performed one C4 restoration write and passed 17 pre-operation and 17 post-operation controls. Fault injection and startup writes are counted separately.

| Successful Phase 4 run | Fault start to protected request receipt | Protected request receipt to verified restoration | Fault start to verified restoration | C4 restoration writes |
|---|---:|---:|---:|---:|
| Automated | 20.824 s | 5.499 s | 26.323 s | 1 |
| Manual | 16.488 s | 5.196 s | 21.684 s | 1 |

The first interval combines detection, eligibility checks and pre-request processing. It is not an isolated detection-delay measurement. The protected interval covers execution and verification within the 20-second budget. These are two observed runs, not a statistical benchmark. [Automated timing](../../evidence/c5-c6/phase4-run-01/timing.json) · [Manual receipt and verification](../../evidence/c5-c6/phase4-manual-run-01/README.md)

## C6 individual contribution material · Chaw Yen Hua

**Boundary and credentials.** The validation-only C6 API binds to loopback, accepts catalog identifiers rather than arbitrary paths or commands, runs C1 validation, and records structured audit events. C4 separately authenticates operator and C5 bearer credentials. The operator may plan and apply approved changes; C5 may read protected state, submit the exact recovery operation and retrieve its record. Lab credentials are distinct and private. The exporter reads monitoring history without management credentials or a Docker socket.

**Verification.** Phase 5 exercised missing or invalid authorization, role and origin rejection, stale plans and no-op behavior, and confirmed the managed-write count stayed at 125 during C4 checks. The lab bound C4 to loopback with no host port, and all seven tenant loopback probes to C4 were refused. The archived and live checks support this lab boundary. SSH local forwarding is documented for deployment with host-key verification and separate HTTP authentication. It was not exercised against a live SSH endpoint in Phase 5. [C6 contract](../../security/README.md) · [Phase 5 results](../../evidence/integration/phase5-run-01/acceptance.md)

## Method, results and limits

Phase 5 ran 224 Python tests with zero failures or skips, strict YANG validation and Prometheus checks. It executed scoped live C1–C6 checks, authenticated Grafana provisioning, one spine outage/restoration and a synthetic notification receipt on the real local receiver. It revalidated older packet evidence offline and reviewed the committed automated and manual recovery records. Simulated recovery tests exercise decision, timeout, failure and reconciliation paths separately from actual network measurements.

Sampled revision evidence cannot detect every transient out-of-band change between readbacks. Guarded recovery covers one approved IPv4 flow. Its isolation controls are scoped and complement the archived comprehensive cases. The lab demonstrates segmentation and role separation without claiming production-grade security. On this scope, the integrated design demonstrates overlapping tenant isolation, resilient forwarding, controlled changes and a verified exact recovery path.
