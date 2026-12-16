# C3 — Traditional nftables implementation

Implemented by the `nftables` adapter in [backends.py](../backends.py), using the shared [policy compiler](../policy.py). A two-port unnumbered Linux bridge replaces only L1's A1 policy stage; a bridge-family forward chain filters both directions with default drop and counters.

See the [C3 run instructions and ADR compatibility table](../README.md). Live validation passed on the prepared Ubuntu VM: [run 04](../../evidence/c3/run-04/README.md) records five paired rounds with both backends and strict packet-evidence validation. Windows/WSL2's kernel still lacks `CONFIG_NF_TABLES_BRIDGE`, so reproduce both-backend tests in the compatible Ubuntu VM after its capability probe. No fallback to another firewall is automatic.
