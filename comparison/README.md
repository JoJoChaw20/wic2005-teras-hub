# C3: one access policy, two implementations

Owner: Cheong Li Hua (23004903). Both adapters implement the A1 access-control experiment from ADR-003 on C2's existing topology. This is a disposable development runner, equivalent in lifecycle to the C2 debug runner. Normal managed deployment still requires the C4 authenticated, single-writer service; C3 does not replace it. The [integration review](../docs/architecture/C3_INTEGRATION_REVIEW.md) records the check against the latest remote implementation and remaining cross-component work.

## Current validation boundary

The image is `teras-c3:dev`, derived from `teras-c2:clean`: OVS 3.3.9, OpenFlow 1.3, FRR 8.4.4, Mininet 2.3.0 and nftables 1.0.9. **Both backends passed five paired rounds on Ubuntu kernel 6.8.0-155-generic**, with 2,684 independently validated packet cases. The C2 regression passed 812 checks. See [run 04 and the measured recommendation](../evidence/c3/run-04/README.md). OpenFlow remains the integration baseline. Windows/WSL2's kernel still lacks bridge-family nftables support; use the dedicated Ubuntu VM for both-backend runs.

The [current-source follow-up, run 05](../evidence/c3/run-05/README.md), also passed five alternating paired rounds on revision `c98938a`: 10 trials and 2,684 independently checked packet cases. It includes the current service-readiness code and reports fixed-schedule HTTP latency, ping RTT/loss, and rule-install/admission timings.

Use a compatible Linux VM/host to reproduce both-backend tests and measurements. Run the capability probe there first; a package installation is insufficient. Detailed results and measurement scope are recorded in [C3 evidence](../evidence/c3/README.md). The [implementation plan](../docs/architecture/C3_IMPLEMENTATION_PLAN.md) records the original review and acceptance gates.

## Build and run from PowerShell

For the prepared Ubuntu VM on this PC, use [the manual walkthrough](../docs/architecture/C3_MANUAL_TEST.md) and `scripts/open-c3.ps1`. It opens an interactive C3 lab with policy and service listeners active. The Docker Desktop commands below apply only when that host's Linux kernel supports the requested backend.

Start Docker Desktop in Linux-container mode. Use the repository root:

```powershell
docker build --progress=plain -f topology/Dockerfile -t teras-c2:clean topology
if ($LASTEXITCODE -ne 0) { throw 'C2 build failed' }
docker build --progress=plain -f comparison/Dockerfile -t teras-c3:dev comparison
if ($LASTEXITCODE -ne 0) { throw 'C3 build failed' }

# Isolated capability check; does not change a host firewall table.
docker run --rm --network none --privileged -v "${PWD}:/lab:ro" teras-c3:dev python3 -m comparison.environment
```

On a supported kernel, run the complete comparison. Each variant gets a fresh lab, with alternating order in five paired rounds. The first round also exercises link 1, S1 and S2 outages and restorations for both variants.

```powershell
$out = Join-Path $PWD ('.cache/c3-' + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path $out -ErrorAction Stop | Out-Null
docker run --rm --network none --privileged -v "${PWD}:/lab:ro" -v "${out}:/evidence" teras-c3:dev python3 -m comparison.run --evidence /evidence/data --rounds 5 --samples 10 --faults 2>&1 | Tee-Object -FilePath "$out/run.txt"
if ($LASTEXITCODE -ne 0) { throw "C3 failed; inspect $out" }
python -B -m comparison.evidence "$out/data"
if ($LASTEXITCODE -ne 0) { throw 'Evidence verification failed' }
python -B -m comparison.summarize "$out/data"
```

For an OpenFlow-only integration check on the current machine, add `--backend openflow --rounds 1 --samples 2 --faults` to the runner instead of the complete-comparison arguments above. Validate it using:

```powershell
python -B -m comparison.evidence "$out/data" --minimum-rounds 1 --allow-single-backend
```

This command exercises an OpenFlow-only integration diagnostic. Use the complete comparison command above for both backends. Every requested backend must complete for a comparison result to be accepted. Preserve each output directory and its exit status. Do not run other benchmarks concurrently with measured trials.

## How the implementation fits the ADRs

