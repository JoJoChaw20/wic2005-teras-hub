# Presentation outline and speaker notes

Use the allocation in [team responsibilities](TEAM_RESPONSIBILITIES.md). Confirm presentation length, slide count, and participation requirements with the official brief before assigning times or slides.

| Segment | Speaker notes and visual |
|---|---|
| Scenario and architecture | Explain why an IP address alone cannot identify the start-up or research endpoint. Show two spines, three leaf VTEPs and the three VLAN/VNI pairs. Point out the A1 OpenFlow stage and separate BMS segment. [Diagrams](architecture/ARCHITECTURE_OVERVIEW.md) |
| C1 and C4 | Walk through approved YAML, schema checks, desired and observed fingerprints, planning, locked apply and verification. Use the Phase 5 invalid/stale/no-op records to show the managed counter stayed at 125. |
| C2 and C3 | Show the surviving paths after the one-spine outage. Explain that both equal-cost next hops were restored. Present one metric for each direction of the comparison trade-off, and label the 2,684 cases as archived and independently revalidated. |
| C5 · Chaw Yen Hua | Show native A1 probes, 8080 A2 identity and expected 8081 denial. Explain history sequences and sampled revision checks. Walk from three distinct eligible failures to independent positive controls, exact protected restoration and one managed write. Show the operation ID, post-write results and original fingerprint. |
| C6 · Chaw Yen Hua | Explain loopback confinement, separate roles, intent allowlists, audit hygiene and the lack of a tenant management route. State what happened after disablement and how the same operation ID is used after an uncertain response. Identify SSH forwarding as documented. |
| Verification and close | Show the 224-test regression and scope of live acceptance. Use the two recorded recovery observations with their distinct time intervals. Finish with default-disabled behavior, the tested limitations and scoped cleanup. |

[Demonstration sequence](FINAL_DEMO.md) · [Evidence links and backup figures](EVIDENCE_INDEX.md)

## Likely questions

| Question | Short answer |
|---|---|
| How can both tenants use the same address? | Independent VLAN/VNI contexts select the tenant. An identity-bearing request confirms A1 reaches A2 and B1 reaches B2 on the same address. |
| Did ECMP double throughput? | The lab verified both next hops and reachability through the surviving spine. No concurrent flow distribution or throughput measurement was taken. |
| Did Phase 5 rerun the nftables experiment? | It independently revalidated the archived Ubuntu packet results. Its new live checks used integrated OpenFlow. |
| How do you separate a policy denial from a dead listener? | For the guarded check, A2 responds on an independent positive-control path while the monitored A1 path shows the expected denial. An absent listener fails the control. |
| Could a scrape retry trigger recovery? | Recovery counts distinct eligible probes in validated history tied to the same revision. The scheduler does not count Prometheus scrapes. |
| What if the recovery response is lost? | Look up the persisted operation ID. Ambiguous or failed operations halt rather than trigger a second write. |
| Does the dashboard prove recovery is enabled or disabled? | The banner is fixed. Authenticated C4 readback shows admission and the durable operation record shows what happened. |
| Was the system proven production-secure? | The evidence covers the scoped lab and isolated management services. SSH forwarding is documented; transient out-of-band drift remains a sampling limitation. |
