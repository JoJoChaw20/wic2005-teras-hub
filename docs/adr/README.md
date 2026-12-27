# Architecture Decision Records

Each record explains one design decision for Teras Hub. Every ADR answers four questions:

1. What was decided, and why it matters to Teras Hub.
2. Which options were considered (at least two real ones).
3. What was chosen, and the evidence: a measurement, a test, a deliberate failure or a source.
4. What it costs, and what would make us change it.

Each ADR was committed when its decision was made, so Git history shows when. Later implementation results are added as dated sections and revision entries; original decisions are never silently rewritten.

## Index

| ADR | Component | Owner | Decision |
|---|---|---|---|
| [ADR-001](ADR-001.md) | C1 Intent with a schema | Yap Zhe Cheng (4982) | One intent file, checked by one YANG model and a Python preflight, is the single source of truth. |
| [ADR-002](ADR-002.md) | C2 Underlay and tenants | Sim Jing Jia (4919) | A two-spine, three-leaf OSPF/ECMP fabric gives every leaf a backup path. Each tenant gets its own VLAN and VXLAN overlay, so start-up and research can share addresses. |
| [ADR-003](ADR-003.md) | C3 One job, two ways | Cheong Li Hua (4903) | Access control is built with static nftables rules and with OpenFlow on Open vSwitch, then measured. OpenFlow is recommended: equal correctness, equal or lower medians on every measure except IPv4 ping, and C4 readback. |
| [ADR-004](ADR-004.md) | C4 Safe change pipeline | Yap Zhe Cheng (4982) | A small REST change service checks, reads, plans, applies under one writer lock and verifies. It is the only writer, so a second run changes nothing and hand changes are refused. |
| [ADR-005](ADR-005.md) | C5 Monitoring and one automatic fix | Chaw Yen Hua (5019) | Prometheus and Grafana show live service health. The only automatic repair restores the exact missing IPv4 allow rule 10, behind strict safety checks. |
| [ADR-006](ADR-006.md) | C6 Security | Chaw Yen Hua (5019) | Management is authenticated and loopback-only, with separate operator and recovery roles, allow-lists and redacted audit logs. |
| [ADR-007](ADR-007.md) | C7 Week 10 curveball | Cheong Li Hua (4903) | Tenant-specific HTTP checks with identity and freshness make research health visible. Repair is refused unless research is Up, and a pipeline check enforces that every tenant is monitored. |

## How the decisions fit together

![Teras Hub network design: change path, network fabric, access rules, monitoring and security](../architecture/design-review/teras-hub-topology.png)

- **Change path (ADR-001, ADR-004):** every change starts from the validated intent and reaches the devices only through C4.
- **Network (ADR-002, ADR-003):** the fabric and overlays carry the tenants, and the OpenFlow rules at A1's port enforce the approved access policy.
- **Operations (ADR-005, ADR-007):** monitoring watches both service tenants. The one automatic repair goes back through C4 and only when all evidence is healthy.
- **Protection (ADR-006):** authentication, roles and loopback confinement protect the change path itself.

ADR-007 extends ADR-001 to ADR-006 without replacing them. The C2 link and subnet diagram is in [ADR-002](ADR-002.md). Verification results for all components are in the [Phase 5 acceptance matrix](../../evidence/integration/phase5-run-01/acceptance.md) and the [main README](../../README.md#verified-results).