| ADR | Preserved contract | C3 implementation |
|---|---|---|
| 001 | One validated YAML/YANG intent and canonical hash | Validate a private snapshot before namespace creation; compile both backends from its ordered rules. Unsupported attachment/layout changes are rejected in pure preflight. No schema or address changes. |
| 002 | Existing fabric, six links, tenants, VXLAN and OSPF ownership | Optional `Lab.start(policy_stage=...)` admission hook; C2's default debug mode remains transparent. Only A1's two-port stage changes; `fabric-in` stays access VLAN 10. C3 never adjusts routes. |
| 003 | Stateless nftables bridge versus OpenFlow13 at the same stage | Shared `Entry` model, explicit outputs/default deny, equivalent directional matches, packet tests and alternating trials. OpenFlow remains the integrated choice; no speed winner is assumed. |
| 004 | Thin adapters behind a future authenticated change service | `Stage.read/diff/verify/export` and checked no-op `apply` are local adapter building blocks. They are not a live reconciliation API, rollback service or writer lock. Drift stops admission; new-policy deployment requires a fresh gated lab. |
| 005 | Only missing IPv4 forward rule 10 may be repaired through C4 | Logical IDs 10/11/20/21 preserved with stable cookie/comment mappings. Runner starts no recovery process and records experiment mode with live recovery off. C3 does not enable or implement autonomous repair. |
| 006 | Tenant/VNI isolation and host-only authenticated management | No tenant-exposed management listener; Unix OVS sockets remain private. Both service identities, all ordered endpoint pairs and both families are checked. C3 filtering does not replace C2 segmentation or C6 token checks. |

## Policy and admission details

`comparison/policy.py` expands the validated policy into ordered backend-neutral entries. The adapters resolve live namespace addresses/MACs and OVS ofports rather than using global sockets or assuming ofport 1. Rule ID and physical subentry are stored in cookies `0xc300<RULE:04x><PART:04x>` or nft comments `c3:RULE:PART`. Rule 10 currently has one physical entry. The table-miss drop has its own cookie. Source MAC binding supplements the declared IP/direction matches; it is not proof against a host spoofing the complete allowed tuple and does not add a MAC field to C1.

A1's link is created administratively down in C3 mode. The hook installs and reads back default deny and all allows before explicit `admit()`. Exceptions leave A1 down. OpenFlow13 modification commands complete before readback; no OpenFlow14 bundles are used. There is no NORMAL/FLOOD fallback on the policy bridge. `br-tenant` keeps its original VLAN switching behavior.

ARP is limited to the endpoint pair. IPv6 rules 34/35 expand into endpoint echo request/reply and targeted NS/NA handling, including solicited-node multicast, observed link-local addresses, and DAD from `::` only to an endpoint's own target. ND requires code 0 and hop limit 255. RA and redirects are not allowed. nftables 1.0.9 uses the NS/NA target's transport-header bit range (64,128), constrained by ICMPv6 type, instead of newer named target syntax.

Transport rules remain stateless: reverse traffic matches ingress, endpoint addresses, MAC and source port 8080, not a verified existing connection. Non-atomic fragments are rejected. IPv6 atomic fragments (offset zero, no more-fragments flag) are treated like ordinary traffic; both backends passed these cases in run 04. Ordinary IPv6 hop-by-hop parsing is also tested. Exhaustive extension chains and malformed headers are outside the tested scope. Do not claim a general-purpose firewall or production security.

## Readback and evidence

OpenFlow readback uses OVS's normalized `diff-flows` against the rendered file, checking cookies, matches, priorities and actions, plus bridge membership/fail mode and current ofports. nftables saves normalized kernel JSON after its checked transaction and detects later changes to ordered expressions, chain configuration or membership; handles/counters are excluded from comparisons. Independent live packet validation of both backends passed on Ubuntu in run 04. The adapters export semantic mappings only after successful readback and verification.

Each live trial calibrates persistent A2/B2 services and both 8080/8081 listeners before filtering in a separate unrestricted lab. Filtered trials exercise cold ARP/ND, overlapping A/B identities, same-tenant pings, MTU, crafted TCP/UDP/ARP/ND, spoofed endpoints, wrong ingress, tags, fragments, and cross-tenant/BMS non-delivery. Seven endpoint captures contain unique markers with positive controls. Raw policy counters must record drops. The offline checker independently parses PCAP records and rejects incomplete captures, missing controls or mismatched counts.

Timing separates installation/readback, admission to first usable service, and steady HTTP request samples. HTTP wall timings include curl and namespace-command overhead; curl time_total is recorded separately. Fault timings are software observations. Full paired measurement and the measured recommendation are complete in run 04, with current-source revalidation in run 05. Managed C4/C5/C6 integration is recorded in the [Phase 5 acceptance](../evidence/integration/phase5-run-01/acceptance.md) and [Curveball acceptance](../evidence/integration/readback-retry-run-03/README.md).

Measurement suite 2 makes the controls explicit: fixed endpoint MACs (only in C3/calibration labs), fixed TCP source ports, `--warmup 5` requests per family, and `--interval 0.25` seconds between the scheduled starts of `--samples` requests. Each family gets the same `samples * interval` request window in both variants. Only in-window workloads enter the comparison, and `measurements.json` is preserved for every trial. The manifest records cgroup CPU/memory/cpuset limits; avoid concurrent workloads when comparing performance.

The summary includes compilation, policy-stage setup, rendering, policy installation/readback, preparation, admission-to-service, request wall time, curl `time_total`, ping RTT and packet loss. Raw observations and start-time deviations are retained. Suite 1's old install timer included stage construction, so its numbers are not directly interchangeable with suite 2's separated fields. Descriptive spread is not a claim of statistical significance or hardware speed.
