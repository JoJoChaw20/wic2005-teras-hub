# WIC2005 Mini-Project — Teras Hub

> Group project reference repository for the WIC2005 Programmable Networks mini-project.

## Project scenario

The team acts as the network engineering team for Teras Hub, a co-working building in Cyberjaya. The network must support separate tenants (a software start-up and a university research group) that may use overlapping IP addresses, alongside building-management systems (BMS) such as CCTV, door access and sensors. Tenant traffic must remain isolated, and tenants must not gain unauthorised access to BMS resources.

**Important:** Treat the lecturer's official mini-project brief as the source of truth. Update the project design and implementation if the brief or lecturer feedback specifies different details.

## Group details

| Student ID | Member | Assigned component(s) | Ownership |
|---|---|---|---|
| 4919 | Sim Jing Jia | C2 | Underlay, topology, tenant overlays and isolation |
| 4903 | Cheong Li Hua | C3 | Traditional vs programmable implementation and comparison |
| 4982 | Yap Zhe Cheng | C1 + C4 | Intent/schema and safe automation pipeline |
| 5019 | Chaw Yen Hua | C5 + C6 | Monitoring, recovery and security |

### Network address allocation

The group uses the address block of the member with the lowest student ID: **4903, Cheong Li Hua**.

- IPv4 allocation: `10.3.0.0/16`
- IPv6 allocation: `fd00:4903::/32`

| Range | Use | VLAN / VNI |
|---|---|---|
| `10.3.0.0/24` | Underlay: six /30 spine–leaf links (`10.3.0.0/30` … `10.3.0.20/30`) and VTEP loopbacks `10.3.0.101`–`103/32` | — |
| `10.3.1.0/24`, `fd00:4903:1::/64` | Start-up (A) **and** research (B), shared on purpose | A: 10 / 100 · B: 20 / 200 |
| `10.3.2.0/24`, `fd00:4903:2::/64` | Building systems (BMS), protected | 30 / 300 |
| `10.3.3.0/24` | Management, reserved (nothing built there; the change service runs on the host, ADR-006) | — |

IPv4 and IPv6 are both in scope. The full plan and the reasons are in [ADR-002](docs/adr/ADR-002.md); the machine-checked version is `intent/teras-hub.yaml`.

## Manually test C1–C3

On the prepared Windows PC, open PowerShell or VS Code's PowerShell terminal in this repository and run:

```powershell
.\scripts\open-c3.ps1
```

Follow the [C1–C3 manual testing guide](docs/architecture/C3_MANUAL_TEST.md) for intent validation, topology/routing checks, allowed/blocked traffic, nftables comparison, expected results and troubleshooting. At `mininet>`, enter **one command at a time** and wait for the prompt before entering the next; pasting multiple lines can send commands to a node's shell. The launcher uses the prepared Ubuntu VM source snapshot. Docker Desktop can stay closed.

## Component requirements and ownership

### C1 — Intent with a schema (Yap Zhe Cheng, 4982)

- Define the desired network state in a structured intent file (for example YAML).
- Create a YANG model describing the supported configuration and constraints.
- Validate valid and invalid intent examples; show that invalid input is rejected before deployment.
- Document schema choices and validation evidence.

**Status: built and tested.** Network file `intent/teras-hub.yaml`, model `yang/teras-hub.yang`, checker `automation/validate.py`, 37 invalid examples in `intent/examples/`, results in `evidence/c1/`. Decision: [ADR-001](docs/adr/ADR-001.md).

### C2 — Underlay and tenants (Sim Jing Jia, 4919)

- Build the physical/logical topology using the environment specified by the project brief (for example Mininet or containers).
- Implement the underlay with a backup path (two spines, OSPF + ECMP).
- Implement separate tenant overlays using VXLAN.
- Preserve the scenario's overlapping tenant IP requirement where specified.
- Demonstrate tenant-to-tenant isolation and restrictions between tenants and BMS.
- Provide topology, configuration, connectivity and failure-test evidence.

**C2 lab verified on Docker Desktop.** The [live results](evidence/c2/README.md) cover link 1 and each spine separately, including restoration of both equal-cost next hops. The WSL2 captures show one forwarding spine at a time. Simultaneous traffic sharing remains unverified. See [ADR-002](docs/adr/ADR-002.md) and the [C3/C4 handoff](topology/INTEGRATION.md).

### C3 — One job, two ways (Cheong Li Hua, 4903)

