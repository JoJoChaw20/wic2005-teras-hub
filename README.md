# WIC2005 Mini-Project — Teras Hub

> Group project reference repository for the WIC2005 Programmable Networks mini-project.

## Project scenario

The team acts as the network engineering team for Teras Hub, a co-working building in Cyberjaya. The network must support separate tenants (a software start-up and a university research group) that may use overlapping IP addresses, alongside building-management systems (BMS) such as CCTV, door access and sensors. Tenant traffic must remain isolated, and tenants must not gain unauthorised access to BMS resources.

**Important:** Treat the lecturer's official mini-project brief as the source of truth. This repository is a planning scaffold; update it if the brief or lecturer feedback specifies different details.

## Group details

| Student ID | Member | Assigned component(s) | Ownership |
|---|---|---|---|
| 4919 | Sim Jing Jia | C2 | Underlay, topology, tenant overlays and isolation |
| 4903 | Cheong Li Hua | C3 | Traditional vs programmable implementation and comparison |
| 4982 | Yap Zhe Cheng | C1 + C4 | Intent/schema and safe automation pipeline |
| 5019 | Chaw Yen Hua | C5 + C6 | Monitoring, recovery and security |

### Network address allocation

The group uses the address block associated with the lowest student ID, **4903**:

- IPv4 allocation: `10.3.0.0/16`
- IPv6 allocation: `fd00:4903::/32`

Use canonical network notation (`10.3.0.0/16`, not `10.03.0.0/16`). The team must document the detailed subnet/VLAN/VNI allocation in `docs/architecture/ADDRESSING_PLAN.md` before implementation. Avoid assigning overlapping subnets across the underlay and tenant address spaces unless the design intentionally requires tenant overlap.

## Component requirements and ownership

### C1 — Intent with a schema (Yap Zhe Cheng, 4982)

- Define the desired network state in a structured intent file (for example YAML).
- Create a YANG model describing the supported configuration and constraints.
- Validate valid and invalid intent examples; show that invalid input is rejected before deployment.
- Document schema choices and validation evidence.

### C2 — Underlay and tenants (Sim Jing Jia, 4919)

- Build the physical/logical topology using the environment specified by the project brief (for example Mininet or containers).
- Implement the underlay and required primary/backup paths.
- Implement separate tenant overlays using VXLAN.
- Preserve the scenario's overlapping tenant IP requirement where specified.
- Demonstrate tenant-to-tenant isolation and restrictions between tenants and BMS.
- Provide topology, configuration, connectivity and failure-test evidence.

### C3 — One job, two ways (Cheong Li Hua, 4903)

- Select one function required by the brief (for example access control, failover or load balancing).
- Implement the same function using a traditional networking method and a programmable method (OpenFlow or P4, as appropriate to the brief).
- Test both implementations under comparable conditions.
- Compare measured results such as recovery time, packet loss, latency or throughput, as relevant.
- Explain the trade-offs and justify the recommended approach. Do not invent or estimate measurements.

### C4 — Safe change pipeline (Yap Zhe Cheng, 4982)

- Implement a pipeline that validates intent, plans changes, applies changes through the required API/interface, and verifies the resulting state.
- Demonstrate idempotency by safely rerunning the pipeline.
- Detect configuration drift or out-of-band/manual changes.
- Reject invalid changes before they are applied.
- Record command output, API responses and verification evidence.

### C5 — Monitoring and automatic recovery (Chaw Yen Hua, 5019)

- Collect at least two meaningful network measurements/metrics.
- Present the metrics in a readable dashboard or visualisation.
- Implement at least one automatic recovery/remediation action.
- Include safeguards (for example thresholds, cooldowns, bounded retries, or recovery verification) to avoid repeated or harmful actions.
- Demonstrate normal operation, fault detection, recovery and post-recovery verification.

### C6 — Security (Chaw Yen Hua, 5019)

- Identify relevant threats and assess likelihood/impact or another clearly explained risk method.
- Implement at least one security protection in the network or automation workflow.
- Demonstrate the protection with a positive/negative test.
- Document residual risks and limitations.

## Required project outputs — verify against the official brief

### Group deliverables

- [ ] GitHub repository link with source code, configurations, documentation and evidence.
- [ ] Reproducible README instructions: prerequisites, setup, run, test and cleanup.
- [ ] Technical report PDF (follow the official page limit and required sections).
- [ ] Recorded presentation (follow the official duration, participation and demo requirements).
- [ ] At least six Architecture Decision Records (ADRs), with at least one covering each C1–C6.
- [ ] Curveball problem analysis, automated fix, prevention check and evidence after the curveball is released.

### Individual deliverables

- [ ] Individual reflection in the format/page limit required by the brief.
- [ ] Peer contribution rating/form, completed individually.
- [ ] Each member can explain their own implementation and the overall integration.

## Suggested milestones

Use the dates in the lecturer's latest announcement/official brief; the following are planning checkpoints, not replacements for official deadlines.

- [ ] Agree on architecture, addressing and C3 function.
- [ ] Prepare design-review material and obtain feedback.
- [ ] Complete each component independently with documented interfaces.
- [ ] Integrate and test the full system.
- [ ] When the curveball is released: reproduce, diagnose, compare fixes, automate the chosen fix, and add a regression check.
- [ ] Freeze implementation, capture evidence, finish report/video/reflections, and verify submission links.

## Repository map

```text
.
├── README.md
├── .gitignore
├── docs/
│   ├── PROJECT_PLAN.md
│   ├── TEAM_RESPONSIBILITIES.md
│   ├── DEVELOPMENT_GUIDE.md
│   ├── architecture/
│   │   ├── ARCHITECTURE_OVERVIEW.md
│   │   └── ADDRESSING_PLAN.md
│   ├── adr/
│   │   ├── README.md
│   │   └── ADR-001-template.md ... ADR-006-template.md
│   └── report/
│       └── REPORT_OUTLINE.md
├── intent/                 # C1: intent examples and schema inputs
├── yang/                   # C1: YANG model
├── topology/               # C2: topology and underlay
├── overlays/               # C2: VXLAN and tenant configuration
├── comparison/             # C3: traditional and programmable variants
├── automation/             # C4: validate / plan / apply / verify
├── monitoring/             # C5: metrics and dashboard
├── recovery/               # C5: remediation logic
├── security/               # C6: risk assessment and protection
├── tests/                  # integration and regression tests
└── evidence/
    ├── c1/ ... c6/
    └── curveball/
```

## Working agreement

1. Each member owns their assigned component but must coordinate interfaces with the other owners.
2. Agree on shared topology, VLAN/VNI/subnet identifiers, API contract and file formats before implementation.
3. Work on separate branches; use pull requests for integration into `main`.
4. Commit small, meaningful changes. Do not commit generated caches, secrets, passwords, tokens or large temporary files.
5. Every claimed result must be supported by reproducible test output, logs, measurements or screenshots.
6. Record design decisions in `docs/adr/` when they are made, not retrospectively at the end.
7. Keep the root README and setup instructions updated whenever the run procedure changes.
8. Everyone should review and understand the integrated system, not only their own folder.

## AI-use declaration

Complete this declaration honestly in the final README/report according to the lecturer's policy. State which AI tools were used, for what tasks (e.g. brainstorming, explanation, code assistance, editing), what the team independently checked or modified, and how correctness was tested. Do not claim AI-generated code or results were independently implemented unless the team actually reviewed, understood and verified them.

## Status

This repository currently provides the project structure and planning templates. Replace placeholders with the team's actual design, implementation, test evidence and final decisions.
