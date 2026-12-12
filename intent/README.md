# C1 — Intent

`teras-hub.yaml` is the single desired state of the network (ADR-001): the fabric
(spines s1–s2, leaf VTEPs l1–l3, links 1–6), the three tenants, the seven endpoint
attachments and the shared stateless access policy. C2 builds it, C3 enforces its policy,
C4 reconciles it and C5 repairs through it.

| Tenant | VLAN | VNI | IPv4 | IPv6 (proposal) | Endpoints |
|---|---|---|---|---|---|
| startup | 10 | 100 | 10.3.1.0/24 | fd00:4903:1::/64 | a1 (l1), a2 (l2) |
| research | 20 | 200 | 10.3.1.0/24 (shared) | fd00:4903:1::/64 (shared) | b1 (l1), b2 (l2) |
| bms (protected) | 30 | 300 | 10.3.2.0/24 | fd00:4903:2::/64 | sensor (l1), cctv (l3), door (l3) |

Reserved: underlay `10.3.0.0/24` (links 10.3.0.0–.23, VTEPs 10.3.0.101–.103), management `10.3.3.0/24`.
Access-port names (`eth3`+) are a proposal to confirm with C2.

`examples/` holds `good.yaml` and one `bad-*.yaml` per rule; each says in its first line what it breaks.

```bash
python3 automation/validate.py intent/teras-hub.yaml
```
