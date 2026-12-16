# C3 paired validation on Ubuntu

The isolated C3 experiment passed five alternating paired rounds (10 trials), with C5 live repair disabled. The strict offline validator independently checked 2,684 packet cases: 122 per baseline trial plus six outage/restoration phases per backend in the first round. The archive was validated again after download. All 18 C3 unit tests passed in the same image before the run.

The separate C2 regression passed 812 live checks. Its offline checker passed seven phases and 67 PCAPs. C2 ran before the C3 capture-only fix; the tested topology source is identical. See [C2 audit](c2-audit.txt), [run log](run.txt), [manifest](c3/manifest.json), [raw measurements and spread](c3/comparison.md), [CSV](c3/comparison.csv), [source hashes](source-sha256.txt) and [environment](environment.txt).

## Capture correction

The earlier VM experiment completed its trials but failed offline validation: one capture saved 85 packets while the filter counted 90, with zero reported kernel drops. That run remains diagnostic in `/home/c3/lab/evidence/data/c3`; it is not included as a passing comparison here.

C3 now waits two extra seconds after its generated traffic, checks every PCAP against tcpdump's captured/filter/drop counts before using it, and retries an incomplete capture up to three times. It preserves every attempt. Policy assertion failures are never retried. The strict offline validator was not relaxed, and the shared C2 capture helper was not changed. This fresh run needed zero retries: every phase succeeded on attempt 01. The phase root holds the selected validated captures published here. Duplicate attempt directories and generated daemon state/logs are excluded from Git; the complete local/VM archive retains them.

## Measured comparison and recommendation

Both methods passed the same IPv4/IPv6 policy, endpoint identity, ARP/ND, 8080 allow/reply, 8081 deny, spoofing, fragment/header, MTU, default-deny, idempotency and drift checks. Fixed MACs, source ports, warm-up, request schedule, hosts and resources match across backends. First-round link and spine outages/restorations passed with the policy installed.

Selected values below are medians across five trials. Curl values are medians of the per-trial request medians; ping values are medians of per-trial mean RTT. The complete min/median/max spread is in the linked comparison.

| Metric | nftables | OpenFlow |
|---|---:|---:|
| Install plus readback | 146.418 ms | 136.270 ms |
| Total preparation | 310.635 ms | 214.411 ms |
| Admission to service | 2.366 s | 2.393 s |
| IPv4 curl time_total | 2.531 ms | 3.246 ms |
| IPv6 curl time_total | 2.543 ms | 3.403 ms |
| IPv4 ping mean RTT | 0.746 ms | 0.850 ms |
| IPv6 ping mean RTT | 0.820 ms | 0.804 ms |
| IPv4/IPv6 measured ping loss | 0% / 0% | 0% / 0% |

Retain OpenFlow as ADR-003's integrated baseline because stable rule IDs, explicit flow ownership and readback fit the planned C4/C5 integration. These observations provide no consistent overall speed winner: nftables had lower median HTTP latency, while OpenFlow had lower preparation time and slightly lower median IPv6 RTT. Nftables remains a validated alternative with a direct bridge ruleset. The result does not justify changing the agreed baseline solely on speed.

This is one 1-vCPU/1-GB Ubuntu VM using VirtualBox's Windows compatibility execution mode. Mininet warned about resource limits. Trials alternate order, but five pairs do not establish statistical significance. HTTP uses a fixed offered request schedule; this is not a saturation-throughput benchmark. Admission includes link readiness and neighbour discovery. Installation timing includes verification. These are software lab observations, not hardware-switch results or stateful-session security guarantees.

## Reproduction and integration boundary

Use the [comparison instructions](../../../comparison/README.md) on a compatible Linux kernel and a fresh writable evidence directory. The source mount can be read-only; temporary unit-test data now uses the OS temporary directory.

`python -B -m comparison.evidence evidence/c3/run-04/c3`

`python -B tests/check_c2_evidence.py evidence/c3/run-04/c2`

The transferred archive SHA-256 was `74e13d0142eeb40a2f51ced8cf5ab4a0d9d0613ed4efd7de22e5da20ceaaf8b0`. Test source hashes match the workspace. Existing ADR documents, shared intent/schema, recovery and security implementations were not modified. C4's persistent writer service and live C4/C5/C6 deployment remain separate team integration work; this run validates the isolated C3 job against the implemented C2 network.
