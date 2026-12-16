# Project Plan

## Purpose

This document is the team's shared checklist. The official WIC2005 mini-project brief and lecturer announcements take precedence if a requirement differs.

## C1–C6 completion tracker

| Component | Owner | Implementation status | Current evidence or repository location | Outstanding work |
|---|---|---|---|---|
| C1 — Intent and schema | Yap Zhe Cheng (4982) | Built and tested | [Intent](../intent/teras-hub.yaml), [YANG schema](../yang/teras-hub.yang), [validator](../automation/validate.py) and [validation evidence](../evidence/c1/README.md) | Verify that rejected changes leave devices unchanged once the C4 service is available. |
| C2 — Underlay and tenants | Sim Jing Jia (4919) | Standalone lab passed on Docker Desktop, including restoration after link 1, S1 and S2 outages. | [Run instructions](../topology/README.md), [evidence](../evidence/c2/README.md) and [handoff](../topology/INTEGRATION.md) | Reproduce manually and integrate C3/C4. Simultaneous ECMP traffic distribution remains unverified on WSL2. |
| C3 — One function, two ways | Cheong Li Hua (4903) | Both methods validated on the C2 network: five alternating paired rounds, 2,684 packet cases and the 812-check C2 regression passed. OpenFlow retained as the integration baseline. | [Implementation](../comparison/README.md), [paired results and recommendation](../evidence/c3/run-04/README.md) | Team review/manual reproduction and later C4-managed deployment with C5/C6. |
| C4 — Safe change pipeline | Yap Zhe Cheng (4982) | Controlled change service not yet built. The existing check stage uses C1. | [Pipeline plan](../automation/README.md) and [C1 validator](../automation/validate.py) | Implement live readback, plan, apply and verify. Demonstrate drift detection, idempotency and safe failure handling. |
| C5 — Monitoring and recovery | Chaw Yen Hua (5019) | Phase 1 monitoring complete. Phase 2 simulated recovery implemented and hardened. Merged into `main` through [PR #5](https://github.com/JoJoChaw20/wic2005-teras-hub/pull/5). | [Monitoring](../monitoring/README.md), [recovery](../recovery/README.md) and [test and demonstration evidence](../evidence/c5/README.md) | Verify the C2 probe path and the C4 change contract. Live automatic recovery remains disabled. |
| C6 — Security | Chaw Yen Hua (5019) | Validation-only management service built and locally tested. Committed on `feature/c6-management` and merged into `main` through [PR #6](https://github.com/JoJoChaw20/wic2005-teras-hub/pull/6). | [Management service](../security/README.md) and [local test evidence](../evidence/c6/README.md) | Deploy and test the documented SSH tunnel, verify C2 tenant isolation and BMS protection, and integrate with C4 when network-changing operations are available. |

- **C5 recovery scope.** The simulator can restore only IPv4 forward rule 10. Reply rule 11 must already be present and correct.
- **C6 service scope.** The host-loopback-only service uses bearer-token authentication, device and operation allowlists, C1 intent validation, and audit logging with secret redaction. SSH tunnel deployment is pending, and C4 network-changing operations are unavailable.
- **Overall integration.** End-to-end project integration is pending. Merge status reflects remote `main` at `efd070c`, checked on 14 December 2026.

## Group deliverables checklist

- [ ] Repository is reproducible from a clean environment.
- [ ] README includes prerequisites, setup, execution, testing and cleanup.
- [ ] Technical report follows the official brief's page limit and content requirements.
- [ ] Recorded presentation follows the official duration and participation requirements.
- [ ] Six or more ADRs are committed, with at least one for each C1–C6.
- [ ] Curveball is documented and fixed through the automation pipeline after release.
- [ ] All links and evidence are accessible to the lecturer.

## Individual deliverables checklist

| Member | Individual reflection | Peer rating | Presentation contribution |
|---|---:|---:|---:|
| Sim Jing Jia (4919) | [ ] | [ ] | [ ] |
| Cheong Li Hua (4903) | [ ] | [ ] | [ ] |
| Yap Zhe Cheng (4982) | [ ] | [ ] | [ ] |
| Chaw Yen Hua (5019) | [ ] | [ ] | [ ] |

## Team decisions to settle before implementation

- [ ] Confirm exact interpretation of the official address allocation rule.
- [ ] Agree on detailed IPv4/IPv6 subnet plan.
- [ ] Agree on topology and device naming.
- [ ] Agree on VLAN IDs, VXLAN VNIs and tenant/BMS mapping.
- [ ] Select the C3 function and define fair comparison conditions.
- [ ] Define the intent file and API contract shared by C1/C4/C2.
- [ ] Define monitoring metrics and recovery trigger shared by C2/C5.
- [ ] Define security boundary and test cases shared by C2/C6.
- [ ] Agree on integration dates and code review process.

## Weekly meeting notes

For each meeting, record date, attendees, decisions, blockers, action owner and due date. Keep decisions that affect architecture in ADRs as well.