- Select one function required by the brief (for example access control, failover or load balancing).
- Implement the same function using a traditional networking method and a programmable method (OpenFlow or P4, as appropriate to the brief).
- Test both implementations under comparable conditions.
- Compare measured results such as recovery time, packet loss, latency or throughput, as relevant.
- Explain the trade-offs and justify the recommended approach. Do not invent or estimate measurements.

**C3 lab implementation and paired comparison passed.** The [C3 guide](comparison/README.md) maps the implementation to ADR-001–006 and documents the shared compiler, safe A1 admission and both adapters. [Run 04](evidence/c3/run-04/README.md) records five paired rounds on the Ubuntu VM, 2,684 independently checked packet cases and the 812-check C2 regression. Windows/WSL's kernel lacks nftables bridge support; use the prepared Ubuntu VM for both methods. C4-managed deployment and live C5 recovery remain pending.

### C4 — Safe change pipeline (Yap Zhe Cheng, 4982)

- Implement a pipeline that validates intent, plans changes, applies changes through the required API/interface, and verifies the resulting state.
- Demonstrate idempotency by safely rerunning the pipeline.
- Detect configuration drift or out-of-band/manual changes.
- Reject invalid changes before they are applied.
- Record command output, API responses and verification evidence.

**Status:** the change service is built: check → plan → apply → verify over a token-protected loopback API, with a single-writer lock, two fingerprints, rollback and a one-command rebuild. See the [C4 guide](automation/README.md) and [evidence](evidence/c4/README.md). Decision: [ADR-004](docs/adr/ADR-004.md).

### C5 — Monitoring and automatic recovery (Chaw Yen Hua, 5019)

- Collect at least two meaningful network measurements/metrics.
- Present the metrics in a readable dashboard or visualisation.
- Implement at least one automatic recovery/remediation action.
- Include safeguards (for example thresholds, cooldowns, bounded retries, or recovery verification) to avoid repeated or harmful actions.
- Demonstrate normal operation, fault detection, recovery and post-recovery verification.
- Alert email (optional, ADR-005): _not set yet; add the address here._

### C6 — Security (Chaw Yen Hua, 5019)

- Identify relevant threats and assess likelihood/impact or another clearly explained risk method.
- Implement at least one security protection in the network or automation workflow.
- Demonstrate the protection with a positive/negative test.
- Document residual risks and limitations.

Run and test the validation-only C6 management service using the [C6 instructions](security/README.md).

## Decision records

| ADR | Decision | Owner |
|---|---|---|
| [ADR-001](docs/adr/ADR-001.md) | One shared, checked network description is the source of truth (C1) | Yap Zhe Cheng (4982) |
| [ADR-002](docs/adr/ADR-002.md) | Separate private networks for each tenant, over a network with a backup path (C2) | Sim Jing Jia (4919) |
| [ADR-003](docs/adr/ADR-003.md) | One access rule set, built two ways and measured (C3) | Cheong Li Hua (4903) |
| [ADR-004](docs/adr/ADR-004.md) | Check, plan, apply through a service, and verify against the real devices (C4) | Yap Zhe Cheng (4982) |
| [ADR-005](docs/adr/ADR-005.md) | Show live network health and automatically fix one approved missing rule (C5) | Chaw Yen Hua (5019) |
| [ADR-006](docs/adr/ADR-006.md) | Keep tenants apart and protect how changes are made (C6) | Chaw Yen Hua (5019) |

One-page design diagram: [`docs/architecture/design-review/teras-hub-topology.png`](docs/architecture/design-review/teras-hub-topology.png).

## How to check and run

### Check the network file (C1)

Inside the course tools container (Docker image built from the Week 8 `yanglab` container):

```bash
pyang --strict yang/teras-hub.yang
python3 automation/validate.py intent/teras-hub.yaml
sh tests/run_c1_tests.sh
```

The same checks run automatically on every pull request (`.github/workflows/c1-check.yml`).

### Run the C2 development lab

Follow the [Docker build and test instructions](topology/README.md). The disposable lab uses a transparent A1 policy stage for the C2 baseline. To check the recorded output without Docker, run `python tests/check_c2_evidence.py evidence/c2/run-03` from the repository root.

### Rebuild the whole network

One command, from the repository root with Docker Desktop running (Linux containers):

```powershell
powershell -File scripts/rebuild.ps1
```

