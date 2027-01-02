# WIC2005 Teras Hub

Teras Hub is a programmable network for a co-working building in Cyberjaya. It carries three tenants: a software start-up, and a university research group that deliberately reuses the start-up's IPv4 and IPv6 addresses. The third is the building's own systems (BMS: CCTV, door access and sensors), which no tenant can reach. All network state comes from one validated intent file. A change service is the only writer, and it applies every change through check, plan, apply and verify. Live monitoring covers both service tenants, and one narrowly scoped automatic repair runs under strict safety limits.

**Status:** all components are complete and verified. On 28 December 2026 the code at `91a6cc7` passed the checks below. Later commits change documentation and evidence only. [Final verification evidence](evidence/final-2026-12-28/README.md)

- all 253 Python unit tests;
- strict YANG and intent validation;
- the one-command network rebuild;
- the automated curveball acceptance.

GitHub Actions runs the C1, C3 and C4 checks on every pull request and every push to `main`, and all pass.

## Team

| Member | Student ID | Owns | Decision records |
|---|---|---|---|
| Yap Zhe Cheng | 4982 | C1 intent and schema, C4 change pipeline | [ADR-001](docs/adr/ADR-001.md), [ADR-004](docs/adr/ADR-004.md) |
| Sim Jing Jia | 4919 | C2 underlay and tenant overlays | [ADR-002](docs/adr/ADR-002.md) |
| Cheong Li Hua | 4903 | C3 comparison, C7 curveball | [ADR-003](docs/adr/ADR-003.md), [ADR-007](docs/adr/ADR-007.md) |
| Chaw Yen Hua | 5019 | C5 monitoring and recovery, C6 security | [ADR-005](docs/adr/ADR-005.md), [ADR-006](docs/adr/ADR-006.md) |

Detailed responsibilities and interfaces between components are in [Team responsibilities](docs/TEAM_RESPONSIBILITIES.md).

## Team Agreement

Our team mainly communicates through WhatsApp to share progress, discuss technical issues and coordinate tasks. We also meet in person to review our work, conduct integration testing and resolve issues together.

When disagreements arise, we discuss the available options and consider their technical feasibility, experimental results and alignment with the project requirements. We aim to reach a consensus through discussion. If an agreement cannot be reached, we make the decision through a majority vote.

## Addressing

The group uses the address block of Cheong Li Hua (4903), the member with the lowest student ID: `10.3.0.0/16` and `fd00:4903::/32`.

| Tenant | IPv4 | IPv6 | VLAN | VNI | Leaves |
|---|---|---|---:|---:|---|
| Start-up (A) | `10.3.1.0/24` | `fd00:4903:1::/64` | 10 | 100 | l1, l2 |
| Research (B) | `10.3.1.0/24` | `fd00:4903:1::/64` | 20 | 200 | l1, l2 |
| BMS | `10.3.2.0/24` | `fd00:4903:2::/64` | 30 | 300 | l1, l3 |

Start-up and research share the same subnets on purpose; their separate VXLAN overlays keep them apart. Underlay links and tunnel endpoints are listed in the [addressing plan](docs/architecture/ADDRESSING_PLAN.md).

## Architecture

![Teras Hub design: change path, network fabric, access rules, monitoring and security](docs/architecture/design-review/teras-hub-topology.png)

The intent file (C1) describes the whole network. The change service (C4) validates it, reads the live devices, plans the difference, applies it and verifies the result. The fabric (C2) is two spines and three leaves running OSPF with equal-cost paths. Each tenant has its own VLAN and VXLAN overlay. OpenFlow rules at A1's port (C3) allow the approved TCP 8080 service and drop TCP 8081. Monitoring (C5) probes both tenants from inside their own namespaces and feeds Prometheus and Grafana. C5 can request one guarded repair through C4. Security controls (C6) restrict who may change the network and from where. More diagrams are in the [architecture overview](docs/architecture/ARCHITECTURE_OVERVIEW.md).

## Components

