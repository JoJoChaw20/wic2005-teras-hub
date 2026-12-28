# C3 implementation and integration plan

Draft for Cheong Li Hua (4903), reviewed against `main` at `80a09e9` on 15 December 2026. This is a proposed implementation, not a claim of completed C3 tests. The official course brief still takes precedence; it is not present in this checkout.

## Existing implementation and verified starting point

| Component | What is implemented | Consequence for C3 |
|---|---|---|
| C1 | YAML intent, YANG schema, semantic checks, canonical fingerprint, valid/invalid fixtures and CI | Consume the existing policy and rule IDs. Validate before mutations. |
| C2 | `topology/c2_lab.py`: Mininet namespaces, private FRR/OVS per fabric node, native VXLAN, two spines/three leaves/seven endpoints | Reuse `Lab`, its namespace commands, private sockets and cleanup. |
| C2 policy boundary | A separate, transparent userspace OVS `br-policy` on A1 inside L1 | Replace/configure only this stage; it currently permits traffic. |
| C3 | ADR-003 and two README placeholders | Neither backend nor comparison runner exists yet. |
| C4 | C1 validation stage and documented API design | Live plan/apply/readback service is absent. Offer callable C3 adapters for its future integration; do not invent a second management service. |
| C5 | Standalone exporter/Prometheus/Grafana demo; guarded recovery simulator | Demo probes do not traverse C2. Live recovery is disabled. Keep it disabled during C3 experiments. |
| C6 | Authenticated host-loopback validation service, allowlists and audit tests | This is not a live C3 write API. Tenant/network and SSH integration still need testing. |

Review validation performed:

- Nine C2 model unit tests passed locally.
- `python -B tests/check_c2_evidence.py evidence/c2/run-03` passed: 812 checks, seven phases, 67 PCAP files. This verifies the saved run, not a new live run on this machine.
- Native Windows fingerprint test could not run because `yanglint` is absent. The subsequent Linux-container run passed the fingerprint tests and baseline YANG/semantic validation, retaining fingerprint `ab9c0a022b4dc2a80cc1d29ce3da66a1ef09beb1a7c7c888c48b728c324e84a3`. Do not weaken validation to accommodate Windows.
- Built `teras-c2:clean` locally with Docker Engine 28.0.1 and the unchanged C2 Dockerfile. Verified exact package versions for both OVS packages, FRR and Mininet against the teammate's recorded versions below.
- The disposable container successfully negotiated OpenFlow 1.3 with L1's private `br-policy` management socket. The live full-topology smoke check passed namespace separation, OSPF FULL peers, two equal-cost next hops per directed remote-leaf route, six successful VTEP ping directions and observed ICMP crossing a spine. The complete seven-phase live suite was not rerun.
- Environment evidence: `.cache/c3-review/environment-20261215-215319/` (`run.txt`, `versions.json`, `openflow13.txt`, `state.json`, smoke captures). Build log: `.cache/c3-review/c2-build.txt`. These local ignored files are not committed test evidence. Mininet emitted its resource-limit warning; do not treat these timings as hardware benchmarks.

C2's saved run demonstrates both installed next hops after restoration and forwarding on either surviving spine. Simultaneous ECMP traffic distribution remains unproven. C3 must not turn those observations into a load-sharing or hardware-performance claim.

## Fixed integration boundary

```text
A1 eth0 -- L1 eth3 -- [C3 stage] -- policy-out == fabric-in -- br-tenant/VLAN 10
                                                                  |
                                                            vx100 to L2/A2
```

The OpenFlow stage uses `br-policy`; the traditional stage uses a two-port Linux bridge in L1. Both contain only `eth3` and `policy-out`. Keep `fabric-in` in `br-tenant` as access VLAN 10. Do not connect `eth3` directly to `br-tenant`.

Preserve every address, VLAN/VNI, tunnel, MTU and FRR setting from C2. A/B intentionally share addresses: always run service probes from A1 or B1's actual namespace and verify response identity. An HTTP request from the host to `10.3.1.20` cannot establish which tenant answered.

Do not change `overlays.config.bridge_commands()` globally to secure mode: `br-tenant` intentionally uses normal VLAN switching. Apply secure mode only to the C3 OpenFlow policy bridge.

## Setup and version checks

Build the existing C2 image from the repository root:

```powershell
docker build --progress=plain -f topology/Dockerfile -t teras-c2:clean topology
```

