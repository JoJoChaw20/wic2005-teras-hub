# Architecture Decision Records

Create at least six ADRs, with at least one covering each C1–C6. These files record the group's design decisions and supporting evidence.

Suggested ownership:
- ADR-001 (C1): Yap Zhe Cheng — intent format and YANG schema.
- ADR-002 (C2): Sim Jing Jia — underlay and VXLAN tenant isolation.
- ADR-003 (C3): Cheong Li Hua — selected function and comparison approach.
- ADR-004 (C4): Yap Zhe Cheng — safe automation pipeline/API.
- ADR-005 (C5): Chaw Yen Hua — metrics and recovery strategy.
- ADR-006 (C6): Chaw Yen Hua — security threat and protection.
- ADR-007 (C7, Week 10 curveball): Cheong Li Hua — trustworthy service monitoring and safe automatic repair.

Record decisions when made. Do not backdate ADRs. If a decision changes, update its status and create a new ADR or superseding note rather than silently rewriting history.

The ADRs preserve the original design and record the implemented contracts where they differ. Use the [final Phase 5 acceptance matrix](../../evidence/integration/phase5-run-01/acceptance.md) for the verification scope and results.

## Design overview

The one-page design diagram shows how the six decisions fit together: the change path (ADR-001, ADR-004), the network fabric (ADR-002), access rules (ADR-003), monitoring and repair (ADR-005) and security (ADR-006).

![Teras Hub network design: change path, network fabric, access rules, monitoring and security](../architecture/design-review/teras-hub-topology.png)

The C2 topology on its own (links 1 to 6 and their subnets) is in [ADR-002](ADR-002.md).

[ADR-007](ADR-007.md) records the curveball's lab-proven monitoring gap, tenant-specific
HTTP identity/freshness decision and the fail-closed repair boundary without
rewriting ADR-001–006.
