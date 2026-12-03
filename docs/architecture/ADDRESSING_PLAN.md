# Addressing and Identifier Plan

> Draft only. Do not allocate detailed subnets/VLANs/VNIs until the group agrees.

## Group allocation

- Lowest student ID: `4903`
- IPv4 allocation: `10.3.0.0/16`
- IPv6 allocation: `fd00:4903::/32`

## Allocation table

| Segment / tenant | VLAN ID | VXLAN VNI | IPv4 subnet | IPv6 prefix | Gateway | Notes |
|---|---:|---:|---|---|---|---|
| Underlay | TBD | N/A | TBD | TBD | TBD | Transport only |
| Tenant A | TBD | TBD | TBD | TBD | TBD | Preserve required overlap |
| Tenant B | TBD | TBD | TBD | TBD | TBD | Preserve required overlap with Tenant A |
| BMS | TBD | TBD | TBD | TBD | TBD | Restrict tenant access |
| Management | TBD | TBD | TBD | TBD | TBD | Restrict access |

## Rules

- Use the assigned group block and document every subnet.
- Tenant A and Tenant B may intentionally use overlapping IP prefixes if required by the scenario; keep their forwarding domains separate.
- Do not accidentally overlap underlay and management networks.
- Record gateways, interface names, VLANs and VNIs consistently across intent, topology, tests and diagrams.
- Do not assume a VLAN ID and VNI need to have the same numeric value.