The teammate's recorded packages include OVS `3.3.9-0ubuntu0.24.04.1`, FRR `8.4.4-1.1ubuntu6.8` and Mininet `2.3.0-1.1`; all matched in the local build. OpenFlow **1.3** is the configured wire protocol, not a separate package. Pass `-O OpenFlow13` explicitly to policy commands. The local image configuration ID is `sha256:c03ddf20e5f087685dc3b6a3c94d796196f46e23b39d58188e1c0e7f52cb460f`; the Ubuntu base digest recorded by the build is `sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391`.

Ubuntu package repositories and `ubuntu:24.04` are mutable. A rebuild is not automatically an exact reproduction. Save the image ID/base digest, `dpkg-query` output, kernel, Docker version and OVS version. If OVS differs, stop the exact-version claim and check availability of the recorded packages; do not silently substitute or compile a different OVS into the baseline.

During implementation add a C3 Dockerfile derived from the verified C2 image, installing `nftables` and the chosen measurement tool. Check versions again: installing extra packages must not silently replace the matched OVS/FRR packages. Use the same C3 image for both backends. Verify Linux bridge creation and a temporary bridge-family nftables chain in a disposable namespace. Installing `nft` alone does not prove kernel support.

Use a dedicated privileged Linux container with `--network none`, read-only repository mount and a fresh writable evidence directory, following C2's documented model. No Windows Mininet/FRR/OVS installation is needed. Preserve existing evidence directories.

## Implementation layout and ownership

Proposed new files, not existing commands:

| Location | Responsibility |
|---|---|
| `comparison/policy.py` | Pure shared policy model, supported-feature checks, deterministic logical-to-physical rule mapping |
| `comparison/programmable/openflow.py` | Render/install/read/verify only the policy bridge flows |
| `comparison/traditional/nftables.py` | Render/install/read/verify only the owned Linux bridge/table |
| `comparison/run.py` | One lab lifecycle, readiness, mode selection and guaranteed cleanup |
| `comparison/probes.py` | Persistent identity services, traffic cases and packet evidence |
| `comparison/benchmark.py` | Balanced trials and raw result collection |
| `comparison/Dockerfile` | C3 tools layered on the verified C2 image |
| `tests/test_c3_policy.py`, `tests/run_c3_tests.sh` | Pure compiler tests and explicit privileged integration gate |
| `evidence/c3/<fresh-run>/` | Versions, hashes, policies, counters, captures, raw results and run manifest |

Use `feature/c3-access-control` for implementation. This draft does not create a branch, commit, push or modify the network implementation.

Expose bounded adapter methods such as `render`, `read`, `diff`, `apply`, `verify`, `close`; take the live `Lab` and validated snapshot explicitly. Use argument arrays and checked subprocess results. Do not construct shell commands from intent values. Resolve live port numbers and private sockets on every new lab instance.

## Admission and backend lifecycle

The current `Lab.start()` brings links up and creates a transparent stage before finishing endpoint setup. Calling it and then adding rules leaves an initial unrestricted interval. A production-style C3 start therefore needs a small, optional policy-stage hook in C2:

1. Keep the default C2 development behavior and existing runner unchanged.
2. In C3 mode create the A1 attachment gated down from creation. Refactor link creation narrowly if necessary; a callback after `Lab.start()` is too late.
3. Create the chosen policy stage with both physical sides disconnected/down. Default deny must be installed before endpoint admission/address setup can emit packets.
4. Validate and compile the exact intent snapshot, discover ports, install the complete policy, and read it back. Reject missing/unexpected ports, unsupported features or foreign permissive state.
5. Admit A1, allow bounded neighbour readiness, then verify allowed/denied traffic. On error keep A1 gated down and preserve diagnostic state.

Use a fresh lab for each backend trial first. This avoids unnecessary hot-swap complexity. If interactive backend switching is added later: gate A1 down, stop old stage forwarding, remove only owned memberships, create/readback the replacement, then reconnect. At no point may both stages or a bypass forward.

For OpenFlow use `Lab.ovs('l1', ...)` and `unix:<lab.temp>/l1/br-policy.mgmt`, never the host's default OVS socket. Use `fail_mode=secure`, OpenFlow13, explicit outputs and a counted table-miss drop. Refuse NORMAL, FLOOD, controller fallback, hidden bypass memberships and unexpected flows. Do not remove unrelated objects to make verification pass.

Do not use `--bundle` while claiming an OpenFlow13-only path: OVS documents bundles as OpenFlow 1.4+. Keep A1 gated while replacing rules, wait for command completion and read back before admission. A future requirement for uninterrupted multi-rule replacement needs a separately tested transaction design.

