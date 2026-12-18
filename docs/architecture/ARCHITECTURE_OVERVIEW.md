# Teras Hub architecture

[Approved intent](../../intent/teras-hub.yaml) · [Address and port details](ADDRESSING_PLAN.md) · [Final integration evidence](../../evidence/integration/phase5-run-01/acceptance.md)

## Network and tenant traffic

```mermaid
flowchart TB
    S1["s1 · spine"] --- L1["l1 · VTEP .101"]
    S1 --- L2["l2 · VTEP .102"]
    S1 --- L3["l3 · VTEP .103"]
    S2["s2 · spine"] --- L1
    S2 --- L2
    S2 --- L3
    A1["A1 · start-up"] --- OF["L1 OpenFlow policy stage"]
    OF --- L1
    B1["B1 · research"] --- L1
    SENSOR["Sensor · BMS"] --- L1
    L2 --- A2["A2 · start-up"]
    L2 --- B2["B2 · research"]
    L3 --- BMS["CCTV and door · BMS"]
    L1 -. "VXLAN 100 and 200" .- L2
    L1 -. "VXLAN 300" .- L3
```

Six routed IPv4 /30 links run OSPF area 0. Each leaf can reach the other VTEPs over two equal-cost paths. The Phase 5 outage confirmed surviving forwarding and restoration of both next hops. The test scope did not include simultaneous path distribution or throughput. The VXLAN overlays carry tenant IPv4 and IPv6 over that underlay.

| Segment | VLAN / VNI | IPv4 / IPv6 |
|---|---|---|
| Start-up | 10 / 100 | `10.3.1.0/24` / `fd00:4903:1::/64` |
| Research | 20 / 200 | `10.3.1.0/24` / `fd00:4903:1::/64` |
| BMS | 30 / 300 | `10.3.2.0/24` / `fd00:4903:2::/64` |

A1/B1 and A2/B2 reuse addresses across different segments. The A1 policy stage admits approved flows toward its own tenant and preserves the expected TCP 8081 denial. BMS has its own VLAN/VNI and no tenant gateway. Management uses loopback rather than a tenant attachment; the management reservation has no interface in the C2 lab.

## Control and management paths

```mermaid
flowchart LR
    I["C1 approved YAML and YANG validation"] --> P["C4 read · plan · apply · verify"]
    I --> C["C3 policy compiler"]
    C -->|"Ordered OpenFlow entries"| P
    O["Operator credential"] -->|"Loopback plan / apply"| P
    R["C5 restricted credential"] -->|"Loopback protected recovery"| P
    A["C6 role checks and audit"] -.-> P
    M["C6 validation-only API"] -->|"Validate approved catalog intent"| I
    P ==>|"Only managed device writer"| N["C2 FRR / OVS substrate"]
    N -. "Actual state readback" .-> P
```

C4 stores intent and observed fingerprints, serializes writers, rechecks drift before a change, and records verification. The general operator API and narrow C5 recovery contract have separate authorization. The C6 validation-only API has no device write path. The lab management API has no host port or tenant route. SSH forwarding is an optional documented deployment procedure.

## Monitoring and recovery paths

```mermaid
flowchart TD
    A["A1 namespace probes · IPv4 / IPv6"] --> H["Validated history · freshness and generation"]
    H --> X["Read-only exporter"] --> P["Prometheus"] --> G["Grafana"]
    G -->|"Local notifications only"| W["Notification receiver"]
    H --> E["C5 revision-attested decision"]
    R["Bracketed C4 readbacks"] --> E
    E -->|"Observation-only mode"| O["Log decision"]
    E -->|"Guarded and explicitly enabled"| F["Three eligible failures · positive controls · isolation"]
    F -->|"Refusal when evidence or safeguards fail"| O
    F -->|"Named protected request"| J["C4 durable operation ID and locked revalidation"]
    J ==>|"One exact rule-10 restoration"| N["OpenFlow policy"]
    N --> V["Fresh configuration and traffic verification"]
    V -->|"Pass"| S["Verified operation"]
    V -->|"Failed or uncertain"| T["Halt and reconcile original operation ID"]
```

Tenant probes check reachability, RTT, TCP handshake, endpoint identity and expected denial. Prometheus and Grafana display observations. C5 decisions use validated probe history and C4 readback. Guarded mode requires independent evidence before and after the write, preserves rule 11 and IPv6, and uses the original correlation ID after an uncertain response. The fixed Grafana header has no admission authority. [Observation contract](../../recovery/PHASE_3.md) · [Guarded contract](../../recovery/PHASE_4.md)