**C1 · Intent with a schema.** The approved network is [intent/teras-hub.yaml](intent/teras-hub.yaml). Our YANG model [yang/teras-hub.yang](yang/teras-hub.yang) checks it, followed by a Python preflight for rules YANG cannot express, such as overlapping subnets and every device address lying inside its tenant's subnet. Every accepted intent gets a SHA-256 fingerprint of its canonical JSON. Bad intent is rejected before anything reaches the network: the test suite rejects 37 invalid files, and the live C4 service refused invalid and unknown intents with zero device writes.

**C2 · Underlay and tenants.** [topology/](topology/) builds a Mininet fabric of two spines (s1, s2) and three leaves (l1–l3) with FRR OSPF and ECMP, so every leaf has a backup path. [overlays/](overlays/) maps each tenant to its own VLAN and VNI. Packet captures prove that start-up, research and BMS cannot reach each other: 812 checks and 67 captures, including outages of each spine and a link. A live spine outage kept same-tenant service up, and the full fabric was restored afterwards.

**C3 · One job, two ways.** The job is access control at A1's port on leaf l1. [comparison/](comparison/) builds the same IPv4/IPv6 policy twice: static nftables rules on a Linux bridge, and OpenFlow rules on Open vSwitch. Five alternating paired rounds (10 trials) passed 2,684 independently checked packet cases on both backends. OpenFlow is recommended. Both backends were equally correct, and OpenFlow's medians were equal or lower on every measure except IPv4 ping. C4 can also read back and own every compiled OpenFlow entry. [Results](evidence/c3/run-05/run/data/comparison.md)

**C4 · Safe change pipeline.** [automation/](automation/) is a REST change service, the only component that writes to the devices. Every change runs check intent → read devices → plan (shows the exact changes) → apply under a single writer lock → verify against the devices. Rebuilding from scratch makes 125 writes, and the second plan is empty, so running twice changes nothing. A stale intent or a hand change makes the device fingerprint differ from the plan, and the change is refused before any write.

**C5 · Monitoring and one automatic fix.** [monitoring/](monitoring/) probes services from inside the tenant namespaces and publishes the results through a Prometheus exporter. The Grafana dashboard shows:

- start-up round-trip time over IPv4 and IPv6;
- TCP 8080 service health;
- the expected TCP 8081 denial;
- research HTTP health and identity;
- how fresh each observation is.

Alerts go to a local receiver. [recovery/](recovery/) repairs exactly one fault: a missing IPv4 allow rule 10. It acts only after three distinct fresh failures, with every other rule intact and all safety checks passing. It makes one write through C4 and verifies traffic afterwards. Two recorded repairs each made one write and passed 17 checks before and 17 after.

**C6 · Security.** [security/](security/) lists eight threats (an outside attacker, an operator mistake, a leaked credential and more), each rated by impact. The controls are:

- separate operator and recovery credentials;
- loopback-only management services;
- allow-lists of devices, operations and approved intents;
- audit logs with redaction.

Live tests showed that unauthorized and spoofed requests were rejected with no writes. All seven tenant namespaces were refused access to the management service, and no credential appeared in any log.

**C7 · Curveball (Week 10).** Research users lost service while the dashboard stayed green, because monitoring only measured the start-up tenant. The fix adds research HTTP probes that require the B2 identity, with freshness checks and separate Up, Down and Unknown states. It adds alerts for Down and for missing evidence. C4 refuses any automatic repair while research health is not Up. A recurrence check in the pipeline refuses to start monitoring if any tenant is left unprobed or a probe points at the wrong tenant. See [ADR-007](docs/adr/ADR-007.md), the [curveball evidence](evidence/curveball/README.md) and the [Grafana screenshots](evidence/curveball/run-13-screenshots/README.md).

![Research Down while the start-up panels stay green](evidence/curveball/run-13-screenshots/02-b2-fault-down-dashboard.png)

## Design decisions

Each ADR records what was decided and why it matters, at least two real options, the evidence for the choice, and its cost and what would change it. The [ADR index](docs/adr/README.md) explains how they fit together.