For nftables use a dedicated owned `bridge` table and a forward base chain with drop policy, exact ingress/egress matches and per-rule counters. Load checked batches with `nft -c -f` followed by `nft -f`, then read JSON state. Keep the bridge unnumbered, without an unintended IPv6 endpoint. Detect interfering host/namespace filtering instead of flushing it. Never use `nft flush ruleset` or unload shared kernel modules.

Rollback restores a previously verified policy while gated, or leaves A1 disconnected if restoration cannot be verified. Never recover from a policy-install failure by enabling transparent forwarding. Close services and the owned lab in `finally`; do not run global cleanup against other labs.

## Shared policy semantics: resolve before coding two compilers

Read the checked `intent/teras-hub.yaml`; `compile_plan()` deliberately contains topology and stage but **does not contain policy rules**. C3 must carry the checked policy alongside the topology plan. Do not reconstruct it from hard-coded addresses or maintain two hand-written policies.

| Logical intent IDs | Required behavior in both backends |
|---|---|
| 10 / 20 | A1 to A2 TCP destination 8080, correct ingress, IPv4/IPv6 endpoint pair and opposite output |
| 11 / 21 | A2 to A1 TCP source 8080, correct reverse ingress and complete endpoint pair |
| 30 / 31 | ARP requests/replies for the declared pair, checking protocol sender/target addresses rather than expecting requests to have a unicast Ethernet destination |
| 32 / 33 | Declared IPv4 ICMP traffic between the endpoints |
| 34 / 35 | Declared IPv6 ICMP traffic plus explicitly defined ND expansion needed for that pair |
| No matching allow | Drop, including TCP 8081, unlisted UDP, tagged injection and unsupported traffic |

These are stateless rules. Source port 8080 plus ingress and both endpoints is narrower than source port alone, but still does not establish an existing connection. Do not add conntrack to only one backend or claim spoof-proof replies.

IPv6 ND is a concrete semantic gap: solicitation uses solicited-node multicast; DAD may use `::`; endpoints also have link-local addresses. Simply translating an endpoint pair into IPv6 source/destination matches breaks cold-start IPv6. Define a shared expansion for NS/NA with allowed target addresses, permitted source/destination forms, ingress/direction and hop limit 255. Inventory endpoint link-local addresses; constrain any DAD exception to the known endpoint target and direction. Reject RA/redirect and arbitrary multicast traffic. Test startup/DAD and cleared-neighbour resolution rather than relying on warm caches.

Record that expansion as an ADR-003 implementation clarification and mapping under logical rules 34/35. If the available backends cannot enforce equivalent conditions, stop and revise the contract with C1/C4; do not silently add broad ICMPv6 acceptance. Define ARP probe/gratuitous behavior the same way.

Keep IDs 10/11/20/21 unchanged for C5. Physical expansion can produce multiple entries per logical rule; store stable cookies/comments and the exact mapping. Normalize observed matches/actions, verify every entry and reject extras before reconstructing a logical rule. Expected intent is not proof of installed state. Fingerprints exclude packet counters, durations, nft handles and transient ofports, but include ordered semantics and bridge membership.

Specify priority and order explicitly, reconciling the schema's ordered list and rule-ID wording. Preserve intent order in fingerprints. All current rules allow, but deterministic priorities and fallback drops are still required.

Reject IP fragments consistently in both modes for the first implementation. Define/test the treatment of IPv6 extension headers and unusual Ethernet headers; unsupported cases must fail closed. Verify supported matches on the actual OVS build. Do not assume that nftables `ip6 nexthdr` and a parsed transport-protocol match treat extension headers identically.

## Acceptance gates and measurements

Run these in order; correctness precedes performance:

