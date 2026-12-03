# Architecture Overview

> Status: Draft — complete this as a group before implementation.

## Scenario zones

- Tenant A: software start-up.
- Tenant B: university research group.
- BMS: CCTV, door access and sensors.
- Underlay: shared transport network connecting the required network devices.
- Overlay: tenant-specific logical networks, using VXLAN where required by the brief.

## Design diagram

Add the agreed diagram to this folder, for example `teras-hub-topology.drawio` and an exported `teras-hub-topology.png`.

## Traffic and security intent

Document:
- Which endpoints should communicate.
- Which endpoints must be isolated.
- Which services, if any, are explicitly shared.
- Which tenant-to-BMS paths must be denied.
- How the design handles overlapping tenant IP addresses.
- How primary/backup paths are selected.

## Component integration

Describe how:
- C1 intent represents the desired state.
- C2 implements the underlay and tenant overlays.
- C3 compares two implementations of one function.
- C4 validates, plans, applies and verifies changes.
- C5 monitors the network and requests safe remediation.
- C6 enforces and tests security controls.

## Open design questions

| Question | Decision / owner | Status |
|---|---|---|
| Exact topology and device count | C2 owner + team | Open |
| VLAN/VNI allocation | Team | Open |
| C3 function selection | C3 owner + team | Open |
| API contract for apply/verify | C1/C4 + C2 | Open |
| Monitoring metrics and thresholds | C5 + C2 | Open |
| Security enforcement point | C6 + C2 | Open |
