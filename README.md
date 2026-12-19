# WIC2005 Teras Hub

Teras Hub is a programmable network for a co-working building in Cyberjaya. It separates a start-up and a university research group that deliberately use the same IPv4 and IPv6 addresses. It also isolates building-management systems (BMS) such as CCTV, door access and sensors. The project demonstrates controlled change, live monitoring and narrowly scoped automatic recovery in a dedicated lab.

**Integration checkpoint:** all six components passed scoped Phase 5 acceptance on the feature branch, with 224 Python tests passed, zero failures and zero skips. [Final acceptance matrix](evidence/integration/phase5-run-01/acceptance.md)

## System and ownership

| Component | Responsibility and source | Assigned owner |
|---|---|---|
| C1 | Validate the approved YAML intent with YANG and semantic checks. [Intent](intent/teras-hub.yaml) · [Schema](yang/) | Yap Zhe Cheng (4982) |
| C2 | Build the two-spine, three-leaf OSPF fabric and VLAN/VXLAN tenant overlays. [Topology](topology/) · [Overlays](overlays/) | Sim Jing Jia (4919) |
| C3 | Compile and compare nftables and OpenFlow access policy. OpenFlow is the integrated backend. [Comparison](comparison/) | Cheong Li Hua (4903) |
| C4 | Read, plan, serialize, apply, verify and audit managed changes. [Change service](automation/) | Yap Zhe Cheng (4982) |
| C5 | Collect genuine A1 namespace probes, expose metrics, and evaluate or request guarded recovery through C4. [Monitoring](monitoring/) · [Recovery](recovery/) | Chaw Yen Hua (5019) |
| C6 | Validate management intent requests, authenticate separate roles and restrict the management interface. [Security](security/) | Chaw Yen Hua (5019) |

Start-up and research share `10.3.1.0/24` and `fd00:4903:1::/64` on VLAN/VNI `10/100` and `20/200`. BMS uses `10.3.2.0/24` and `fd00:4903:2::/64` on `30/300`. The OpenFlow policy at A1 allows the approved TCP 8080 path and drops TCP 8081. C4 alone writes managed configuration. C6 supplies the authentication boundary, and Grafana sends notifications to a local receiver. [Architecture diagrams](docs/architecture/ARCHITECTURE_OVERVIEW.md) · [Addressing](docs/architecture/ADDRESSING_PLAN.md) · [ADRs](docs/adr/)

## Reproduce the lab

Run these commands from the repository root. Use PowerShell and Docker Desktop in Linux-container mode for the demonstrated Windows workflow. The C4 lab uses Mininet, FRR and OVS inside a dedicated privileged container. The monitoring services use the existing unprivileged Compose deployment. For C1, use the course tools environment with Python, PyYAML, pyang and yanglint.

```sh
pyang --strict yang/teras-hub.yang
python3 automation/validate.py intent/teras-hub.yaml
sh tests/run_c1_tests.sh
```

To build and check the C4-managed topology through the normal intent pipeline, run:

```powershell
powershell -File scripts/rebuild.ps1
```

A rebuild checks for an empty second plan and runs traffic checks before stopping the disposable lab. Use the [C2 guide](topology/README.md) for the standalone topology and the [C3 guide](comparison/README.md) for the recorded Ubuntu comparison procedure.

For a persistent monitoring demonstration, start the [Phase 3 lab](recovery/PHASE_3_RUNBOOK.md) and its optional Grafana stack from the same PowerShell session. Browse to **http://127.0.0.1:3300**, sign in as **teras-admin** using the generated password file, and open **Teras Hub | Network Operations**. The dashboard shows dual-stack RTT, verified A2 service, expected TCP 8081 denial, freshness and history. Its recovery-disabled header is fixed dashboard copy. Use authenticated C4 status and operation output for actual admission state.

C4 listens on lab loopback port `8767` and separates the operator and C5 credentials. The separate validation-only C6 service uses loopback port `8766`. [C4 access](automation/PHASE_2BC.md) · [C6 access and documented SSH forwarding](security/README.md)

The Phase 3 observer reads validated history and protected C4 state without submitting changes. The [final demonstration guide](docs/FINAL_DEMO.md) uses the Phase 4 lab to enable guarded recovery explicitly, exercise the approved IPv4 rule-10 fault once, verify the restoration, disable recovery, and remove the dedicated resources. Use the named project cleanup in the linked runbooks.

## Evidence and limits

[Final technical report material](docs/report/FINAL_TECHNICAL_MATERIAL.md) · [Evidence index](docs/EVIDENCE_INDEX.md) · [Presentation notes](docs/PRESENTATION_NOTES.md) · [Submission checklist](docs/PROJECT_PLAN.md)

The Phase 5 spine outage confirmed surviving paths and restoration of equal-cost next hops. Simultaneous ECMP traffic distribution and throughput were not measured. The comprehensive packet comparison is archived and independently revalidated; the current integration run exercised scoped live isolation controls. Management authorization and loopback isolation were tested in the lab. SSH forwarding is documented and was not live-tested in Phase 5. The two successful recovery runs are individual observations. Sampled readback can miss transient out-of-band changes between samples, and guarded recovery is limited to the exact approved missing rule 10.
