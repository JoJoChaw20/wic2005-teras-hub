# C1 — YANG model

`teras-hub.yang` is the one compact model chosen in ADR-001. Rules it enforces:

| Rule | YANG statement |
|---|---|
| startup, research and bms all present; bms protected | `must` on `network` |
| Start-up and research keep their shared subnet | `must` on `network` |
| No other tenant uses the BMS subnet | `must` on `tenant` |
| Unique VNI and VLAN; VNI 1–16777215, VLAN 2–4094 | `unique`, `range` |
| Two spines; full leaf–spine mesh (every leaf links to every spine) | `must` with `count()` |
| Every leaf has a unique VTEP loopback | `must`, `unique "loopback"` |
| Links join a spine and a leaf, as /30s, each pair once | `leafref` + `must`, `pattern`, `unique "spine leaf"` |
| Endpoints attach to a leaf access port (eth3+), one endpoint per port | `leafref` + `must`, `pattern`, `unique "leaf port"` |
| Equal addresses allowed across tenants, never twice in one tenant | `must` with `count()` |
| Addresses only from 10.3.0.0/16 and fd00:4903::/32 | typedefs with `pattern` |
| Policy: default drop; rules only allow; same tenant only; involve the stage; ports only on tcp/udp; protocol matches family; unique descriptions | `enumeration`, `must`, `when`, `unique` |
| The block owner is 4903 | `pattern` |

Address arithmetic is not done in YANG: the semantic preflight in `automation/validate.py`
checks host bits, overlaps (including partial ones), reserved ranges, loopbacks vs links,
and that every endpoint sits inside its tenant's subnet and prefix.

```bash
pyang --strict yang/teras-hub.yang && echo CLEAN
pyang -f tree yang/teras-hub.yang
```