| ADR | Decision | Options compared | Evidence |
|---|---|---|---|
| [001](docs/adr/ADR-001.md) C1 | One YANG model plus a preflight script checks one intent file, the single source of truth | Plain YAML checked by scripts; several linked YANG modules; one small YANG module | 37 invalid intents rejected; deterministic fingerprints |
| [002](docs/adr/ADR-002.md) C2 | Two-spine, three-leaf OSPF/ECMP fabric with a VXLAN overlay per tenant | Spine-leaf with VXLAN; two redundant switches; VLANs only | Spine and link outages with restored ECMP; isolation captures |
| [003](docs/adr/ADR-003.md) C3 | Access control built with nftables and with OpenFlow; OpenFlow recommended | Static nftables rules; OpenFlow on OVS | 10 paired trials, 2,684 packet cases, measured medians |
| [004](docs/adr/ADR-004.md) C4 | A small change service with read, plan, apply and verify in front of thin device adapters | Push scripts; direct device tools; change service | Empty second plan; stale and hand-changed state refused |
| [005](docs/adr/ADR-005.md) C5 | Prometheus and Grafana monitoring; repair only one approved missing rule | Repair one rule; periodically re-apply everything | Two guarded repairs, one write each, checks passed before and after |
| [006](docs/adr/ADR-006.md) C6 | Authenticated loopback-only management with separate roles and audit | Loopback service with SSH tunnel; HTTPS management network | Spoofed and unauthorized requests refused; tenant namespaces blocked |
| [007](docs/adr/ADR-007.md) C7 | Tenant-specific HTTP identity and freshness checks; repair refused unless research is Up | TCP checks per tenant; HTTP identity checks per tenant | Pre-fix reproduction; three passing automated acceptance runs |

## Run the project

**Requirements:** Docker Desktop in Linux-container mode (or Docker Engine on Ubuntu) and PowerShell 7 (`pwsh`). Run every command from the repository root. The lab runs in privileged containers with `--network none` and never changes the host network. On Ubuntu, add your user to the `docker` group, then run the same commands with `pwsh -NoProfile -File <script>`.

**No password or token is needed.** The repository contains no credentials. Each script generates its own random credentials when it starts. It keeps them in a private temporary file readable only by your user and deletes them during cleanup.

### 1. Rebuild the whole network from the repository

```powershell
pwsh -NoProfile -File scripts/rebuild.ps1
```

This command builds the lab images and creates the fabric from scratch. It applies the intent through C4, confirms that a second plan is empty and runs the traffic checks. Then it removes the lab. Expected result: `PASS rebuild: 85 changes, 125 writes, second plan empty`. Evidence goes to `.cache/c4-rebuild-<time>/`.

### 2. Validate the intent (C1) and the monitoring coverage (C7)

```powershell
docker run --rm --network none -v "${PWD}:/lab:ro" -w /lab teras-c3:dev sh -c 'python3 automation/validate.py intent/teras-hub.yaml && python3 automation/service_inventory.py intent/teras-hub.yaml'
```

Expected: `VALID` with fingerprint `ab9c0a022b4dc2a80cc1d29ce3da66a1ef09beb1a7c7c888c48b728c324e84a3`, then `PASS service inventory: 8 probes checked`. In the course YANG container, run the full C1 suite with `pyang --strict yang/teras-hub.yang` and `sh tests/run_c1_tests.sh`.

### 3. Run the unit tests

```powershell
docker run --rm --network none -v "${PWD}:/lab:ro" -w /lab teras-c3:dev python3 -B -m unittest discover -s tests -p 'test_c*.py'
docker run --rm --network none -v "${PWD}:/lab:ro" -w /lab teras-c3:dev sh -c 'python3 -B -m unittest discover -s recovery/tests && python3 -B -m unittest discover -s security/tests'
docker build -f monitoring/exporter/Dockerfile.live -t teras-c5-live:local .
docker run --rm --network none --user 0:0 -e PYTHONPATH=/lab:/lab/monitoring/exporter -v "${PWD}:/lab:ro" -w /lab --entrypoint python teras-c5-live:local -B -m unittest discover -s monitoring/tests
```

