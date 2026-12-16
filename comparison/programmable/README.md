# C3 — Programmable OpenFlow implementation

Implemented by the `openflow` adapter in [backends.py](../backends.py), using the shared [policy compiler](../policy.py). L1's private userspace OVS `br-policy` uses OpenFlow 1.3, secure fail mode, explicit directional output actions and table-miss drop. `br-tenant`, VXLAN and OSPF keep their C2 behavior.

See the [run instructions, mapping and ADR compatibility table](../README.md). OpenFlow remains ADR-003's integrated choice. This local disposable runner is not the future authenticated C4 change service; live C5 recovery remains disabled.
