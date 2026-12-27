# C4 — Safe change pipeline (ADR-004)

Owner: Yap Zhe Cheng (4982) · [ADR-004](../docs/adr/ADR-004.md) · [C2 handoff](../topology/INTEGRATION.md) · [Evidence](../evidence/c4/README.md)

C4 is the only way the network is configured. It owns one live lab, takes the
checked network file (C1) as the only input, and builds or changes the network in
four steps: **check → plan → apply → verify**. A rebuild from nothing uses the
same path as any small change.

## What it does

| Step | What happens | Safety rule |
|---|---|---|
| 1. Check | `validate.py` (C1): YANG + preflight on a private snapshot. C3's `check_supported` and C2's `compile_plan` must also accept it. | Invalid → `422`, zero device writes. The client picks an intent **name** from a list fixed at start-up, never a path. |
| 2. Plan (`POST /plan`) | Reads every managed object from the devices and compares it with what the intent says. Returns the ordered list of changes. | Read-only. Records two fingerprints: the intent (C1 canonical hash) and the observed configuration. |
| 3. Apply (`POST /apply`) | Takes the single-writer lock, re-checks both fingerprints, then writes in ADR order: fabric → tunnels → A1 policy → tenant admission. | Stale intent or changed devices → `409`, zero writes. Plans are single-use. A second writer gets `409 writer_busy`. |
| 4. Verify (`GET /operations/{id}`) | Reads everything back until it matches the intent, and checks OSPF neighbours and ECMP routes (C2's `read_fabric`). | Any failure → undo the writes already made, in reverse, then prove the devices are back to the planned-from fingerprint. |

A1 is never exposed to unchecked policy: before any policy write C4 closes A1's
leaf port (L1 `eth3`), writes the flows, reads them back, and only then re-opens it.
The flows are written as one OpenFlow bundle (`ovs-ofctl --bundle replace-flows`):
OVS applies the whole batch or, if any flow is rejected, none of it.

Every plan and operation is also saved as JSON (`--store`, default `/tmp/teras-c4/store`).
After a restart, `GET /plans/{id}` and `GET /operations/{id}` still answer from that
history. A plan from an earlier run shows as `expired` and is refused (`409 plan_expired`),
because the lab it was made against no longer exists.

### What C4 manages

| Phase | Device objects (read back and compared) |
|---|---|
| Fabric | `ip_forward`/`rp_filter`; fabric port address, MTU 1500, up; leaf loopback; FRR `router ospf` and per-interface OSPF lines (`vtysh show running-config`) |
| Tunnels | `br-tenant` (netdev, standalone, OpenFlow13); `vx100/200/300` (VNI, local, remote, port 4789, no learning) with MTU 1450 and IPv6 off; access ports with VLAN tag; leaf tenant ports MTU 1450, IPv6 off |
| Policy (A1, L1) | `policy-out`/`fabric-in` veth; `br-policy` (netdev, **secure**, OpenFlow13) with `eth3` and `policy-out`; `fabric-in` on `br-tenant` VLAN 10; every C3 OpenFlow entry (cookie, priority, match, actions) compared with `ovs-ofctl diff-flows` |
| Admission | Leaf tenant ports up |

Not compared (they change on their own): counters, durations, learned MACs,
neighbour timers, computed routes, ofport numbers, process paths. Routes are
checked separately by the OSPF/ECMP verification. Extra objects of a kind C4 owns
(an unknown `vx*` device, OVS bridge or port, or OSPF stanza) are reported and
removed. Anything else on the host is left alone.

Not changed by C4 (the *substrate*): nodes, cables, tenant endpoints and their
addresses, and the FRR/OVS daemons themselves. An intent that would need those
to change is refused with `needs_physical_change`; rebuild instead.

## API

Loopback only (`127.0.0.1` or `::1`, default port 8767). Every request uses
`Authorization: Bearer <token>` with C6 token validation. C4 derives the role from
the credential. An enrolled C5 recovery credential can read a three-field state
summary. The operator uses the routes below. See [Phase 2A](PHASE_2A.md) for the
permission matrix, ownership, credential options, and evidence procedure.

| Method and path | Body | Result |
|---|---|---|
| `GET /state` | – | Managed readback, both fingerprints, `in_sync` |
| `POST /plan` | `{"intent": "baseline"}` | Plan ID, ordered changes, fingerprints, `drift` flag |
| `POST /apply` | `{"plan_id": "plan-…"}` | Operation: steps, writes, verification, rollback |
| `GET /plans/{id}`, `GET /operations/{id}` | – | Stored plan or operation |

Built-in intent names: `baseline`, `invalid-example`, `no-ipv6-service`
(baseline without rules 20/21, used to show a real change and its revert).

**C5 recovery.** The general plan and apply routes remain operator-only.
See [Phase 2B and 2C](PHASE_2BC.md) for the separate rule-10 API, authorization,
durable operation records and live refusal behavior.
The [Phase 4 lab contract](../recovery/PHASE_4.md) describes the separate live
opt-in, protected deadline and pre- and post-operation checks.

## Run it

All commands run as root inside the lab image `teras-c3:dev` (built from
`topology/Dockerfile` then `comparison/Dockerfile`). From the repository root in PowerShell:

```powershell
# One command: build images, rebuild the whole network from the intent, keep evidence in .cache/
powershell -File scripts/rebuild.ps1

# Full C4 suite: unit tests + rebuild + every ADR-004 check through the HTTP API
$out = Join-Path $PWD ('.cache/c4-' + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path $out | Out-Null
docker run --rm --network none --privileged -v "${PWD}:/lab:ro" -v "${out}:/evidence" teras-c3:dev sh tests/run_c4_tests.sh /evidence/data 2>&1 | Tee-Object -FilePath "$out/run.txt"
```

Keep a lab running and use the API by hand (two terminals):

```bash
docker run --rm -it --name teras-c4 --network none --privileged -v "$PWD:/lab:ro" teras-c3:dev bash
# inside the container
read -r -s -p 'Management token: ' TERAS_HUB_MANAGEMENT_TOKEN; export TERAS_HUB_MANAGEMENT_TOKEN
python3 -m automation.c4 serve --build
# second terminal: docker exec -it teras-c4 bash, then use curl with the token on 127.0.0.1:8767
```

`--inject-failure KIND[:N]` (test only) makes the Nth write of one kind fail once,
to show rollback. It is printed at start-up and shown in `GET /state`. The demo also
uses a test-only delay on one apply so that a second, real apply arrives while the
first holds the lock.

## Monitoring and ADR-007 (C7)

`serve --build --monitor` starts the C5/C7 probe workers inside the lab's
namespaces after the baseline is built: A1 → A2 (start-up) and B1 → B2
(research, HTTP 200 + identity `b2`). C4 stays the only network writer; the
monitors only read. Before starting them, C4 checks every probe against the
validated intent (`service_inventory.py`): source and destination must be
attachments of the probe's tenant, the probed address must be the destination's
address in the intent, the address must be unique within that tenant, and the
expected HTTP identity must be the destination host. Tenants share addresses
(ADR-002), so a probe is identified by tenant, hosts and address together. Any
mismatch refuses to start monitoring, before the lab is created.

It also enforces coverage: every tenant in the intent must have a live service
probe or be listed in `UNMONITORED` with a reason. Today BMS is that exception
(no defined BMS service to probe; its isolation is tested by the C3 packet matrix
and C5 recovery controls). A new tenant without a probe, or an exception left
behind after a probe is added, fails the check. Check by hand:

```sh
python3 automation/service_inventory.py intent/teras-hub.yaml
```

This is C4's recurrence check for the curveball: the original fault was a
dashboard measuring the wrong tenant's path.

## Files

| File | Role |
|---|---|
| `validate.py` | Step 1 (C1): YANG + preflight + canonical fingerprint; a `yanglint` timeout is a clean failure |
| `service_inventory.py` | ADR-007: every monitoring probe checked against the validated intent; every tenant probed or a recorded exception |
| `c4/model.py` | Intent → managed objects, ordering, delta |
| `c4/driver.py` | Reads and writes through C2's scoped `lab.cmd/ovs/vty`; counts every write |
| `c4/engine.py` | Plan, lock, fingerprints, apply, verify, rollback |
| `c4/substrate.py` | Starts nodes, cables, endpoints and empty FRR/OVS daemons (C2 `Lab` subclass); bounded namespace commands |
| `c4/service.py` | HTTP API; role taken from the credential (C6 token checks) |
| `c4/auth.py` | Separate operator and C5 recovery credentials |
| `c4/deadline.py` | One deadline for protected device work |
| `c4/protected_recovery.py`, `c4/guarded_recovery.py` | C5's rule-10-only recovery path: admission, research-health and control checks, single guarded write |
| `c4/recovery_store.py` | Durable request correlation for recovery operations |
| `c4/demo.py` | Every ADR-004 check through the API, with evidence files |
| `../tests/test_c4_*.py` | 63 tests on fake networks (CI: `c4-check`): engine 29, protected recovery 12, HTTP acceptance 8, service inventory 14 |

## Limits

- OpenFlow only. C3's nftables variant is not managed by C4 (OpenFlow is the
  integration baseline after C3's comparison). Adding it would mean one more resource
  kind; it could only be tested on the Ubuntu VM, because the WSL2 kernel lacks nftables bridge support.
- One lab, one process. Mininet namespaces belong to the process that created them
  (C2's design), so if the service stops, the lab stops with it. Plan and operation
  history is kept on disk; the network is rebuilt through C4 in about 20 s.
- Rollback returns to the state the plan was made from, which can include earlier
  drift. This is deliberate: rollback undoes only C4's own writes. The next plan
  shows any remaining drift so it is repaired through the pipeline, not silently.
- BMS has no live service probe (recorded exception). If CCTV or door access
  stopped answering, the dashboard would not show it; only C3/C5 isolation checks cover BMS.
- The service inventory checks the probe definitions against the intent; it does
  not deploy them. Probe code and the intent still change in separate files, and
  this check (run at `--monitor` start-up and in CI) is what keeps them aligned.
- The demo's concurrency check slows the first apply's first write by 3 s (test hook)
  so the second apply reliably arrives while the lock is held.