Expected: 90 C2/C3/C4 tests, 72 recovery tests, 22 security tests and 69 monitoring tests, all `OK`.

### 4. Test the fabric and tenant isolation (C2)

```powershell
$run = Join-Path $PWD (".cache/c2-" + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path "$run/data" | Out-Null
docker run --rm --network none --privileged -v "${PWD}:/lab:ro" -v "${run}/data:/evidence" teras-c2:clean sh tests/run_c2_tests.sh
python tests/check_c2_evidence.py $run
```

This runs the underlay, VXLAN and isolation checks through spine and link outages and restoration, then independently audits the packet captures. The interactive Mininet CLI is described in the [C2 guide](topology/README.md).

### 5. Run the C3 comparison

```powershell
$out = Join-Path $PWD ('.cache/c3-' + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path $out | Out-Null
docker run --rm --network none --privileged -v "${PWD}:/lab:ro" -v "${out}:/evidence" teras-c3:dev python3 -m comparison.run --evidence /evidence/data --rounds 5 --samples 10 --faults
python -B -m comparison.evidence "$out/data"
python -B -m comparison.summarize "$out/data"
```

This runs five alternating nftables/OpenFlow rounds, validates every packet case and prints the measured comparison table. The [C3 guide](comparison/README.md) has the full procedure.

### 6. Run the curveball acceptance (C7)

```powershell
pwsh -NoProfile -File scripts/run-curveball-acceptance.ps1
```

This command starts an isolated lab and the Prometheus and Grafana stack, then checks that research is Up over IPv4 and IPv6. It injects a B2-only TCP 8080 fault and waits for Down and the Down alert. Then it removes the fault and waits for Up. It stops the research worker and waits for Unknown and its alert. Finally it cleans up. Expected: `PASS Curveball acceptance`. Evidence goes to a new `evidence/curveball/run-12-automated/attempt-NN/` folder.

### 7. Run the guarded recovery check (C4, C5, C6)

```powershell
pwsh -NoProfile -File scripts/check-integration.ps1 -Image teras-c3:dev
```

This command removes approved rule 10 once and checks that C5 restores it through C4 with exactly one write. It then checks that recovery is refused once the monitoring worker fails. It also checks roles, origin restrictions and no-op behaviour. Evidence goes to `.cache/integration-<time>/`.

### 8. Live dashboard demonstration

[docs/FINAL_DEMO.md](docs/FINAL_DEMO.md) walks through the live demo step by step. It starts the lab and Grafana dashboard at `http://127.0.0.1:3300`. Sign in as `teras-admin` with the password the runbook generates; `Get-Content $env:C5_GRAFANA_PASSWORD_FILE` prints it in the same PowerShell session. It then enables guarded recovery, injects the rule-10 fault, shows the verified repair and cleans up. The monitoring and recovery runbooks are [Phase 3](recovery/PHASE_3_RUNBOOK.md) and [Phase 4](recovery/PHASE_4_RUNBOOK.md).

## Verified results

| Check | Result |
|---|---|
| Strict YANG (`pyang --strict`) and intent validation | Pass |
| C1 suite | 1 valid intent accepted, 37 invalid rejected, 4 fingerprint checks passed |
| Unit tests | 253 passed: 90 C2/C3/C4, 72 recovery, 22 security, 69 monitoring |
| Prometheus configuration and rule tests (`promtool`) | Pass, 8 rules |
| One-command rebuild | 85 changes, 125 writes, second plan empty ([evidence](evidence/final-2026-12-28/README.md)) |
| C3 comparison | 10 trials and 2,684 packet cases passed on both backends ([run 05](evidence/c3/run-05/README.md)) |
| Curveball acceptance | Down detected 10.3 s after the fault, alert 46.8 s; Up, Down, Unknown and both alerts confirmed ([attempt 03](evidence/curveball/run-12-automated/README.md)) |
| Guarded recovery check | Rule 10 restored with exactly 1 write, status `verified`, 17 checks passed before and 17 after; refused after monitoring-worker failure ([evidence](evidence/final-2026-12-28/README.md)) |
| Integrated C1–C6 acceptance | Every live integration check run in Phase 5 passed ([Phase 5 matrix](evidence/integration/phase5-run-01/acceptance.md)). The C3 comparison and the guarded repair have their own dedicated runs: [C3 run 05](evidence/c3/run-05/README.md) and the guarded recovery check above. |

