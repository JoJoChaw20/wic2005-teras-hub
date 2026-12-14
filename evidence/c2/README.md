# C2 validation record · 14 December 2026

**Passed on the clean image.** Run 03 completed nine model tests, two smoke checks and **812 live assertions** across seven phases. [Console](run-03/run.txt) · [All checks, timings and route sets](run-03/data/live/checks.json) · [Initial state](run-03/data/live/state.json) · [Final state](run-03/data/live/final-state.json)

The tested implementation is commit `a4dce33` on `feature/c2-topology`. The [intent](../../intent/teras-hub.yaml) passed YANG and preflight with canonical SHA-256 `ab9c0a022b4dc2a80cc1d29ce3da66a1ef09beb1a7c7c888c48b728c324e84a3`. The [compiled plan](run-03/data/plan.txt) retains all six /30s, three loopbacks, seven endpoints and overlapping addresses.

## Reproduction

Follow the [PowerShell instructions and pass criteria](../../topology/README.md) at the repository root. The build command was `docker build --no-cache --progress=plain -f topology/Dockerfile -t teras-c2:clean topology`. [Build log](rebuild/build.txt) records the Ubuntu base, package installation and image export. Application code comes from a read-only mount. The successful invocation used an empty output directory.

```powershell
if (Test-Path evidence/c2/run-03/run.txt) { throw "Use the fresh paths from topology/README.md for a rerun" }
docker run --rm --network none --privileged -v "${PWD}:/lab:ro" -v "${PWD}/evidence/c2/run-03/data:/evidence" teras-c2:clean sh tests/run_c2_tests.sh 2>&1 | Tee-Object -FilePath evidence/c2/run-03/run.txt
```

This command records the original paths. For a rerun use the fresh directory in the [lab guide](../../topology/README.md) to preserve the saved console. To inspect the committed files directly with Python 3, run `python tests/check_c2_evidence.py evidence/c2/run-03`. The expected last line is `PASS 812 checks, 7 phases, 67 PCAP files`. The checker compares PCAP records against tcpdump statistics, checks for foreign tenant markers at any port, and rejects incomplete results.

Docker Desktop 4.93.0, Engine 29.8.1, Linux 5.15.167.4-microsoft-standard-WSL2, FRR 8.4.4, Mininet 2.3.0, OVS 3.3.9 and tcpdump 4.99.4. The run lasted from 13:31:04 to 13:34:23 UTC. Mininet warned about resource limits. Use the timings as lab observations only.

## What was measured

| Fault | Down links | Failover observed | Restoration observed | Missed A1 → A2 samples, down / up |
|---|---|---:|---:|---:|
| L1–S1 link | 1 | 0.324 s | 1.373 s | 0 of 1 / 0 of 3 |
| S1 isolated | 1, 3, 5 | 0.361 s | 11.302 s | 0 of 1 / 0 of 22 |
| S2 isolated | 2, 4, 6 | 1.350 s | 7.647 s | 0 of 3 / 0 of 15 |

The clock starts before the first port change. A sample passes when the A1 → A2 IPv4 probe succeeds and all five OSPF views and six Linux routes match the expected state. The 60-second bound includes probe, command, polling and read-back time. These samples cannot rule out shorter interruptions. A spine outage disables all three fabric ports while retaining the running daemon.