On Linux or macOS use `sh scripts/rebuild.sh`. It builds the lab images, starts empty nodes and cables, and lets C4 build the whole network from `intent/teras-hub.yaml` through plan and apply. It then checks that a second plan is empty and runs the tenant traffic checks. Output goes to `.cache/c4-rebuild-<time>/`. The full C4 suite is in the [C4 guide](automation/README.md).

### Tool versions

| Tool | Version | Used for |
|---|---|---|
| pyang | 2.7.1 | Checking the YANG model (C1) |
| yanglint (libyang) | 2.1.30 in the course container; Ubuntu 24.04 package in CI | Checking the network file against the model (C1) |
| Python | 3 (with PyYAML 6.0.2) | Checker and preflight (C1) |
| Mininet, FRR and OVS | 2.3.0, 8.4.4 and 3.3.9 | C2 namespaces, routing and userspace switching on the recorded Ubuntu 24.04 image |

_Other components add their tools here (FRR, OVS, Mininet, Prometheus, Grafana, …) as they are built._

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
│   │   ├── ADDRESSING_PLAN.md
│   │   └── design-review/      # one-page design diagram (PNG, PDF)
│   ├── adr/
│   │   ├── README.md
│   │   └── ADR-001.md ... ADR-006.md
│   └── report/
│       └── REPORT_OUTLINE.md
├── .github/workflows/      # C1 check on every pull request
├── intent/                 # C1: teras-hub.yaml + examples/ (good and 37 invalid)
├── yang/                   # C1: teras-hub.yang
├── topology/               # C2: topology and underlay
├── overlays/               # C2: VXLAN and tenant configuration
├── comparison/             # C3: traditional and programmable variants
├── automation/             # C1 validate.py; C4 change service in automation/c4/
├── monitoring/             # C5: metrics and dashboard
├── recovery/               # C5: remediation logic
├── security/               # C6: risk assessment and protection
├── tests/                  # run_c1_tests.sh, test_fingerprint.py; integration tests later
└── evidence/
    ├── c1/ ... c6/
    └── curveball/
```

## Working agreement

**Meeting times:** _to be filled in by the team._
**How disagreements are settled:** _to be filled in by the team._

1. Each member owns their assigned component but must coordinate interfaces with the other owners.
2. Agree on shared topology, VLAN/VNI/subnet identifiers, API contract and file formats before implementation.
3. Work on separate branches; use pull requests for integration into `main`.
4. Commit small, meaningful changes. Do not commit generated caches, secrets, passwords, tokens or large temporary files.
5. Every claimed result must be supported by reproducible test output, logs, measurements or screenshots.
6. Record design decisions in `docs/adr/` when they are made, not retrospectively at the end.
7. Keep the root README and setup instructions updated whenever the run procedure changes.
8. Everyone should review and understand the integrated system, not only their own folder.

## AI use

**C2 — Sim Jing Jia (4919) · Level 3 (Open)**

I used ChatGPT mainly to check and debug the C2 lab. It helped me brainstorm ways to restore both ECMP paths after a link failure and explained why OSPF neighbours could return to the FULL state while Linux still showed only one next hop. I also used it for help editing the network configuration and fixing packet capture errors in the test scripts.

I reran the live test suite on my laptop and reported a mismatch in the packet counts. The coding agent corrected the offline checker and verified my run using the unchanged captures. The [C2 evidence record](https://github.com/JoJoChaw20/wic2005-teras-hub/blob/feature/c2-topology/evidence/c2/README.md) documents the original runs and their limitations.

## Status

- Design: ADR-001 to ADR-006 agreed and recorded in `docs/adr/`.
- C1 intent validation is built and tested.
- C2 passed the standalone lab suite. C3 passed five paired nftables/OpenFlow rounds and the C2 regression; see [results and recommendation](evidence/c3/run-04/README.md).
- The C4 change service is built and builds the C2 network with the C3 OpenFlow policy from the intent. [Run 02](evidence/c4/README.md) passed all 20 unit tests, the one-command rebuild and 17 safety checks through the API on Docker Desktop.
- C5 monitoring and hardened simulated recovery are built and merged into `main`. Live automatic recovery remains disabled.
- C6's host-only validation service is built and merged into `main`. Its integration with the C2 lab and network-changing operations remains pending.
- End-to-end integration is pending. See the [project plan](docs/PROJECT_PLAN.md) for owners, evidence and outstanding work.