All recorded evidence is listed in the [evidence index](docs/EVIDENCE_INDEX.md). Material for the report is in [docs/report/](docs/report/).

## Design scope

- Automatic repair covers exactly one fault, the missing IPv4 allow rule 10. Every other difference is refused and left for an operator to fix through C4.
- BMS has no service endpoint to probe. Its isolation is enforced by the overlays and verified by the C2 and C3 packet tests, and the coverage check records it as a deliberate exception.
- The lab exposes management on loopback only. Remote operators reach it through the SSH tunnel documented in the [security guide](security/README.md#remote-access-through-ssh).
- C4 detects hand changes when it reads the devices before each plan and apply. The C3 measurements describe this software lab, not hardware switches.

## AI use

This project used AI at **Level 3 (Open)**, as allowed by the mini-project brief and declared under the UM Ethical Use of AI Guidelines. The tools were **Claude** (Anthropic) and **Codex** (OpenAI). They helped in the following four areas for each decision:

### ADR-001: Intent and schema

- **Research:** YANG and preflight validation approaches.
- **Learning:** YANG, intent validation and deterministic fingerprinting.
- **Implementation:** Validation, semantic preflight and fingerprinting.
- **Testing:** Invalid-intent rejection, valid intent and fingerprint checks.

### ADR-002: Underlay and tenants

- **Research:** OSPF/ECMP fabrics, VLANs and VXLAN overlays.
- **Learning:** Mininet, FRR, OSPF, ECMP and VXLAN.
- **Implementation:** Topology, routing and tenant-overlay configuration.
- **Testing:** Outage, restoration, IPv4/IPv6 and tenant-isolation checks.

### ADR-003: Access-control comparison

- **Research:** nftables and OpenFlow policy implementations.
- **Learning:** Open vSwitch, OpenFlow and nftables behaviour.
- **Implementation:** Comparison backends and equivalent access policies.
- **Testing:** Paired policy, packet-case and performance trials.

### ADR-004: Safe change pipeline

- **Research:** Plan/apply workflows and device read-back.
- **Learning:** REST workflows, fingerprints, drift and stale plans.
- **Implementation:** Check, plan, apply and verify service.
- **Testing:** No-op, drift, stale-plan, zero-write and rebuild checks.

### ADR-005: Monitoring and recovery

- **Research:** Prometheus/Grafana monitoring and bounded automatic recovery.
- **Learning:** Metrics, alerts, freshness and guarded repair controls.
- **Implementation:** Monitoring, alerts and narrow rule-10 recovery.
- **Testing:** Monitoring, refusal, recovery and safety-limit checks.

### ADR-006: Security

- **Research:** Least-privilege management and tenant-isolation controls.
- **Learning:** Authentication, authorization, audit handling and network isolation.
- **Implementation:** Security validation, role separation and audit controls.
- **Testing:** Authorization, origin, isolation and zero-write refusal checks.

### Curveball (ADR-007): Research service monitoring

- **Research:** Tenant-specific HTTP identity, freshness and fail-closed repair evidence.
- **Learning:** Monitoring coverage, stale evidence, service identity and scoped health.
- **Implementation:** Research probes, dashboards, alerts and recurrence checks.
- **Testing:** Pre-fix reproduction, Down/Up/Unknown states, alerts and combined-fault refusal.

Team members reviewed, corrected and integrated AI-assisted code and documentation.

The team made every design decision recorded in the ADRs. All measurements, packet captures and test results come from our own lab runs. Each member can explain and defend the work they own, including any code that AI helped write. Git history shows who committed each change.