- **Smoke.** [Five-node state](run-03/data/smoke/smoke.json) and [twelve-node state](run-03/data/live/smoke.json) show distinct namespaces. All six VTEP directions responded and [ICMP crossed a spine](run-03/data/live/underlay/s2.pcap).
- **Connectivity and identity.** Each phase passed 20 same-tenant ping tests and four HTTP identities. A1 received `a2` and B1 received `b2` at 10.3.1.20 and fd00:4903:1::20 on TCP 8080.
- **Isolation.** Each phase passed 20 same-tenant controls and 64 cross-tenant checks including BMS. All 448 negative tests observed zero deliveries to the wrong tenant. Direct-MAC UDP markers bypass the need for a gateway. [Example A1 capture](run-03/data/live/baseline/isolation/a1.pcap) and [B2 capture](run-03/data/live/baseline/isolation/b2.pcap) include transmitted and received frames.
- **Encapsulation.** Each phase passed three additional tenant probes during capture, both 1450-byte probes, the VNI check and the [outer IP length check](run-03/data/live/baseline/vxlan/mtu.json). All 67 final PCAPs matched the filter counts and reported zero kernel drops.
- **Counting.** 115 assertions per phase × 7, plus three failovers, three restorations and one final fabric check. The two smoke modes and nine model tests are separate.

## What actually crossed the spines

Each column counts VXLAN observations in `tcpdump -i any` across both ingress and egress. The counts include forwarded copies and replies. They are neither unique flow counts nor throughput figures. A header-only PCAP with zero matching packets is retained.

| Phase and decoded VNI counts | S1 | S2 |
|---|---:|---:|
| [Baseline](run-03/data/live/baseline/vxlan/summary.json) | 0 | 472 |
| [Link 1 down](run-03/data/live/down-link-1/vxlan/summary.json) | 0 | 466 |
| [Link 1 restored](run-03/data/live/restored-link-1/vxlan/summary.json) | 0 | 460 |
| [S1 down](run-03/data/live/down-spine-s1/vxlan/summary.json) | 0 | [460](run-03/data/live/down-spine-s1/vxlan/s2.pcap) |
| [S1 restored](run-03/data/live/restored-spine-s1/vxlan/summary.json) | 0 | 460 |
| [S2 down](run-03/data/live/down-spine-s2/vxlan/summary.json) | [464](run-03/data/live/down-spine-s2/vxlan/s1.pcap) | 0 |
| [S2 restored](run-03/data/live/restored-spine-s2/vxlan/summary.json) | 460 | 0 |

**Scope.** Both spines independently carried VNIs 100, 200 and 300. The six directed leaf routes regained two equal-weight Linux next hops after every restoration. Final L1 group 64 contains 45 via 10.3.0.2 and 60 via 10.3.0.6. The kernel reports `CONFIG_IP_ROUTE_MULTIPATH` unset. Healthy capture windows show one spine at a time. Simultaneous per-flow distribution remains unproven. The transparent policy stage, short-lived HTTP servers and deliberate port faults are C2 fixtures. No C3, C4, C5 or C6 integration pass is implied.

## Investigation and failed attempts

1. [Default Zebra and proposed workaround](investigation/zebra.txt). The original underlay passed startup and link loss, then timed out at restoration. FRR selected both next hops but L1's group 25 retained only ID 18. Disabling kernel nexthop objects timed out at startup. [Raw inline-route inspection](investigation/inline.txt) showed rejected multipath routes.
2. [Short retention trial](investigation/keep.txt). `zebra nexthop-group keep 1` allowed group 25 to retire and group 36 to appear with IDs 18 and 35. The diagnostic repeated link 1 down for eight seconds and inspected Linux and FRR state after link-up. See [ADR-002](../../docs/adr/ADR-002.md) for the decision.
3. [Run 01](run-01/run.txt) stopped at the outer MTU check. Both endpoint pings succeeded but [452 of 472 observations](run-01/data/live/baseline/vxlan/capture.json) were saved, missing the IPv6 request in the decode.
4. [Run 02](run-02/run.txt) tried immediate delivery while writing directly to the Windows mount. [388 kernel drops](run-02/data/live/baseline/vxlan/capture.json) invalidated the capture. Neither partial run reached the fault phases.
5. [Run 03](run-03/run.txt) used immediate capture into Linux temporary storage with a larger receive buffer. Each closed file was copied to the evidence directory. The full suite then passed from the beginning with the original MTU checks intact.
