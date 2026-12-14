# C2 underlay and tenant lab

Sim Jing Jia (4919) · [ADR-002](../docs/adr/ADR-002.md) · [Addresses](../docs/architecture/ADDRESSING_PLAN.md) · [Results](../evidence/c2/README.md) · [C3/C4 handoff](INTEGRATION.md)

This is a disposable C2 development lab. The A1 policy stage is transparent until C3 installs its rules. Use the integrated C4 service for normal changes once it exists.

## Reproduce from PowerShell

Start Docker Desktop in Linux-container mode and run from the repository root. Use a dedicated lab machine. The container needs privileged namespace, veth, TUN/TAP and native VXLAN support. It uses userspace OVS and does not require the OVS kernel datapath. No external connectivity is needed once the image is built.

```powershell
docker build --no-cache --progress=plain -f topology/Dockerfile -t teras-c2:clean topology
if ($LASTEXITCODE -ne 0) { throw "C2 build failed" }

$run = Join-Path $PWD (".cache/c2-" + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path "$run/data" -ErrorAction Stop | Out-Null
docker run --rm --network none --privileged -v "${PWD}:/lab:ro" -v "${run}/data:/evidence" teras-c2:clean sh tests/run_c2_tests.sh 2>&1 | Tee-Object -FilePath "$run/run.txt"
if ($LASTEXITCODE -ne 0) { throw "C2 failed. Inspect $run" }
```

Run the build once, then use a new output directory for every suite. The read-only repository provides the code and intent. Only the evidence directory is writable on the host. The runner rejects a nonempty destination. The image installs Ubuntu 24.04 packages at build time. Check actual versions in `run.txt` when comparing runs.

## What must pass

| Stage | Pass criteria |
|---|---|
| Model and plan | Unit tests pass. C1 validates the exact YAML against YANG and preflight before node creation. The plan contains five fabric devices, six links, seven attachments and six native tunnel devices. |
| Smoke | Five separate fabric namespaces, expected FULL OSPF router IDs, two equal-weight gateways per directed remote VTEP route, all six ping directions and a spine ICMP capture. The full lab repeats this with twelve distinct namespaces. |
| Tenant connectivity | Ping answers for both families in both directions for A1/A2, B1/B2 and every BMS pair. Review packet counts in the raw output for loss. |
| MTU and VXLAN | All three VNIs appear across the spine captures. A1 → A2 uses 1422 bytes of ICMPv4 payload and 1402 of ICMPv6 payload with fragmentation disabled. Both 1450-byte IP probes must succeed and both inner requests must appear in 1500-byte outer IP packets. |
| HTTP identity | A1 must receive `a2` and B1 must receive `b2` from the identical IPv4 and IPv6 service addresses on TCP 8080. |
| Isolation | Send two uniquely marked UDP frames per ordered device pair and family, directly to the target MAC. Both must be captured leaving the source. Every same-tenant destination must see a marker. Every other target, including BMS in either direction, must see zero. Receiver calibration prevents a missing route or a broken capture from counting as isolation. |
| Faults in sequence | Disable link 1, then all three S1 ports, then all three S2 ports. Restore each before the next fault. Within 60 seconds require the exact remaining FULL peers and shortest OSPF gateways plus a successful A1 → A2 probe. The L2 ↔ L3 routes retain both gateways during link 1 loss. All VNIs must traverse the survivor during a spine outage. |
| Restoration | Within 60 seconds require all adjacencies FULL, both expected gateways on each of six Linux routes and a successful probe. Repeat all tenant tests in each down and restored state. Check the complete fabric once more at the end. |

A spine outage means all its fabric ports are down. It does not emulate a daemon crash or two simultaneous faults. Observed times include commands, probes, polling and state reads. Test traffic is synthetic and controlled. A two-member route is insufficient evidence of equal load sharing. Compare both `vxlan/summary.json` files across phases and inspect the captures.

## Check a finished run

```powershell
python tests/check_c2_evidence.py $run
$checks = Get-Content -Raw "$run/data/live/checks.json" | ConvertFrom-Json
$checks | Group-Object phase | Format-Table Name,Count
$checks | Where-Object { -not $_.passed }
$checks | Where-Object { $_.test -match '^(failover|restore)-' } |
    Select-Object test, @{Name='Seconds';Expression={$_.detail.observed_s}}, @{Name='Misses';Expression={$_.detail.failed_probes}}
Get-Content "$run/data/live/down-spine-s1/vxlan/summary.json"
Get-Content "$run/data/live/down-spine-s2/vxlan/summary.json"
```

Require a successful container exit, two `PASS smoke` lines, seven traffic phases and a final `PASS ... live checks` line. A partial checks file alone cannot prove completion. The failed-check query must be empty. Both summaries should have entries for 100, 200 and 300 only on the surviving spine. In Wireshark open the survivor's PCAP with `udp.dstport == 4789`, expand VXLAN and compare the outer VTEP addresses with the inner tenant addresses. In the endpoint captures, look for `TERAS-` markers on UDP port 39002. The saved `mtu.json` is a tcpdump decode filtered to outer IP length 1500.

## Interactive checks

```powershell
docker run --rm -it --network none --privileged -v "${PWD}:/lab:ro" teras-c2:clean python3 topology/c2_lab.py cli --evidence /tmp/cli
```

At the Mininet prompt check the two gateways, A/B overlap, and BMS connectivity.

```text
nodes
l1 ip route show 10.3.0.102/32
l1 ip nexthop show
l1 ip -d link show vx100
a1 ping -c 2 10.3.1.20
b1 ping -6 -c 2 fd00:4903:1::20
sensor ping -c 2 10.3.2.20
exit
```

Match the route's `nhid` to its group and then its two member IDs, via 10.3.0.2 on eth1 and 10.3.0.6 on eth2. IDs vary. VXLAN 100 must show local 10.3.0.101, remote 10.3.0.102 and destination port 4789. The short-lived HTTP servers run only during `test`. Ping to an overlapping address alone cannot identify the receiving tenant.

## Runtime and troubleshooting

- `plan`, `smoke`, `test` and `cli` are separate modes of `python3 topology/c2_lab.py`. For an individual mode use a fresh `--evidence` path. The lab stops its own daemons and nodes on exit. Docker removes the disposable container.
- FRR runs in each fabric namespace with private sockets. Leaves each run a private OVSDB and userspace `ovs-vswitchd`. Routed uplinks stay off tenant bridges. Fixed-peer [VXLAN mappings](../overlays/README.md) carry both tenant IP families over IPv4. Endpoint TX checksum offload is disabled to avoid corrupt TCP checksums on the userspace path.
- FRR keeps unused next-hop groups for one second. This avoids reusing a pruned group after a tested outage. Do not disable kernel next hops on this WSL2 build. See the [comparison logs](../evidence/c2/README.md). A shorter-than-one-second flap was not tested.
- If a stage fails, retain `run.txt`, `error.txt`, `daemon-logs/`, partial checks and PCAPs. Inspect `state.json`, `smoke.json` and the expected/actual route sets. Mininet can warn about resource limits in Docker. Do not use these timings as hardware benchmarks. A capture error or kernel drop invalidates that stage.