1. **Reproduce C2:** fresh Linux build, C1 validation, unchanged full C2 suite and saved-output checker. Require actual exit success and complete captures. Keep this transparent baseline separate.
2. **Compiler checks:** valid policy mapping, bad input/unsupported-feature rejection before writes, exact forward/reverse endpoints, ARP/ND expansion, stable IDs and unexpected-state detection. Test packet semantics, not just expected command strings.
3. **Unfiltered service calibration:** A2 serves identity `a2` on both 8080 and 8081 in both families. Verify both from A1 before filtering in a dedicated baseline. Keep services alive through each filtered trial; verify listener health locally during denied cases. Include B2's distinct identity.
4. **Backend correctness:** each mode allows IPv4/IPv6 8080 and ICMP, blocks 8081 and unlisted UDP, resolves ARP/ND from empty caches, and preserves B/BMS connectivity. Probe wrong ingress, wrong endpoint/source-port combinations, spoofed/foreign ARP/ND, VLAN tags, fragments and the agreed header edge cases. A forged packet matching the complete stateless allow tuple is an acknowledged limitation, not a test expected to fail.
5. **Isolation:** retain unrestricted C2 receiver calibration in its own run. With C3 active, calibrate A1/A2 receivers using permitted packets, then prove cross-tenant/BMS non-delivery with source capture, receiver readiness and policy counters. A1's raw UDP should now be blocked; do not edit C2's expected UDP success into an artificial pass. Ensure policy drops do not masquerade as proof of VLAN/VNI separation; retain independent baseline and unaffected-path checks.
6. **Failure and restoration:** repeat link 1, S1 and S2 outages/restorations using C2's expected routes/peers and allowed traffic. Verify 8080 remains usable, 8081 remains denied, and B/BMS stay isolated in each state. Do not invoke C2's entire unrestricted `verify()` and expect it to pass behind C3.
7. **Failure safety/readback:** malformed install, stale/missing port, changed ofport, absent socket, interrupted update, missing rule 10, extra permissive flow, nft conflict and failed rollback. Require no unintended admission. Reapplying identical policy yields an empty diff with no mutation.
8. **Fair comparison:** at least five balanced paired rounds, alternating nftables→OpenFlow and OpenFlow→nftables; fresh lab per variant and equal resources. Record warm-up, service readiness, neighbour state, probe count/duration, counters and system versions. Run C5 with experiment mode enabled and live recovery disabled; preserve the operator's original mode file by using a dedicated configuration copy.

For blocked traffic require emitted test packets, a healthy calibrated receiver, no delivered application payload and corresponding drop evidence. A curl timeout alone is insufficient. TCP connects alone are also insufficient for allowed identity tests. Capture drops, startup failures and incomplete runs invalidate affected trials; retain them as failures, never silently exclude them.

Measure separately: (a) render/validation time, (b) gated installation and readback time, (c) time until first verified usable service after admission, and (d) steady-state RTT/loss and allowed-service request time or throughput. Do not time expected denial timeouts as latency. Save raw observations, trial order and uncertainty/spread; do not pick a winner from command duration alone. Benchmark packet capture overhead must be identical or excluded from both timed runs.

## C4/C5/C6 handoff and completion

Provide OpenFlow as the integrated backend chosen in ADR-003, regardless of which backend wins a benchmark. A separate recommendation change requires updating the ADR and downstream contracts.

- C4 owns live writer locking, authenticated operations, intent/observed revisions and stale-plan rejection. Supply stage-scoped adapters/readback; do not enable writes through the existing validation-only C6 endpoint.
- C5 expects only missing IPv4 forward rule 10 to be repairable, with reply rule 11 and the remaining policy intact. Preserve that boundary, stable mappings and policy evidence. Keep live recovery disabled until C4 supports authoritative readback and operation-correlated verification.
- A real monitoring exporter must probe from A1's namespace; current Compose demo targets are simulated. Coordinate persistent A2 services instead of reusing C2's short-lived HTTP test fixture as a deployment.
- Keep C6 management host-loopback-only; do not publish OVS control sockets on tenant-accessible TCP ports.

C3 is complete when both implementations pass the same traffic matrix, failure safety and topology-regression gates; at least five balanced paired rounds have usable raw evidence; commands reproduce from a fresh image; readback/mapping are documented for C4; and ADR-003, both backend READMEs and the report reflect measured results. Full C4/C5/C6 integration against the actual lab is verified in the [Phase 5 acceptance](../../evidence/integration/phase5-run-01/acceptance.md).

## Technical references checked during this review

- [OVS ovs-ofctl manual](https://www.openvswitch.org/support/dist-docs/ovs-ofctl.8.html): explicit protocol selection, Unix management sockets and the OpenFlow 1.4 requirement for bundles.
- [OVS field reference](https://www.openvswitch.org/support/dist-docs/ovs-fields.7.html): protocol prerequisites, ARP/ND matches and `nd_target`.
- [Netfilter nft manual](https://netfilter.org/projects/nftables/manpage.html): bridge-family rules, check mode, JSON readback and IPv6 header matching.

Current manuals explain the approach; capabilities still need checking against the installed OVS 3.3.9 and actual host kernel before implementation is accepted.
