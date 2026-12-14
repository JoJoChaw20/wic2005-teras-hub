# C2 handoff for C3 and C4

Use the [lab instructions](README.md) to reproduce the isolated C2 baseline. The [port map](../docs/architecture/ADDRESSING_PLAN.md) and [validated intent](../intent/teras-hub.yaml) define the boundary. The development lab starts with transparent A1 forwarding. This permits calibration and **does not enforce the C3 default drop**.

## Cheong Li Hua · C3

Keep the comparison inside L1. Both variants use the same physical sides, endpoints, addresses, MTU and underlay.

```text
a1:eth0 -- l1:eth3 -- [policy stage] -- policy-out == fabric-in -- br-tenant (access VLAN 10)
                                                                      |
                                                              vx100 to l2 / a2
```

- **OpenFlow 1.3** uses L1's userspace OVS `br-policy`. Resolve live ofports for `eth3` and `policy-out` through L1's private OVSDB. Use the management socket `unix:<lab.temp>/l1/br-policy.mgmt`. Install explicit outputs in both directions, a table-miss drop and secure fail mode. Remove standalone forwarding and any NORMAL fallback before connecting A1.
- **nftables** uses a Linux bridge in L1 with just `eth3` and `policy-out` and a bridge-family forward chain with drop policy. Replace only the policy stage while A1 is disconnected. Include nftables tools and verify bridge/netfilter kernel support in the comparison environment. This C2 image does not validate that backend.
- Use one backend at a time. Keep `fabric-in` as an access port on `br-tenant`. Never join `eth3` directly to the tenant bridge. Leave B, BMS, routed uplinks, tunnel peers and OSPF unchanged.
- Compile the same C1 rules for each backend. Match ingress, direction, address family, endpoints and protocol. Allow A1 → A2 TCP destination 8080 and the corresponding reverse traffic with source 8080. Include the specified ARP, ICMP and IPv6 neighbour discovery traffic. Deny 8081 and unlisted traffic. A source port alone cannot identify a valid reply. Record the limits of stateless rules.
- Prove both services work before filtering. For each variant show 8080 succeeds and 8081 fails over IPv4 and IPv6 with receiver captures and rule counters. Repeat with equal resources and warm-up, alternating order at least five times with C5 repair disabled. Separate activation time from steady performance. See [ADR-003](../docs/adr/ADR-003.md).
- C2 sends raw UDP markers to calibrate every receiver. A1's UDP calibration is intentionally unlisted in C3. Run the unrestricted baseline separately, then calibrate the integrated policy with permitted traffic and use counters plus captures to distinguish a policy drop from tenant separation. Keep C2's isolation tests intact.

## Yap Zhe Cheng · C4

1. Own one persistent lab lifecycle. The C2 CLI and test runner tear the lab down on exit. The temporary directory and namespace PIDs change each run. Reuse the live `Lab` object or provide equivalent scoped adapters. Never assume global FRR/OVS sockets.
2. Run C1 validation on the exact input and bind its canonical fingerprint to the plan. Use `topology.model.compile_plan`, `ospf_config`, `zebra_config` and `overlays.config` as desired-state inputs. C2 startup creates devices once. Calling it twice would duplicate resources.
3. Read actual state before and after changes. `Lab.state()` includes fabric addresses, detailed links, Linux routes and next hops, FRR configuration, neighbours and an OVS overview. Query the extra structured fields below for the owned configuration fingerprint. Exclude process paths, system-generated identifiers, counters, lifetimes, neighbour timers, learned MACs and computed routes. Monitor route health separately via `read_fabric(lab)`.
4. Follow [ADR-004](../docs/adr/ADR-004.md) for authenticated `GET /state`, read-only `POST /plan`, locked `POST /apply` and `GET /operations/{id}`. Reject stale intent or device fingerprints before writing. Use bounded adapters, reject unsupported changes and report partial failures. Bring up tenant access only after isolation and C3 policy are installed. The C2 debug runner bypasses this path and must stay separate.
5. Demonstrate an empty second plan, drift detection, invalid/stale rejection with no writes, safe partial failure, verified rollback/reapply and a rebuild through the service. Read back both IPv4 and IPv6 settings, run the overlap and isolation checks, and confirm the active C3 policy. Do not fingerprint raw `state.json` as a whole.

| Owned state | Read in the target namespace |
|---|---|
| Address, MTU, VXLAN ID, local/remote, nolearning and UDP 4789 | `Lab.cmd(node, "ip", "-j", "-d", "link", "show")` and `ip -j addr`. VXLAN is a Linux device. |
| OSPF cost, timers, network type, router IDs, passive ports, paths and Zebra group lifetime | `Lab.vty(node, "-c", "show running-config")` |
| Userspace bridge, access tag/mode, memberships and ofports | `Lab.ovs(leaf, ...)` with explicit Bridge, Port and Interface columns. VXLAN ports appear as system interfaces. |
| A1 policy | Read OpenFlow table, priority, cookie, matches and ordered actions or nftables table, chain and expressions. Exclude counters and transient handles. |

**C5/C6 coordination.** The test HTTP servers are temporary. Provide a persistent A2 service with identity `a2` and run the C5 probe from A1, since B2 shares the same IP. C5 may request rule 10 repair through C4 under its existing safeguards. OSPF alone reroutes around outages. Keep live recovery off until the C4 contract and C6 authorization are tested. C2 isolation evidence does not validate the management service or SSH tunnel.
