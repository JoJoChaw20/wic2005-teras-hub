# C2 tenant overlays

[The Mininet lab](../topology/README.md) calls [config.py](config.py) to build a separate userspace OVS `br-tenant` on each leaf. A native Linux VXLAN device sends to one fixed remote VTEP over UDP 4789. Each device is an untagged OVS access port, just like a tenant-facing port. OVS applies the local VLAN internally. The Linux device supplies the VNI.

| Leaf | Device | VLAN | VNI | Remote |
|---|---|---:|---:|---|
| l1 | vx100 | 10 | 100 | l2 · 10.3.0.102 |
| l1 | vx200 | 20 | 200 | l2 · 10.3.0.102 |
| l1 | vx300 | 30 | 300 | l3 · 10.3.0.103 |
| l2 | vx100 | 10 | 100 | l1 · 10.3.0.101 |
| l2 | vx200 | 20 | 200 | l1 · 10.3.0.101 |
| l3 | vx300 | 30 | 300 | l1 · 10.3.0.101 |

No tenant gateway or routed uplink joins the tenant bridge. Each tenant spans two leaves. Fixed peers and `nolearning` on the VXLAN devices avoid dynamic remote selection. Extending a VNI to more leaves would need a flooding and loop-prevention design.

See [host ports and addresses](../docs/architecture/ADDRESSING_PLAN.md) and [the A1 policy boundary](../topology/INTEGRATION.md). For read-back inspect both the OVS access tag and `ip -d link show vx100` in the relevant leaf. OVS alone cannot report a native device's tunnel settings.
