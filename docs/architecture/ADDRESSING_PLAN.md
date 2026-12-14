# Teras Hub addressing and identifiers

C2 implements the [C1 intent](../../intent/teras-hub.yaml) and [ADR-002](../adr/ADR-002.md). The lowest member ID, 4903, gives the group blocks `10.3.0.0/16` and `fd00:4903::/32`. The intent remains the machine-readable source. No new addresses are required for C3 or C4.

## Routed fabric

`10.3.0.0/24` is a reservation containing six separate IPv4 point-to-point networks and three /32 loopbacks. Each leaf takes the first usable address, each spine the second. The six links have MTU 1500, OSPF area 0 and cost 10 in each direction.

| Link | Subnet | Leaf port | Leaf IP | Spine port | Spine IP |
|---:|---|---|---|---|---|
| 1 | 10.3.0.0/30 | l1 eth1 | 10.3.0.1 | s1 eth1 | 10.3.0.2 |
| 2 | 10.3.0.4/30 | l1 eth2 | 10.3.0.5 | s2 eth1 | 10.3.0.6 |
| 3 | 10.3.0.8/30 | l2 eth1 | 10.3.0.9 | s1 eth2 | 10.3.0.10 |
| 4 | 10.3.0.12/30 | l2 eth2 | 10.3.0.13 | s2 eth2 | 10.3.0.14 |
| 5 | 10.3.0.16/30 | l3 eth1 | 10.3.0.17 | s1 eth3 | 10.3.0.18 |
| 6 | 10.3.0.20/30 | l3 eth2 | 10.3.0.21 | s2 eth3 | 10.3.0.22 |

The leaf router IDs and VXLAN endpoints are `l1 lo 10.3.0.101/32`, `l2 lo 10.3.0.102/32` and `l3 lo 10.3.0.103/32`. Spine router IDs reuse S1's `10.3.0.2` and S2's `10.3.0.6`. An ID remains fixed even when its corresponding interface goes down. The management reservation `10.3.3.0/24` has no C2 interface. C6 runs on host loopback.

## Isolated tenant segments

| Segment | IPv4 | IPv6 | Access VLAN | VNI | Participating leaves |
|---|---|---|---:|---:|---|
| Start-up A | 10.3.1.0/24 | fd00:4903:1::/64 | 10 | 100 | l1, l2 |
| Research B | 10.3.1.0/24 | fd00:4903:1::/64 | 20 | 200 | l1, l2 |
| BMS | 10.3.2.0/24 | fd00:4903:2::/64 | 30 | 300 | l1, l3 |

All seven endpoints use `eth0`, MTU 1450 and the listed static addresses. No tenant gateway, inter-tenant routing, management attachment, Internet uplink, DHCP or DNS is configured. Each port belongs to exactly one tenant. An address alone cannot identify A or B.

| ID | Attachment | Tenant | IPv4 | IPv6 |
|---|---|---|---|---|
| a1 | l1 eth3 via policy stage | A | 10.3.1.10/24 | fd00:4903:1::10/64 |
| b1 | l1 eth4 | B | 10.3.1.10/24 | fd00:4903:1::10/64 |
| sensor | l1 eth5 | BMS | 10.3.2.10/24 | fd00:4903:2::10/64 |
| a2 | l2 eth3 | A | 10.3.1.20/24 | fd00:4903:1::20/64 |
| b2 | l2 eth4 | B | 10.3.1.20/24 | fd00:4903:1::20/64 |
| cctv | l3 eth3 | BMS | 10.3.2.20/24 | fd00:4903:2::20/64 |
| door | l3 eth4 | BMS | 10.3.2.30/24 | fd00:4903:2::30/64 |

L1's unnumbered `policy-out` ↔ `fabric-in` veth carries only A1's traffic. The VLAN 10 access port on `br-tenant` is `fabric-in`. L1's `eth3` belongs solely to the policy stage. See [the C3/C4 handoff](../../topology/INTEGRATION.md) for the two permitted implementations at that boundary.
